"""抖音适配器的流程测试：只对本机的假设页面跑（tests/fixtures/douyin/，按假设写的，不是真实页面）。

验证的是流程逻辑（扫码回传、两个面、等上传、提交界线、正向确认、失败与不确定的判定、拦截、候选链回退），
不代表选择器对真实页面有效（契约第 23.7 节）。入口地址换成本机测试服务器；浏览器上下文里另外挂了一道拦截，
任何 douyin.com 的请求都会被掐掉并让测试失败。
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from mkrunner.__main__ import build_parser
from mkrunner.adapters.base import (
    AccountRestricted,
    AdapterError,
    CaptchaRequired,
    NeedLogin,
    RateLimited,
    Rejected,
    SelectorBroken,
    TargetGone,
)
from mkrunner.adapters.douyin import ADAPTER, engage, publish, urls
from mkrunner.adapters.douyin.common import CREATOR_EXPIRED, WEB_EXPIRED
from mkrunner.debug import run_debug
from mkrunner.jobs import classify_failure
from mkrunner.probe import run_probe
from mkrunner.types import Comment, FileRef, Item, PublishPost, UserRef
from tests.helpers import adapter_ctx, wait_until

FIXTURES = Path(__file__).resolve().parent / "fixtures"
PAGES = FIXTURES / "douyin"
DOUYIN = re.compile(r"^https?://([^/]*\.)?douyin\.com(?:[/:?#]|$)")
NOW = int(time.time())
AUTHORS = [
    {"nickname": "探店小王", "sec_uid": "MS4wAUTHOR1", "uid": "2001"},
    {"nickname": "吃货老李", "sec_uid": "MS4wAUTHOR2", "uid": "2002"},
]
SELF_USER = {
    "nickname": "测试抖音号",
    "sec_uid": "MS4wSELF",
    "uid": "1001",
    "unique_id": "dy_test_01",
    "avatar_thumb": {"url_list": ["https://p3.example.invalid/self.jpg"]},
}


def make_aweme(number: int) -> dict:
    return {
        "aweme_id": str(7000 + number),
        "aweme_type": 68 if number == 3 else 0,
        "desc": f"第{number}条作品 探店好去处\n更多内容在这里",
        "create_time": NOW - number * 3600,
        "author": dict(AUTHORS[number % 2]),
        "statistics": {"digg_count": 100 * number, "comment_count": 25 if number == 1 else 2},
    }


CATALOG = [make_aweme(number) for number in range(1, 9)]


def make_comments(aweme_id: str) -> list[dict]:
    total = 25 if aweme_id == "7001" else 2
    rows = []
    for number in range(1, total + 1):
        text = "请问这家店在哪里" if number == 3 else f"评论{number}号 看着就好吃"
        nick = "路人甲" if number == 3 else f"用户{number}"
        rows.append(
            {
                "cid": f"c-{number}",
                "aweme_id": aweme_id,
                "text": text,
                "reply_id": "0",
                "create_time": NOW - 400 * 86400 if number == total and total > 2 else NOW - number * 60,
                "digg_count": number,
                "ip_label": "广东",
                "user": {"nickname": nick, "sec_uid": f"MS4wU{number}", "uid": str(3000 + number)},
            }
        )
    return rows


class Site:
    """本机测试服务器的状态：两个面的登录、各个写动作的场景、页面提交上来的东西。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.state = {
            "creator": "wait",
            "web": "wait",
            "act": "ok",
            "upload": "ok",
            "upload_ms": 600,
            "drop_image": False,
            "captcha_on_open": False,
        }
        self.versions = {"creator": 1, "web": 1}
        self.liked: set[str] = set()
        self.collected: set[str] = set()
        self.following: set[str] = set()
        self.posts: list[dict] = []
        self.sent: list[dict] = []
        self.calls: list[str] = []
        self.paths: list[str] = []
        self.feed_served = 0

    def set(self, **values) -> None:
        with self.lock:
            self.state.update(values)

    def logged_in(self) -> None:
        self.set(creator="done", web="done")


SITE = Site()


def _json(handler: BaseHTTPRequestHandler, data: dict, *, tag: str = "") -> None:
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(200)
    handler.send_header("content-type", "application/json; charset=utf-8")
    handler.send_header("content-length", str(len(body)))
    if tag:
        handler.send_header("x-fixture", tag)
    handler.end_headers()
    handler.wfile.write(body)


