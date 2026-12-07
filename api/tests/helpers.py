from __future__ import annotations

import itertools

from api.auth import captcha

_seq = itertools.count(1)


def solve_captcha(client) -> dict:
    c = client.get("/api/v1/auth/captcha").json()
    return {"captcha_id": c["id"], "captcha_code": captcha.TEST_BYPASS[c["id"]]}


def register(client, phone: str | None = None, password: str = "abc12345", invite: str | None = None,
             device: str | None = None, ua: str | None = None) -> dict:
    phone = phone or f"139{next(_seq):08d}"
    body = {"phone": phone, "password": password, "agree": True, **solve_captcha(client)}
    if invite:
        body["invite_code"] = invite
    if device:
        body["device_id"] = device
    headers = {"user-agent": ua} if ua else {}
    r = client.post("/api/v1/auth/register", json=body, headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    return {"token": data["token"], "user": data["user"], "phone": phone,
            "h": {"authorization": f"Bearer {data['token']}"}}


def make_admin(db, user_id: int, role: str = "admin") -> None:
    from api.models import User
    u = db.get(User, user_id)
    u.role = role
    db.commit()
