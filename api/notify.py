"""站内消息与运维告警。dedupe_key 相同的消息只发一次（到期提醒等定时任务用）。"""
from __future__ import annotations

import logging
import threading
import time
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import site
from .core.config import get_settings
from .models import Message, User

log = logging.getLogger("notify")
_recent: dict[str, float] = {}
_recent_lock = threading.Lock()


def send(db: Session, user_id: int, kind: str, title: str, body: str, link: str | None = None,
         dedupe_key: str | None = None) -> bool:
    if dedupe_key and db.scalar(select(Message.id).where(Message.dedupe_key == dedupe_key)):
        return False
    with db.begin_nested():
        db.add(Message(user_id=user_id, kind=kind, title=title, body=body, link=link, dedupe_key=dedupe_key))
    return True


def notify_staff(db: Session, title: str, body: str, link: str | None = None, dedupe_key: str | None = None) -> None:
    """发给全部管理员和客服；同时推送到后台配置的群机器人。"""
    for uid in db.scalars(select(User.id).where(User.role.in_(["admin", "support"]), User.status == 1)):
        send(db, uid, "system", title, body, link, f"{dedupe_key}:{uid}" if dedupe_key else None)
    url = (site.get(db, "alerts").get("webhook_url") or "").strip()
    if url and _first_time(dedupe_key):
        full = f"{get_settings().web_base_url}{link}" if link and link.startswith("/") else link
        brand = site.get(db, "brand").get("name") or ""
        threading.Thread(target=post_webhook, args=(url, title, body, full, brand), daemon=True).start()


def _first_time(key: str | None, ttl: float = 6 * 3600) -> bool:
    if not key:
        return True
    now = time.monotonic()
    with _recent_lock:
        for k in [k for k, t in _recent.items() if now - t > ttl]:
            del _recent[k]
        if key in _recent:
            return False
        _recent[key] = now
        return True


def webhook_payload(url: str, title: str, body: str, link: str | None, brand: str = "") -> dict:
    text = (f"【{brand}】" if brand else "") + f"{title}\n{body}" + (f"\n{link}" if link else "")
    host = urlparse(url).hostname or ""
    if host.endswith("feishu.cn") or host.endswith("larksuite.com"):
        return {"msg_type": "text", "content": {"text": text}}
    if host.endswith("qyapi.weixin.qq.com") or host.endswith("dingtalk.com"):
        return {"msgtype": "text", "text": {"content": text}}
    return {"title": title, "body": body, "link": link, "text": text}


def post_webhook(url: str, title: str, body: str, link: str | None = None, brand: str = "") -> bool:
    try:
        r = httpx.post(url, json=webhook_payload(url, title, body, link, brand), timeout=8)
        if r.status_code >= 400:
            log.warning("alert webhook %s: %s", r.status_code, r.text[:200])
        return r.status_code < 400
    except httpx.HTTPError as e:
        log.warning("alert webhook failed: %s", e)
        return False