def _file(handler: BaseHTTPRequestHandler, path: Path, ctype: str = "text/html; charset=utf-8") -> None:
    body = path.read_bytes()
    handler.send_response(200)
    handler.send_header("content-type", ctype)
    handler.send_header("content-length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _redirect(handler: BaseHTTPRequestHandler, where: str) -> None:
    handler.send_response(302)
    handler.send_header("location", where)
    handler.send_header("content-length", "0")
    handler.end_headers()


def _detail(aweme_id: str) -> dict:
    found = next((dict(row) for row in CATALOG if row["aweme_id"] == aweme_id), None)
    if found is None:
        return {"status_code": 0, "aweme_detail": None}
    found["author"] = dict(found["author"])
    found["user_digged"] = 1 if aweme_id in SITE.liked else 0
    found["collect_stat"] = 1 if aweme_id in SITE.collected else 0
    found["author"]["follow_status"] = 1 if found["author"]["sec_uid"] in SITE.following else 0
    return {"status_code": 0, "aweme_detail": found}


def _api_get(path: str, query: dict) -> dict:
    first = {key: values[0] for key, values in query.items() if values}
    if "/tab/feed/" in path:
        rows = [CATALOG[(SITE.feed_served + index) % len(CATALOG)] for index in range(4)]
        SITE.feed_served += 4
        return {"status_code": 0, "aweme_list": rows, "has_more": 1}
    if "/search/item/" in path:
        offset = int(first.get("offset") or 0)
        count = int(first.get("count") or 4)
        rows = CATALOG[offset:offset + count]
        return {"status_code": 0, "data": [{"type": 1, "aweme_info": row} for row in rows], "has_more": int(offset + count < len(CATALOG))}
    if "/aweme/detail/" in path:
        return _detail(first.get("aweme_id", ""))
    if "/comment/list/" in path:
        rows = make_comments(first.get("aweme_id", ""))
        cursor = int(first.get("cursor") or 0)
        page = rows[cursor:cursor + 10]
        return {"status_code": 0, "comments": page, "cursor": cursor + len(page), "has_more": int(cursor + 10 < len(rows))}
    if "/aweme/post/" in path:
        return {"status_code": 0, "aweme_list": CATALOG[:5], "has_more": 0}
    if "/user/profile/self/" in path:
        return {"status_code": 0, "user": dict(SELF_USER)}
    if "/user/profile/other/" in path:
        sec_uid = first.get("sec_user_id", "")
        if sec_uid == "gone":
            return {"status_code": 0, "user": None}
        follow = 1 if sec_uid in SITE.following else 0
        return {"status_code": 0, "user": {"nickname": "别人", "sec_uid": sec_uid, "follow_status": follow}}
    return {"status_code": 0}


def _api_post(handler: BaseHTTPRequestHandler, path: str, body: dict) -> None:
    with SITE.lock:
        SITE.calls.append(path)
        act = SITE.state["act"]
    if act == "silent":
        handler.send_response(204)
        handler.send_header("content-length", "0")
        handler.end_headers()
        return
    if act == "captcha":
        payload = b"verify"
        handler.send_response(200)
        handler.send_header("content-type", "text/plain")
        handler.send_header("x-fixture", "captcha")
        handler.send_header("content-length", str(len(payload)))
        handler.end_headers()
        handler.wfile.write(payload)
        return
    if act == "login":
        _json(handler, {"status_code": 8, "status_msg": "用户未登录"}, tag="login")
        return
    if act == "rate":
        _json(handler, {"status_code": 2154, "status_msg": "操作过于频繁，请稍后再试"})
        return
    if act == "restricted":
        _json(handler, {"status_code": 3, "status_msg": "你的账号已被限制使用此功能"})
        return
    if act == "reject":
        _json(handler, {"status_code": 1, "status_msg": "内容违反社区规定，请修改后再试"})
        return
    with SITE.lock:
        if "/commit/item/digg/" in path:
            SITE.liked.add(str(body.get("aweme_id")))
            _json(handler, {"status_code": 0, "is_digg": 0})
        elif "/aweme/collect/" in path:
            SITE.collected.add(str(body.get("aweme_id")))
            _json(handler, {"status_code": 0})
        elif "/commit/follow/user/" in path:
            target = body.get("sec_user_id") or _detail(str(body.get("aweme_id")))["aweme_detail"]["author"]["sec_uid"]
            SITE.following.add(str(target))
            _json(handler, {"status_code": 0, "follow_status": 1})
        elif "/comment/publish/" in path:
            SITE.sent.append(body)
            cid = f"c-new-{len(SITE.sent)}"
            comment = {
                "cid": cid,
                "text": body.get("text"),
                "aweme_id": body.get("aweme_id"),
                "reply_id": body.get("reply_id") or "0",
                "user": {"nickname": "测试抖音号", "sec_uid": "MS4wSELF"},
            }
            _json(handler, {"status_code": 0, "comment": comment})
        elif "/aweme/create/" in path:
            SITE.posts.append(body)
            reply = {"status_code": 0} if act == "noid" else {"status_code": 0, "aweme_id": "7400000000000000001"}
            _json(handler, reply)
        else:
            _json(handler, {"status_code": 0})


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        query = parse_qs(parts.query)
        SITE.paths.append(self.path)
        if path.startswith("/fixtures/"):
            _file(self, FIXTURES / path[len("/fixtures/"):], "application/javascript; charset=utf-8")
            return
        if path == "/__state":
            with SITE.lock:
                _json(self, dict(SITE.state))
            return
        if path == "/__login":
            surface = (query.get("surface") or ["web"])[0]
            with SITE.lock:
                if query.get("refresh"):
                    SITE.state[surface] = "wait"
                    SITE.versions[surface] += 1
                _json(self, {"step": SITE.state[surface], "qr_version": SITE.versions[surface]})
            return
        if path == "/c" or path.startswith("/c/"):
            self._creator(path[2:] or "/")
            return
        if path == "/w" or path.startswith("/w/"):
            self._web(path[2:] or "/", query)
            return
        self.send_error(404)

    def _creator(self, rest: str) -> None:
        done = SITE.state["creator"] == "done"
        if rest in ("/", ""):
            if done:
                _redirect(self, "/c/creator-micro/home")
            else:
                _file(self, PAGES / "creator_login.html")
            return
        if rest == "/__posts":
            _json(self, {"titles": [post.get("title") for post in SITE.posts]})
            return
        if not rest.startswith("/creator-micro/"):
            self.send_error(404)
            return
        if not done:
            _redirect(self, "/c/")
            return
        if rest.startswith("/creator-micro/home"):
            _file(self, PAGES / "creator_home.html")
        elif rest.startswith("/creator-micro/content/manage"):
            _file(self, PAGES / "creator_manage.html")
        else:
            _file(self, PAGES / "creator_upload.html")

    def _web(self, rest: str, query: dict) -> None:
        if rest.startswith("/aweme/v1/web/"):
            _json(self, _api_get(rest, query))
        elif rest.startswith("/__posts_of/"):
            # 主页第一屏的作品随页面一起给的情形：地址不像任何一个接口，适配器只能从卡片上读。
            _json(self, {"aweme_list": CATALOG[:5]})
        elif rest == "/":
            _file(self, PAGES / "web_home.html")
        elif rest.startswith("/search/"):
            _file(self, PAGES / "web_search.html")
        elif rest.startswith("/video/") or rest.startswith("/note/"):
            _file(self, PAGES / "web_item.html")
        elif rest.startswith("/user/"):
            _file(self, PAGES / "web_user.html")
        else:
            self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            body = {}
        path = unquote(urlsplit(self.path).path)
        _api_post(self, path, body if isinstance(body, dict) else {})


@pytest.fixture(scope="module")
def dy_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=8)


