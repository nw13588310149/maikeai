from api.core.config import get_settings

from .helpers import register, solve_captcha


def test_register_login_me(client):
    u = register(client, phone="13800000001")
    me = client.get("/api/v1/me", headers=u["h"]).json()
    assert me["phone"] == "138****0001"
    assert me["balance_cents"] == 0
    r = client.post("/api/v1/auth/login", json={"account": "13800000001", "password": "abc12345"})
    assert r.status_code == 200
    assert client.get("/api/v1/me", headers={"authorization": "Bearer " + r.json()["token"]}).status_code == 200


def test_register_requires_captcha_and_agreement(client):
    r = client.post("/api/v1/auth/register", json={"phone": "13800000002", "password": "abc12345", "agree": True,
                                                   "captcha_id": "x", "captcha_code": "y"})
    assert r.json()["error"]["code"] == "captcha_invalid"
    r = client.post("/api/v1/auth/register", json={"phone": "13800000002", "password": "abc12345",
                                                   **solve_captcha(client)})
    assert r.status_code == 400


def test_weak_password_and_duplicate(client):
    r = client.post("/api/v1/auth/register", json={"phone": "13800000003", "password": "12345678", "agree": True,
                                                   **solve_captcha(client)})
    assert r.status_code == 400
    register(client, phone="13800000003")
    r = client.post("/api/v1/auth/register", json={"phone": "13800000003", "password": "abc12345", "agree": True,
                                                   **solve_captcha(client)})
    assert r.status_code == 409


def test_captcha_required_after_failures(client):
    register(client, phone="13800000004")
    for _ in range(3):
        r = client.post("/api/v1/auth/login", json={"account": "13800000004", "password": "bad12345"})
        assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"account": "13800000004", "password": "abc12345"})
    assert r.json()["error"]["code"] == "captcha_required"
    r = client.post("/api/v1/auth/login", json={"account": "13800000004", "password": "abc12345",
                                                **solve_captcha(client)})
    assert r.status_code == 200


def test_device_limit_kicks_oldest(client):
    u = register(client, phone="13800000005", ua="Mozilla/5.0 (iPhone; CPU iPhone OS 16_0) Safari")
    tokens = [u["token"]]
    for i in range(get_settings().max_devices):
        r = client.post("/api/v1/auth/login", json={"account": "13800000005", "password": "abc12345",
                                                    "device_id": f"dev-{i}"})
        tokens.append(r.json()["token"])
    r = client.get("/api/v1/me", headers={"authorization": "Bearer " + tokens[0]})
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_kicked"
    h = {"authorization": "Bearer " + tokens[-1]}
    sessions = client.get("/api/v1/me/sessions", headers=h).json()["items"]
    assert len(sessions) == get_settings().max_devices
    other = next(s for s in sessions if not s["current"])
    assert client.delete(f"/api/v1/me/sessions/{other['id']}", headers=h).status_code == 200
    assert len(client.get("/api/v1/me/sessions", headers=h).json()["items"]) == get_settings().max_devices - 1


def test_change_password_revokes_others(client):
    u = register(client, phone="13800000006")
    r = client.post("/api/v1/auth/login", json={"account": "13800000006", "password": "abc12345"})
    other = {"authorization": "Bearer " + r.json()["token"]}
    r = client.post("/api/v1/me/password", headers=u["h"], json={"old_password": "abc12345", "new_password": "xyz98765"})
    assert r.status_code == 200
    assert client.get("/api/v1/me", headers=other).status_code == 401
    assert client.get("/api/v1/me", headers=u["h"]).status_code == 200


def test_invite_code_binds_parent(client, db):
    a = register(client)
    b = register(client, invite=a["user"]["invite_code"])
    from api.models import User
    assert db.get(User, b["user"]["id"]).parent_id == a["user"]["id"]
