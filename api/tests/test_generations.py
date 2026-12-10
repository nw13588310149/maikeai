"""生成工作台接口、额度和媒体进程（契约第 27 节）。"""

from __future__ import annotations

from sqlalchemy import select

from api.content import consts
from api.content.models import Asset, Generation
from api.media_worker import run_once
from api.mk.models import QuotaHold
from api.mk import usage

from .studio_helpers import merchant, workspace_of


def _create_image(client, headers, **overrides):
    body = {
        "kind": "image",
        "mode": "t2i",
        "prompt": "刚出炉的面包，暖色晨光",
        "model": "seedream-5.5",
        "ratio": "3:4",
        "resolution": "1K",
        "count": 2,
        **overrides,
    }
    response = client.post("/api/v1/generations", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_options_create_worker_draft_filter_and_save(client, db, studio):
    user = merchant(client, db, "13995000101")
    options = client.get("/api/v1/generations/options", headers=user["h"])
    assert options.status_code == 200, options.text
    assert {row["id"] for row in options.json()["models"]} >= {"seedream-5.5", "wan-3.0", "seedance-2.5"}
    assert options.json()["defaults"]["image"]["count"] == 1

    created = _create_image(client, user["h"])
    assert created["status"] == "queued" and created["units"] == 80
    generation_id = created["id"]
    hold = db.scalar(select(QuotaHold).where(QuotaHold.ref_id == generation_id))
    assert hold is not None and hold.state == "held" and hold.units == 80

    assert run_once() == 1
    detail = client.get(f"/api/v1/generations/{generation_id}", headers=user["h"]).json()
    assert detail["status"] == "done" and len(detail["results"]) == 2 and all(item["saved"] is False for item in detail["results"])
    assert client.get("/api/v1/assets", headers=user["h"]).json()["total"] == 0
    drafts = client.get("/api/v1/assets", headers=user["h"], params={"draft": 1}).json()
    assert drafts["total"] == 2

    saved = client.post(f"/api/v1/generations/{generation_id}/save", headers=user["h"], json={}).json()
    assert all(item["saved"] is True for item in saved["results"])
    assert client.get("/api/v1/assets", headers=user["h"]).json()["total"] == 2
    db.expire_all()
    assert db.scalar(select(QuotaHold).where(QuotaHold.id == hold.id)).state == "settled"


def test_cancel_refunds_units_and_video_clips(client, db, studio):
    user = merchant(client, db, "13995000102")
    workspace_id = workspace_of(db, user).id
    before_units = usage.read(db, workspace_id, "ai_units")
    created = _create_image(client, user["h"], count=1)
    after_hold = usage.read(db, workspace_id, "ai_units")
    assert after_hold == before_units + 40
    cancelled = client.post(f"/api/v1/generations/{created['id']}/cancel", headers=user["h"])
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert usage.read(db, workspace_id, "ai_units") == before_units
    hold = db.scalar(select(QuotaHold).where(QuotaHold.ref_id == created["id"]))
    assert hold.state == "refunded"


def test_bad_generation_params_and_prompt_charge(client, db, studio):
    user = merchant(client, db, "13995000103")
    bad = client.post(
        "/api/v1/generations",
        headers=user["h"],
        json={"kind": "image", "mode": "t2i", "prompt": "", "model": "seedream-5.5", "ratio": "3:4"},
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "bad_params"
    workspace_id = workspace_of(db, user).id
    before = usage.read(db, workspace_id, "ai_units")
    expanded = client.post("/api/v1/generations/prompt", headers=user["h"], json={"kind": "image", "text": "面包店门口"})
    assert expanded.status_code == 200 and expanded.json()["text"]
    assert usage.read(db, workspace_id, "ai_units") == before + 2


def _image_asset(db, workspace_id: int, description: str, **overrides) -> int:
    fields = {
        "workspace_id": workspace_id,
        "kind": "image",
        "source": "upload",
        "name": "a.jpg",
        "path": f"x/{workspace_id}-{description}.jpg",
        "mime": "image/jpeg",
        "size": 1,
        "width": 10,
        "height": 10,
        "duration_ms": 0,
        "sha256": "0" * 64,
        "tags": [],
        "description": description,
        "status": "ready",
        **overrides,
    }
    row = Asset(**fields)
    db.add(row)
    db.commit()
    return row.id


def test_prompt_takes_panel_settings_and_stays_tolerant(client, db, studio):
    user = merchant(client, db, "13995000104")
    workspace_id = workspace_of(db, user).id
    ref = _image_asset(db, workspace_id, "一碗牛肉面放在木桌上")
    before = usage.read(db, workspace_id, "ai_units")

    # 面板上选的生成方式、模型、时长和参考图一起带上：带参考图时先交代图怎么用
    body = {"kind": "video", "text": "让它动起来", "mode": "i2v", "model": "kling-3.0", "seconds": 5, "ref_ids": [ref]}
    moved = client.post("/api/v1/generations/prompt", headers=user["h"], json=body)
    assert moved.status_code == 200, moved.text
    text = moved.json()["text"]
    assert text.startswith("以图片的画面作为开头")
    assert "让它动起来" in text
    assert "画面不出现字幕和任何文字" in text
    assert len(text) <= consts.GEN_PROMPT_MAX

    # 认不出的取值、别人的或不存在的参考图：当作没给，照常写
    odd = {"kind": "image", "text": "面包店门口", "mode": "???", "model": "no-such-model", "seconds": -3, "ref_ids": [999999, 2**40, -1]}
    tolerant = client.post("/api/v1/generations/prompt", headers=user["h"], json=odd)
    assert tolerant.status_code == 200, tolerant.text
    assert "面包店门口" in tolerant.json()["text"]
    assert usage.read(db, workspace_id, "ai_units") == before + 4

    crowded = {"kind": "image", "text": "面包店门口", "ref_ids": [1, 2, 3, 4, 5]}
    too_many = client.post("/api/v1/generations/prompt", headers=user["h"], json=crowded)
    assert too_many.status_code in (400, 422)
    assert usage.read(db, workspace_id, "ai_units") == before + 4


def test_prompt_reference_notes_are_scoped_to_the_workspace(client, db, studio):
    from api.content.generations import _ref_notes

    mine = workspace_of(db, merchant(client, db, "13995000105")).id
    other = workspace_of(db, merchant(client, db, "13995000106")).id
    first = _image_asset(db, mine, "一碗牛肉面放在木桌上")
    second = _image_asset(db, mine, "白色马克杯")
    blank = _image_asset(db, mine, "")
    video = _image_asset(db, mine, "一段视频", kind="video")
    foreign = _image_asset(db, other, "别人店里的图")

    # 按给的先后；别人的、没有说明的、不是图片的都跳过
    assert _ref_notes(db, mine, [video, second, foreign, first]) == ["白色马克杯", "一碗牛肉面放在木桌上"]
    assert _ref_notes(db, mine, [blank, first]) == ["一碗牛肉面放在木桌上"]
    assert _ref_notes(db, mine, [second, second, first]) == ["白色马克杯", "一碗牛肉面放在木桌上"]
    # 最多看四张
    assert _ref_notes(db, mine, [blank, video, foreign, 999999, first]) == []
    assert _ref_notes(db, other, [first, second]) == []
    assert _ref_notes(db, mine, []) == []
    assert _ref_notes(db, mine, [0, -5, 2**40]) == []


def test_media_worker_retries_produce_and_keeps_content_generating(client, db, studio, monkeypatch):
    from datetime import timedelta

    from api.content.models import ContentItem, RenderJob
    from api.core.db import utcnow
    from api.media import MediaUnavailable

    user = merchant(client, db, "13995000109")
    ws = workspace_of(db, user)
    item = ContentItem(workspace_id=ws.id, format="image_text", origin="gift", status=consts.CONTENT_GENERATING, title="开业第一天")
    db.add(item)
    db.flush()
    job = RenderJob(workspace_id=ws.id, content_id=item.id, kind=consts.RENDER_PRODUCE, payload={"content_id": item.id}, max_attempts=2)
    db.add(job)
    db.commit()
    content_id, job_id = item.id, job.id

    def broken(session, cid):
        # 和 produce_item 一样：先把内容记成失败，再把错误抛给调用方
        row = session.get(ContentItem, cid)
        row.status, row.error = consts.CONTENT_FAILED, "媒体服务暂时不可用，请稍后重试"
        session.commit()
        raise MediaUnavailable("还没有配置配图服务")

    monkeypatch.setattr("api.media_worker.produce_item", broken)
    assert run_once() == 1
    db.expire_all()
    job, item = db.get(RenderJob, job_id), db.get(ContentItem, content_id)
    assert job.status == consts.RENDER_QUEUED and job.attempts == 1
    assert item.status == consts.CONTENT_GENERATING and item.error is None

    job.run_after = utcnow() - timedelta(seconds=1)
    db.commit()
    assert run_once() == 1
    db.expire_all()
    job, item = db.get(RenderJob, job_id), db.get(ContentItem, content_id)
    assert job.status == consts.RENDER_FAILED and job.attempts == 2
    assert item.status == consts.CONTENT_FAILED