@pytest.fixture
def dy(runner_env, dy_server, monkeypatch):
    """每条测试：服务器状态清零，入口地址换成本机，确认等待缩短（确认不了的场景不用干等）。"""
    SITE.reset()
    monkeypatch.setattr(urls, "CREATOR_BASE", dy_server + "/c")
    monkeypatch.setattr(urls, "WEB_BASE", dy_server + "/w")
    monkeypatch.setattr(engage, "TOGGLE_CONFIRM_S", 1.5)
    monkeypatch.setattr(engage, "COMMENT_CONFIRM_S", 1.5)
    monkeypatch.setattr(publish, "PUBLISH_CONFIRM_S", 2.5)
    return SITE


async def _guard(context, blocked: list) -> None:
    async def stop(route):
        blocked.append(route.request.url)
        await route.abort()

    await context.route(DOUYIN, stop)


@asynccontextmanager
async def douyin_ctx(seconds: float = 90.0, reporter=None):
    blocked: list[str] = []
    async with adapter_ctx("douyin", "dy-1", seconds=seconds, reporter=reporter) as ctx:
        await _guard(ctx.context, blocked)
        yield ctx
    assert blocked == [], f"测试里不该有 douyin.com 的请求：{blocked}"


def fresh(ctx, seconds: float = 60.0) -> None:
    """同一个上下文里换下一个场景：重新给时限，提交界线复位。"""
    ctx.deadline = time.monotonic() + seconds
    ctx.reset_submitted()


def item(number: int = 1) -> Item:
    aweme_id = str(7000 + number)
    return Item.from_dict({"platform_item_id": aweme_id, "url": urls.item_page(aweme_id), "author_uid": AUTHORS[number % 2]["sec_uid"]})


def status_of(exc: BaseException, ctx, kind: str) -> str:
    return classify_failure(exc, kind=kind, submitted=ctx.submitted)[0]


# ---- 登录、检查登录态 ----


@pytest.mark.asyncio
async def test_login_both_surfaces_with_qr_relay_and_refresh(dy):
    progress: list[tuple] = []
    images: dict[str, set] = {"creator": set(), "web": set()}

    async def reporter(stage, png, surface):
        progress.append((stage, bool(png), surface))
        if png:
            images[surface].add(bytes(png))

    def seen(stage, surface, png=None):
        return any(row[0] == stage and row[2] == surface and (png is None or row[1] == png) for row in progress)

    async def phone():
        await wait_until(lambda: seen("qr", "creator", True), 20, "创作面的二维码")
        # 二维码过期：页面上出现「点击刷新」，适配器点它，新二维码再回传一次。
        await asyncio.sleep(1.2)
        before = len(images["creator"])
        dy.set(creator="expired")
        await wait_until(lambda: dy.versions["creator"] >= 2, 20, "适配器点了刷新")
        await wait_until(lambda: len(images["creator"]) > before, 20, "刷新后的二维码")
        dy.set(creator="scanned")
        await wait_until(lambda: seen("scanned", "creator"), 20, "创作面已扫码")
        dy.set(creator="done")
        await wait_until(lambda: seen("qr", "web", True), 30, "网页版的二维码")
        dy.set(web="scanned")
        await wait_until(lambda: seen("scanned", "web"), 20, "网页版已扫码")
        dy.set(web="done")

    async with douyin_ctx(reporter=reporter) as ctx:
        driver = asyncio.create_task(phone())
        profile = await ADAPTER.login(ctx, 60)
        await driver
        assert profile.platform_uid == "MS4wSELF"
        assert profile.nickname == "测试抖音号"
        assert profile.avatar_url == "https://p3.example.invalid/self.jpg"
        assert profile.extra["surfaces"] == {"creator": True, "web": True}
        assert profile.extra["profile_url"] == urls.user_page("MS4wSELF")
        assert profile.extra["douyin_id"] == "dy_test_01"
        # 创作面二维码没有 aria-label，命中的是第 2 个候选。
        assert ctx.hits["login.qr"] in (0, 1)
    stages = [(row[0], row[2]) for row in progress]
    assert stages[0] == ("opening", "creator")
    assert ("opening", "web") in stages
    assert stages.index(("scanned", "creator")) < stages.index(("opening", "web"))


