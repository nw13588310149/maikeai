"""支付回调、模拟支付、微信内获取 openid。"""
from __future__ import annotations

import base64
import time
import urllib.parse

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..billing import service as billing
from ..core.config import get_settings
from ..core.crypto import decrypt_bytes, encrypt_bytes, encrypt_json
from ..core.db import get_db
from ..core.errors import AppError, Forbidden, NotFound
from ..core.security import current_user
from ..models import Merchant, Order, User
from . import service

router = APIRouter(prefix="/api/v1/pay", tags=["pay"])


@router.post("/notify/{channel}/{merchant_id}")
async def pay_notify(channel: str, merchant_id: int, request: Request, db: Session = Depends(get_db)):
    body = await request.body()
    headers = {k: v for k, v in request.headers.items()}
    status, text, ctype = service.handle_notify(db, channel, merchant_id, headers, body)
    return Response(content=text, status_code=status, media_type=ctype)


@router.post("/mock/{order_no}/complete")
def mock_complete(order_no: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not get_settings().enable_mock_pay:
        raise Forbidden("模拟支付未开启")
    o = db.scalar(select(Order).where(Order.order_no == order_no))
    if not o or o.user_id != user.id:
        raise NotFound("订单不存在")
    if o.pay_channel != "mock":
        raise AppError("这笔订单不是模拟支付")
    _, newly = billing.mark_paid(db, o.order_no, o.amount_cents, channel="mock", trade_no=f"MOCK{o.id}")
    db.commit()
    if newly:
        billing.after_paid(o.id)
    return {"ok": True, "status": o.status}


# ───────────────────────── 微信内 openid ─────────────────────────
def _wx_app(m: Merchant) -> tuple[str, str]:
    cfg = service.merchant_config(m)
    if m.channel == "wechat":
        return cfg.get("appid", ""), cfg.get("app_secret", "")
    return cfg.get("wx_appid", ""), cfg.get("wx_secret", "")


def make_openid_token(openid: str, merchant_id: int) -> str:
    return encrypt_json({"o": openid, "m": merchant_id, "e": int(time.time()) + 7200}, aad="openid")


def read_openid_token(token: str) -> str | None:
    from ..core.crypto import decrypt_json
    try:
        data = decrypt_json(token, aad="openid")
    except Exception:
        return None
    return data["o"] if data.get("e", 0) > time.time() else None


def _state(payload: str) -> str:
    return base64.urlsafe_b64encode(encrypt_bytes(payload.encode(), b"wx-oauth")).decode().rstrip("=")


def _unstate(state: str) -> str:
    raw = base64.urlsafe_b64decode(state + "=" * (-len(state) % 4))
    return decrypt_bytes(raw, b"wx-oauth").decode()


def _safe_back(back: str) -> str:
    web = get_settings().web_base_url.rstrip("/")
    if back.startswith(web + "/"):
        return back
    if back.startswith("/") and not back.startswith("//") and "\\" not in back:
        return web + back
    return web + "/orders"


@router.get("/wechat/oauth")
def wechat_oauth(merchant: int, order_no: str, back: str = "", db: Session = Depends(get_db)):
    m = db.get(Merchant, merchant)
    if not m or not m.enabled:
        raise NotFound("商户不存在")
    appid, _ = _wx_app(m)
    if not appid:
        raise AppError("商户未配置公众号")
    redirect = f"{get_settings().public_base_url}/api/v1/pay/wechat/oauth/callback"
    state = _state(f"{merchant}|{order_no}|{_safe_back(back)}")
    url = ("https://open.weixin.qq.com/connect/oauth2/authorize?" + urllib.parse.urlencode(
        {"appid": appid, "redirect_uri": redirect, "response_type": "code", "scope": "snsapi_base", "state": state})
        + "#wechat_redirect")
    return RedirectResponse(url, status_code=302)


@router.get("/wechat/oauth/callback")
def wechat_oauth_callback(code: str, state: str, db: Session = Depends(get_db)):
    try:
        merchant_id, order_no, back = _unstate(state).split("|", 2)
    except Exception as e:
        raise AppError("授权参数无效，请返回重试") from e
    m = db.get(Merchant, int(merchant_id))
    if not m:
        raise NotFound("商户不存在")
    appid, secret = _wx_app(m)
    try:
        r = httpx.get("https://api.weixin.qq.com/sns/oauth2/access_token",
                      params={"appid": appid, "secret": secret, "code": code, "grant_type": "authorization_code"},
                      timeout=10)
        data = r.json()
    except Exception as e:
        raise AppError("微信授权失败，请重试") from e
    openid = data.get("openid")
    if not openid:
        raise AppError(f"微信授权失败：{data.get('errmsg') or '未取得 openid'}")
    token = make_openid_token(openid, m.id)
    sep = "&" if "?" in back else "?"
    q = urllib.parse.urlencode({"wx_openid": token, "order_no": order_no, "autopay": "wechat"})
    return RedirectResponse(f"{back}{sep}{q}", status_code=302)
