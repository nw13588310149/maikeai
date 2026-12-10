"""支付路由：选商户、下单、回调、查单、关单、退款。

用户在收银台只选“支付宝 / 微信支付 / 银行转账 / 余额”，后端按环境和商户配置决定走哪个渠道：
  官方渠道（alipay / wechat）与聚合渠道（shengpay / lakalapay）一起按优先级排序，
  过滤掉停用、不在生效时段、金额超限、当前环境不支持的商户。
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from .. import notify
from ..billing import service as billing
from ..core import site
from ..core.config import get_settings
from ..core.crypto import decrypt_json, encrypt_json, random_code
from ..core.db import utcnow
from ..core.errors import AppError, Conflict
from ..core.security import audit
from ..core.util import cn_now, new_order_no, yuan
from ..models import Merchant, Order, PayNotify, Plan, Refund, User
from .base import OrderInfo, PayAction, PaymentChannel, PaymentError, Scene, SignatureError
from .mock import MockChannel
from .registry import get_class

log = logging.getLogger("payments")

PAY_TYPES = {"alipay": "支付宝", "wechat": "微信支付", "bank": "银行转账", "balance": "余额支付"}


# ───────────────────────── 商户 ─────────────────────────
def merchant_config(m: Merchant) -> dict:
    return decrypt_json(m.config_enc, aad=f"merchant:{m.channel}")


def save_merchant_config(m: Merchant, config: dict) -> None:
    m.config_enc = encrypt_json(config, aad=f"merchant:{m.channel}")


def notify_url(m: Merchant) -> str:
    return f"{get_settings().public_base_url}/api/v1/pay/notify/{m.channel}/{m.id}"


def channel_of(m: Merchant) -> PaymentChannel:
    cls = get_class(m.channel)
    methods = [x for x in (m.methods or "").split(",") if x] or None
    return cls(m.id, merchant_config(m), sandbox=m.sandbox, notify_url=notify_url(m), enabled_methods=methods)


def _in_window(m: Merchant) -> bool:
    if not m.time_start or not m.time_end:
        return True
    now = cn_now().strftime("%H:%M")
    if m.time_start <= m.time_end:
        return m.time_start <= now <= m.time_end
    return now >= m.time_start or now <= m.time_end


def candidates(db: Session, pay_type: str, scene: Scene, amount: int) -> list[tuple[Merchant, PaymentChannel, str]]:
    out = []
    rows = db.scalars(select(Merchant).where(Merchant.enabled.is_(True)).order_by(Merchant.priority.desc(), Merchant.id))
    for m in rows:
        if m.channel in ("bank", "admin") or not _in_window(m):
            continue
        if amount < (m.min_cents or 0) or (m.max_cents and amount > m.max_cents):
            continue
        try:
            ch = channel_of(m)
        except Exception as e:
            log.warning("商户 %s 参数无法加载：%s", m.id, e)
            continue
        method = ch.method_for(pay_type, scene)
        if method:
            out.append((m, ch, method))
    return out


def _mock_allowed() -> bool:
    return get_settings().enable_mock_pay


def order_info(o: Order) -> OrderInfo:
    try:
        action_info = (json.loads(o.pay_action) or {}).get("info") or {} if o.pay_action else {}
    except (ValueError, AttributeError):
        action_info = {}
    sess = object_session(o)
    plan = sess.get(Plan, o.plan_id) if sess is not None and o.plan_id else None
    return OrderInfo(order_no=o.order_no, amount_cents=o.amount_cents, subject=o.title, created_at=o.created_at,
                     expire_at=o.expire_at, trade_no=o.channel_trade_no, paid_cents=o.paid_cents, method=o.pay_method,
                     buyer_id=str(o.user_id or ""), plan_code=plan.code if plan else "",
                     action_info=action_info if isinstance(action_info, dict) else {})


def qr_code(db: Session, pay_type: str) -> str:
    """后台配置的个人收款码内容；没开启或没配返回空串。"""
    cfg = site.get(db, "qrpay")
    return str(cfg.get(pay_type) or "").strip() if cfg["enabled"] else ""


def manual_only(db: Session) -> bool:
    """微信、支付宝是否只能走个人收款码：配了收款码，又没有启用中的在线支付商户。
    这时付款要等客服人工核对，不能及时到账，下单前的页面据此提示并引导用卡密。"""
    if not (qr_code(db, "wechat") or qr_code(db, "alipay")):
        return False
    online = db.scalar(select(Merchant.id).where(Merchant.enabled.is_(True), Merchant.channel.notin_(("bank", "admin"))).limit(1))
    return online is None


# ───────────────────────── 收银台 ─────────────────────────
def alipay_only(db: Session) -> bool:
    """后台「收银台只用支付宝」：开着时收银台只列支付宝，其他方式也不能发起。"""
    return bool(site.get(db, "billing").get("alipay_only"))


def options(db: Session, user: User, order: Order, scene: Scene) -> list[dict]:
    out = []
    only = alipay_only(db)
    for pay_type in (("alipay",) if only else ("wechat", "alipay")):
        cands = candidates(db, pay_type, scene, order.amount_cents)
        item = {"type": pay_type, "name": PAY_TYPES[pay_type], "available": bool(cands)}
        if not cands and qr_code(db, pay_type):
            item.update(available=True, manual=True)
        elif not cands and pay_type == "alipay" and scene.kind == "wechat":
            other = candidates(db, "alipay", Scene(kind="mobile"), order.amount_cents)
            if other or _mock_allowed():
                item.update(available=False, guide="open_in_browser",
                            reason="微信里不能使用支付宝，请点右上角“…”选择“在浏览器打开”")
        elif not cands and _mock_allowed():
            item.update(available=True, mock=True)
        elif not cands:
            item["reason"] = "暂不可用"
        out.append(item)
    if only:
        return out
    bank = site.get(db, "bank")
    out.append({"type": "bank", "name": PAY_TYPES["bank"], "available": bool(bank["enabled"]),
                **({} if bank["enabled"] else {"reason": "暂未开通"})})
    if order.kind == "plan" and site.get(db, "billing")["balance_pay_enabled"]:
        enough = user.balance_cents >= order.amount_cents
        out.append({"type": "balance", "name": PAY_TYPES["balance"], "available": enough,
                    "balance_cents": user.balance_cents, **({} if enough else {"reason": "余额不足"})})
    return out


def _close_previous(db: Session, order: Order, keep_merchant: int | None) -> None:
    if order.merchant_id and order.merchant_id != keep_merchant:
        m = db.get(Merchant, order.merchant_id)
        if m:
            try:
                channel_of(m).close(order_info(order))
            except Exception as e:
                log.info("关闭旧支付单失败 %s: %s", order.order_no, e)


def start(db: Session, user: User, order: Order, pay_type: str, scene: Scene) -> dict:
    if order.user_id != user.id:
        raise AppError("订单不存在", status=404)
    if order.status != billing.PENDING:
        raise Conflict("订单状态已变化", code="order_not_pending")
    if order.expire_at <= utcnow():
        billing.close_order(db, order, "timeout")
        db.commit()
        raise Conflict("订单已超时关闭，请重新下单", code="order_expired")
    if order.claimed_paid_at:
        raise Conflict("你已提交付款，客服正在核对，请稍候", code="order_claimed")
    if order.plan_id:
        plan = db.get(Plan, order.plan_id)
        if plan:
            billing.check_plan_limit(db, user.id, plan, exclude_order_id=order.id)
    if pay_type != "alipay" and alipay_only(db):
        raise AppError("现在只支持支付宝付款", code="pay_type_closed")
    if pay_type == "balance":
        billing.pay_with_balance(db, order, user)
        db.commit()
        billing.after_paid(order.id)
        return {"action": {"type": "paid"}, "paid": True}
    if pay_type == "bank":
        bank = site.get(db, "bank")
        if not bank["enabled"]:
            raise AppError("银行转账暂未开通")
        info = {k: bank[k] for k in ("account_name", "account_no", "bank_name", "alipay_account", "note")}
        return _start_manual(db, order, "bank", "transfer", PayAction(type="offline", info=info, method="transfer"))
    if pay_type not in ("alipay", "wechat"):
        raise AppError("不支持的支付方式")
    cands = candidates(db, pay_type, scene, order.amount_cents)
    if not cands:
        code = qr_code(db, pay_type)
        if code:
            action = PayAction(type="manual_qr", code=code, method=pay_type, info={"note": site.get(db, "qrpay")["note"]})
            return _start_manual(db, order, "qrpay", pay_type, action)
        if pay_type == "alipay" and scene.kind == "wechat":
            return {"action": PayAction(type="guide", message="微信里不能使用支付宝，请点右上角“…”选择“在浏览器打开”").to_dict(),
                    "paid": False}
        if _mock_allowed():
            ch, m, method = MockChannel(0, {}), None, "mock"
            cands = [(m, ch, method)]
        else:
            raise AppError(f"{PAY_TYPES[pay_type]}暂不可用，请换一种方式", code="pay_unavailable")
    last_error = None
    for m, ch, method in cands:
        try:
            action = ch.create(order_info(order), scene, method)
        except PaymentError as e:
            last_error = str(e)
            log.warning("下单失败 merchant=%s order=%s: %s", m.id if m else 0, order.order_no, e)
            continue
        _close_previous(db, order, m.id if m else None)
        order.merchant_id = m.id if m else None
        order.pay_channel = m.channel if m else "mock"
        order.pay_method = action.method or method
        order.scene = scene.kind
        order.pay_action = json.dumps(action.to_dict(), ensure_ascii=False)
        db.commit()
        return {"action": action.to_dict(), "paid": False}
    raise AppError(f"下单失败：{last_error or '渠道暂不可用'}", code="pay_create_failed")


def _start_manual(db: Session, order: Order, channel: str, method: str, action: PayAction) -> dict:
    """人工核对的付款方式（转账、个人收款码）：发一个备注码，用户付完点“我已支付”，等客服核对。"""
    _close_previous(db, order, None)
    if not order.transfer_code:
        code = random_code(6, "23456789")
        while db.scalar(select(Order.id).where(Order.transfer_code == code, Order.status == billing.PENDING)):
            code = random_code(6, "23456789")
        order.transfer_code = code
    order.pay_channel, order.pay_method, order.merchant_id = channel, method, None
    # 客服核对需要时间，留足一天，避免用户刚付完订单就超时关闭
    order.expire_at = max(order.expire_at, utcnow() + timedelta(hours=24))
    action.info = {**(action.info or {}), "amount": yuan(order.amount_cents), "remark_code": order.transfer_code}
    order.pay_action = json.dumps(action.to_dict(), ensure_ascii=False)
    db.commit()
    return {"action": action.to_dict(), "paid": False}


# ───────────────────────── 回调与查单 ─────────────────────────
def handle_notify(db: Session, channel_code: str, merchant_id: int, headers: dict[str, str],
                  body: bytes) -> tuple[int, str, str]:
    rec = PayNotify(channel=channel_code, merchant_id=merchant_id, raw_body=body.decode("utf-8", "replace")[:20000],
                    headers=json.dumps({k: v for k, v in headers.items() if k.lower().startswith(("wechatpay", "content", "x-"))}))
    db.add(rec)
    db.commit()
    m = db.get(Merchant, merchant_id)
    if not m or m.channel != channel_code:
        rec.error = "商户不存在"
        db.commit()
        return (404, "unknown merchant", "text/plain")
    ch = channel_of(m)
    try:
        result = ch.parse_notify(headers, body)
    except SignatureError as e:
        rec.error = f"验签失败：{e}"[:255]
        db.commit()
        return ch.ack(False)
    except Exception as e:
        rec.error = f"解析失败：{e}"[:255]
        db.commit()
        log.exception("回调解析失败")
        return ch.ack(False)
    rec.verified, rec.order_no = True, result.order_no
    if not result.paid:
        rec.handled = True
        db.commit()
        return ch.ack(True)
    order = db.scalar(select(Order).where(Order.order_no == result.order_no))
    if order is None:
        rec.error = "订单不存在"
        db.commit()
        return ch.ack(True)
    newly = _settle(db, order, result, m)
    rec.handled = True
    db.commit()
    if newly:
        billing.after_paid(order.id)
    return ch.ack(True)


def _settle(db: Session, order: Order, result, m: Merchant | None) -> bool:
    if order.status in (billing.PAID, billing.PART_REFUNDED, billing.REFUNDED) and \
            result.trade_no and order.channel_trade_no and result.trade_no != order.channel_trade_no:
        notify.notify_staff(db, "重复支付", f"订单 {order.order_no} 已支付（{order.channel_trade_no}），"
                            f"又收到一笔支付 {result.trade_no}（{m.name if m else ''}），请核对后退款。",
                            f"/admin/orders?q={order.order_no}", f"dup:{order.order_no}:{result.trade_no}")
        return False
    if m is not None and order.merchant_id != m.id and order.status == billing.PENDING:
        order.merchant_id, order.pay_channel = m.id, m.channel
    _, newly = billing.mark_paid(db, order.order_no, result.amount_cents, channel=m.channel if m else "mock",
                                 trade_no=result.trade_no)
    return newly


def query_and_settle(db: Session, order: Order) -> bool:
    """主动查单。已入账返回 True。"""
    if order.status in (billing.PAID, billing.PART_REFUNDED):
        return True
    if order.status not in (billing.PENDING, billing.CLOSED) or not order.merchant_id:
        return False
    m = db.get(Merchant, order.merchant_id)
    if not m:
        return False
    order.last_query_at = utcnow()
    db.commit()
    try:
        result = channel_of(m).query(order_info(order))
    except PaymentError as e:
        log.info("查单失败 %s: %s", order.order_no, e)
        return False
    if not result.paid:
        return False
    newly = _settle(db, order, result, m)
    db.commit()
    if newly:
        billing.after_paid(order.id)
    db.refresh(order)
    return order.status == billing.PAID


def close_with_remote(db: Session, order: Order, reason: str) -> bool:
    if order.merchant_id:
        m = db.get(Merchant, order.merchant_id)
        if m:
            try:
                ch = channel_of(m)
                if ch.query(order_info(order)).paid:
                    return query_and_settle(db, order) and False
                ch.close(order_info(order))
            except PaymentError:
                pass
    ok = billing.close_order(db, order, reason)
    db.commit()
    return ok


# ───────────────────────── 退款 ─────────────────────────
def refundable_cents(order: Order) -> int:
    return max(0, order.paid_cents - order.refunded_cents)


def prorated_refund(db: Session, order: Order) -> int:
    """按剩余天数折算的建议退款额。"""
    from ..workspaces.service import subscription_of
    if order.kind != "plan" or not order.workspace_id or not order.days:
        return refundable_cents(order)
    sub = subscription_of(db, order.workspace_id)
    remain = max(0, int((sub.expire_at - utcnow()).total_seconds())) if sub else 0
    ratio = min(1.0, remain / (order.days * 86400))
    return min(refundable_cents(order), int(order.paid_cents * ratio))


def refund(db: Session, order: Order, amount: int, reason: str, admin: User, *, to_balance: bool = False,
           ip: str | None = None) -> Refund:
    from ..agent import service as agent_service
    from ..workspaces.service import subscription_of
    if order.status not in (billing.PAID, billing.PART_REFUNDED):
        raise Conflict("只有已支付的订单可以退款")
    if amount <= 0 or amount > refundable_cents(order):
        raise AppError(f"退款金额需在 0.01–{yuan(refundable_cents(order))} 元之间")
    rf = Refund(refund_no=new_order_no("F"), order_id=order.id, amount_cents=amount, reason=reason[:200],
                to_balance=to_balance, admin_id=admin.id)
    db.add(rf)
    db.flush()
    original = order.pay_channel
    if order.kind == "recharge" and (to_balance or original in ("admin", "bank", "qrpay", "mock")):
        to_balance = False
        rf.status, rf.channel_refund_no = 1, "OFFLINE"
        rf.error = None if original == "mock" else "线下退款：请通过原转账方式把钱退给用户"
    elif to_balance or original in ("balance", "admin", "cardkey", "mock", "bank", "qrpay"):
        if original == "mock" and not to_balance:
            rf.channel_refund_no = "MOCK" + rf.refund_no
        else:
            billing.wallet_change(db, order.user_id, amount, "refund", idem_key=f"refund:{rf.refund_no}",
                                  ref=order.order_no, remark=f"订单 {order.order_no} 退款")
            rf.to_balance = True
        rf.status = 1
    else:
        m = db.get(Merchant, order.merchant_id) if order.merchant_id else None
        if not m:
            raise AppError("找不到原支付商户，只能退到余额")
        res = channel_of(m).refund(order_info(order), rf.refund_no, amount, reason)
        rf.channel_refund_no = res.channel_refund_no
        if res.ok:
            rf.status = 0 if res.pending else 1
        else:
            rf.status, rf.error = 2, (res.message or "渠道退款失败")[:255]
            db.commit()
            raise AppError(f"渠道退款失败：{res.message}")
    if rf.status == 1:
        rf.finished_at = utcnow()
    order.refunded_cents += amount
    order.status = billing.REFUNDED if order.refunded_cents >= order.paid_cents else billing.PART_REFUNDED
    if order.kind == "plan" and order.workspace_id:
        sub = subscription_of(db, order.workspace_id)
        if sub:
            cut = int(order.days * 86400 * amount / max(order.paid_cents, 1))
            sub.expire_at = max(utcnow(), sub.expire_at - timedelta(seconds=cut))
            sub.remind_stage = 0
    elif order.kind == "recharge":
        take = min(amount + (order.bonus_cents if order.status == billing.REFUNDED else 0),
                   db.get(User, order.user_id).balance_cents)
        if take > 0:
            billing.wallet_change(db, order.user_id, -take, "refund", idem_key=f"refund:{rf.refund_no}:debit",
                                  ref=order.order_no, remark="充值退款扣回余额")
    agent_service.reverse_commissions(db, order, amount)
    audit(db, admin.id, "order.refund", order.order_no, {"amount": amount, "reason": reason, "to_balance": rf.to_balance}, ip)
    notify.send(db, order.user_id, "billing", "退款已受理",
                f"订单 {order.order_no} 退款 {yuan(amount)} 元" + ("已退回余额。" if rf.to_balance else "将原路退回。"), "/orders")
    db.commit()
    return rf