@pytest.mark.asyncio
async def test_check_session_per_surface(dy):
    async with douyin_ctx() as ctx:
        dy.logged_in()
        both = await ADAPTER.check_session(ctx)
        assert both.extra["surfaces"] == {"creator": True, "web": True}
        assert both.platform_uid == "MS4wSELF" and both.extra["douyin_id"] == "dy_test_01"

        fresh(ctx)
        dy.set(creator="done", web="wait")
        creator_only = await ADAPTER.check_session(ctx)
        assert creator_only.extra["surfaces"] == {"creator": True, "web": False}
        # 网页版没登录时，主页地址拿不到，用创作者中心上的抖音号。
        assert creator_only.platform_uid == "dy_test_01" and creator_only.nickname == "测试抖音号"
        assert "profile_url" not in creator_only.extra

        fresh(ctx)
        dy.set(creator="wait", web="wait")
        assert await ADAPTER.check_session(ctx) is None


# ---- 搜索、读评论 ----


@pytest.mark.asyncio
async def test_search_and_fetch_comments(dy):
    dy.logged_in()
    async with douyin_ctx() as ctx:
        found = await ADAPTER.search(ctx, "探店", 6, "latest")
        assert [entry.platform_item_id for entry in found] == ["7001", "7002", "7003", "7004", "7005", "7006"]
        first = found[0]
        assert first.title == "第1条作品 探店好去处" and "更多内容" in first.content
        assert first.author_uid == "MS4wAUTHOR2" and first.author_name == "吃货老李"
        assert first.like_count == 100 and first.comment_count == 25 and first.published_at
        assert first.url == urls.item_page("7001")
        assert found[2].url == urls.item_page("7003", "note") and found[2].extra["kind"] == "note"
        assert any("sort_type=1" in path for path in dy.paths if "/search/" in path)

        fresh(ctx)
        comments = await ADAPTER.fetch_comments(ctx, first, 30, 30)
        # 25 条里最后一条是 400 天前的，超过 max_age_days 不要；要翻三页才拿全。
        assert len(comments) == 24
        assert comments[0].platform_comment_id == "c-1" and comments[0].parent_comment_id is None
        third = comments[2]
        assert third.content == "请问这家店在哪里" and third.user.nickname == "路人甲"
        assert third.user.platform_uid == "MS4wU3" and third.ip_location == "广东" and third.created_at
        assert third.extra["aweme_id"] == "7001"

        # 翻页靠把最后一条评论滚进视野；右边「相关推荐」的「点击加载更多」和评论没关系，不能去点。
        assert await ctx.page.evaluate("document.body.dataset.relatedClicks") == "0"

        fresh(ctx)
        assert len(await ADAPTER.fetch_comments(ctx, first, 5, 0)) == 5
        fresh(ctx)
        assert await ADAPTER.fetch_comments(ctx, item(2), 0, 0) == []


@pytest.mark.asyncio
async def test_user_posts_reads_the_response_then_falls_back_to_cards(dy):
    dy.logged_in()
    async with douyin_ctx() as ctx:
        found = await ADAPTER.user_posts(ctx, urls.user_page("MS4wAUTHOR1") + "?posts=api", 3)
        assert [entry.platform_item_id for entry in found] == ["7001", "7002", "7003"] and found[0].like_count == 100

        # 作品随页面一起给、没有单独的响应：从主页的作品卡片上读。
        fresh(ctx)
        cards = await ADAPTER.user_posts(ctx, urls.user_page("MS4wAUTHOR1"), 4)
        assert [entry.platform_item_id for entry in cards] == ["7001", "7002", "7003", "7004"]
        assert cards[0].extra["source"] == "dom" and cards[0].author_uid == "MS4wAUTHOR1"
        assert cards[0].title.startswith("第1条作品") and cards[0].author_name == "别人"
        assert cards[2].url == urls.item_page("7003", "note")

        fresh(ctx)
        with pytest.raises(TargetGone):
            await ADAPTER.user_posts(ctx, urls.user_page("gone"), 3)


