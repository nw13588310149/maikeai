"""小红书适配器流程测试用的本机假设站点。

按假设写的，不是真实页面，校准后替换。页面结构、接口路径和返回字段都是照着适配器的选择器初稿和参考仓库的描述编的，
用它验证的是流程逻辑（候选链回退、等上传、提交界线、正向确认、失败和不确定的判定、拦截识别），
不代表选择器或接口字段对真实的小红书有效（契约第 23.7 节）。

起两个本机服务：一个扮演网页版（浏览面），一个扮演创作服务平台（创作面）。页面是同目录下的静态 HTML，
服务只做两件事：按路径挑页面并把当前场景写进页面；回应页面自己发出的请求并记下来（测试用来核对提交了什么）。
"""

from __future__ import annotations

import json
import re
import threading
import time
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.helpers import adapter_ctx

HERE = Path(__file__).resolve().parent
PLACEHOLDER = "/*SCENARIO*/{}"
# 测试里的浏览器一律不许去真实的小红书：万一地址拼错了，请求在浏览器里就被掐掉。
REAL_SITE = re.compile(r"^https?://([^/]*\.)?(xiaohongshu\.com|xhscdn\.com)(/|$)")


@pytest.fixture(scope="session")
def xhs_site():
    site = Site()
    site.web_url, site.creator_url = site.start()
    yield site
    site.stop()


@pytest.fixture
def xhs(runner_env, xhs_site, monkeypatch):
    """每条用例一个干净的场景，入口地址指向本机的两个假设站点。"""
    xhs_site.reset()
    monkeypatch.setenv("MK_XHS_WEB_URL", xhs_site.web_url)
    monkeypatch.setenv("MK_XHS_CREATOR_URL", xhs_site.creator_url)
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "6")
    return xhs_site


@asynccontextmanager
async def xhs_ctx(seconds=90, reporter=None, uploader=None):
    async with adapter_ctx("xhs", "xhs-1", seconds=seconds, reporter=reporter, uploader=uploader) as ctx:
        await ctx.context.route(REAL_SITE, lambda route: route.abort())
        yield ctx

DEFAULTS = {
    # 两个面有没有登录态。
    "web_login": True,
    "creator_login": True,
    # 打开任何网页版页面时：ok 正常，captcha 被带到安全验证页。
    "nav": "ok",
    # 笔记页上的初始状态。
    "missing": False,
    "liked": False,
    "favorited": False,
    "following": False,
    "user_following": False,
    "no_comments": False,
    # 点赞、收藏、关注点下去之后：ok 成功；silent 页面没反应；rate、captcha、login 被拦。
    "toggle": "ok",
    # 发评论、回复：ok 成功（有请求）；dom_only 只在评论区出现、看不到请求；silent 没反应；rate、captcha、login、rejected。
    "comment": "ok",
    # 发布：ok 成功（请求成功后跳到成功页）；redirect_only 只跳成功页；rejected 被拒；silent 没反应。
    "publish": "ok",
    # 上传：ok 传完；error 上传失败；stuck 一直在传。
    "upload": "ok",
    # 发布页有没有 AI 声明、功能引导卡；联想列表里故意没有的话题。
    "declare": True,
    "guide": False,
    # 创作平台登录页：class 带参考仓库里的类名，plain 类名全是随机的（见 creator_login.html）；扫码确认后要不要再短信验证。
    "creator_switch": "class",
    "creator_verify": False,
    "no_topic": [],
    # 推荐流第几页之后接口要求安全验证（0 表示不会）；推荐流直接报频繁。
    "feed_risk_after": 0,
    "feed_rate": False,
}


