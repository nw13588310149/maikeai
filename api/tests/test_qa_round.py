"""2026-12-09 排查清单里几条的回归测试：没发出去的再发一次、留着不发的原因、被平台拦过后的减量期、
站内信标题带账号名、抖音不声明私信、战报里的时长说法（契约第 31.2、32、33 节）。"""

from __future__ import annotations

from datetime import timedelta, timezone

from api.core.db import utcnow
from api.flow.jobs import human_minutes
from api.mk import consts
from api.mk.limits import RISK_COOLDOWN_DAYS, caps_today, risk_cooldown_until
from api.mk.models import OutreachAction, PlatformAccount
from api.mk.results import account_title
from api.mk.time_filter import CN_TZ

from .mk_helpers import make_logged_in_account, register_merchant
from .test_engage_order import _seed


def _failed(db, action: OutreachAction, code: str) -> None:
    row = db.get(OutreachAction, action.id)
    row.state = consts.ACTION_FAILED
    row.error_code = code
    row.error = "当时的错误说明"
    row.job_id = 999
    db.commit()


def test_failed_reply_can_be_sent_again(client, db):
    user = register_merchant(client, db, "13995200001")
    _, account = make_logged_in_account(client, db, user)
    made = _seed(db, user, account["id"], {})
    _failed(db, made["old"], "selector_broken")
    _failed(db, made["new"], "target_gone")
    ids = [made["old"].id, made["new"].id]
    r = client.post("/api/v1/actions/batch", headers=user["h"], json={"ids": ids, "op": "retry"}).json()
    assert r["ok"] == 1 and [item["id"] for item in r["failed"]] == [made["new"].id]
    db.expire_all()
    again = db.get(OutreachAction, made["old"].id)
    assert again.state == consts.ACTION_APPROVED and again.job_id is None and again.error_code is None and again.error is None
    # 对方的内容已经没了：再发也没用，原样留着
    assert db.get(OutreachAction, made["new"].id).state == consts.ACTION_FAILED
    # 不是「没发出去」的不能再发
    r = client.post("/api/v1/actions/batch", headers=user["h"], json={"ids": [made["old"].id], "op": "retry"}).json()
    assert r["ok"] == 0 and r["failed"]


def test_held_reason_shows_on_replies_outside_the_time_range(client, db):
    today = utcnow().replace(tzinfo=timezone.utc).astimezone(CN_TZ).date()
    options = {
        "engage_time_range": "custom",
        "engage_date_from": (today - timedelta(days=3)).isoformat(),
        "engage_date_to": (today + timedelta(days=1)).isoformat(),
    }
    user = register_merchant(client, db, "13995200002")
    _, account = make_logged_in_account(client, db, user)
    made = _seed(db, user, account["id"], options)
    items = client.get("/api/v1/actions?state=approved", headers=user["h"]).json()["items"]
    held = {item["id"]: item["held"] for item in items}
    assert held == {made["old"].id: "time_range", made["new"].id: None}


def test_caps_are_halved_for_a_few_days_after_the_platform_stops_the_account(client, db):
    user = register_merchant(client, db, "13995200003")
    _, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    row.warmup_from = None
    db.commit()
    normal = caps_today(db, row)
    assert risk_cooldown_until(row) is None
    assert client.get(f"/api/v1/accounts/{row.id}", headers=user["h"]).json()["risk_cooldown_until"] is None

    row.risk_at = utcnow() - timedelta(days=1)
    db.commit()
    cooled = caps_today(db, row)
    assert risk_cooldown_until(row) is not None
    for key, value in normal.items():
        assert cooled[key] == (max(1, value // 2) if value > 0 else 0), key
    assert client.get(f"/api/v1/accounts/{row.id}", headers=user["h"]).json()["risk_cooldown_until"]

    row.risk_at = utcnow() - timedelta(days=RISK_COOLDOWN_DAYS, minutes=1)
    db.commit()
    assert risk_cooldown_until(row) is None and caps_today(db, row) == normal


def test_account_notice_title_names_the_account():
    named = PlatformAccount(platform="douyin", nickname="生如夏花")
    assert account_title(named, "账号已风控暂停") == "账号已风控暂停：抖音「生如夏花」"
    unnamed = PlatformAccount(platform="xhs", nickname=None, label=None)
    assert account_title(unnamed, "账号需要重新登录") == "账号需要重新登录：小红书账号"


def test_douyin_does_not_declare_dm():
    assert "dm" not in consts.PLATFORM_CAPABILITIES["douyin"]
    assert "reply" in consts.PLATFORM_CAPABILITIES["douyin"]


def test_human_minutes():
    assert human_minutes(45) == " 45 分钟"
    assert human_minutes(60) == " 1 小时"
    assert human_minutes(867) == " 14 小时 27 分钟"
    assert human_minutes(0) == " 0 分钟"