@pytest.mark.asyncio
async def test_login_and_check_only_touch_the_surfaces_the_account_uses(dy):
    """获客号、养号只登网页版（普通用户页），运营号只登创作者中心（契约第 30.1 节）。"""
    async with douyin_ctx() as ctx:
        ctx.surfaces = ("web",)
        dy.set(web="done")
        profile = await ADAPTER.login(ctx, 20)
        assert profile.extra["surfaces"] == {"creator": False, "web": True} and profile.platform_uid == "MS4wSELF"
        assert not any(path.startswith("/c") for path in dy.paths)
        checked = await ADAPTER.check_session(ctx)
        assert checked.extra["surfaces"] == {"creator": False, "web": True}
        assert not any(path.startswith("/c") for path in dy.paths)

        fresh(ctx)
        dy.paths.clear()
        ctx.surfaces = ("creator",)
        dy.set(creator="done", web="wait")
        profile = await ADAPTER.login(ctx, 20)
        assert profile.extra["surfaces"] == {"creator": True, "web": False}
        assert not any(path.startswith("/w") for path in dy.paths)
        dy.set(creator="wait", web="done")
        fresh(ctx)
        assert await ADAPTER.check_session(ctx) is None


@pytest.mark.asyncio
async def test_web_blocks_before_anything_is_submitted(dy):
    async with douyin_ctx() as ctx:
        dy.set(creator="done", web="wait")
        with pytest.raises(NeedLogin) as login:
            await ADAPTER.like(ctx, item())
        assert login.value.message == WEB_EXPIRED and not ctx.submitted
        fresh(ctx)
        with pytest.raises(NeedLogin):
            await ADAPTER.search(ctx, "探店", 5, "general")

        fresh(ctx)
        dy.logged_in()
        dy.set(captcha_on_open=True)
        with pytest.raises(CaptchaRequired):
            await ADAPTER.comment(ctx, item(), "说得好")
        assert not ctx.submitted and dy.calls == []

        fresh(ctx)
        dy.set(captcha_on_open=False)
        with pytest.raises(TargetGone):
            await ADAPTER.like(ctx, Item.from_dict({"platform_item_id": "404"}))
        fresh(ctx)
        with pytest.raises(TargetGone):
            await ADAPTER.follow(ctx, UserRef(platform_uid="gone", nickname=""), None)
        assert dy.calls == []


@pytest.mark.asyncio
async def test_search_stays_on_captcha_page_until_human_clears_it(dy):
    """搜索时页面弹出验证码：停在这一页等人处理（不重新打开、不从头走），处理完接着把结果读出来。"""
    dy.logged_in()
    stages: list[str] = []

    async def hook(stage, reason):
        stages.append(stage)

    async with douyin_ctx() as ctx:
        ctx.verify_hook = hook
        dy.set(captcha_on_open=True)
        opened: list[str] = []
        ctx.page.on("framenavigated", lambda frame: opened.append(frame.url) if frame == ctx.page.main_frame else None)

        async def human():
            await wait_until(lambda: "start" in stages, 30, "叫人验证")
            dy.set(captcha_on_open=False)
            await ctx.page.evaluate("document.getElementById('captcha_container').hidden = true")

        driver = asyncio.create_task(human())
        found = await ADAPTER.search(ctx, "探店", 5, "general")
        await driver
        assert found, "验证完要接着读出搜索结果"
        assert stages == ["start", "done"]
        # 等人的时候没有离开搜索页去别的地方重新开始
        assert all("/search" in url for url in opened), opened


# ---- 点赞、收藏、关注 ----


@pytest.mark.asyncio
async def test_like_favorite_follow(dy):
    dy.logged_in()
    async with douyin_ctx() as ctx:
        # 成功：按钮变成「已…」。
        assert (await ADAPTER.like(ctx, item())).state == "sent"
        assert dy.liked == {"7001"} and ctx.submitted
        fresh(ctx)
        assert (await ADAPTER.favorite(ctx, item())).state == "sent"
        assert dy.collected == {"7001"}
        fresh(ctx)
        # 关注按钮在作者信息里（真实页面也是）；点赞、收藏点的是标题下面那一排看得见的按钮，不是播放器里看不见的那两个。
        assert ctx.hits["post.like"] == 0 and ctx.hits["post.favorite"] == 0
        assert (await ADAPTER.follow(ctx, UserRef(platform_uid="MS4wAUTHOR2", nickname=""), item())).state == "sent"
        assert dy.following == {"MS4wAUTHOR2"} and ctx.hits["post.follow"] == 0
        fresh(ctx)
        assert (await ADAPTER.follow(ctx, UserRef(platform_uid="MS4wOTHER", nickname=""), None)).state == "sent"
        assert "MS4wOTHER" in dy.following

        # 已经做过：不再点（再点一次就是取消），直接算成功。
        calls = len(dy.calls)
        for action in ("like", "favorite"):
            fresh(ctx)
            result = await getattr(ADAPTER, action)(ctx, item())
            assert result.state == "sent" and not ctx.submitted
        fresh(ctx)
        assert (await ADAPTER.follow(ctx, UserRef(platform_uid="MS4wAUTHOR2", nickname=""), item())).state == "sent"
        fresh(ctx)
        assert (await ADAPTER.follow(ctx, UserRef(platform_uid="MS4wOTHER", nickname=""), None)).state == "sent"
        assert not ctx.submitted and len(dy.calls) == calls

        # 点了之后页面没变化、请求也没回应：uncertain，不重试。
        dy.set(act="silent")
        fresh(ctx)
        result = await ADAPTER.like(ctx, item(2))
        assert result.state == "uncertain" and result.error_code == "timeout"
        assert dy.calls.count("/w/aweme/v1/web/commit/item/digg/") == 2
        fresh(ctx)
        assert (await ADAPTER.follow(ctx, UserRef(platform_uid="MS4wNEW", nickname=""), None)).state == "uncertain"

        # 点下去之后出现验证码、登录失效、操作频繁、账号受限：各自的错误码，按平台明确拒绝记 failed。
        for act, error, action in (
            ("captcha", CaptchaRequired, "like"),
            ("login", NeedLogin, "favorite"),
            ("rate", RateLimited, "like"),
            ("restricted", AccountRestricted, "favorite"),
        ):
            dy.set(act=act)
            fresh(ctx)
            with pytest.raises(error) as caught:
                await getattr(ADAPTER, action)(ctx, item(4))
            assert ctx.submitted and status_of(caught.value, ctx, action) == "failed", act
        assert dy.liked == {"7001"} and dy.collected == {"7001"}