class Site:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.servers: list = []
        self.web_url = ""
        self.creator_url = ""
        self.reset()

    def reset(self) -> None:
        with self.lock:
            self.state = json.loads(json.dumps(DEFAULTS))
            self.posted: list[dict] = []
            self.qr = {"web": "wait", "creator": "wait"}
            self.qr_version = {"web": 1, "creator": 1}

    def set(self, **values) -> None:
        with self.lock:
            self.state.update(values)

    def scan(self, surface: str, step: str) -> None:
        """模拟手机：scan 扫码、confirm 确认（这个面随即有登录态）、expire 二维码过期。"""
        with self.lock:
            if step == "scan":
                self.qr[surface] = "scanned"
            elif step == "confirm":
                self.qr[surface] = "confirmed"
                self.state[f"{surface}_login"] = True
            elif step == "expire":
                self.qr[surface] = "expired"

    def posts(self, kind: str | None = None) -> list[dict]:
        with self.lock:
            return [dict(item) for item in self.posted if kind is None or item["kind"] == kind]

    def start(self) -> tuple[str, str]:
        urls = []
        for surface in ("web", "creator"):
            handler = type(f"{surface.title()}Handler", (Handler,), {"site": self, "surface": surface})
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.servers.append((server, thread))
            urls.append(f"http://127.0.0.1:{server.server_address[1]}")
        return urls[0], urls[1]

    def stop(self) -> None:
        for server, thread in self.servers:
            server.shutdown()
            server.server_close()
            thread.join(timeout=8)
        self.servers = []


def _note(prefix: str, page: int, index: int, title: str) -> dict:
    note_id = f"{prefix}{page}-{index}"
    return {
        "id": note_id,
        "model_type": "note",
        "xsec_token": "tok-" + note_id,
        "note_card": {
            "type": "video" if index == 2 else "normal",
            "display_title": title,
            "user": {"user_id": f"u-a{index}", "nickname": f"作者{index}", "avatar": ""},
            "interact_info": {"liked_count": "1.2万" if index == 1 else str(10 * index)},
        },
    }


def _comment(cid: str, text: str, days: int, sub: list | None = None) -> dict:
    return {
        "id": cid,
        "note_id": "n1",
        "content": text,
        "create_time": int((time.time() - days * 86400) * 1000),
        "like_count": "3",
        "ip_location": "上海",
        "user_info": {"user_id": "u-" + cid, "nickname": "评论人" + cid, "image": ""},
        "sub_comments": sub or [],
        "sub_comment_count": len(sub or []),
    }


COMMENT_PAGES = [
    [
        _comment("c1", "请问在哪里买", 1, [_comment("c1-1", "同问", 1)]),
        _comment("c2", "看起来不错", 2),
        _comment("c3", "很久以前的评论", 400),
    ],
    [_comment("c4", "第二页的评论", 3), _comment("c5", "多少钱", 3)],
]


