"""媒体任务：AI 视频的画面不阻塞调度、每天段数上限、失败后的处理（契约第 13.4、19 节；核查第 10、26 条）。"""

from __future__ import annotations

import json
import time
from datetime import timedelta

import pytest
from sqlalchemy import select

from api.content.jobs import media_cleanup, media_produce
from api.content.models import ContentItem, RenderJob
from api.core.db import utcnow
from api.models import SiteSetting
from api.media import fake as media_fake
from api.media import ffmpeg_available
from api.mk import usage

from .studio_helpers import content_row, merchant, run_media, workspace_of


def _ai_video(client, user) -> int:
    created = client.post("/api/v1/contents", headers=user["h"], json={"format": "ai_video", "topic": "三十秒看懂小班课"})
    assert created.status_code == 200, created.text
    assert [step["key"] for step in created.json()["progress"]] == ["script", "clips", "voice", "compose", "cover"]
    return created.json()["id"]


def _job(db, content_id: int) -> RenderJob:
    db.expire_all()
    return db.scalar(select(RenderJob).where(RenderJob.content_id == content_id).order_by(RenderJob.id.desc()))


def test_video_clips_do_not_block_the_worker(client, db, studio, monkeypatch):
    # 服务商那边一直说「还在生成」
    monkeypatch.setattr(media_fake, "PENDING_SECONDS", 3600.0)
    user = merchant(client, db, "13990200001")
    content_id = _ai_video(client, user)
    started = time.monotonic()
    assert media_produce(db) == 1
    assert time.monotonic() - started < 20, "一轮只查一次状态，不能在这里等视频生成"

    item = content_row(db, content_id)
    shots = item.script["shots"]
    assert item.status == "generating" and shots and all(shot["task_id"] and not shot.get("asset_id") for shot in shots)
    assert {step["key"]: step["state"] for step in item.progress}["clips"] == "running"
    job = _job(db, content_id)
    # 任务放回队列、过几秒再查；等服务商不算一次失败的尝试
    assert job.status == "queued" and job.attempts == 0 and job.run_after > utcnow() and job.locked_at is None
    assert media_produce(db) == 0

    # 这期间别的任务照常做
    other = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic": "另一条图文"}).json()["id"]
    assert media_produce(db) == 1
    assert content_row(db, other).status == "draft"
    # 再来查一次：任务号不变，不会重复起任务、重复花钱
    task_ids = [shot["task_id"] for shot in shots]
    assert media_produce(db, now=utcnow() + timedelta(minutes=1)) == 1
    assert [shot["task_id"] for shot in content_row(db, content_id).script["shots"]] == task_ids
    assert usage.read(db, workspace_of(db, user).id, "video_clips") == 0

    # 等了太久算超时：内容记失败，原因写给商家看
    item = content_row(db, content_id)
    old = (utcnow() - timedelta(minutes=20)).isoformat()
    item.script = {**item.script, "shots": [{**shot, "task_at": old} for shot in item.script["shots"]]}
    db.commit()
    assert media_produce(db, now=utcnow() + timedelta(minutes=2)) == 1
    item = content_row(db, content_id)
    assert item.status == "failed" and "超时" in item.error
    assert {step["key"]: step["state"] for step in item.progress}["clips"] == "failed"
    assert _job(db, content_id).status == "failed"


@pytest.mark.skipif(not ffmpeg_available(), reason="没装 ffmpeg，合成相关的用例跳过")
def test_ai_video_finishes_over_several_rounds(client, db, studio, monkeypatch):
    monkeypatch.setattr(media_fake, "PENDING_SECONDS", 3600.0)
    user = merchant(client, db, "13990200002")
    ws_id = workspace_of(db, user).id
    content_id = _ai_video(client, user)
    assert media_produce(db) == 1
    assert content_row(db, content_id).status == "generating"
    monkeypatch.setattr(media_fake, "PENDING_SECONDS", 0.0)
    run_media(db)
    detail = client.get(f"/api/v1/contents/{content_id}", headers=user["h"]).json()
    assert detail["status"] == "draft", detail["error"]
    assert detail["video"]["kind"] == "video" and detail["cover"] and detail["declare_ai"] is True
    shots = detail["script"]["shots"]
    assert all(shot["source"] == "ai" and shot["asset_id"] for shot in shots)
    assert {step["state"] for step in detail["progress"]} == {"done"}
    assert usage.read(db, ws_id, "video_clips") == len(shots)
    # 脚本 10、每段画面 300、配音 10
    assert usage.read(db, ws_id, "ai_units") == 10 + 300 * len(shots) + 10
    assert usage.read(db, ws_id, "produced_video") == 1


