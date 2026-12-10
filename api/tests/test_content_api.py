"""内容接口：新建、列表、详情、编辑、确认、重新生成（契约第 15.6 节；核查第 15、16、18、23、30 条）。"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from api.content.models import ContentItem, Publication, RenderJob
from api.core.db import utcnow
from api.media import ffmpeg_available
from api.mk import usage
from api.models import WorkspaceSubscription

from .mk_helpers import make_logged_in_account
from .studio_helpers import content_row, image_bytes, make_content, merchant, run_media, upload, workspace_of

CONTENT_KEYS = {
    "id", "format", "origin", "status", "stage", "title", "body", "hashtags", "cover", "images", "video", "script",
    "progress", "check", "declare_ai", "error", "topic_id", "platforms", "publications", "created_at", "updated_at",
}
ASSET_REF_KEYS = {"id", "kind", "source", "url", "thumb_url", "width", "height", "duration_ms"}
PUBLICATION_KEYS = {
    "id", "content_id", "account", "platform", "state", "scheduled_at", "published_at", "url", "error_code", "error",
    "wait_reason", "artifact_id", "content",
}


def _progress(content: dict) -> dict[str, str]:
    return {step["key"]: step["state"] for step in content["progress"]}


def test_create_and_detail_follow_contract(client, db, studio):
    user = merchant(client, db, "13994000001")
    created = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic": "小班课怎么选"})
    assert created.status_code == 200, created.text
    body = created.json()
    assert set(body) == CONTENT_KEYS
    assert body["status"] == "generating" and body["stage"] == "producing" and body["origin"] == "manual"
    assert body["cover"] is None and body["images"] == [] and body["video"] is None and body["topic_id"] is None
    assert [step["key"] for step in body["progress"]] == ["write", "images", "cover"]
    assert db.scalar(select(RenderJob).where(RenderJob.content_id == body["id"])).kind == "produce"

    run_media(db)
    detail = client.get(f"/api/v1/contents/{body['id']}", headers=user["h"]).json()
    assert set(detail) == CONTENT_KEYS
    assert detail["status"] == "draft" and detail["stage"] == "review", detail["error"]
    assert detail["title"] and detail["body"] and detail["hashtags"]
    assert set(_progress(detail).values()) == {"done"}
    assert set(detail["cover"]) == ASSET_REF_KEYS
    assert detail["cover"]["source"] == "cover" and detail["cover"]["kind"] == "image"
    assert detail["cover"]["url"] == f"/api/v1/assets/{detail['cover']['id']}/file"
    assert detail["cover"]["thumb_url"] == f"/api/v1/assets/{detail['cover']['id']}/file?thumb=1"
    assert len(detail["images"]) >= 3 and all(set(image) == ASSET_REF_KEYS for image in detail["images"])
    assert detail["check"]["ok"] is True and detail["declare_ai"] is True
    assert detail["publications"] == []
    # 写一条图文 10 加配图每张 20
    ai_images = sum(1 for image in detail["images"] if image["source"] == "ai")
    assert ai_images == 3
    assert usage.read(db, workspace_of(db, user).id, "ai_units") == 10 + 20 * ai_images

    other = merchant(client, db, "13994000002")
    assert client.get(f"/api/v1/contents/{body['id']}", headers=other["h"]).status_code == 404


def test_create_from_topic_and_bad_input(client, db, studio):
    user = merchant(client, db, "13994000003")
    topic = client.post("/api/v1/topics", headers=user["h"], json={"title": "开学季怎么报班", "planned_date": "2026-12-05"}).json()
    created = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic_id": topic["id"]})
    assert created.status_code == 200, created.text
    assert created.json()["topic_id"] == topic["id"]
    assert client.post("/api/v1/contents", headers=user["h"], json={"format": "gif"}).status_code == 400
    missing = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "asset_ids": [999999]})
    assert missing.status_code == 404

    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_of(db, user).id))
    sub.expire_at = utcnow() - timedelta(seconds=1)
    db.commit()
    expired = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic": "x"})
    assert expired.status_code == 402 and expired.json()["error"]["code"] == "subscription_required"
    # 到期后仍然能读、能删
    assert client.get("/api/v1/contents", headers=user["h"]).status_code == 200
    assert client.delete(f"/api/v1/contents/{created.json()['id']}", headers=user["h"]).status_code == 200


def test_create_with_uploaded_images(client, db, studio):
    user = merchant(client, db, "13994000004")
    asset = upload(client, user["h"]).json()
    content = make_content(client, db, user["h"], asset_ids=[asset["id"]])
    assert content["status"] == "draft", content["error"]
    assert asset["id"] in [image["id"] for image in content["images"]]


def test_list_filters_and_counts(client, db, studio):
    user = merchant(client, db, "13994000005")
    first = make_content(client, db, user["h"], topic="暑假编程营")
    client.post("/api/v1/contents", headers=user["h"], json={"format": "ai_video", "topic": "三十秒看懂小班课"})
    listed = client.get("/api/v1/contents", headers=user["h"]).json()
    assert listed["total"] == 2 and len(listed["items"]) == 2
    assert all(set(item) == CONTENT_KEYS for item in listed["items"])

    videos = client.get("/api/v1/contents", headers=user["h"], params={"format": "ai_video"}).json()
    assert videos["total"] == 1 and videos["items"][0]["format"] == "ai_video"
    posts = client.get("/api/v1/contents", headers=user["h"], params={"format": "image_text"}).json()
    assert [item["id"] for item in posts["items"]] == [first["id"]]
    review = client.get("/api/v1/contents", headers=user["h"], params={"stage": "review"}).json()
    assert [item["id"] for item in review["items"]] == [first["id"]]
    found = client.get("/api/v1/contents", headers=user["h"], params={"q": first["title"][:4]}).json()
    assert first["id"] in [item["id"] for item in found["items"]]
    paged = client.get("/api/v1/contents", headers=user["h"], params={"page": 2, "size": 1}).json()
    assert paged["total"] == 2 and len(paged["items"]) == 1
    counts = client.get("/api/v1/contents/counts", headers=user["h"]).json()
    assert counts == {"producing": 1, "review": 1, "scheduled": 0, "published": 0, "problem": 0}


def test_edit_text_images_and_cover(client, db, studio):
    user = merchant(client, db, "13994000006")
    content = make_content(client, db, user["h"])
    image_ids = [image["id"] for image in content["images"]]

    edited = client.put(f"/api/v1/contents/{content['id']}", headers=user["h"], json={"title": "新标题", "body": "新的正文，讲清楚小班课适合谁。", "hashtags": ["#少儿编程", "小班课"]})
    assert edited.status_code == 200, edited.text
    assert edited.json()["title"] == "新标题" and edited.json()["hashtags"] == ["少儿编程", "小班课"]
    assert edited.json()["status"] == "draft"

    # 只传要改的键；图片换顺序、换封面
    order = list(reversed(image_ids))
    moved = client.put(f"/api/v1/contents/{content['id']}", headers=user["h"], json={"image_ids": order, "cover_id": order[0]})
    assert moved.status_code == 200, moved.text
    assert [image["id"] for image in moved.json()["images"]] == order
    assert moved.json()["cover"]["id"] == order[0]
    assert moved.json()["title"] == "新标题"
    assert client.put(f"/api/v1/contents/{content['id']}", headers=user["h"], json={"image_ids": [999999]}).status_code == 404

    # 文本检查重新做：带联系方式的正文会被拦下，这时不能确认
    risky = client.put(f"/api/v1/contents/{content['id']}", headers=user["h"], json={"body": "想了解的加微信 abc123456 聊"})
    assert risky.status_code == 200, risky.text
    assert risky.json()["check"]["ok"] is False
    blocked = client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={})
    assert blocked.status_code == 400 and blocked.json()["error"]["code"] == "content_check_failed"


def test_edit_state_rules(client, db, studio):
    user = merchant(client, db, "13994000007")
    created = client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic": "x"}).json()
    making = client.put(f"/api/v1/contents/{created['id']}", headers=user["h"], json={"title": "改"})
    assert making.status_code == 400 and making.json()["error"]["code"] == "invalid_state"
    run_media(db)

    # 已确认、还没排队的可以改，改完仍是已确认
    approved = client.post(f"/api/v1/contents/{created['id']}/approve", headers=user["h"], json={})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    edited = client.put(f"/api/v1/contents/{created['id']}", headers=user["h"], json={"title": "确认后再改"})
    assert edited.status_code == 200 and edited.json()["status"] == "approved"

    rejected = client.post(f"/api/v1/contents/{created['id']}/reject", headers=user["h"])
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected" and rejected.json()["stage"] == "problem"
    assert client.put(f"/api/v1/contents/{created['id']}", headers=user["h"], json={"title": "x"}).status_code == 400


def test_approve_schedules_each_account(client, db, studio):
    user = merchant(client, db, "13994000008")
    content = make_content(client, db, user["h"])
    # 一个账号都没有：照样变已确认，等接入账号后补排
    alone = client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={})
    assert alone.status_code == 200, alone.text
    assert alone.json()["status"] == "approved" and alone.json()["stage"] == "scheduled" and alone.json()["publications"] == []
    assert client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={}).status_code == 400

    _, account = make_logged_in_account(client, db, user)
    second = make_content(client, db, user["h"], topic="第二条")
    approved = client.post(f"/api/v1/contents/{second['id']}/approve", headers=user["h"], json={})
    assert approved.status_code == 200, approved.text
    publications = approved.json()["publications"]
    assert len(publications) == 1
    publication = publications[0]
    assert set(publication) == PUBLICATION_KEYS
    assert publication["content_id"] == second["id"] and publication["state"] == "scheduled" and publication["platform"] == "fake"
    assert publication["account"] == {"id": account["id"], "nickname": "假账号", "platform": "fake"}
    assert publication["content"] == {"id": second["id"], "title": second["title"], "format": "image_text", "cover_thumb_url": second["cover"]["thumb_url"]}
    assert publication["artifact_id"] is None and publication["scheduled_at"] > utcnow().isoformat()


def test_approve_with_accounts_and_time(client, db, studio):
    user = merchant(client, db, "13994000009")
    _, account = make_logged_in_account(client, db, user)
    content = make_content(client, db, user["h"])
    when = (utcnow() + timedelta(days=2)).replace(microsecond=0)
    bad = client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={"account_ids": [999999]})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "account_unavailable"
    approved = client.post(
        f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={"account_ids": [account["id"]], "scheduled_at": when.isoformat() + "Z"}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["publications"][0]["scheduled_at"] == when.isoformat() + "Z"
    assert approved.json()["publications"][0]["account"]["id"] == account["id"]


def test_delete_cancels_pending_publications(client, db, studio):
    user = merchant(client, db, "13994000010")
    make_logged_in_account(client, db, user)
    content = make_content(client, db, user["h"])
    client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={})
    assert len(client.get("/api/v1/publications", headers=user["h"]).json()) == 1
    assert client.delete(f"/api/v1/contents/{content['id']}", headers=user["h"]).json() == {"ok": True}
    # 删掉的内容详情打不开，它的发布记录也不在日历上出现
    assert client.get(f"/api/v1/contents/{content['id']}", headers=user["h"]).status_code == 404
    assert client.get("/api/v1/publications", headers=user["h"]).json() == []
    assert content_row(db, content["id"]).status == "archived"
    assert [row.state for row in db.scalars(select(Publication).where(Publication.content_id == content["id"])).all()] == ["cancelled"]
    assert client.get("/api/v1/contents", headers=user["h"]).json()["total"] == 0


def test_rewrite_charges_five_units(client, db, studio):
    user = merchant(client, db, "13994000011")
    content = make_content(client, db, user["h"])
    ws_id = workspace_of(db, user).id
    before = usage.read(db, ws_id, "ai_units")
    rewritten = client.post(f"/api/v1/contents/{content['id']}/rewrite", headers=user["h"], json={"instruction": "语气再活泼一点"})
    assert rewritten.status_code == 200, rewritten.text
    assert set(rewritten.json()) == CONTENT_KEYS and rewritten.json()["status"] == "draft"
    assert usage.read(db, ws_id, "ai_units") == before + 5


def test_regenerate_respects_part(client, db, studio):
    user = merchant(client, db, "13994000012")
    content = make_content(client, db, user["h"])

    again = client.post(f"/api/v1/contents/{content['id']}/regenerate", headers=user["h"], json={"part": "images"})
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "generating" and again.json()["images"] == [] and again.json()["cover"] is None
    assert again.json()["title"] == content["title"]
    run_media(db)
    redone = client.get(f"/api/v1/contents/{content['id']}", headers=user["h"]).json()
    assert redone["status"] == "draft", redone["error"]
    assert _progress(redone) == {"write": "skipped", "images": "done", "cover": "done"}
    assert len(redone["images"]) >= 3 and redone["cover"]

    text = client.post(f"/api/v1/contents/{content['id']}/regenerate", headers=user["h"], json={"part": "text"})
    assert text.status_code == 200 and text.json()["title"] == "" and len(text.json()["images"]) >= 3
    run_media(db)
    rewritten = client.get(f"/api/v1/contents/{content['id']}", headers=user["h"]).json()
    assert rewritten["status"] == "draft" and rewritten["title"]
    assert _progress(rewritten)["write"] == "done"

    assert client.post(f"/api/v1/contents/{content['id']}/regenerate", headers=user["h"], json={"part": "nope"}).status_code == 400
    client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={})
    locked = client.post(f"/api/v1/contents/{content['id']}/regenerate", headers=user["h"], json={"part": "all"})
    assert locked.status_code == 400 and locked.json()["error"]["code"] == "invalid_state"


def test_auto_review_approves_after_produce(client, db, studio):
    user = merchant(client, db, "13994000013")
    _, account = make_logged_in_account(client, db, user)
    ops = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "review.mode", "value": "auto"}]})
    assert ops.status_code == 200, ops.text
    content = make_content(client, db, user["h"])
    assert content["status"] == "approved", content["error"]
    assert [publication["account"]["id"] for publication in content["publications"]] == [account["id"]]
    assert db.scalar(select(ContentItem.approved_at).where(ContentItem.id == content["id"])) is not None


@pytest.mark.skipif(not ffmpeg_available(), reason="没装 ffmpeg，合成相关的用例跳过")
def test_mix_cut_script_edit_and_recut(client, db, studio):
    user = merchant(client, db, "13994000014")
    # 没有上传素材时不硬做
    empty = make_content(client, db, user["h"], format="mix_cut", topic="店里的一天")
    assert empty["status"] == "failed" and "素材" in empty["error"] and empty["stage"] == "problem"

    assets = [upload(client, user["h"], name="店面.png").json(), upload(client, user["h"], name="教室.png", data=image_bytes((30, 120, 200))).json()]
    content = make_content(client, db, user["h"], format="mix_cut", topic="店里的一天", asset_ids=[asset["id"] for asset in assets])
    assert content["status"] == "draft", content["error"]
    assert content["video"]["kind"] == "video" and content["video"]["duration_ms"] > 0
    assert set(content["script"]) == {"voice", "shots"}
    shot = content["script"]["shots"][0]
    assert set(shot) == {"source", "asset_id", "prompt", "start_ms", "duration_ms", "caption", "narration"}
    assert {item["asset_id"] for item in content["script"]["shots"]} <= {asset["id"] for asset in assets}

    ws_id = workspace_of(db, user).id
    before = usage.read(db, ws_id, "ai_units")
    recut = client.post(f"/api/v1/contents/{content['id']}/recut", headers=user["h"], json={"instruction": "节奏再快一点"})
    assert recut.status_code == 200, recut.text
    assert recut.json()["status"] == "generating" and recut.json()["video"] is None
    assert usage.read(db, ws_id, "ai_units") == before + 5
    run_media(db)
    done = client.get(f"/api/v1/contents/{content['id']}", headers=user["h"]).json()
    assert done["status"] == "draft" and done["video"], done["error"]

    shots = [{**item, "caption": "新字幕"} for item in done["script"]["shots"][:1]]
    edited = client.put(f"/api/v1/contents/{content['id']}/script", headers=user["h"], json={"shots": shots})
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "generating"
    run_media(db)
    final = client.get(f"/api/v1/contents/{content['id']}", headers=user["h"]).json()
    assert final["status"] == "draft", final["error"]
    assert [item["caption"] for item in final["script"]["shots"]] == ["新字幕"]

    image_only = make_content(client, db, user["h"])
    refused = client.post(f"/api/v1/contents/{image_only['id']}/recut", headers=user["h"], json={"instruction": "x"})
    assert refused.status_code == 400


def test_content_from_existing_video_asset_does_not_regenerate(client, db, studio):
    """用已有视频素材做内容（video_asset_id）：原样复用该视频，只写文案和做封面，绝不重新生成或混剪视频。"""
    from api.content import consts
    from api.content.models import Asset
    from api.media import get_storage, new_rel_path

    user = merchant(client, db, "13994000015")
    ws_id = workspace_of(db, user).id
    storage = get_storage()
    rel = new_rel_path(ws_id, "video", "mp4")
    thumb_rel = new_rel_path(ws_id, "thumb", "jpg")
    storage.save(rel, b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
    storage.save(thumb_rel, image_bytes((60, 140, 220)))
    video = Asset(
        workspace_id=ws_id, kind=consts.ASSET_VIDEO, source=consts.SOURCE_AI,
        name="ready.mp4", path=rel, thumb_path=thumb_rel, mime="video/mp4",
        size=24, width=720, height=1280, duration_ms=5000, sha256="a" * 64,
        tags=["可颂", "现烤"], description="门店实拍可颂出炉特写",
        status=consts.ASSET_READY, draft=True,
    )
    db.add(video)
    db.commit()

    # 校验入参拒绝：不存在的 ID、图片素材、图文格式
    img = upload(client, user["h"], name="图.png").json()
    assert client.post("/api/v1/contents", headers=user["h"], json={"format": "mix_cut", "topic": "x", "video_asset_id": 999999}).status_code == 400
    assert client.post("/api/v1/contents", headers=user["h"], json={"format": "mix_cut", "topic": "x", "video_asset_id": img["id"]}).status_code == 400
    assert client.post("/api/v1/contents", headers=user["h"], json={"format": "image_text", "topic": "x", "video_asset_id": video.id}).status_code == 400

    created = client.post(
        "/api/v1/contents", headers=user["h"],
        json={"format": "ai_video", "topic": "清晨现烤可颂", "video_asset_id": video.id},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["video"]["id"] == video.id
    assert body["declare_ai"] is True
    assert [step["key"] for step in body["progress"]] == ["write", "cover"]
    db.refresh(video)
    assert video.draft is False  # 草稿自动转正进素材库

    run_media(db)
    done = client.get(f"/api/v1/contents/{body['id']}", headers=user["h"]).json()
    assert done["status"] == "draft", done["error"]
    assert done["video"]["id"] == video.id
    assert done["title"] and done["body"] and done["cover"]
    assert done["script"] is None
    assert [step["state"] for step in done["progress"]] == ["done", "done"]

    # 现成视频不允许重剪、改脚本或重做视频
    assert client.post(f"/api/v1/contents/{body['id']}/recut", headers=user["h"], json={"instruction": "快一点"}).status_code == 400
    assert client.post(f"/api/v1/contents/{body['id']}/regenerate", headers=user["h"], json={"part": "video"}).status_code == 400
    assert client.put(f"/api/v1/contents/{body['id']}/script", headers=user["h"], json={"shots": [{"source": "asset", "asset_id": img["id"]}]}).status_code == 400

    # 重写文案时必须继续保留原视频不丢失
    redo = client.post(f"/api/v1/contents/{body['id']}/regenerate", headers=user["h"], json={"part": "text"})
    assert redo.status_code == 200, redo.text
    assert redo.json()["video"]["id"] == video.id
    run_media(db)
    after = client.get(f"/api/v1/contents/{body['id']}", headers=user["h"]).json()
    assert after["status"] == "draft" and after["video"]["id"] == video.id and after["title"]
