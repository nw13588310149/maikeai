from __future__ import annotations

from .base import Scene


def detect(user_agent: str, hint: str | None = None, client_ip: str = "", openid: str | None = None,
           return_url: str = "") -> Scene:
    ua = (user_agent or "").lower()
    if "micromessenger" in ua:
        kind = "wechat"
    elif "alipayclient" in ua:
        kind = "alipay"
    elif any(k in ua for k in ("iphone", "android", "mobile", "ipad", "harmonyos")):
        kind = "mobile"
    else:
        kind = "desktop"
    if hint in ("app",):
        kind = hint
    os_name = "ios" if ("iphone" in ua or "ipad" in ua) else "android" if "android" in ua else ""
    return Scene(kind=kind, client_ip=client_ip, openid=openid, return_url=return_url, os=os_name)
