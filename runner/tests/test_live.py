"""实时查看（契约第 30.3 节）：执行端把「账号现在在干什么」报上去，有人看时传页面画面，按要求显示浏览器窗口。"""

from __future__ import annotations

import asyncio

import pytest

import os
import sys
from pathlib import Path

from mkrunner.browser import BrowserPool, _command_uses_profile, _process_command_line
from mkrunner.client import ApiError, NetworkError
from mkrunner.live import LiveFeed, conclude, describe
from tests.helpers import JPEG_MAGIC, account, site_flags, start, wait_result, wait_until


def test_describe_and_conclude_use_only_what_the_merchant_already_sees():
    assert describe("search", {"keyword": "面包 店", "limit": 10}) == "开始：搜索关键词（「面包 店」）"
    assert describe("user_posts", {"url": "https://x/u/1?token=abc", "name": "同行A"}) == "开始：进主页看作品（同行A）"
    # 养号进潜在客户的主页：只说是谁，不带地址
    nurture = describe("user_posts", {"url": "https://x/u/1?token=abc", "name": "想吃面包的人", "nurture": True})
    assert nurture == "开始：进潜在客户的主页（想吃面包的人）" and "token" not in nurture
    assert describe("like", {"item": {"title": "周末做的肉桂卷" * 5}}).startswith("开始：点赞（作品《周末做的肉桂卷")
    assert describe("reply_comment", {"item": {"author_name": "探店博主"}, "comment": {"user": {"nickname": "路人"}}, "text": "不该出现"}) == "开始：回复评论（探店博主 的作品，回复 路人）"
    assert describe("login", None) == "开始：扫码登录"
    assert conclude("fetch_comments", "done", {"comments": [1, 2, 3]}, None) == ("完成：读评论，读到 3 条", "info")
    assert conclude("check_session", "done", {"logged_in": False}, None) == ("登录已失效，需要重新扫码", "warn")
    assert conclude("comment", "uncertain", {}, "没看到自己的评论") == ("结果不确定：发评论（没看到自己的评论）", "warn")
    assert conclude("like", "failed", {}, None) == ("没有成功：点赞（没有成功）", "error")


class StubPage:
    def __init__(self, data: bytes = JPEG_MAGIC + b"frame"):
        self.data = data
        self.shots = 0

    async def screenshot(self, **kwargs):
        assert kwargs["type"] == "jpeg"
        self.shots += 1
        return self.data


class StubBrowsers:
    def __init__(self):
        self.open: list = []
        self.pages: dict = {}
        self.moves: list = []
        self.muted: set[str] = set()
        self.pending: set[str] = set()

    def open_account_ids(self):
        return list(self.open)

    def page_for(self, account_id):
        return self.pages.get(str(account_id))

    async def present(self, account_id):
        self.moves.append(("present", str(account_id)))

    async def conceal(self, account_id):
        self.moves.append(("conceal", str(account_id)))

    async def open_for_view(self, account_id):
        self.moves.append(("open", str(account_id)))
        self.open.append(account_id)
        return True

    def release_view(self, account_id):
        self.moves.append(("release", str(account_id)))

    def set_mute_ids(self, ids):
        self.muted = {str(item) for item in ids}

    def audio_pending(self, account_id, *, busy):
        return str(account_id) in self.pending

    async def sync_audio(self, account_id, *, busy):
        self.moves.append(("audio", str(account_id), busy))
        self.pending.discard(str(account_id))


class StubClient:
    def __init__(self):
        self.calls: list = []
        self.frames: list = []
        self.reply: dict = {"watch": [], "show": []}
        self.fail: Exception | None = None

    async def live(self, *, events, accounts):
        if self.fail is not None:
            raise self.fail
        self.calls.append({"events": list(events), "accounts": list(accounts)})
        return self.reply

    async def live_frame(self, account_id, jpeg):
        self.frames.append((account_id, bytes(jpeg)))
        return {"ok": True}


@pytest.mark.asyncio
async def test_feed_reports_events_and_requeues_when_the_network_is_down():
    client, browsers = StubClient(), StubBrowsers()
    feed = LiveFeed(client, browsers)
    browsers.open = [5]
    feed.begin(5, 11, "search", {"keyword": "面包"})
    feed.tracer(5, 11, "search")("打开页面 www.douyin.com/search")
    client.fail = NetworkError("断网")
    await feed.tick()
    assert client.calls == [] and len(feed.events) == 2
    client.fail = None
    await feed.tick()
    sent = client.calls[0]
    assert [event["text"] for event in sent["events"]] == ["开始：搜索关键词（「面包」）", "打开页面 www.douyin.com/search"]
    assert set(sent["events"][0]) == {"account_id", "job_id", "kind", "level", "text", "at"}
    assert sent["accounts"] == [{"id": 5, "open": True, "job_id": 11, "kind": "search"}]
    feed.end(5, 11, "search", "done", {"items": [1, 2]}, None)
    await feed.tick()
    assert client.calls[1]["events"][0]["text"] == "完成：搜索关键词，找到 2 条作品"
    assert client.calls[1]["accounts"] == [{"id": 5, "open": True, "job_id": None, "kind": None}]


