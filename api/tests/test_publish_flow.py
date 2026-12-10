"""发布：确认 → 排期 → 下发 → 执行端取素材、传截图、上报 → 发布记录（契约第 15.7、18、19 节；核查第 1–3、6–8、29 条）。"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from api.content.jobs import flow_publish
from api.content.models import Publication
from api.core.db import utcnow
from api.mk import consts, usage
from api.mk.jobs import job_mk_leases
from api.mk.models import Job, PlatformAccount, Runner
from api.models import Message

from .mk_helpers import FakeRunner
from .studio_helpers import make_content, merchant_with_account, workspace_of

ROOT = Path(__file__).resolve().parents[2]
PUBLICATION_KEYS = {
    "id", "content_id", "account", "platform", "state", "scheduled_at", "published_at", "url", "error_code", "error",
    "wait_reason", "artifact_id", "content",
}


def _approve_now(client, db, user) -> tuple[dict, Publication]:
    """做一条内容并确认，发布时间排到现在。"""
    content = make_content(client, db, user["h"])
    when = utcnow().replace(microsecond=0) - timedelta(seconds=5)
    approved = client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={"scheduled_at": when.isoformat() + "Z"})
    assert approved.status_code == 200, approved.text
    publication = db.scalar(select(Publication).where(Publication.content_id == content["id"]))
    assert publication is not None and publication.state == "scheduled"
    return content, publication


def _dispatch(client, db, user, runner) -> tuple[dict, Publication, dict]:
    content, publication = _approve_now(client, db, user)
    runner.heartbeat()
    assert flow_publish(db) == 1
    jobs = runner.lease()
    assert [job["kind"] for job in jobs] == ["publish"]
    db.expire_all()
    return content, db.get(Publication, publication.id), jobs[0]


def _state(db, publication: Publication) -> Publication:
    db.expire_all()
    return db.get(Publication, publication.id)


def test_api_process_registers_publish_handler():
    """只起 API 应用、不导入 api.worker 时，发布结果的处理器也要在。"""
    code = (
        "import sys\n"
        "from api.main import create_app\n"
        "create_app()\n"
        "from api.mk.results import HANDLERS\n"
        "from api.mk import queue\n"
        "assert 'api.worker' not in sys.modules\n"
        "assert 'publish' in HANDLERS, sorted(HANDLERS)\n"
        "assert 'publish' in queue._LEASED_HANDLERS and 'publish' in queue._LEASE_EXPIRED_HANDLERS\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(os.environ), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]


def test_publish_done_end_to_end(client, db, studio):
    user, runner, account = merchant_with_account(client, db, "13996000001")
    content, publication, job = _dispatch(client, db, user, runner)
    assert publication.state == "publishing" and publication.job_id == job["id"]

    # 任务载荷按契约第 18 节
    assert job["payload"]["publication_id"] == publication.id
    post = job["payload"]["post"]
    assert set(post) == {"format", "title", "body", "hashtags", "images", "video", "cover", "declare_ai"}
    assert post["format"] == "image_text" and post["title"] == content["title"] and post["video"] is None
    assert all(set(ref) == {"asset_id", "name", "mime", "size", "sha256"} for ref in post["images"])
    assert post["cover"]["asset_id"] == content["cover"]["id"] and post["images"][0]["asset_id"] == content["cover"]["id"]

    # 执行端取素材：只能取这个任务引用的，任务必须正被自己租着
    ref = post["images"][0]
    query = {"job_id": job["id"], "lease_token": job["lease_token"]}
    got = client.get(f"/api/v1/runner/assets/{ref['asset_id']}", headers=runner.h, params=query)
    assert got.status_code == 200, got.text
    assert len(got.content) == ref["size"] and hashlib.sha256(got.content).hexdigest() == ref["sha256"]
    assert client.get(f"/api/v1/runner/assets/{ref['asset_id']}", params=query).status_code == 401
    assert client.get(f"/api/v1/runner/assets/{ref['asset_id']}", headers=runner.h, params={**query, "lease_token": "wrong"}).status_code == 409
    other_asset = make_content(client, db, user["h"], topic="另一条")["cover"]["id"]
    assert client.get(f"/api/v1/runner/assets/{other_asset}", headers=runner.h, params=query).status_code == 404
    stranger = FakeRunner(client, user["h"], "另一台")
    stranger.pair()
    assert client.get(f"/api/v1/runner/assets/{ref['asset_id']}", headers=stranger.h, params=query).status_code == 404

    artifact_id = runner.upload_jpeg(job).json()["artifact_id"]
    reported = client.post(
        f"/api/v1/runner/jobs/{job['id']}/result",
        headers=runner.h,
        json={"lease_token": job["lease_token"], "status": "done", "result": {"url": "http://fake.test/post/9", "platform_ref": "9"}, "artifact_ids": [artifact_id]},
    )
    assert reported.status_code == 200, reported.text
    # 任务结束之后不能再取
    assert client.get(f"/api/v1/runner/assets/{ref['asset_id']}", headers=runner.h, params=query).status_code == 409

    row = _state(db, publication)
    assert row.state == "published" and row.url == "http://fake.test/post/9" and row.platform_ref == "9"
    assert row.published_at is not None and row.artifact_id == artifact_id and row.counted is True
    ws_id = workspace_of(db, user).id
    assert usage.read(db, ws_id, "publish", account_id=account["id"]) == 1
    assert usage.read(db, ws_id, "published") == 1

    detail = client.get(f"/api/v1/contents/{content['id']}", headers=user["h"]).json()
    assert detail["stage"] == "published"
    assert detail["publications"][0]["state"] == "published" and detail["publications"][0]["artifact_id"] == artifact_id
    out = client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()
    assert out["used_today"]["publish"] == 1 and out["caps_today"]["publish"] == 3
    # 第一次发出去：站内信一条，清单带上这条记录
    titles = [row.title for row in db.scalars(select(Message)).all()]
    assert "第一条内容已经发出去了" in titles
    checklist = client.get("/api/v1/checklist", headers=user["h"]).json()
    assert checklist["first_published"]["publication_id"] == publication.id
    assert checklist["first_published"]["artifact_id"] == artifact_id


def test_publish_failed_then_retry(client, db, studio):
    user, runner, account = merchant_with_account(client, db, "13996000002")
    content, publication, job = _dispatch(client, db, user, runner)
    assert runner.report(job, status="failed", error_code="rejected", error="平台提示内容违规").status_code == 200
    row = _state(db, publication)
    assert row.state == "failed" and row.error_code == "rejected" and row.error == "平台提示内容违规" and row.counted is False
    assert usage.read(db, workspace_of(db, user).id, "publish", account_id=account["id"]) == 0
    assert client.get(f"/api/v1/contents/{content['id']}", headers=user["h"]).json()["stage"] == "problem"

    # 失败不自动重发
    assert flow_publish(db) == 0
    wrong = client.post(f"/api/v1/publications/{publication.id}/resolve", headers=user["h"], json={"result": "published"})
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "invalid_state"
    retried = client.post(f"/api/v1/publications/{publication.id}/retry", headers=user["h"])
    assert retried.status_code == 200, retried.text
    assert set(retried.json()) == PUBLICATION_KEYS
    assert retried.json()["state"] == "scheduled" and retried.json()["id"] != publication.id
    assert _state(db, publication).state == "failed"
    assert flow_publish(db) == 1


def test_publish_uncertain_then_resolve(client, db, studio):
    user, runner, account = merchant_with_account(client, db, "13996000003")
    _, publication, job = _dispatch(client, db, user, runner)
    assert runner.report(job, status="uncertain", error_code="timeout", error="没等到发布成功的提示").status_code == 200
    row = _state(db, publication)
    assert row.state == "uncertain" and row.error_code == "timeout" and row.counted is True
    ws_id = workspace_of(db, user).id
    assert usage.read(db, ws_id, "publish", account_id=account["id"]) == 1
    assert "发布结果需要核对" in [message.title for message in db.scalars(select(Message)).all()]

    assert client.post(f"/api/v1/publications/{publication.id}/resolve", headers=user["h"], json={"result": "maybe"}).status_code == 400
    resolved = client.post(f"/api/v1/publications/{publication.id}/resolve", headers=user["h"], json={"result": "published", "url": "http://fake.test/post/3"})
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["state"] == "published" and resolved.json()["url"] == "http://fake.test/post/3"
    # 同一条记录只计一次
    assert usage.read(db, ws_id, "publish", account_id=account["id"]) == 1
    assert usage.read(db, ws_id, "published") == 1


def test_lease_expiry_marks_uncertain(client, db, studio):
    user, runner, _ = merchant_with_account(client, db, "13996000004")
    _, publication, job = _dispatch(client, db, user, runner)
    row = db.get(Job, job["id"])
    row.lease_expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert job_mk_leases(db) >= 1
    assert _state(db, publication).state == "uncertain"
    # 过期之后执行端带着原来的租约报了明确结果：照常接受
    assert runner.report(job, status="done", result={"url": "http://fake.test/post/5"}).status_code == 200
    assert _state(db, publication).state == "published"


def test_flow_publish_gates(client, db, studio):
    user, runner, account = merchant_with_account(client, db, "13996000005")
    _, publication = _approve_now(client, db, user)
    ws = workspace_of(db, user)

    # 工作流暂停
    client.post("/api/v1/workflow/pause", headers=user["h"])
    assert flow_publish(db) == 0
    client.post("/api/v1/workflow/resume", headers=user["h"])
    # 执行端不在线
    row = db.get(Runner, runner.runner_id)
    row.last_seen_at = utcnow() - timedelta(minutes=10)
    db.commit()
    assert flow_publish(db) == 0
    runner.heartbeat()
    # 不在活跃时段（窗口放在两小时之后的那一分钟）
    later = utcnow() + timedelta(hours=10)
    window = {"active_start": later.strftime("%H:%M"), "active_end": (later + timedelta(minutes=1)).strftime("%H:%M")}
    client.put("/api/v1/workspace", headers=user["h"], json={"settings": window})
    assert flow_publish(db) == 0
    client.put("/api/v1/workspace", headers=user["h"], json={"settings": {"active_start": "00:00", "active_end": "23:59"}})
    # 今天的发布数到上限了
    usage.bump(db, ws.id, "publish", 3, account_id=account["id"])
    db.commit()
    assert flow_publish(db) == 0
    usage.bump(db, ws.id, "publish", -3, account_id=account["id"])
    db.commit()
    # 账号停用
    client.post(f"/api/v1/accounts/{account['id']}/pause", headers=user["h"])
    assert flow_publish(db) == 0
    client.post(f"/api/v1/accounts/{account['id']}/resume", headers=user["h"])
    db.commit()
    assert _state(db, publication).state == "scheduled"

    assert flow_publish(db) == 1
    assert _state(db, publication).state == "queued"
    # 这个账号已经有排队中的写任务：下一条留到下次
    _approve_now(client, db, user)
    assert flow_publish(db) == 0


def test_publish_gap_between_two_posts(client, db, studio):
    user, runner, _ = merchant_with_account(client, db, "13996000006")
    _, _, job = _dispatch(client, db, user, runner)
    assert runner.report(job, result={"url": "http://fake.test/post/1"}).status_code == 200
    _, second = _approve_now(client, db, user)
    assert flow_publish(db) == 0
    assert flow_publish(db, now=utcnow() + timedelta(seconds=1900)) == 1
    assert _state(db, second).state == "queued"


def test_scheduling_only_uses_active_accounts(client, db, studio):
    user, _, account = merchant_with_account(client, db, "13996000007")
    row = db.get(PlatformAccount, account["id"])
    row.state = consts.ACCOUNT_NEED_LOGIN
    db.commit()
    content = make_content(client, db, user["h"])
    approved = client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={})
    assert approved.status_code == 200 and approved.json()["publications"] == []
    # 账号恢复之后由调度补排
    db.get(PlatformAccount, account["id"]).state = consts.ACCOUNT_ACTIVE
    db.commit()
    flow_publish(db)
    rows = db.scalars(select(Publication).where(Publication.content_id == content["id"])).all()
    assert [item.state for item in rows] == ["scheduled"]


def test_publication_endpoints(client, db, studio):
    user, _, account = merchant_with_account(client, db, "13996000008")
    content = make_content(client, db, user["h"])
    client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={})
    listed = client.get("/api/v1/publications", headers=user["h"]).json()
    assert len(listed) == 1 and set(listed[0]) == PUBLICATION_KEYS
    publication = listed[0]
    assert publication["account"] == {"id": account["id"], "nickname": "假账号", "platform": "fake"}
    assert publication["content"]["id"] == content["id"] and publication["content"]["cover_thumb_url"]

    day = publication["scheduled_at"][:10]
    assert len(client.get("/api/v1/publications", headers=user["h"], params={"from": day, "to": day, "state": "scheduled", "account_id": account["id"]}).json()) == 1
    assert client.get("/api/v1/publications", headers=user["h"], params={"state": "published"}).json() == []
    assert client.get("/api/v1/publications", headers=user["h"], params={"from": "2020-01-01", "to": "2020-01-02"}).json() == []
    assert client.get("/api/v1/publications", headers=user["h"], params={"from": "2026-01-01", "to": "2026-06-01"}).status_code == 400

    when = (utcnow() + timedelta(days=3)).replace(microsecond=0)
    moved = client.put(f"/api/v1/publications/{publication['id']}", headers=user["h"], json={"scheduled_at": when.isoformat() + "Z"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["scheduled_at"] == when.isoformat() + "Z"
    now = client.post(f"/api/v1/publications/{publication['id']}/now", headers=user["h"])
    assert now.status_code == 200 and now.json()["scheduled_at"][:19] <= utcnow().isoformat()[:19]
    cancelled = client.post(f"/api/v1/publications/{publication['id']}/cancel", headers=user["h"])
    assert cancelled.status_code == 200 and cancelled.json()["state"] == "cancelled"
    for path in ("now", "cancel", "retry"):
        again = client.post(f"/api/v1/publications/{publication['id']}/{path}", headers=user["h"])
        assert again.status_code == 400 and again.json()["error"]["code"] == "invalid_state"
    assert client.put(f"/api/v1/publications/{publication['id']}", headers=user["h"], json={"scheduled_at": when.isoformat() + "Z"}).status_code == 400
    other, _, _ = merchant_with_account(client, db, "13996000009")
    assert client.post(f"/api/v1/publications/{publication['id']}/cancel", headers=other["h"]).status_code == 404


def test_cancel_queued_publication_before_lease(client, db, studio):
    user, runner, _ = merchant_with_account(client, db, "13996000010")
    _, publication = _approve_now(client, db, user)
    runner.heartbeat()
    assert flow_publish(db) == 1
    cancelled = client.post(f"/api/v1/publications/{publication.id}/cancel", headers=user["h"])
    assert cancelled.status_code == 200 and cancelled.json()["state"] == "cancelled"
    assert db.get(Job, _state(db, publication).job_id).status == "cancelled"
    assert runner.lease() == []

    _, second, job = _dispatch(client, db, user, runner)
    late = client.post(f"/api/v1/publications/{second.id}/cancel", headers=user["h"])
    assert late.status_code == 400 and late.json()["error"]["code"] == "invalid_state"
    assert job["kind"] == "publish"


def test_risk_pause_returns_queued_publication(client, db, studio):
    """账号风控暂停时，排队中的发布任务被取消，发布记录退回已排期（契约第 18 节末尾）。"""
    user, runner, account = merchant_with_account(client, db, "13996000011")
    _, publication = _approve_now(client, db, user)
    runner.heartbeat()
    # 先让执行端领走一个检查任务，再下发发布任务：发布任务排着队，还没被领
    check = client.post(f"/api/v1/accounts/{account['id']}/check", headers=user["h"]).json()
    job = runner.lease()[0]
    assert job["id"] == check["job_id"]
    assert flow_publish(db) == 1
    assert _state(db, publication).state == "queued"
    assert runner.report(job, status="failed", error_code="captcha", error="出现验证码").status_code == 200
    row = _state(db, publication)
    assert db.get(PlatformAccount, account["id"]).state == consts.ACCOUNT_RISK_PAUSED
    assert row.state == "scheduled" and row.job_id is None
    # 账号恢复后同一条记录能再次下发（去重键不能挡住它）
    db.get(PlatformAccount, account["id"]).state = consts.ACCOUNT_ACTIVE
    db.commit()
    runner.heartbeat()
    assert flow_publish(db) == 1
    assert [item["kind"] for item in runner.lease()] == ["publish"]


def test_publish_wait_reason(client, db, studio):
    """到点或点击现在发但被拦截时，接口返回人话等待原因（离线、30分钟间隔、前面排队等）。"""
    user, runner, account = merchant_with_account(client, db, "13996000012")
    # 1) 助手离线
    _, pub1 = _approve_now(client, db, user)
    r_row = db.get(Runner, db.get(PlatformAccount, account["id"]).runner_id)
    r_row.last_seen_at = utcnow() - timedelta(minutes=10)
    db.commit()
    res_offline = client.post(f"/api/v1/publications/{pub1.id}/now", headers=user["h"]).json()
    assert res_offline["wait_reason"] and "脉客助手未在线" in res_offline["wait_reason"]

    # 2) 助手在线 -> 具备下发条件，wait_reason 为 None
    runner.heartbeat()
    res_ready = client.post(f"/api/v1/publications/{pub1.id}/now", headers=user["h"]).json()
    assert res_ready["wait_reason"] is None

    # 3) 同一账号前面还有一条到期排期 -> 提示排队
    _, pub2 = _approve_now(client, db, user)
    res_ahead = client.post(f"/api/v1/publications/{pub2.id}/now", headers=user["h"]).json()
    assert res_ahead["wait_reason"] and "前面还有 1 条" in res_ahead["wait_reason"]

    # 4) pub1 刚发完 -> pub2 受 30 分钟发布间隔保护，返回明确原因和预计时间
    p1 = db.get(Publication, pub1.id)
    p1.state = "published"
    p1.published_at = utcnow() - timedelta(minutes=5)
    db.commit()
    res_gap = client.post(f"/api/v1/publications/{pub2.id}/now", headers=user["h"]).json()
    assert res_gap["wait_reason"] and "30 分钟" in res_gap["wait_reason"] and "预计" in res_gap["wait_reason"]

