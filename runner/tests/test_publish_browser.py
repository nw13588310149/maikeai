"""用无界面浏览器在假平台站上发布图文和视频，并覆盖平台拒绝、静默丢弃、未登录和素材下载失败。"""

from __future__ import annotations

import asyncio
import json
import os
import time

import pytest

from mkrunner.config import load_settings
from mkrunner.loop import RunnerApp
from tests.helpers import HTTP

RESULT_KEYS = {"state", "platform_ref", "error_code", "error", "url"}


def account(account_id):
    return {
        "id": account_id,
        "platform": "fake",
        "runtime": "local",
        "proxy": None,
        "storage_state": None,
    }


def attempts_of(control, job_id):
    with control.lock:
        return [item for item in control.attempts if item["id"] == job_id]


def site_posts(site_url):
    return HTTP.get(site_url + "/__control/posts", timeout=10).json()


def publish_attempts(site_url, title):
    """假平台站收到了几次这个标题的发布提交（含被拒绝和被丢弃的）。"""
    items = HTTP.get(site_url + "/__control/outbox", timeout=10).json()["items"]
    return [item for item in items if item.get("kind") == "publish" and item.get("text") == title]


def flags(site_url, **values):
    HTTP.post(site_url + "/__control/state", json=values, timeout=10)


async def wait_result(control, job_id, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with control.lock:
            if job_id in control.results:
                return control.results[job_id]
        await asyncio.sleep(0.1)
    raise AssertionError(f"任务 {job_id} 在 {timeout} 秒内没有上报结果")


async def wait_file_version(home, version, timeout=15):
    path = home / "selectors" / "fake.json"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("version") or 0) >= version:
                return data
        await asyncio.sleep(0.1)
    raise AssertionError(f"选择器没有更新到版本 {version}")


class Running:
    def __init__(self, app, task):
        self.app = app
        self.task = task

    async def stop(self):
        self.app.request_stop()
        try:
            await asyncio.wait_for(self.task, 40)
        except TimeoutError:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


def start() -> Running:
    app = RunnerApp(load_settings())
    task = asyncio.create_task(app.run())
    return Running(app, task)


def login_job(control, account_id):
    return control.enqueue(
        kind="login",
        account_id=account_id,
        account=account(account_id),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )


def publish_job(control, account_id, post, publication_id=1):
    return control.enqueue(
        kind="publish",
        account_id=account_id,
        account=account(account_id),
        payload={"publication_id": publication_id, "post": post},
        lease_seconds=120,
    )


def image_text(title, images, **changes):
    post = {
        "format": "image_text",
        "title": title,
        "body": "",
        "hashtags": [],
        "images": images,
        "video": None,
        "cover": None,
        "declare_ai": False,
    }
    post.update(changes)
    return post


def check_artifacts(control, body, minimum):
    assert len(body["artifact_ids"]) >= minimum, body
    for art_id in body["artifact_ids"]:
        saved = control.artifacts[art_id]
        assert saved["kind"] == "screenshot"
        assert saved["size"] > 0
        assert bytes(saved["magic"]).startswith(b"\xff\xd8")


