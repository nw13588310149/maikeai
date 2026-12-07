"""用无界面浏览器走通假平台，并覆盖失败、并发、取消和选择器。"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone

import pytest

from mkrunner.config import load_settings
from mkrunner.loop import RunnerApp
from tests.helpers import HTTP

ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
ITEM_KEYS = (
    "platform_item_id",
    "url",
    "title",
    "content",
    "author_uid",
    "author_name",
    "like_count",
    "comment_count",
    "published_at",
    "extra",
)
USER_KEYS = ("platform_uid", "nickname", "avatar_url", "extra")
COMMENT_KEYS = (
    "platform_comment_id",
    "parent_comment_id",
    "user",
    "content",
    "created_at",
    "like_count",
    "ip_location",
    "extra",
)
SEND_KEYS = ("state", "platform_ref", "error_code", "error")
THREAD_KEYS = ("kind", "platform_thread_id", "peer", "item", "messages")
MESSAGE_KEYS = ("platform_msg_id", "direction", "text", "sent_at")


def account(account_id, runtime="local", storage=None):
    return {
        "id": account_id,
        "platform": "fake",
        "runtime": runtime,
        "proxy": None,
        "storage_state": storage,
    }


def attempts_of(control, job_id):
    with control.lock:
        return [item for item in control.attempts if item["id"] == job_id]


def outbox(site_url):
    data = HTTP.get(site_url + "/__control/outbox", timeout=10).json()
    return data["items"]


async def wait_result(control, job_id, timeout=70):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with control.lock:
            if job_id in control.results:
                return control.results[job_id]
        await asyncio.sleep(0.1)
    raise AssertionError(f"任务 {job_id} 在 {timeout} 秒内没有上报结果")


async def wait_attempt(control, job_id, timeout=70):
    deadline = time.time() + timeout
    while time.time() < deadline:
        found = attempts_of(control, job_id)
        if found:
            return found
        await asyncio.sleep(0.1)
    raise AssertionError(f"任务 {job_id} 在 {timeout} 秒内没有上报尝试")


async def wait_file_version(home, version, timeout=15):
    path = home / "selectors" / "fake.json"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            import json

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


def flags(site_url, **values):
    HTTP.post(site_url + "/__control/state", json=values, timeout=10)


@pytest.mark.asyncio
async def test_full_flow(runner_env, control, site_url):
    login_id = control.enqueue(
        kind="login",
        account_id=1,
        account=account(1, "cloud"),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        profile = login["result"]["profile"]
        assert profile["platform_uid"] == "me-001"
        assert profile["nickname"] == "陈麦"
        assert profile["avatar_url"]
        state = login["result"].get("storage_state")
        assert isinstance(state, dict) and state.get("cookies")
        check_id = control.enqueue(
            kind="check_session",
            account_id=2,
            account=account(2, "local", state),
            payload={},
            lease_seconds=80,
        )
        checked = await wait_result(control, check_id, 50)
        assert checked["status"] == "done", checked
        assert checked["result"]["logged_in"] is True
        assert checked["result"]["profile"]["platform_uid"] == "me-001"
        search_id = control.enqueue(
            kind="search",
            account_id=1,
            account=account(1, "cloud"),
            payload={"keyword": "测试", "limit": 4, "sort": "general"},
            lease_seconds=90,
        )
        searched = await wait_result(control, search_id, 50)
        assert searched["status"] == "done", searched
        items = searched["result"]["items"]
        assert len(items) == 4
        for item in items:
            for key in ITEM_KEYS:
                assert key in item
            assert item["title"]
            assert item["url"].startswith(site_url)
        target = items[0]
        fetch_id = control.enqueue(
            kind="fetch_comments",
            account_id=1,
            account=account(1, "cloud"),
            payload={"item": target, "limit": 6, "max_age_days": 60},
            lease_seconds=90,
        )
        fetched = await wait_result(control, fetch_id, 50)
        assert fetched["status"] == "done", fetched
        comments = fetched["result"]["comments"]
        assert len(comments) == 6
        for comment in comments:
            for key in COMMENT_KEYS:
                assert key in comment
            for key in USER_KEYS:
                assert key in comment["user"]
            assert comment["user"]["platform_uid"]
            assert ISO.fullmatch(comment["created_at"])
        parent = next(comment for comment in comments if not comment["parent_comment_id"])
        reply_text = "回复意向客户，想了解一下价格"
        comment_text = "我也来补充一句使用感受"
        dm_text = "你好，看到你的留言了"
        reply_id = control.enqueue(
            kind="reply_comment",
            account_id=1,
            account=account(1, "cloud"),
            payload={"action_id": 11, "item": target, "comment": parent, "text": reply_text},
            lease_seconds=90,
        )
        comment_id = control.enqueue(
            kind="comment",
            account_id=1,
            account=account(1, "cloud"),
            payload={"action_id": 12, "item": target, "text": comment_text},
            lease_seconds=90,
        )
        dm_id = control.enqueue(
            kind="send_dm",
            account_id=1,
            account=account(1, "cloud"),
            payload={
                "action_id": 13,
                "user": parent["user"],
                "text": dm_text,
                "item": target,
            },
            lease_seconds=90,
        )
        for job_id, text in ((reply_id, reply_text), (comment_id, comment_text), (dm_id, dm_text)):
            body = await wait_result(control, job_id, 50)
            assert body["status"] == "done", body
            for key in SEND_KEYS:
                assert key in body["result"]
            assert body["result"]["state"] == "sent"
            assert body["result"]["platform_ref"]
            assert body["artifact_ids"]
            assert len(attempts_of(control, job_id)) == 1
            for art_id in body["artifact_ids"]:
                saved = control.artifacts[art_id]
                assert saved["size"] > 0
                assert bytes(saved["magic"]).startswith(b"\xff\xd8")
            assert text in [item["text"] for item in outbox(site_url)]
        texts = [item["text"] for item in outbox(site_url)]
        assert texts.count(reply_text) == 1
        assert texts.count(comment_text) == 1
        assert texts.count(dm_text) == 1
        HTTP.post(
            site_url + "/__control/inbound",
            json={"thread": "dm:u-1003", "text": "私信里的回复"},
            timeout=10,
        )
        HTTP.post(
            site_url + "/__control/inbound",
            json={
                "thread": {
                    "kind": "comment",
                    "uid": "u-1004",
                    "post_id": target["platform_item_id"],
                    "title": target["title"],
                },
                "text": "评论里的回复",
            },
            timeout=10,
        )
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        sync_id = control.enqueue(
            kind="sync_inbox",
            account_id=1,
            account=account(1, "cloud"),
            payload={"since": since, "kinds": ["dm", "comment"]},
            lease_seconds=90,
        )
        synced = await wait_result(control, sync_id, 50)
        assert synced["status"] == "done", synced
        threads = synced["result"]["threads"]
        assert threads
        flat = []
        for thread in threads:
            for key in THREAD_KEYS:
                assert key in thread
            for key in USER_KEYS:
                assert key in thread["peer"]
            assert thread["kind"] in {"dm", "comment"}
            for message in thread["messages"]:
                for key in MESSAGE_KEYS:
                    assert key in message
                flat.append(message["text"])
        assert "私信里的回复" in flat
        assert "评论里的回复" in flat
        print("BROWSER_CHANNEL", runner.app.browsers.channel)
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_write_faults(runner_env, control, site_url, monkeypatch):
    import mkrunner.adapters.base as base_mod
    import mkrunner.jobs as jobs_mod

    monkeypatch.setattr(base_mod, "VERIFY_WAIT_S", 1.0)
    monkeypatch.setattr(jobs_mod, "VERIFY_WAIT_S", 1.0)
    login_id = control.enqueue(
        kind="login",
        account_id=1,
        account=account(1),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        search_id = control.enqueue(
            kind="search",
            account_id=1,
            account=account(1),
            payload={"keyword": "故障", "limit": 1, "sort": "latest"},
            lease_seconds=90,
        )
        searched = await wait_result(control, search_id, 50)
        item = searched["result"]["items"][0]
        cases = [
            ("captcha", {"captcha": True}, "验证码这句话", "failed", "captcha", 0),
            ("rate", {"rate_limited": True}, "频率这句话只发一次", "failed", "rate_limited", 1),
            ("fail", {"fail_send": True}, "失败这句话只发一次", "failed", "rejected", 1),
            ("silent", {"silent_drop": True}, "静默这句话只发一次", "uncertain", None, 1),
            ("logout", {"logged_out": True}, "掉线这句话不应发出", "failed", "need_login", 0),
        ]
        for name, flag, text, status, code, times in cases:
            flags(site_url, captcha=False, rate_limited=False, fail_send=False, silent_drop=False, logged_out=False)
            flags(site_url, **flag)
            job_id = control.enqueue(
                kind="comment",
                account_id=1,
                account=account(1),
                payload={"action_id": name, "item": item, "text": text},
                lease_seconds=90,
            )
            body = await wait_result(control, job_id, 50)
            assert body["status"] == status, body
            if code is not None:
                assert body["error_code"] == code, body
            assert len(attempts_of(control, job_id)) == 1
            assert [row["text"] for row in outbox(site_url)].count(text) == times
            if status != "done":
                assert body["artifact_ids"]
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_parallel_heartbeat(runner_env, control, site_url):
    first = control.enqueue(
        kind="login",
        account_id=1,
        account=account(1),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    second = control.enqueue(
        kind="login",
        account_id=2,
        account=account(2),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    runner = start()
    try:
        done = await asyncio.gather(wait_result(control, first, 80), wait_result(control, second, 80))
        assert done[0]["status"] == "done"
        assert done[1]["status"] == "done"
        flags(site_url, search_delay=1.2)
        a1 = control.enqueue(
            kind="search",
            account_id=1,
            account=account(1),
            payload={"keyword": "并发甲", "limit": 2, "sort": "general"},
            lease_seconds=90,
        )
        a2 = control.enqueue(
            kind="search",
            account_id=1,
            account=account(1),
            payload={"keyword": "并发乙", "limit": 2, "sort": "general"},
            lease_seconds=90,
        )
        b1 = control.enqueue(
            kind="search",
            account_id=2,
            account=account(2),
            payload={"keyword": "并发丙", "limit": 2, "sort": "general"},
            lease_seconds=90,
        )
        bodies = await asyncio.gather(
            wait_result(control, a1, 50),
            wait_result(control, a2, 50),
            wait_result(control, b1, 50),
        )
        assert all(body["status"] == "done" for body in bodies)
        with control.lock:
            a1s, a1e = control.leased_at[a1], control.finished_at[a1]
            a2s, a2e = control.leased_at[a2], control.finished_at[a2]
            bs, be = control.leased_at[b1], control.finished_at[b1]
            beats = list(control.heartbeats)
        first_s, first_e, second_s = (a1s, a1e, a2s) if a1s <= a2s else (a2s, a2e, a1s)
        assert second_s >= first_e - 0.2
        overlaps = a1s < be and bs < a1e or a2s < be and bs < a2e
        assert overlaps
        wanted = {a1, a2, b1}
        seen = False
        for beat in beats:
            running = {str(item) for item in beat["running"]}
            if running & {str(item) for item in wanted}:
                seen = True
        assert seen
        metrics = HTTP.get(site_url + "/__control/metrics", timeout=10).json()
        assert metrics["search_peak"] >= 2
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_cancel_login(runner_env, control, monkeypatch):
    monkeypatch.setenv("MK_FAKE_AUTOLOGIN", "0")
    job_id = control.enqueue(
        kind="login",
        account_id=3,
        account=account(3),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    runner = start()
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            with control.lock:
                if job_id in control.leased_at:
                    break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("登录任务没有被领走")
        await asyncio.sleep(0.3)
        control.add_cancel(job_id)
        body = await wait_result(control, job_id, 30)
        assert body["status"] == "failed"
        assert body["error_code"] == "cancelled"
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_lease_lost_discards_and_continues(runner_env, control):
    lost_id = control.enqueue(
        kind="check_session",
        account_id=4,
        account=account(4),
        payload={},
        lease_seconds=80,
        lost=True,
    )
    next_id = control.enqueue(
        kind="check_session",
        account_id=4,
        account=account(4),
        payload={},
        lease_seconds=80,
    )
    runner = start()
    try:
        await wait_attempt(control, lost_id, 60)
        followed = await wait_result(control, next_id, 60)
        with control.lock:
            assert lost_id not in control.results
        assert followed["status"] == "done"
        assert followed["result"]["logged_in"] is False
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_selector_override(runner_env, control, monkeypatch):
    import mkrunner.adapters.base as base_mod

    async def unrecognised(*_args, **_kwargs):
        return None

    # 只看下发的选择器本身：页面语义回退另有用例
    monkeypatch.setattr(base_mod, "semantic_locator", unrecognised)
    control.set_selector("fake", 1, {"search.item": "[data-testid='missing-item']"})
    runner = start()
    try:
        await wait_file_version(runner_env, 1)
        login_id = control.enqueue(
            kind="login",
            account_id=5,
            account=account(5),
            payload={"timeout_s": 25},
            lease_seconds=90,
        )
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        bad_id = control.enqueue(
            kind="search",
            account_id=5,
            account=account(5),
            payload={"keyword": "选择器", "limit": 2, "sort": "general"},
            lease_seconds=90,
        )
        bad = await wait_result(control, bad_id, 40)
        assert bad["status"] == "failed"
        assert bad["error_code"] == "selector_broken"
        control.set_selector("fake", 2, {"search.item": "[data-testid='search-item']"})
        await wait_file_version(runner_env, 2)
        good_id = control.enqueue(
            kind="search",
            account_id=5,
            account=account(5),
            payload={"keyword": "选择器", "limit": 2, "sort": "general"},
            lease_seconds=90,
        )
        good = await wait_result(control, good_id, 40)
        assert good["status"] == "done", good
        assert len(good["result"]["items"]) == 2
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_bad_confirm_selector_is_uncertain(runner_env, control, site_url):
    control.set_selector("fake", 1, {"comment.mine": "[data-testid='missing-mine']"})
    login_id = control.enqueue(
        kind="login",
        account_id=6,
        account=account(6),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    runner = start()
    try:
        await wait_file_version(runner_env, 1)
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        search_id = control.enqueue(
            kind="search",
            account_id=6,
            account=account(6),
            payload={"keyword": "确认", "limit": 1, "sort": "latest"},
            lease_seconds=90,
        )
        searched = await wait_result(control, search_id, 50)
        item = searched["result"]["items"][0]
        text = "确认选择器坏了这句话"
        job_id = control.enqueue(
            kind="comment",
            account_id=6,
            account=account(6),
            payload={"action_id": 61, "item": item, "text": text},
            lease_seconds=90,
        )
        body = await wait_result(control, job_id, 50)
        assert body["status"] == "uncertain", body
        assert body["error_code"] == "selector_broken"
        assert len(attempts_of(control, job_id)) == 1
        matched = [row for row in outbox(site_url) if row["text"] == text]
        assert len(matched) == 1
    finally:
        await runner.stop()