# ---- 评论、回复 ----


@pytest.mark.asyncio
async def test_comment_and_reply(dy):
    dy.logged_in()
    async with douyin_ctx() as ctx:
        sent = await ADAPTER.comment(ctx, item(), "看着真不错")
        assert sent.state == "sent" and sent.platform_ref == "c-new-1"
        assert dy.sent == [{"aweme_id": "7001", "text": "看着真不错"}]

        fresh(ctx)
        target = Comment.from_dict(
            {"platform_comment_id": "c-3", "content": "请问这家店在哪里", "user": {"nickname": "路人甲", "platform_uid": "MS4wU3"}}
        )
        replied = await ADAPTER.reply_comment(ctx, item(), target, "在市中心步行街")
        assert replied.state == "sent" and replied.platform_ref == "c-new-2"
        assert dy.sent[-1] == {"aweme_id": "7001", "text": "在市中心步行街", "reply_id": "c-3"}

        # 要回复的评论在评论区里找不到：TargetGone，什么都没提交。
        fresh(ctx)
        missing = Comment.from_dict({"platform_comment_id": "c-x", "content": "这句话没人说过", "user": {"nickname": "谁"}})
        with pytest.raises(TargetGone):
            await ADAPTER.reply_comment(ctx, item(), missing, "你好")
        assert not ctx.submitted and len(dy.sent) == 2

        # 发出去之后既没有回执、评论区也没多出这句：uncertain。
        dy.set(act="silent")
        fresh(ctx)
        unsure = await ADAPTER.comment(ctx, item(), "这句不会有回音")
        assert unsure.state == "uncertain" and ctx.submitted

        # 平台明确拒绝、验证码、登录失效、操作频繁。
        for act, error in (("reject", Rejected), ("captcha", CaptchaRequired), ("login", NeedLogin), ("rate", RateLimited)):
            dy.set(act=act)
            fresh(ctx)
            with pytest.raises(error) as caught:
                await ADAPTER.comment(ctx, item(2), "再来一句")
            assert ctx.submitted and status_of(caught.value, ctx, "comment") == "failed", act
        dy.set(act="rate")
        fresh(ctx)
        with pytest.raises(RateLimited):
            await ADAPTER.reply_comment(ctx, item(), target, "再回一句")
        assert len(dy.sent) == 2


@pytest.mark.asyncio
async def test_comment_waits_for_human_verification_then_sends_once(dy):
    """点发送后平台弹出验证：叫人处理（窗口放前面、报给控制面），处理完接着发，同一句只发出去一次。"""
    dy.logged_in()
    stages: list[str] = []

    async def hook(stage, reason):
        stages.append(stage)

    async with douyin_ctx() as ctx:
        ctx.verify_hook = hook
        dy.set(act="captcha")

        async def human():
            await wait_until(lambda: "start" in stages, 30, "叫人验证")
            dy.set(act="ok")
            await ctx.page.evaluate("document.getElementById('captcha_container').hidden = true")

        driver = asyncio.create_task(human())
        sent = await ADAPTER.comment(ctx, item(3), "验证完接着发")
        await driver
        assert sent.state == "sent" and sent.platform_ref
        assert stages == ["start", "done"]
        assert [row["text"] for row in dy.sent].count("验证完接着发") == 1

        # 没人处理：等满时限还是报验证码失败，不会当成发出去
        fresh(ctx)
        stages.clear()
        dy.set(act="captcha")
        import mkrunner.adapters.base as base_mod

        old = base_mod.VERIFY_WAIT_S
        base_mod.VERIFY_WAIT_S = 1.0
        try:
            with pytest.raises(CaptchaRequired):
                await ADAPTER.comment(ctx, item(4), "没人管的这句")
        finally:
            base_mod.VERIFY_WAIT_S = old
            dy.set(act="ok")
        assert stages == ["start", "timeout"]