@pytest.mark.asyncio
async def test_publish_image_text(runner_env, control, site_url):
    images = [
        control.add_asset(os.urandom(180_000), name="门头.jpg", mime="image/jpeg"),
        control.add_asset(os.urandom(90_000), name="吧台.PNG", mime="image/png"),
        control.add_asset(os.urandom(240_000), name="没有扩展名的图", mime="image/webp"),
    ]
    cover = control.add_asset(os.urandom(60_000), name="封面.jpg", mime="image/jpeg")
    title = "周末探店：巷子里的手冲咖啡"
    text = "第一段：环境安静，适合带电脑办公。\n第二段：手冲 38 元一杯，豆子可以自己选。"
    post = image_text(title, images, body=text, hashtags=["探店", "#咖啡", "周末去哪儿"], cover=cover, declare_ai=True)
    login_id = login_job(control, 1)
    first_id = publish_job(control, 1, post, 501)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        body = await wait_result(control, first_id)
        assert body["status"] == "done", body
        assert "error_code" not in body
        result = body["result"]
        assert set(result) == RESULT_KEYS
        assert result["state"] == "sent"
        assert result["error_code"] is None and result["error"] is None
        post_id = result["platform_ref"]
        assert post_id
        assert result["url"] == f"{site_url}/post/{post_id}"
        # 发布前一张（填好的发布页）、结束后一张，都是 JPEG。
        check_artifacts(control, body, 2)
        assert len(attempts_of(control, first_id)) == 1

        posts = site_posts(site_url)
        assert posts["count"] == 1
        item = posts["items"][0]
        assert item["id"] == post_id
        assert item["uid"] == "me-001"
        assert item["title"] == title
        assert item["body"] == text
        assert item["tags"] == ["探店", "咖啡", "周末去哪儿"]
        assert item["declare_ai"] is True
        assert [row["sha256"] for row in item["files"]] == [raw["sha256"] for raw in images]
        assert [row["size"] for row in item["files"]] == [raw["size"] for raw in images]
        # 平台看到的文件名是缓存文件名：sha256 加原扩展名（没有扩展名的按 mime 补）。
        assert [row["name"] for row in item["files"]] == [
            images[0]["sha256"] + ".jpg",
            images[1]["sha256"] + ".png",
            images[2]["sha256"] + ".webp",
        ]
        assert item["cover"] == {"name": cover["sha256"] + ".jpg", "size": cover["size"], "sha256": cover["sha256"]}
        assert len(publish_attempts(site_url, title)) == 1

        # 取素材：每个文件各取一次，带着任务编号和租约；任务结束后缓存还在。
        for raw in images + [cover]:
            assert control.asset_requests(raw["asset_id"]) == 1
        with control.lock:
            hits = list(control.asset_hits)
        assert {hit["job_id"] for hit in hits} == {str(first_id)}
        assert {hit["lease_token"] for hit in hits} == {f"lease-{first_id}"}
        cache_dir = runner_env / "cache" / "assets"
        names = sorted(path.name for path in cache_dir.iterdir())
        assert names == sorted(row["name"] for row in item["files"] + [item["cover"]])

        # 同样的素材再发一条（不声明 AI、没有封面、没有话题）：直接用缓存，不再下载。
        again = image_text("第二条：同一组图换个标题", images[:2], body="只有一段正文")
        second_id = publish_job(control, 1, again, 502)
        second = await wait_result(control, second_id)
        assert second["status"] == "done", second
        assert second["result"]["platform_ref"] != post_id
        assert control.asset_requests() == 4
        posts = site_posts(site_url)
        assert posts["count"] == 2
        latest = posts["items"][1]
        assert latest["id"] == second["result"]["platform_ref"]
        assert latest["title"] == "第二条：同一组图换个标题"
        assert latest["body"] == "只有一段正文"
        assert latest["tags"] == []
        assert latest["declare_ai"] is False
        assert latest["cover"] is None
        assert [row["sha256"] for row in latest["files"]] == [raw["sha256"] for raw in images[:2]]

        # 新帖子能在搜索页搜到，也能像内置帖子一样评论。
        search_id = control.enqueue(
            kind="search",
            account_id=1,
            account=account(1),
            payload={"keyword": "手冲咖啡", "limit": 3, "sort": "latest"},
            lease_seconds=90,
        )
        searched = await wait_result(control, search_id, 50)
        assert searched["status"] == "done", searched
        found = searched["result"]["items"][0]
        assert found["platform_item_id"] == post_id
        assert found["title"] == title
        assert found["url"] == result["url"]
        comment_text = "自己的帖子下面补充一句"
        comment_id = control.enqueue(
            kind="comment",
            account_id=1,
            account=account(1),
            payload={"action_id": 71, "item": found, "text": comment_text},
            lease_seconds=90,
        )
        commented = await wait_result(control, comment_id, 50)
        assert commented["status"] == "done", commented
        assert commented["result"]["state"] == "sent"
        assert "url" not in commented["result"]
        outbox = HTTP.get(site_url + "/__control/outbox", timeout=10).json()["items"]
        mine = [row for row in outbox if row.get("kind") == "comment" and row["text"] == comment_text]
        assert len(mine) == 1 and mine[0]["post_id"] == post_id
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_publish_video_waits_for_upload(runner_env, control, site_url):
    video = control.add_asset(os.urandom(9_000_000), name="新品上手.mp4", mime="video/mp4")
    cover = control.add_asset(os.urandom(50_000), name="视频封面.png", mime="image/png")
    title = "新品上手：三十秒看完"
    post = {
        "format": "video",
        "title": title,
        "body": "开箱、上手、总结，一条视频讲完。",
        "hashtags": ["开箱"],
        "images": [],
        "video": video,
        "cover": cover,
        "declare_ai": True,
    }
    # 平台上没有「内容由 AI 生成」这个选项时不算失败，照常发布。
    control.set_selector("fake", 1, {"publish.declare_ai": "[data-testid='no-such-option']"})
    # 让发布页的「正在上传」持续 2 秒：适配器必须等上传完成才能点发布。
    flags(site_url, upload_delay=2)
    login_id = login_job(control, 2)
    runner = start()
    try:
        await wait_file_version(runner_env, 1)
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        job_id = publish_job(control, 2, post, 601)
        body = await wait_result(control, job_id)
        assert body["status"] == "done", body
        result = body["result"]
        assert set(result) == RESULT_KEYS
        assert result["state"] == "sent"
        assert result["url"] == f"{site_url}/post/{result['platform_ref']}"
        assert body["duration_ms"] >= 2000
        check_artifacts(control, body, 2)
        assert len(attempts_of(control, job_id)) == 1
        posts = site_posts(site_url)
        assert posts["count"] == 1
        item = posts["items"][0]
        assert item["id"] == result["platform_ref"]
        assert item["title"] == title
        assert item["body"] == "开箱、上手、总结，一条视频讲完。"
        assert item["tags"] == ["开箱"]
        assert item["declare_ai"] is False
        assert item["files"] == [{"name": video["sha256"] + ".mp4", "size": video["size"], "sha256": video["sha256"]}]
        assert item["cover"] == {"name": cover["sha256"] + ".png", "size": cover["size"], "sha256": cover["sha256"]}
        assert control.asset_requests(video["asset_id"]) == 1
        assert control.asset_requests(cover["asset_id"]) == 1
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_publish_faults(runner_env, control, site_url, monkeypatch):
    import mkrunner.adapters.base as base_mod
    import mkrunner.jobs as jobs_mod

    monkeypatch.setattr(base_mod, "VERIFY_WAIT_S", 1.0)
    monkeypatch.setattr(jobs_mod, "VERIFY_WAIT_S", 1.0)
    picture = control.add_asset(os.urandom(40_000), name="图.jpg", mime="image/jpeg")
    gone = control.add_asset(os.urandom(40_000), name="已删除.jpg", mime="image/jpeg", mode="missing")
    login_id = login_job(control, 3)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        cases = [
            ("captcha", {"captcha": True}, "验证码拦住的这一条", "failed", "captcha", 0),
            ("rate", {"rate_limited": True}, "太频繁的这一条", "failed", "rate_limited", 1),
            ("fail", {"fail_send": True}, "平台拒绝的这一条", "failed", "rejected", 1),
            ("silent", {"silent_drop": True}, "没有回音的这一条", "uncertain", "timeout", 1),
            ("logout", {"logged_out": True}, "掉线时的这一条", "failed", "need_login", 0),
        ]
        for name, flag, title, status, code, times in cases:
            flags(site_url, captcha=False, rate_limited=False, fail_send=False, silent_drop=False, logged_out=False)
            flags(site_url, **flag)
            job_id = publish_job(control, 3, image_text(title, [picture], body="正文"))
            body = await wait_result(control, job_id)
            assert body["status"] == status, (name, body)
            assert body["error_code"] == code, (name, body)
            result = body["result"]
            assert set(result) == RESULT_KEYS, (name, body)
            assert result["state"] == status, (name, body)
            assert result["error_code"] == code, (name, body)
            assert result["platform_ref"] is None and result["url"] == "", (name, body)
            assert body["error"], (name, body)
            # 写任务不重试：只上报一次，平台最多收到一次提交；没有任何一条真的发出去。
            assert len(attempts_of(control, job_id)) == 1, name
            assert len(publish_attempts(site_url, title)) == times, name
            assert site_posts(site_url)["count"] == 0, name
            check_artifacts(control, body, 1)
            if name == "fail":
                assert body["error"] == "发布失败"
        flags(site_url, captcha=False, rate_limited=False, fail_send=False, silent_drop=False, logged_out=False)

        # 素材下载失败：还没打开发布页就报 failed（network），假平台站没有收到任何提交。
        before = len(HTTP.get(site_url + "/__control/outbox", timeout=10).json()["items"])
        title = "素材取不到的这一条"
        job_id = publish_job(control, 3, image_text(title, [picture, gone], body="正文"))
        body = await wait_result(control, job_id)
        assert body["status"] == "failed", body
        assert body["error_code"] == "network", body
        assert body["error"].startswith("素材下载失败"), body
        assert body["result"] == {
            "state": "failed",
            "platform_ref": None,
            "error_code": "network",
            "error": body["error"],
            "url": "",
        }
        assert body["artifact_ids"] == []
        assert len(attempts_of(control, job_id)) == 1
        assert site_posts(site_url)["count"] == 0
        assert publish_attempts(site_url, title) == []
        assert len(HTTP.get(site_url + "/__control/outbox", timeout=10).json()["items"]) == before
        assert control.asset_requests(gone["asset_id"]) == 1

        # 故障都撤掉之后，同一个账号照常能发。
        title = "恢复之后的这一条"
        job_id = publish_job(control, 3, image_text(title, [picture], body="正文"))
        body = await wait_result(control, job_id)
        assert body["status"] == "done", body
        posts = site_posts(site_url)
        assert posts["count"] == 1
        assert posts["items"][0]["title"] == title
        assert posts["items"][0]["id"] == body["result"]["platform_ref"]
    finally:
        await runner.stop()
