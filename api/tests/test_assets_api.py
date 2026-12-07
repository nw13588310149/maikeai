"""素材库：上传、列表、搜索、改名改标签、取文件（契约第 15.8 节；核查第 11、12、17、18、30 条）。"""

from __future__ import annotations

import hashlib

from sqlalchemy import select

from api.content.models import Asset, RenderJob
from api.mk import usage

from .studio_helpers import image_bytes, make_content, merchant, run_media, upload, workspace_of

ASSET_KEYS = {
    "id", "kind", "source", "name", "mime", "size", "width", "height", "duration_ms", "tags", "description", "status",
    "url", "thumb_url", "used", "draft", "created_at",
}


def test_upload_returns_contract_asset(client, db, studio):
    user = merchant(client, db, "13995000001")
    data = image_bytes()
    response = upload(client, user["h"], data=data)
    assert response.status_code == 200, response.text
    asset = response.json()
    assert set(asset) == ASSET_KEYS
    assert asset["kind"] == "image" and asset["source"] == "upload" and asset["name"] == "店面.png"
    assert asset["mime"] == "image/png" and asset["size"] == len(data) and (asset["width"], asset["height"]) == (320, 240)
    assert asset["url"] == f"/api/v1/assets/{asset['id']}/file"
    assert asset["thumb_url"] == f"/api/v1/assets/{asset['id']}/file?thumb=1"
    assert asset["used"] == 0 and asset["status"] == "ready"

    # 内容相同的直接返回已有的那条
    assert upload(client, user["h"], name="换个名字.png", data=data).json()["id"] == asset["id"]
    # 旧路径保留一个版本
    alias = upload(client, user["h"], name="另一张.png", data=image_bytes((1, 2, 3)), path="/api/v1/assets/upload")
    assert alias.status_code == 200 and set(alias.json()) == ASSET_KEYS

    bad = upload(client, user["h"], name="说明.png", data=b"this is not an image at all", mime="image/png")
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_media"
    assert upload(client, {}, data=data).status_code == 401


def test_upload_queues_tag_job(client, db, studio):
    user = merchant(client, db, "13995000002")
    asset = upload(client, user["h"], name="教室一角.png").json()
    job = db.scalar(select(RenderJob).where(RenderJob.asset_id == asset["id"]))
    assert job is not None and job.kind == "tag" and job.status == "queued"
    ws_id = workspace_of(db, user).id
    before = usage.read(db, ws_id, "ai_units")
    run_media(db)
    db.expire_all()
    assert db.get(RenderJob, job.id).status == "done"
    row = db.get(Asset, asset["id"])
    assert row.status == "ready" and row.tags and row.description
    # 素材分析 1 个 2 额度
    assert usage.read(db, ws_id, "ai_units") == before + 2


def test_list_search_and_paging(client, db, studio):
    user = merchant(client, db, "13995000003")
    first = upload(client, user["h"], name="门头照片.png", data=image_bytes((10, 20, 30))).json()
    second = upload(client, user["h"], name="课堂.png", data=image_bytes((40, 50, 60))).json()
    content = make_content(client, db, user["h"])

    everything = client.get("/api/v1/assets", headers=user["h"]).json()
    assert everything["total"] >= 2 and all(set(item) == ASSET_KEYS for item in everything["items"])
    uploads = client.get("/api/v1/assets", headers=user["h"], params={"source": "upload"}).json()
    assert {item["id"] for item in uploads["items"]} == {first["id"], second["id"]}
    covers = client.get("/api/v1/assets", headers=user["h"], params={"source": "cover", "kind": "image"}).json()
    assert [item["id"] for item in covers["items"]] == [content["cover"]["id"]]
    assert covers["items"][0]["used"] == 1
    assert client.get("/api/v1/assets", headers=user["h"], params={"kind": "video"}).json()["total"] == 0

    by_name = client.get("/api/v1/assets", headers=user["h"], params={"q": "门头"}).json()
    assert [item["id"] for item in by_name["items"]] == [first["id"]]
    paged = client.get("/api/v1/assets", headers=user["h"], params={"source": "upload", "page": 2, "size": 1}).json()
    assert paged["total"] == 2 and len(paged["items"]) == 1

    usage_out = client.get("/api/v1/assets/usage", headers=user["h"]).json()
    assert usage_out["quota_bytes"] == 2048 * 1024 * 1024 and usage_out["used_bytes"] >= first["size"] + second["size"]


def test_rename_and_tags_are_searchable(client, db, studio):
    user = merchant(client, db, "13995000004")
    asset = upload(client, user["h"]).json()
    edited = client.put(f"/api/v1/assets/{asset['id']}", headers=user["h"], json={"name": "新店开业", "tags": ["开业", " 门头 ", "开业"]})
    assert edited.status_code == 200, edited.text
    assert set(edited.json()) == ASSET_KEYS
    assert edited.json()["name"] == "新店开业" and edited.json()["tags"] == ["开业", "门头"]
    only_name = client.put(f"/api/v1/assets/{asset['id']}", headers=user["h"], json={"name": "只改名"})
    assert only_name.json()["tags"] == ["开业", "门头"]
    # q 搜名称、标签、描述
    by_tag = client.get("/api/v1/assets", headers=user["h"], params={"q": "门头"}).json()
    assert [item["id"] for item in by_tag["items"]] == [asset["id"]]
    assert client.get("/api/v1/assets", headers=user["h"], params={"q": "找不到的词"}).json()["total"] == 0
    assert client.put(f"/api/v1/assets/{asset['id']}", headers=user["h"], json={"name": ""}).status_code == 422
    other = merchant(client, db, "13995000005")
    assert client.put(f"/api/v1/assets/{asset['id']}", headers=other["h"], json={"name": "x"}).status_code == 404


def test_file_download(client, db, studio):
    user = merchant(client, db, "13995000006")
    data = image_bytes()
    asset = upload(client, user["h"], data=data).json()
    full = client.get(asset["url"], headers=user["h"])
    assert full.status_code == 200 and hashlib.sha256(full.content).hexdigest() == hashlib.sha256(data).hexdigest()
    assert full.headers["content-type"] == "image/png"
    thumb = client.get(asset["thumb_url"], headers=user["h"])
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg" and thumb.content[:2] == b"\xff\xd8"
    # 图片标签带不了请求头，用 ?access_token=
    assert client.get(asset["url"], params={"access_token": user["token"]}).status_code == 200
    assert client.get(asset["url"]).status_code == 401
    part = client.get(asset["url"], headers={**user["h"], "range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == data[:10]
    other = merchant(client, db, "13995000007")
    assert client.get(asset["url"], headers=other["h"]).status_code == 404


def test_delete(client, db, studio):
    user = merchant(client, db, "13995000008")
    asset = upload(client, user["h"]).json()
    assert client.delete(f"/api/v1/assets/{asset['id']}", headers=user["h"]).json() == {"ok": True}
    assert client.get("/api/v1/assets", headers=user["h"]).json()["total"] == 0
    assert client.get(asset["url"], headers=user["h"]).status_code == 404
    assert client.delete(f"/api/v1/assets/{asset['id']}", headers=user["h"]).status_code == 404