@pytest.mark.asyncio
async def test_comment_and_reply_on_note_page(dy):
    """图文作品页上排在前面的那份评论列表、评论框是藏起来的，要用侧栏里看得见的那份（2026-12-06 的线上故障）。"""
    dy.logged_in()
    note = Item.from_dict({"platform_item_id": "7001", "url": urls.item_page("7001", "note"), "extra": {"kind": "note"}})
    async with douyin_ctx() as ctx:
        target = Comment.from_dict(
            {"platform_comment_id": "c-3", "content": "请问这家店在哪里", "user": {"nickname": "路人甲", "platform_uid": "MS4wU3"}}
        )
        replied = await ADAPTER.reply_comment(ctx, note, target, "在市中心步行街")
        assert replied.state == "sent" and replied.platform_ref
        assert dy.sent[-1] == {"aweme_id": "7001", "text": "在市中心步行街", "reply_id": "c-3"}

        fresh(ctx)
        sent = await ADAPTER.comment(ctx, note, "图文也能评论")
        assert sent.state == "sent" and sent.platform_ref
        assert dy.sent[-1] == {"aweme_id": "7001", "text": "图文也能评论"}


# ---- 发布 ----


def _media(tmp_path: Path, name: str, size: int = 4096) -> FileRef:
    path = tmp_path / name
    path.write_bytes(b"\0" * size)
    return FileRef(asset_id=1, name=name, mime="", size=size, sha256="0" * 64, path=str(path))


def video_post(tmp_path: Path, **changes) -> PublishPost:
    data = {
        "format": "video",
        "title": "这是一个超过三十个字的视频标题，用来测本地截断到抖音上限的逻辑是否正确",
        "body": "店里的招牌菜",
        "hashtags": ["探店", "美食", "周末", "好去处", "推荐", "第六个"],
        "video": _media(tmp_path, "门店.mp4"),
        "cover": _media(tmp_path, "封面.jpg"),
        "declare_ai": True,
    }
    data.update(changes)
    return PublishPost(**data)


def image_post(tmp_path: Path, count: int = 3, **changes) -> PublishPost:
    data = {
        "format": "image_text",
        "title": "周末探店合集",
        "body": "三家店",
        "hashtags": ["探店"],
        "images": [_media(tmp_path, f"图{index}.jpg") for index in range(count)],
    }
    data.update(changes)
    return PublishPost(**data)


@pytest.mark.asyncio
async def test_publish_video_and_images(dy, tmp_path):
    dy.logged_in()
    async with douyin_ctx(seconds=120) as ctx:
        result = await ADAPTER.publish(ctx, video_post(tmp_path))
        assert result.state == "sent" and result.platform_ref == "7400000000000000001"
        assert result.url == urls.item_page("7400000000000000001")
        posted = dy.posts[-1]
        assert posted["format"] == "video" and posted["files"] == ["门店.mp4"]
        assert posted["title"] == video_post(tmp_path).title[:30]
        assert posted["desc"].startswith("店里的招牌菜")
        for tag in ("#探店", "#美食", "#周末", "#好去处", "#推荐"):
            assert tag in posted["desc"]
        assert "#第六个" not in posted["desc"]
        assert posted["cover"] is True and posted["declared"] == "ai"
        assert any(path.name.endswith("-publish-form.jpg") for path in ctx.evidence.paths)

        # 图文：接口说成功但没给作品编号，跳到作品管理页按标题对上才算发出。
        dy.set(act="noid")
        fresh(ctx, 120)
        result = await ADAPTER.publish(ctx, image_post(tmp_path))
        assert result.state == "sent" and result.platform_ref is None
        posted = dy.posts[-1]
        assert posted["format"] == "image_text" and len(posted["files"]) == 3
        assert posted["title"] == "周末探店合集" and posted["declared"] == "" and posted["cover"] is False


@pytest.mark.asyncio
async def test_publish_failures(dy, tmp_path):
    dy.logged_in()
    async with douyin_ctx(seconds=120) as ctx:
        # 平台拒绝：点过发布，按明确拒绝记 failed。
        dy.set(act="reject")
        with pytest.raises(Rejected) as rejected:
            await ADAPTER.publish(ctx, image_post(tmp_path, 1))
        assert "违反社区规定" in rejected.value.message
        assert ctx.submitted and status_of(rejected.value, ctx, "publish") == "failed"

        for act, error in (("captcha", CaptchaRequired), ("login", NeedLogin), ("rate", RateLimited), ("need_cover", Rejected)):
            dy.set(act=act)
            fresh(ctx, 120)
            with pytest.raises(error):
                await ADAPTER.publish(ctx, image_post(tmp_path, 1))
            assert ctx.submitted, act

        # 点了发布之后什么都没发生：uncertain。
        dy.set(act="silent")
        fresh(ctx, 120)
        unsure = await ADAPTER.publish(ctx, image_post(tmp_path, 1))
        assert unsure.state == "uncertain" and unsure.error_code == "timeout"
        assert dy.posts == []

        # 点发布之前的问题：上传失败、平台少收了图片、创作者中心没登录。都没有提交。
        dy.set(act="ok", upload="fail")
        fresh(ctx, 120)
        with pytest.raises(Rejected) as failed:
            await ADAPTER.publish(ctx, video_post(tmp_path))
        assert failed.value.message == "上传失败" and not ctx.submitted
        dy.set(upload="ok", drop_image=True)
        fresh(ctx, 120)
        with pytest.raises(Rejected) as dropped:
            await ADAPTER.publish(ctx, image_post(tmp_path, 3))
        assert "只收下 2 张" in dropped.value.message and not ctx.submitted
        dy.set(drop_image=False, upload="stuck")
        fresh(ctx, 6)
        with pytest.raises(AdapterError) as stuck:
            await ADAPTER.publish(ctx, video_post(tmp_path))
        assert stuck.value.code == "timeout" and "文件没传完" in stuck.value.message and not ctx.submitted
        dy.set(upload="ok", creator="wait")
        fresh(ctx, 120)
        with pytest.raises(NeedLogin) as login:
            await ADAPTER.publish(ctx, video_post(tmp_path))
        assert login.value.message == CREATOR_EXPIRED and not ctx.submitted
        assert dy.posts == []


