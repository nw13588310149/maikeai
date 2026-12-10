"""战报和启动清单（契约第 15.9、22.2、22.3 节；核查第 19、20、22 条）。"""

from __future__ import annotations

from datetime import timedelta

from api.core import site
from api.core.db import utcnow
from api.mk import usage

from .mk_helpers import FakeRunner, make_logged_in_account, register_merchant
from .studio_helpers import build_team, make_content, merchant, workspace_of

REPORT_KEYS = {"day", "produced", "published", "replies", "leads", "qualified", "won", "saved_minutes", "basis", "highlights", "top_content"}
CHECKLIST_STEPS = [
    ("profile", "明确定位", "看定位", "/team"),
    ("team", "搭建团队", "看团队", "/team"),
    ("account", "连接发布账号", "去连接", "/accounts?connect=1"),
    ("approve", "确认第一条内容", "去看看", "/content?stage=review"),
    ("publish", "发出第一条内容", "看排期", "/content?view=calendar"),
]


def _today() -> str:
    return (utcnow() + timedelta(hours=8)).strftime("%Y-%m-%d")


def test_report_counts_and_time_basis(client, db, studio):
    user = merchant(client, db, "13997000001")
    empty = client.get("/api/v1/report", headers=user["h"]).json()
    assert set(empty) == REPORT_KEYS
    assert empty["day"] == _today() and empty["saved_minutes"] == 0 and empty["highlights"] == []
    assert [item["key"] for item in empty["basis"]] == ["image_text", "video", "publish", "reply", "screen"]
    assert all(set(item) == {"key", "label", "count", "minutes_each"} and item["count"] == 0 for item in empty["basis"])
    assert [item["minutes_each"] for item in empty["basis"]] == [40, 90, 5, 2, 0.5]

    content = make_content(client, db, user["h"])
    ws_id = workspace_of(db, user).id
    usage.bump(db, ws_id, "published", 2)
    usage.bump(db, ws_id, "sent", 3)
    usage.bump(db, ws_id, "leads", 5)
    usage.bump(db, ws_id, "qualified", 2)
    db.commit()
    report = client.get("/api/v1/report", headers=user["h"], params={"day": _today()}).json()
    assert (report["produced"], report["published"], report["replies"], report["leads"], report["qualified"]) == (1, 2, 3, 5, 2)
    counts = {item["key"]: item["count"] for item in report["basis"]}
    assert counts == {"image_text": 1, "video": 0, "publish": 2, "reply": 3, "screen": 5}
    # saved_minutes = Σ count × minutes_each：1×40 + 2×5 + 3×2 + 5×0.5 = 58.5，四舍五入取整
    assert report["saved_minutes"] == 59
    assert any(content["title"] in line or "1 条内容" in line for line in report["highlights"])

    # 口径取站点设置，改了就跟着变
    site.put(db, "assistant", {**site.get(db, "assistant"), "time_basis": {"image_text": 60, "video": 90, "publish": 5, "reply": 2, "screen": 0.5}})
    db.commit()
    changed = client.get("/api/v1/report", headers=user["h"]).json()
    assert changed["saved_minutes"] == 79 and changed["basis"][0]["minutes_each"] == 60

    yesterday = (utcnow() + timedelta(hours=8) - timedelta(days=1)).strftime("%Y-%m-%d")
    past = client.get("/api/v1/report", headers=user["h"], params={"day": yesterday}).json()
    assert past["day"] == yesterday and past["produced"] == 0 and past["saved_minutes"] == 0
    assert client.get("/api/v1/report", headers=user["h"], params={"day": "昨天"}).status_code == 400


def test_report_recent(client, db, studio):
    user = merchant(client, db, "13997000002")
    ws_id = workspace_of(db, user).id
    usage.bump(db, ws_id, "published", 1)
    db.commit()
    week = client.get("/api/v1/report/recent", headers=user["h"]).json()
    assert len(week) == 7 and week[-1]["day"] == _today()
    assert all(set(day) == {"day", "produced", "published", "replies", "leads", "saved_minutes"} for day in week)
    assert week[-1]["published"] == 1 and week[-1]["saved_minutes"] == 5 and week[0]["saved_minutes"] == 0
    assert [day["day"] for day in week] == sorted(day["day"] for day in week)
    three = client.get("/api/v1/report/recent", headers=user["h"], params={"days": 3}).json()
    assert len(three) == 3 and three[-1]["day"] == _today()
    assert client.get("/api/v1/report/recent", headers=user["h"], params={"days": 0}).status_code == 422
    assert client.get("/api/v1/report/recent", headers=user["h"], params={"days": 99}).status_code == 422


def test_checklist_steps(client, db, studio):
    user = register_merchant(client, db, "13997000003")
    fresh = client.get("/api/v1/checklist", headers=user["h"])
    assert fresh.status_code == 200, fresh.text
    body = fresh.json()
    assert set(body) == {"steps", "done", "total", "first_published"}
    assert [(step["key"], step["label"], step["cta_label"], step["cta_path"]) for step in body["steps"]] == CHECKLIST_STEPS
    assert all(set(step) == {"key", "label", "done", "cta_label", "cta_path"} for step in body["steps"])
    assert body["done"] == 0 and body["total"] == 5 and body["first_published"] is None

    build_team(client, user["h"])
    built = client.get("/api/v1/checklist", headers=user["h"]).json()
    assert [step["done"] for step in built["steps"]] == [True, True, False, False, False] and built["done"] == 2
    # 助手状态里的清单是同一份
    assert client.get("/api/v1/assistant", headers=user["h"]).json()["checklist"] == built

    # 账号这一步要的是「可用的发布账号」：加了但没登录的不算
    runner = FakeRunner(client, user["h"])
    runner.pair()
    runner.heartbeat()
    created = client.post("/api/v1/accounts", headers=user["h"], json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True})
    assert created.status_code == 200, created.text
    assert client.get("/api/v1/checklist", headers=user["h"]).json()["steps"][2]["done"] is False
    make_logged_in_account(client, db, user)
    assert client.get("/api/v1/checklist", headers=user["h"]).json()["steps"][2]["done"] is True

    content = make_content(client, db, user["h"])
    client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={})
    done = client.get("/api/v1/checklist", headers=user["h"]).json()
    assert [step["done"] for step in done["steps"]] == [True, True, True, True, False] and done["done"] == 4
    # 确认过就算，之后删掉这条内容也不退回
    client.delete(f"/api/v1/contents/{content['id']}", headers=user["h"])
    assert client.get("/api/v1/checklist", headers=user["h"]).json()["steps"][3]["done"] is True