@pytest.mark.asyncio
async def test_feed_sends_frames_only_for_watched_accounts_and_never_during_login():
    client, browsers = StubClient(), StubBrowsers()
    feed = LiveFeed(client, browsers)
    browsers.open = [5, 6]
    browsers.pages = {"5": StubPage(), "6": StubPage()}
    feed.begin(5, 11, "fetch_comments", {})
    feed.begin(6, 12, "login", {})
    await feed.tick()
    assert client.frames == []  # 没人在看
    client.reply = {"watch": [5, 6], "show": []}
    await feed.tick()
    assert [frame[0] for frame in client.frames] == [5]
    assert browsers.pages["6"].shots == 0  # 登录页上有二维码，不截
    browsers.pages["5"] = StubPage(JPEG_MAGIC + b"x" * (400 * 1024))
    await feed.tick()
    assert len(client.frames) == 1  # 太大的不传
    feed.end(5, 11, "fetch_comments", "done", {"comments": []}, None)
    browsers.pages["5"] = StubPage()
    await feed.tick()
    assert len(client.frames) == 1  # 任务结束后不再截


@pytest.mark.asyncio
async def test_feed_shows_and_hides_windows_and_stops_on_old_control_plane():
    client, browsers = StubClient(), StubBrowsers()
    feed = LiveFeed(client, browsers)
    browsers.open = [5]
    client.reply = {"watch": [], "show": [5, 9]}
    await feed.tick()
    assert browsers.moves == [("present", "5"), ("open", "9"), ("present", "9")]
    assert feed.wants_show(5) and feed.wants_show(9) and not feed.wants_show(6)
    await feed.tick()
    assert browsers.moves == [("present", "5"), ("open", "9"), ("present", "9")]  # 已经显示着的不重复挪
    client.reply = {"watch": [], "show": []}
    await feed.tick()
    assert ("conceal", "5") in browsers.moves and ("conceal", "9") in browsers.moves and not feed.wants_show(5)
    assert ("release", "5") in browsers.moves and ("release", "9") in browsers.moves
    # 正在扫码登录的窗口不收回去
    feed.mark_presented(5)
    feed.begin(5, 3, "login", {})
    await feed.tick()
    assert browsers.moves.count(("conceal", "5")) == 1
    client.fail = ApiError(404, "", "Not Found")
    await feed.tick()
    assert feed.supported is False
    feed.note(5, 3, "login", "不会再记")
    assert all(event["text"] != "不会再记" for event in feed.events)


@pytest.mark.asyncio
async def test_window_closed_by_merchant_is_not_reopened_until_toggled_again():
    """「显示浏览器窗口」开着、账号又没事做：商家把那个空窗口关了，不再一关就弹一个新的。"""
    client, browsers = StubClient(), StubBrowsers()
    feed = LiveFeed(client, browsers)
    client.reply = {"watch": [], "show": [11]}
    await feed.tick()
    assert ("open", "11") in browsers.moves
    # 商家关掉窗口
    browsers.open = []
    await feed.tick()
    await feed.tick()
    assert browsers.moves.count(("open", "11")) == 1
    assert ("release", "11") in browsers.moves
    # 网页上关掉再打开开关：重新打开
    client.reply = {"watch": [], "show": []}
    await feed.tick()
    client.reply = {"watch": [], "show": [11]}
    await feed.tick()
    assert browsers.moves.count(("open", "11")) == 2


@pytest.mark.asyncio
async def test_window_gone_while_a_job_runs_is_reopened():
    """跑任务时浏览器没了（崩了）：照常重新打开，不当成商家关的。"""
    client, browsers = StubClient(), StubBrowsers()
    feed = LiveFeed(client, browsers)
    client.reply = {"watch": [], "show": [11]}
    await feed.tick()
    feed.begin(11, 7, "search", {"keyword": "x"})
    browsers.open = []
    await feed.tick()
    assert browsers.moves.count(("open", "11")) == 2


@pytest.mark.asyncio
async def test_feed_mutes_an_open_browser_and_remembers_a_closed_one():
    client, browsers = StubClient(), StubBrowsers()
    feed = LiveFeed(client, browsers)
    browsers.open = [5]
    client.reply = {"watch": [], "show": [], "mute": [5, 8]}
    await feed.tick()
    assert browsers.muted == {"5", "8"}
    assert ("audio", "5", False) in browsers.moves
    await feed.tick()
    assert browsers.moves.count(("audio", "5", False)) == 1
    browsers.pending.add("5")
    feed.begin(5, 4, "browse", {})
    await feed.tick()
    assert ("audio", "5", True) in browsers.moves


