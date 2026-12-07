"""登录态：不透明令牌（只存 sha256），每台设备一条会话，使用中自动续期。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditLog, User, UserSession
from .config import get_settings
from .crypto import random_token, sha256_hex
from .db import get_db, utcnow
from .errors import Forbidden, Unauthorized


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy:
        real = request.headers.get("x-real-ip")
        if real:
            return real.strip()[:45]
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[-1].strip()[:45]
    return (request.client.host if request.client else "")[:45]


def describe_device(ua: str) -> tuple[str, str]:
    """从 UA 粗略识别设备名与环境，用于“设备管理”展示。"""
    u = ua.lower()
    if "micromessenger" in u:
        env = "微信"
    elif "alipayclient" in u:
        env = "支付宝"
    elif "edg/" in u:
        env = "Edge"
    elif "chrome" in u and "safari" in u:
        env = "Chrome"
    elif "safari" in u:
        env = "Safari"
    elif "firefox" in u:
        env = "Firefox"
    else:
        env = "浏览器"
    if "iphone" in u:
        dev = "iPhone"
    elif "ipad" in u:
        dev = "iPad"
    elif "android" in u:
        dev = "安卓手机"
        for brand in ("huawei", "honor", "xiaomi", "redmi", "oppo", "vivo", "oneplus", "samsung", "meizu"):
            if brand in u:
                dev = {"huawei": "华为", "honor": "荣耀", "xiaomi": "小米", "redmi": "红米", "oppo": "OPPO",
                       "vivo": "vivo", "oneplus": "一加", "samsung": "三星", "meizu": "魅族"}[brand] + "手机"
                break
    elif "windows" in u:
        dev = "Windows 电脑"
    elif "mac os" in u:
        dev = "Mac"
    else:
        dev = "未知设备"
    return f"{dev} · {env}", env


def create_session(db: Session, user: User, request: Request, device_id: str | None = None) -> str:
    s = get_settings()
    token = random_token()
    ua = request.headers.get("user-agent", "")[:500]
    name, platform = describe_device(ua)
    now = utcnow()
    if device_id:
        for old in db.scalars(select(UserSession).where(
                UserSession.user_id == user.id, UserSession.device_id == device_id,
                UserSession.revoked_at.is_(None))):
            old.revoked_at, old.revoke_reason = now, "relogin"
    db.add(UserSession(user_id=user.id, token_hash=sha256_hex(token), device_id=device_id,
                       device_name=name, platform=platform, user_agent=ua, ip=client_ip(request),
                       created_at=now, last_seen_at=now, expires_at=now + timedelta(days=s.session_days)))
    db.flush()
    live = list(db.scalars(select(UserSession).where(
        UserSession.user_id == user.id, UserSession.revoked_at.is_(None), UserSession.expires_at > now,
    ).order_by(UserSession.last_seen_at.desc())))
    for extra in live[s.max_devices:]:
        extra.revoked_at, extra.revoke_reason = now, "device_limit"
    user.last_login_at, user.last_login_ip = now, client_ip(request)
    return token


@dataclass
class Auth:
    user: User
    session: UserSession


def _token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.query_params.get("access_token") or None


def resolve_session(db: Session, token: str | None) -> Auth | None:
    if not token:
        return None
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == sha256_hex(token)))
    now = utcnow()
    if not sess or sess.revoked_at or sess.expires_at <= now:
        return None
    user = db.get(User, sess.user_id)
    if not user or user.status != 1:
        return None
    s = get_settings()
    changed = False
    if (now - sess.last_seen_at).total_seconds() > 300:
        sess.last_seen_at = now
        changed = True
    if sess.expires_at - now < timedelta(days=s.session_days / 2):
        sess.expires_at = now + timedelta(days=s.session_days)
        changed = True
    if changed:
        db.commit()
    return Auth(user=user, session=sess)


def current_auth(request: Request, db: Session = Depends(get_db)) -> Auth:
    token = _token(request)
    if token:
        sess = db.scalar(select(UserSession).where(UserSession.token_hash == sha256_hex(token)))
        if sess and sess.revoked_at and sess.revoke_reason in ("kicked", "device_limit"):
            raise Unauthorized("你的账号已在其他设备登录，本设备已下线", code="session_kicked")
    auth = resolve_session(db, token)
    if not auth:
        raise Unauthorized("请先登录")
    return auth


def current_user(auth: Auth = Depends(current_auth)) -> User:
    return auth.user


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """公开接口里带上登录信息（没登录或登录失效都当游客）。"""
    auth = resolve_session(db, _token(request))
    return auth.user if auth else None


def require_staff(user: User = Depends(current_user)) -> User:
    if user.role not in ("admin", "support"):
        raise Forbidden("没有后台权限")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise Forbidden("只有管理员可以执行这个操作")
    return user


def audit(db: Session, actor_id: int | None, action: str, target: str | None = None,
          detail: dict | None = None, ip: str | None = None) -> None:
    db.add(AuditLog(actor_id=actor_id, action=action, target=target,
                    detail=json.dumps(detail, ensure_ascii=False) if detail else None, ip=ip))
