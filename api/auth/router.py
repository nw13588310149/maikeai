from __future__ import annotations

import logging
import re
import threading
import time

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..billing import service as billing
from ..core import site
from ..core.crypto import hash_password, random_code, verify_password
from ..core.db import get_db, utcnow
from ..core.errors import AppError, Conflict, NotFound, Unauthorized
from ..core.ratelimit import limiter
from ..core.security import Auth, audit, client_ip, create_session, current_auth, current_user
from ..core.util import iso, mask_phone
from ..models import Message, User, UserSession
from ..growth import service as growth
from ..workspaces.service import get_or_create_workspace, grant_trial
from . import captcha

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
me_router = APIRouter(prefix="/api/v1/me", tags=["me"])
log = logging.getLogger("auth")

PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,19}$")

_fail_lock = threading.Lock()
_failures: dict[str, list[float]] = {}


def _fail_count(key: str) -> int:
    now = time.time()
    with _fail_lock:
        items = [t for t in _failures.get(key, []) if t > now - 900]
        _failures[key] = items
        return len(items)


def _record_fail(key: str) -> None:
    with _fail_lock:
        _failures.setdefault(key, []).append(time.time())


def _clear_fail(key: str) -> None:
    with _fail_lock:
        _failures.pop(key, None)


def check_password_strength(pw: str) -> None:
    if len(pw) < 8 or len(pw) > 64:
        raise AppError("密码长度需要 8–64 位", fields={"password": "密码长度需要 8–64 位"})
    if pw.isdigit() or pw.isalpha():
        raise AppError("密码需要同时包含字母和数字", fields={"password": "密码需要同时包含字母和数字"})


def user_out(db: Session, user: User) -> dict:
    unread = db.scalar(select(func.count()).select_from(Message).where(
        Message.user_id == user.id, Message.read_at.is_(None))) or 0
    return {
        "id": user.id, "username": user.username, "phone": mask_phone(user.phone), "nickname": user.nickname,
        "role": user.role, "balance_cents": user.balance_cents, "commission_cents": user.commission_cents,
        "agent_level": user.agent_level, "invite_code": user.invite_code, "has_parent": user.parent_id is not None,
        "created_at": iso(user.created_at), "stats": {"unread_messages": unread},
    }

class CaptchaOut(BaseModel):
    id: str
    image: str


@router.get("/captcha", response_model=CaptchaOut)
def get_captcha(request: Request, db: Session = Depends(get_db)):
    limiter.hit(f"captcha:{client_ip(request)}", 30, 60)
    return captcha.create(db)


class RegisterIn(BaseModel):
    phone: str | None = None
    username: str | None = None
    password: str
    nickname: str | None = Field(default=None, max_length=30)
    captcha_id: str | None = None
    captcha_code: str | None = None
    invite_code: str | None = None
    device_id: str | None = Field(default=None, max_length=64)
    agree: bool = False
    # 注册来源（第一次进站时记下的 utm、来源网址、落地页）和首页漏斗的访客编号，见 api/growth/service.py
    source: dict | None = None
    visitor_id: str | None = Field(default=None, max_length=40)


