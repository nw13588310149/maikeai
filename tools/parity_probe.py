"""接口返回结构探针：在一个后端项目里跑一遍固定场景，把各接口返回的 JSON 结构打印出来。

由 `check_parity.py` 分别对 `product/` 和 `marketing/` 调用，不直接使用。
用法：`python parity_probe.py <项目根目录>`（项目根目录下要有 `api` 包）。

只用临时目录里的 SQLite 库，不读写项目自己的数据。
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

_tmp = Path(tempfile.mkdtemp(prefix="mk-parity-"))
os.environ["APP_ENV"] = "test"
os.environ["APP_MASTER_KEY"] = base64.b64encode(secrets.token_bytes(32)).decode()
os.environ["DATABASE_URL"] = f"sqlite:///{(_tmp / 'probe.db').as_posix()}"
os.environ["ENABLE_MOCK_PAY"] = "1"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from api.billing import service as billing  # noqa: E402
from api.core import site  # noqa: E402
from api.core.db import get_engine, new_session  # noqa: E402
from api.db_init import upgrade  # noqa: E402
from api.main import create_app  # noqa: E402
from api.models import Order, Plan, User  # noqa: E402
from api.seed import seed  # noqa: E402
from api.tests.helpers import make_admin, register  # noqa: E402

PREFIX = "/api/v1"
shapes: dict[str, object] = {}
errors: dict[str, str] = {}


def shape(value):
    """把 JSON 值化成只剩键名的结构：字典保留键，列表取第一个元素，其余记成 v。"""
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    return "v"


def call(client, label: str, method: str, path: str, headers: dict, **kw):
    """调一个接口并记录返回结构；非 200 记到 errors。返回解析后的 JSON（失败时为 None）。"""
    try:
        response = client.request(method, PREFIX + path, headers=headers, **kw)
    except Exception as exc:  # noqa: BLE001  探针要把所有失败都记下来
        errors[label] = f"异常 {type(exc).__name__}: {exc}"
        return None
    if response.status_code != 200:
        errors[label] = f"HTTP {response.status_code}: {response.text[:200]}"
        return None
    try:
        data = response.json()
    except ValueError:
        shapes[label] = "非 JSON"
        return None
    shapes[label] = shape(data)
    return data


def main() -> None:
    upgrade(get_engine())
    db = new_session()
    seed(db)

    with TestClient(create_app()) as client:
        admin = register(client)
        make_admin(db, admin["user"]["id"])
        ah = admin["h"]

        # 代理链：a（1 级代理）→ b（2 级）→ c（普通用户），c 的付费给 b 产生佣金
        a = register(client)
        ua = db.get(User, a["user"]["id"])
        ua.agent_level = 1
        db.commit()
        b = register(client, invite=a["user"]["invite_code"])
        call(client, "POST /agent/apply", "POST", "/agent/apply", b["h"])
        c = register(client, invite=b["user"]["invite_code"])
        ch = c["h"]
        uid = c["user"]["id"]

        site.put(db, "bank", {**site.get(db, "bank"), "enabled": True})
        db.commit()

        plan = db.scalars(select(Plan).where(Plan.enabled.is_(True), Plan.price_cents > 0)
                          .order_by(Plan.sort_order, Plan.id)).first()

        # 一笔真实渠道已付的套餐订单
        created = call(client, "POST /orders (plan)", "POST", "/orders", ch, json={"kind": "plan", "plan_id": plan.id})
        no1 = created["order_no"] if created else None
        if no1:
            order = db.scalar(select(Order).where(Order.order_no == no1))
            billing.mark_paid(db, no1, order.amount_cents, channel="alipay", trade_no="T" + no1)
            db.commit()
            billing.after_paid(order.id)
            db.expire_all()

        # 一笔银行转账、用户已点「我已转账」的订单
        created = call(client, "POST /orders (plan 2)", "POST", "/orders", ch, json={"kind": "plan", "plan_id": plan.id})
        no2 = created["order_no"] if created else None
        if no2:
            call(client, "GET /orders/{no}/pay-options", "GET", f"/orders/{no2}/pay-options", ch)
            call(client, "POST /orders/{no}/pay (bank)", "POST", f"/orders/{no2}/pay", ch, json={"pay_type": "bank"})
            call(client, "POST /orders/{no}/claim-transfer", "POST", f"/orders/{no2}/claim-transfer", ch)

        # 商家端
        for label, path, headers in (
            ("GET /me", "/me", ch),
            ("GET /me/sessions", "/me/sessions", ch),
            ("GET /plans", "/plans", ch),
            ("GET /recharge-packages", "/recharge-packages", ch),
            ("GET /billing/config", "/billing/config", ch),
            ("GET /wallet", "/wallet", ch),
            ("GET /orders", "/orders", ch),
            ("GET /messages", "/messages", ch),
            ("GET /messages/unread-count", "/messages/unread-count", ch),
            ("GET /agent", "/agent", b["h"]),
            ("GET /agent/commissions", "/agent/commissions", b["h"]),
            ("GET /agent/downlines", "/agent/downlines", b["h"]),
            ("GET /agent/withdrawals", "/agent/withdrawals", b["h"]),
        ):
            call(client, label, "GET", path, headers)
        if no1:
            call(client, "GET /orders/{no}", "GET", f"/orders/{no1}", ch)

        # 管理端的改动类接口
        body = {"delta_cents": 1000, "remark": "活动补偿", "request_id": uuid.uuid4().hex}
        call(client, "POST /admin/users/{uid}/balance", "POST", f"/admin/users/{uid}/balance", ah, json=body)
        call(client, "PATCH /admin/users/{uid}", "PATCH", f"/admin/users/{uid}", ah, json={"nickname": "测试用户"})
        if no1:
            body = {"amount_cents": 100, "reason": "部分退款", "to_balance": True}
            call(client, "POST /admin/orders/{no}/refund", "POST", f"/admin/orders/{no1}/refund", ah, json=body)
        cards = call(client, "POST /admin/cardkeys", "POST", "/admin/cardkeys", ah,
                     json={"kind": "balance", "count": 2, "amount_cents": 1000})
        batch_no = cards.get("batch_no") if isinstance(cards, dict) else None

        # 管理端的查询类接口
        for label, path in (
            ("GET /admin/dashboard", "/admin/dashboard"),
            ("GET /admin/users", "/admin/users"),
            ("GET /admin/users/{uid}", f"/admin/users/{uid}"),
            ("GET /admin/orders", "/admin/orders"),
            ("GET /admin/orders?claimed=true", "/admin/orders?claimed=true"),
            ("GET /admin/pay-notifies", "/admin/pay-notifies"),
            ("GET /admin/merchants", "/admin/merchants"),
            ("GET /admin/plans", "/admin/plans"),
            ("GET /admin/recharge-packages", "/admin/recharge-packages"),
            ("GET /admin/cardkeys/batches", "/admin/cardkeys/batches"),
            ("GET /admin/agent-rates", "/admin/agent-rates"),
            ("GET /admin/withdrawals", "/admin/withdrawals"),
            ("GET /admin/reports/daily", "/admin/reports/daily?days=2"),
            ("GET /admin/audit", "/admin/audit"),
        ):
            call(client, label, "GET", path, ah)
        if no1:
            call(client, "GET /admin/orders/{no}", "GET", f"/admin/orders/{no1}", ah)
        if batch_no:
            call(client, "GET /admin/cardkeys?batch_no", "GET", f"/admin/cardkeys?batch_no={batch_no}", ah)
        if no2:
            body = {"amount_cents": plan.price_cents}
            call(client, "POST /admin/orders/{no}/confirm-paid", "POST", f"/admin/orders/{no2}/confirm-paid", ah, json=body)

    db.close()
    print("@@PROBE@@" + json.dumps({"shapes": shapes, "errors": errors}, ensure_ascii=False))


if __name__ == "__main__":
    main()