# ---- 浏览 ----


@pytest.mark.asyncio
async def test_browse_acts_on_judgement_and_stops_on_risk(dy, monkeypatch):
    dy.logged_in()
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "8")
    asked: list[list[dict]] = []

    async def judge(items):
        asked.append(items)
        if len(asked) == 1:
            return [
                {"ref": "1", "action": "like", "reason": "拍得好"},
                {"ref": "2", "action": "favorite", "reason": "以后去"},
                {"ref": "3", "action": "follow", "reason": "预算是 0，不该做"},
            ]
        return []

    async with douyin_ctx(seconds=90) as ctx:
        result = await ADAPTER.browse(ctx, ["探店"], 1, {"like": 1, "favorite": 1}, judge)
        assert result.viewed >= 4 and result.liked == 1 and result.favorited == 1 and result.followed == 0
        assert [action.action for action in result.actions] == ["like", "favorite"]
        assert all(action.state == "done" for action in result.actions)
        assert asked[0][0]["title"].startswith("第1条作品") and asked[0][0]["kind"] in ("video", "post")
        assert len(dy.liked) == 1 and len(dy.collected) == 1 and dy.following == set()

        # 没有话题：看推荐流。点赞时遇到「操作频繁」：立刻停下，已经做的照常留在结果里。
        asked.clear()
        dy.liked.clear()
        dy.set(act="rate")
        fresh(ctx, 90)
        with pytest.raises(RateLimited):
            await ADAPTER.browse(ctx, [], 1, {"like": 2}, judge)
        partial = ctx.partial
        assert partial.viewed >= 1 and [(a.action, a.state) for a in partial.actions] == [("like", "failed")]
        assert any("/tab/feed/" in path for path in dy.paths)


# ---- 命令行：试运行和 probe ----


@pytest.mark.asyncio
async def test_dry_run_stops_at_the_submit_line(dy, tmp_path, capsys):
    dy.logged_in()
    picture = tmp_path / "门头.jpg"
    picture.write_bytes(b"\0" * 2048)
    blocked: list[str] = []

    async def prepare(ctx, adapter):
        del adapter
        await _guard(ctx.context, blocked)

    base = ["debug", "douyin", "publish", "--account", "dy-dry", "--title", "试运行", "--body", "正文", "--tags", "探店"]
    args = build_parser().parse_args([*base, "--file", str(picture), "--declare-ai", "--dry-run"])
    assert await run_debug(args, prepare=prepare) == 0
    out = capsys.readouterr().out
    outcome = json.loads(out[out.index("{"):])
    assert outcome["status"] == "dry_run" and outcome["submitted"] is False
    assert any("publish-form" in path for path in outcome["shots"])
    assert dy.posts == [] and dy.calls == []

    args = build_parser().parse_args(["debug", "douyin", "like", "--account", "dy-dry", "--item-url", urls.item_page("7001"), "--dry-run"])
    assert await run_debug(args, prepare=prepare) == 0
    out = capsys.readouterr().out
    assert json.loads(out[out.index("{"):])["status"] == "dry_run"
    assert dy.liked == set() and dy.calls == []
    assert blocked == []


@pytest.mark.asyncio
async def test_probe_pages_hit_every_required_key(dy, runner_env, monkeypatch):
    dy.logged_in()
    blocked: list[str] = []

    async def before(ctx):
        await _guard(ctx.context, blocked)

    args = build_parser().parse_args(["probe", "douyin", "--account", "dy-probe", "--no-wait", "--settle", "0.5"])
    code = await run_probe(args, before=before)
    reports = sorted((runner_env / "probe").glob("douyin-*.json"))
    assert len(reports) == 1
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    names = [page["name"] for page in report["pages"]]
    assert names == ["creator_login", "creator_home", "upload", "manage", "web_home", "search", "post", "self"]
    assert report["summary"]["missed"] == [], report["summary"]["missed"]
    assert report["summary"]["page_errors"] == [] and code == 0
    assert blocked == []


def test_selector_broken_names_the_key():
    broken = SelectorBroken("publish.title")
    assert broken.code == "selector_broken" and broken.key == "publish.title"