@router.post("/register")
def register(body: RegisterIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    ip = client_ip(request)
    limiter.hit(f"register:{ip}", 5, 3600, "注册太频繁")
    cfg = site.get(db, "register")
    if not cfg["enabled"]:
        raise AppError("暂未开放注册", code="register_closed")
    if not body.agree:
        raise AppError("请先阅读并同意用户协议和隐私政策", fields={"agree": "请勾选同意"})
    if cfg["captcha"] and not captcha.verify(db, body.captcha_id, body.captcha_code):
        db.commit()
        raise AppError("图形验证码不正确", code="captcha_invalid", fields={"captcha_code": "验证码不正确"})
    phone = (body.phone or "").strip() or None
    username = (body.username or "").strip() or None
    if not phone and not username:
        raise AppError("请填写手机号或用户名", fields={"phone": "请填写手机号"})
    if phone and not PHONE_RE.match(phone):
        raise AppError("手机号格式不正确", fields={"phone": "手机号格式不正确"})
    if username and not USERNAME_RE.match(username):
        raise AppError("用户名需以字母开头，4–20 位字母、数字或下划线", fields={"username": "格式不正确"})
    check_password_strength(body.password)
    if phone and db.scalar(select(User.id).where(User.phone == phone)):
        raise Conflict("这个手机号已注册，请直接登录", fields={"phone": "已注册"})
    if username and db.scalar(select(User.id).where(User.username == username)):
        raise Conflict("这个用户名已被占用", fields={"username": "已被占用"})
    parent = None
    code = (body.invite_code or "").strip().upper()
    if code:
        parent = db.scalar(select(User).where(User.invite_code == code, User.status == 1))
        if not parent:
            raise AppError("邀请码无效", fields={"invite_code": "邀请码无效"})
    elif cfg["require_invite"]:
        raise AppError("需要邀请码才能注册", fields={"invite_code": "请填写邀请码"})
    invite = random_code(8)
    while db.scalar(select(User.id).where(User.invite_code == invite)):
        invite = random_code(8)
    user = User(phone=phone, username=username, password_hash=hash_password(body.password),
                nickname=(body.nickname or "").strip() or (f"用户{phone[-4:]}" if phone else username),
                parent_id=parent.id if parent else None, invite_code=invite,
                signup_source=growth.clean_source(body.source, request.headers.get("host", "")))
    db.add(user)
    db.flush()
    growth.record(db, "register", growth.clean_visitor(body.visitor_id) or f"user{user.id:06d}",
                  path=(user.signup_source or {}).get("landing", ""), source=user.signup_source, user_id=user.id)
    workspace = get_or_create_workspace(db, user)
    grant_trial(db, workspace)
    token = create_session(db, user, request, body.device_id)
    audit(db, user.id, "user.register", f"user:{user.id}", {"invite": code or None}, ip)
    gifts: list[int] = []
    if parent:
        # 赠送出错不能让注册失败：放在保存点里，出错只回滚赠送并记日志
        try:
            with db.begin_nested():
                gifts = billing.grant_invite_gift(db, parent, user, int(cfg["invite_gift_days"]))
        except Exception:
            log.exception("邀请注册赠送失败 inviter=%s invitee=%s", parent.id, user.id)
    db.commit()
    for order_id in gifts:
        background.add_task(billing.after_paid, order_id)
    return {"token": token, "user": user_out(db, user)}


class LoginIn(BaseModel):
    account: str
    password: str
    captcha_id: str | None = None
    captcha_code: str | None = None
    device_id: str | None = Field(default=None, max_length=64)


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    ident = body.account.strip()
    limiter.hit(f"login-ip:{ip}", 30, 600, "登录尝试太频繁")
    limiter.hit(f"login-acc:{ident.lower()}", 10, 600, "该账号登录尝试太频繁")
    fail_key = f"{ident.lower()}"
    if _fail_count(fail_key) >= 3 or _fail_count(f"ip:{ip}") >= 10:
        if not captcha.verify(db, body.captcha_id, body.captcha_code):
            db.commit()
            raise AppError("请输入图形验证码", code="captcha_required", fields={"captcha_code": "请输入验证码"})
    user = db.scalar(select(User).where(or_(User.phone == ident, User.username == ident)))
    if not user or not verify_password(user.password_hash, body.password):
        _record_fail(fail_key)
        _record_fail(f"ip:{ip}")
        db.commit()
        need = _fail_count(fail_key) >= 3
        raise Unauthorized("账号或密码不正确", code="captcha_required" if need else "bad_credentials")
    if user.status != 1:
        raise AppError("账号已被停用，请联系客服", code="user_disabled", status=403)
    _clear_fail(fail_key)
    token = create_session(db, user, request, body.device_id)
    audit(db, user.id, "user.login", f"user:{user.id}", None, ip)
    db.commit()
    return {"token": token, "user": user_out(db, user)}


@router.post("/logout")
def logout(auth: Auth = Depends(current_auth), db: Session = Depends(get_db)):
    sess = db.get(UserSession, auth.session.id)
    sess.revoked_at, sess.revoke_reason = utcnow(), "logout"
    db.commit()
    return {"ok": True}


@me_router.get("")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_out(db, user)


class ProfileIn(BaseModel):
    nickname: str = Field(min_length=1, max_length=30)


@me_router.patch("")
def update_me(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id)
    u.nickname = body.nickname.strip()
    db.commit()
    return user_out(db, u)


class PasswordIn(BaseModel):
    old_password: str
    new_password: str


@me_router.post("/password")
def change_password(body: PasswordIn, request: Request, auth: Auth = Depends(current_auth),
                    db: Session = Depends(get_db)):
    limiter.hit(f"pw:{auth.user.id}", 5, 600)
    u = db.get(User, auth.user.id)
    if not verify_password(u.password_hash, body.old_password):
        raise AppError("原密码不正确", fields={"old_password": "原密码不正确"})
    check_password_strength(body.new_password)
    u.password_hash = hash_password(body.new_password)
    now = utcnow()
    for s in db.scalars(select(UserSession).where(UserSession.user_id == u.id, UserSession.revoked_at.is_(None),
                                                  UserSession.id != auth.session.id)):
        s.revoked_at, s.revoke_reason = now, "password_changed"
    audit(db, u.id, "user.password", f"user:{u.id}", None, client_ip(request))
    db.commit()
    return {"ok": True}


@me_router.get("/sessions")
def list_sessions(auth: Auth = Depends(current_auth), db: Session = Depends(get_db)):
    now = utcnow()
    rows = db.scalars(select(UserSession).where(
        UserSession.user_id == auth.user.id, UserSession.revoked_at.is_(None), UserSession.expires_at > now,
    ).order_by(UserSession.last_seen_at.desc()))
    return {"items": [{"id": s.id, "device_name": s.device_name, "platform": s.platform, "ip": s.ip,
                       "created_at": iso(s.created_at), "last_seen_at": iso(s.last_seen_at),
                       "current": s.id == auth.session.id} for s in rows]}


@me_router.delete("/sessions/{sid}")
def kick_session(sid: int, auth: Auth = Depends(current_auth), db: Session = Depends(get_db)):
    s = db.get(UserSession, sid)
    if not s or s.user_id != auth.user.id or s.revoked_at:
        raise NotFound("设备不存在或已下线")
    s.revoked_at, s.revoke_reason = utcnow(), "kicked" if s.id != auth.session.id else "logout"
    db.commit()
    return {"ok": True}


@me_router.post("/sessions/revoke-others")
def kick_others(auth: Auth = Depends(current_auth), db: Session = Depends(get_db)):
    now = utcnow()
    n = 0
    for s in db.scalars(select(UserSession).where(UserSession.user_id == auth.user.id,
                                                  UserSession.revoked_at.is_(None),
                                                  UserSession.id != auth.session.id)):
        s.revoked_at, s.revoke_reason = now, "kicked"
        n += 1
    db.commit()
    return {"ok": True, "count": n}

