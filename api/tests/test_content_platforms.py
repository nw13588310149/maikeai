"""内容的目标平台、按平台筛选、发到指定账号（现在发、定时发、已发过的再发到别的账号）。"""

from __future__ import annotations

from datetime import timedelta

from api.core.db import utcnow

from .mk_helpers import make_logged_in_account
from .studio_helpers import content_row, make_content, merchant


def test_create_with_platforms_and_filter(client, db, studio):
    user = merchant(client, db, "13995000001")
    xhs = make_content(client, db, user["h"], topic="小红书那条", platforms=["xhs"])
    assert xhs["platforms"] == ["xhs"]
    # 选的平台会写进给 AI 的要求里
    assert "小红书" in content_row(db, xhs["id"]).brief["instruction"]
    plain = make_content(client, db, user["h"], topic="没定平台那条")
    assert plain["platforms"] == []

    bad = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic": "x", "platforms": ["moon"]})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_platform"

    def ids(platform: str) -> list[int]:
        res = client.get("/api/v1/contents", headers=user["h"], params={"platform": platform})
        assert res.status_code == 200, res.text
        return [row["id"] for row in res.json()["items"]]

    assert ids("xhs") == [xhs["id"]]
    assert ids("none") == [plain["id"]]
    assert ids("douyin") == []
    summary = client.get("/api/v1/contents/platforms", headers=user["h"]).json()
    assert summary == {"all": 2, "none": 1, "xhs": 1}
    counts = client.get("/api/v1/contents/counts", headers=user["h"], params={"platform": "xhs"}).json()
    assert counts["review"] == 1 and sum(counts.values()) == 1


def test_publish_now_later_and_to_another_account(client, db, studio):
    user = merchant(client, db, "13995000002")
    _, first = make_logged_in_account(client, db, user)
    _, second = make_logged_in_account(client, db, user)
    content = make_content(client, db, user["h"])

    empty = client.post(f"/api/v1/contents/{content['id']}/publish", headers=user["h"], json={"account_ids": []})
    assert empty.status_code == 422

    # 待确认的：直接选账号现在发，等于确认 + 排到现在
    url = f"/api/v1/contents/{content['id']}/publish"
    now = client.post(url, headers=user["h"], json={"account_ids": [first["id"]], "scheduled_at": utcnow().isoformat() + "Z"})
    assert now.status_code == 200, now.text
    body = now.json()
    assert body["status"] == "approved" and body["platforms"] == ["fake"]
    assert [p["account"]["id"] for p in body["publications"]] == [first["id"]]

    # 同一个账号再发一次：拒绝，免得以为又发了一条
    again = client.post(f"/api/v1/contents/{content['id']}/publish", headers=user["h"], json={"account_ids": [first["id"]]})
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_scheduled"

    # 已确认的：补发到另一个账号，定时
    when = (utcnow() + timedelta(days=1)).replace(microsecond=0)
    later = client.post(url, headers=user["h"], json={"account_ids": [second["id"]], "scheduled_at": when.isoformat() + "Z"})
    assert later.status_code == 200, later.text
    pubs = {p["account"]["id"]: p for p in later.json()["publications"]}
    assert set(pubs) == {first["id"], second["id"]}
    assert pubs[second["id"]]["scheduled_at"] == when.isoformat() + "Z"

    too_far = make_content(client, db, user["h"], topic="太远")
    far = client.post(
        f"/api/v1/contents/{too_far['id']}/publish", headers=user["h"],
        json={"account_ids": [first["id"]], "scheduled_at": (utcnow() + timedelta(days=40)).isoformat() + "Z"},
    )
    assert far.status_code == 400 and far.json()["error"]["code"] == "invalid_time"
    assert content_row(db, too_far["id"]).status == "draft"


def test_publish_rejects_unusable_states(client, db, studio):
    user = merchant(client, db, "13995000003")
    _, account = make_logged_in_account(client, db, user)
    content = make_content(client, db, user["h"])
    client.post(f"/api/v1/contents/{content['id']}/reject", headers=user["h"])
    res = client.post(f"/api/v1/contents/{content['id']}/publish", headers=user["h"], json={"account_ids": [account["id"]]})
    assert res.status_code == 400 and res.json()["error"]["code"] == "invalid_state"
    bad = make_content(client, db, user["h"], topic="另一条")
    res = client.post(f"/api/v1/contents/{bad['id']}/publish", headers=user["h"], json={"account_ids": [999999]})
    assert res.status_code == 400 and res.json()["error"]["code"] == "account_unavailable"