def test_viewing_starts_on_screen_and_can_launch_muted(tmp_path):
    class Settings:
        headless = False
        show_browser = False
        browser_channel = "auto"
        profiles_dir = tmp_path
        idle_close_s = 300
        max_parallel = 1

    pool = BrowserPool(Settings())
    hidden = pool._launch_args("3")
    assert "--window-position=-2400,-2400" in hidden and "--mute-audio" not in hidden
    pool.viewing.add("3")
    pool.muted.add("3")
    shown = pool._launch_args("3")
    assert "--window-position=40,40" in shown and "--mute-audio" in shown
    pool.pin("3")
    pool.unpin("3")
    assert "3" in pool.pinned
    pool.release_view("3")
    assert "3" not in pool.pinned
    assert _command_uses_profile(r'"C:\tmp\profiles\3" --other', Path(r"C:\tmp\profiles\3"))


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="只有 Windows 能读进程命令行")
def test_windows_command_line_of_this_process_is_readable():
    text = _process_command_line(os.getpid())
    assert "python" in text.lower() or "pytest" in text.lower()


@pytest.mark.asyncio
async def test_runner_reports_what_each_account_is_doing(runner_env, control, site_url):
    control.watch = {1}
    login_id = control.enqueue(kind="login", account_id=1, account=account(1, "cloud"), payload={"timeout_s": 25}, lease_seconds=90)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        search_id = control.enqueue(kind="search", account_id=1, account=account(1, "cloud"), payload={"keyword": "测试", "limit": 4, "sort": "general"}, lease_seconds=90)
        searched = await wait_result(control, search_id, 50)
        assert searched["status"] == "done", searched
        events = await wait_until(
            lambda: [event for event in control.live_events(1) if event["text"].startswith("完成：搜索关键词")] and control.live_events(1),
            20,
            "搜索任务的结束语报上来",
        )
        texts = [event["text"] for event in events]
        assert "开始：扫码登录" in texts and "完成：扫码登录" in texts
        assert "开始：搜索关键词（「测试」）" in texts and "完成：搜索关键词，找到 4 条作品" in texts
        assert texts.index("开始：搜索关键词（「测试」）") < texts.index("完成：搜索关键词，找到 4 条作品")
        assert {event["job_id"] for event in events} == {login_id, search_id}
        assert all(len(event["text"]) <= 200 and event["level"] in ("info", "warn", "error") for event in events)
        with control.lock:
            seen = [row for call in control.live_calls for row in call["accounts"] if row["id"] == 1]
            frames = [dict(frame) for frame in control.live_frames]
        # 登录要等扫码，足够长，一定有一轮看到它正在跑；搜索太快，不一定赶得上
        assert any(row["kind"] == "login" and row["job_id"] == login_id for row in seen)
        assert any(row["open"] for row in seen)
        # 画面只在非登录任务期间传，都是 JPEG、不超过 400KB
        for frame in frames:
            assert frame["account_id"] == "1" and bytes(frame["magic"]).startswith(JPEG_MAGIC) and 0 < frame["size"] <= 400 * 1024
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_runner_keeps_working_when_control_plane_has_no_live_endpoint(runner_env, control, site_url):
    control.live_enabled = False
    login_id = control.enqueue(kind="login", account_id=1, account=account(1, "cloud"), payload={"timeout_s": 25}, lease_seconds=90)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        await asyncio.sleep(0.5)
        assert runner.app.live.supported is False and control.live_calls == []
        check_id = control.enqueue(kind="check_session", account_id=1, account=account(1, "cloud"), payload={}, lease_seconds=80)
        checked = await wait_result(control, check_id, 50)
        assert checked["status"] == "done" and checked["result"]["logged_in"] is True
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_login_only_touches_the_surfaces_the_server_asks_for(runner_env, control, site_url):
    """登录、检查登录态的载荷里带 surfaces（契约第 30.1 节）：获客号、养号只登社区，不去创作中心。"""
    site_flags(site_url, two_surfaces=True)
    login_id = control.enqueue(kind="login", account_id=1, account=account(1), payload={"timeout_s": 25, "surfaces": ["web"]}, lease_seconds=90)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        assert login["result"]["profile"]["extra"] == {"surfaces": {"creator": False, "web": True}}
        assert {row["surface"] for row in control.progress_of(login_id)} == {"web"}
        check_id = control.enqueue(kind="check_session", account_id=1, account=account(1), payload={"surfaces": ["web"]}, lease_seconds=80)
        checked = await wait_result(control, check_id, 50)
        assert checked["status"] == "done" and checked["result"]["logged_in"] is True
        assert checked["result"]["profile"]["extra"] == {"surfaces": {"creator": False, "web": True}}
        await wait_until(lambda: any(event["text"] == "完成：登录状态正常" for event in control.live_events(1)), 15, "检查登录态的结束语")
        texts = [event["text"] for event in control.live_events(1)]
        assert not any("/creator" in text for text in texts), texts
        # 不带 surfaces（老控制面）时两个面都看：创作中心没登过，要单独再扫
        both_id = control.enqueue(kind="check_session", account_id=1, account=account(1), payload={}, lease_seconds=80)
        both = await wait_result(control, both_id, 50)
        assert both["result"]["profile"]["extra"] == {"surfaces": {"creator": False, "web": True}}
        await wait_until(lambda: any("/creator" in event["text"] for event in control.live_events(1)), 15, "去创作中心的那一句")
    finally:
        await runner.stop()