def test_video_clips_per_day_limit(client, db, studio, monkeypatch):
    user = merchant(client, db, "13990200003")
    ws_id = workspace_of(db, user).id
    usage.bump(db, ws_id, "video_clips", 3)
    db.commit()
    content_id = _ai_video(client, user)
    run_media(db)
    item = content_row(db, content_id)
    assert item.status == "failed" and "3 段" in item.error
    # 只花了写脚本的 10，没有为画面花钱，也没有起任务
    assert usage.read(db, ws_id, "ai_units") == 10
    assert all(not shot.get("task_id") for shot in item.script["shots"])
    assert _job(db, content_id).status == "failed"

    # 上限取站点设置；调高之后重新生成就能接着做（脚本留着，不重写）
    db.add(SiteSetting(key="media", value=json.dumps({"video_clips_per_day": 10})))
    db.commit()
    monkeypatch.setattr(media_fake, "PENDING_SECONDS", 3600.0)
    again = client.post(f"/api/v1/contents/{content_id}/regenerate", headers=user["h"], json={"part": "video"})
    assert again.status_code == 200, again.text
    assert media_produce(db) == 1
    item = content_row(db, content_id)
    assert item.status == "generating" and all(shot["task_id"] for shot in item.script["shots"])
    assert usage.read(db, ws_id, "ai_units") == 10


def test_zero_clip_limit_does_not_stop_video(client, db, studio, monkeypatch):
    from api.content.generations import clip_limit
    from api.mk import aiquota

    user = merchant(client, db, "13990200006")
    ws_id = workspace_of(db, user).id
    usage.bump(db, ws_id, "video_clips", 3)
    db.add(SiteSetting(key="media", value=json.dumps({"video_clips_per_day": 0})))
    db.commit()
    assert clip_limit(db, ws_id) == 0
    held = aiquota.hold(db, ws_id, 10, ref_type="generation", clips=3, clip_limit=0)
    assert held.clips == 3
    db.commit()
    monkeypatch.setattr(media_fake, "PENDING_SECONDS", 3600.0)
    content_id = _ai_video(client, user)
    run_media(db)
    item = content_row(db, content_id)
    assert item.status == "generating" and all(shot.get("task_id") for shot in item.script["shots"])


def test_workspace_clip_limit_overrides_site(client, db, studio):
    from api.content.generations import clip_limit

    user = merchant(client, db, "13990200005")
    workspace = workspace_of(db, user)
    assert clip_limit(db, workspace.id) == 3
    # 商家改设置的接口不收这个键
    client.put("/api/v1/workspace", headers=user["h"], json={"settings": {"video_clips_per_day": 500}})
    db.expire_all()
    assert clip_limit(db, workspace.id) == 3
    workspace = workspace_of(db, user)
    workspace.settings = {**(workspace.settings or {}), "video_clips_per_day": 1000}
    db.commit()
    assert clip_limit(db, workspace.id) == 1000 and clip_limit(db) == 3
    options = client.get("/api/v1/generations/options", headers=user["h"]).json()
    assert options["video_today"]["limit"] == 1000


def test_cleanup_releases_stuck_jobs(client, db, studio):
    user = merchant(client, db, "13990200004")
    content_id = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic": "卡住的"}).json()["id"]
    job = _job(db, content_id)
    job.status, job.attempts, job.locked_at = "running", 1, utcnow() - timedelta(hours=1)
    db.commit()
    assert media_cleanup(db) == 1
    assert _job(db, content_id).status == "queued"
    job = _job(db, content_id)
    job.status, job.attempts, job.locked_at = "running", 2, utcnow() - timedelta(hours=1)
    db.commit()
    assert media_cleanup(db) == 1
    assert _job(db, content_id).status == "failed"
    item = db.get(ContentItem, content_id)
    db.refresh(item)
    assert item.status == "failed" and item.error