class Handler(BaseHTTPRequestHandler):
    site: Site
    surface: str

    def log_message(self, format, *args):
        return

    # ---------- 小工具 ----------

    def _send(self, status: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict, status: int = 200) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _redirect(self, path: str) -> None:
        self._send(302, b"", "text/plain", {"Location": path})

    def _page(self, name: str, **extra) -> None:
        with self.site.lock:
            scenario = dict(self.site.state)
            scenario["qr_version"] = self.site.qr_version[self.surface]
        scenario.update(extra)
        html = (HERE / name).read_text(encoding="utf-8")
        html = html.replace(PLACEHOLDER, json.dumps(scenario, ensure_ascii=False))
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    def _body(self) -> dict:
        size = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(size) if size else b""
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def _record(self, kind: str, data: dict) -> None:
        with self.site.lock:
            self.site.posted.append({**data, "kind": kind})

    def _outcome(self, mode: str, ok: dict) -> None:
        """写请求按场景回应：成功、频繁、要求验证、登录过期、被拒。"""
        if mode == "captcha":
            self._json({"code": 461, "success": False, "msg": "需要安全验证"}, status=461)
        elif mode == "rate":
            self._json({"code": 300013, "success": False, "msg": "访问频次异常，请勿频繁操作"})
        elif mode == "login":
            self._json({"code": -100, "success": False, "msg": "登录已过期"})
        elif mode == "rejected":
            self._json({"code": -1, "success": False, "msg": "内容违规"})
        else:
            self._json({"code": 0, "success": True, "msg": "成功", "data": ok})

    # ---------- 路由 ----------

    def do_GET(self):
        parts = urlsplit(self.path)
        path = parts.path
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        if path.startswith("/static/"):
            name = path.rsplit("/", 1)[1]
            ctype = "image/svg+xml" if name.endswith(".svg") else "application/javascript; charset=utf-8"
            self._send(200, (HERE / name).read_bytes(), ctype)
            return
        if path == "/__qr":
            with self.site.lock:
                self._json({"step": self.site.qr[self.surface], "version": self.site.qr_version[self.surface]})
            return
        if self.surface == "creator":
            self._creator_get(path)
            return
        self._web_get(path, query)

    def do_POST(self):
        path = urlsplit(self.path).path
        data = self._body()
        state = dict(self.site.state)
        if path == "/__qr/refresh":
            with self.site.lock:
                self.site.qr[self.surface] = "wait"
                self.site.qr_version[self.surface] += 1
            self._json({"ok": True})
        elif path == "/api/sns/web/v1/homefeed":
            self._feed(data, state)
        elif path == "/api/sns/web/v1/search/notes":
            self._search(data)
        elif path == "/api/sns/web/v1/comment/post":
            if state["comment"] in ("ok", "rejected", "rate", "captcha", "login"):
                self._record("comment", data)
            self._outcome(state["comment"], {"comment": {"id": "new-1", "content": data.get("content")}})
        elif path in ("/api/sns/web/v1/note/like", "/api/sns/web/v1/note/collect", "/api/sns/web/v1/user/follow"):
            kind = path.rsplit("/", 1)[1]
            self._record(kind, data)
            if state["toggle"] == "ok":
                flag = {"like": "liked", "collect": "favorited", "follow": "following"}[kind]
                self.site.set(**{flag: True})
            self._outcome(state["toggle"], {})
        elif path == "/web_api/sns/v2/note":
            self._record("publish", data)
            if state["publish"] == "rejected":
                self._json({"code": -1, "success": False, "msg": "标题含有违禁词"})
            else:
                self._json({"code": 0, "success": True, "data": {"id": "n-pub-1"}})
        else:
            self._json({"code": -1, "success": False, "msg": "没有这个接口"}, status=404)

    def _web_get(self, path: str, query: dict) -> None:
        state = dict(self.site.state)
        page = not path.startswith("/api/")
        if page and state["nav"] == "captcha" and path != "/website-login/captcha":
            self._redirect("/website-login/captcha?redirectPath=" + path)
            return
        if path == "/explore":
            self._page("home.html")
        elif path.startswith("/explore/"):
            self._page("note.html", note_id=path.rsplit("/", 1)[1])
        elif path == "/search_result":
            self._page("search.html")
        elif path.startswith("/user/profile/"):
            self._page("user.html", uid=path.rsplit("/", 1)[1])
        elif path == "/notification":
            self._page("notification.html")
        elif path == "/website-login/captcha":
            self._page("captcha.html")
        elif path == "/api/sns/web/v2/user/me":
            if state["web_login"]:
                self._json({"code": 0, "success": True, "data": {"user_id": "u-me", "nickname": "测试号", "images": "", "guest": False}})
            else:
                self._json({"code": 0, "success": True, "data": {"guest": True}})
        elif path == "/api/sns/web/v2/comment/page":
            self._comments(query, state)
        elif path == "/api/sns/web/v1/you/mentions":
            self._mentions()
        else:
            self._send(404, b"not found", "text/plain")

    def _creator_get(self, path: str) -> None:
        logged = self.site.state["creator_login"]
        if path == "/login":
            if logged:
                self._redirect("/new/home")
            else:
                self._page("creator_login.html")
        elif path in ("/new/home", "/publish/publish"):
            if not logged:
                self._redirect("/login")
            else:
                self._page("creator_home.html" if path == "/new/home" else "publish.html")
        elif path == "/publish/success":
            self._record("publish_page", {})
            self._page("publish_success.html")
        elif path == "/api/galaxy/user/info":
            self._json({"code": 0, "success": True, "data": {"userId": "u-me", "userName": "创作者昵称", "userAvatar": ""}})
        else:
            self._send(404, b"not found", "text/plain")

    # ---------- 接口数据 ----------

    def _feed(self, data: dict, state: dict) -> None:
        page = int(data.get("page") or 1)
        risk = int(state.get("feed_risk_after") or 0)
        if risk and page > risk:
            self._json({"code": 461, "success": False, "msg": "需要安全验证"}, status=461)
            return
        if state.get("feed_rate"):
            self._json({"code": 300013, "success": False, "msg": "访问频次异常，请勿频繁操作"})
            return
        items = [_note("f", page, index, f"推荐笔记{page}-{index}") for index in range(1, 5)]
        self._json({"code": 0, "success": True, "data": {"items": items, "has_more": page < 3, "cursor_score": str(page)}})

    def _search(self, data: dict) -> None:
        keyword = str(data.get("keyword") or "")
        page = int(data.get("page") or 1)
        latest = data.get("sort") == "time_descending"
        if keyword == "无结果":
            self._json({"code": 0, "success": True, "data": {"items": [], "has_more": False}})
            return
        prefix = "t" if latest else "s"
        items = [_note(prefix, page, index, f"{keyword}笔记{page}-{index}") for index in range(1, 5)]
        if page == 1:
            items.insert(1, {"id": "hot-1", "model_type": "hot_query", "hot_query": {"queries": []}})
            items.append(items[0])
        self._json({"code": 0, "success": True, "data": {"items": items, "has_more": page < 3}})

    def _comments(self, query: dict, state: dict) -> None:
        if state["no_comments"]:
            self._json({"code": 0, "success": True, "data": {"comments": [], "has_more": False, "cursor": ""}})
            return
        cursor = query.get("cursor") or ""
        index = 1 if cursor == "p2" else 0
        has_more = index + 1 < len(COMMENT_PAGES)
        body = {"comments": COMMENT_PAGES[index], "has_more": has_more, "cursor": "p2" if has_more else ""}
        self._json({"code": 0, "success": True, "data": body})

    def _mentions(self) -> None:
        now = int(time.time())
        rows = [
            {
                "id": "m1",
                "type": "comment/item",
                "title": "评论了你的笔记",
                "time": now - 3600,
                "user_info": {"userid": "u-fan1", "nickname": "粉丝一", "image": "", "xsec_token": "tok-fan1"},
                "comment_info": {"id": "mc1", "content": "这个多少钱"},
                "item_info": {"id": "n-mine-1", "type": "note_info", "content": "我的第一篇笔记", "xsec_token": "tok-mine-1"},
            },
            {
                "id": "m2",
                "type": "comment/comment",
                "title": "回复了你的评论",
                "time": now - 7200,
                "user_info": {"userid": "u-fan2", "nickname": "粉丝二"},
                "comment_info": {"id": "mc2", "content": "我也想知道"},
                "item_info": {"id": "n-mine-1", "type": "note_info", "content": "我的第一篇笔记"},
            },
            {
                "id": "m3",
                "type": "mention/comment",
                "time": now - 7300,
                "user_info": {"userid": "u-fan3", "nickname": "粉丝三"},
                "comment_info": {"id": "mc3", "content": "@测试号 看这个"},
            },
            {
                "id": "m4",
                "type": "comment/item",
                "time": now - 7400,
                "user_info": {"userid": "u-fan4", "nickname": "粉丝四"},
                "comment_info": {"id": "mc4", "content": "已经删掉的评论", "illegal_info": {"illegal_status": "DELETE"}},
                "item_info": {"id": "n-mine-2", "type": "note_info"},
            },
            {
                "id": "m5",
                "type": "comment/item",
                "time": now - 86400 * 30,
                "user_info": {"userid": "u-fan5", "nickname": "粉丝五"},
                "comment_info": {"id": "mc5", "content": "一个月前的评论"},
                "item_info": {"id": "n-mine-2", "type": "note_info"},
            },
        ]
        self._json({"code": 0, "success": True, "data": {"message_list": rows, "has_more": False, "cursor": ""}})
