"""假平台站的页面、JSON 接口和控制接口。状态只放在进程内存里。"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from fakesite.data import ME, comments_for, feed_for, page_slice, posts_for, user_ref
from fakesite.pages import (
    creator_page,
    dm_page,
    feed_page,
    home_page,
    inbox_page,
    login_page,
    missing_page,
    notifications_page,
    post_page,
    publish_page,
    search_page,
    user_page,
)
from fakesite.state import SCAN_STATES, STATE, SURFACES, iso_now
from fakesite.upload import FormError, read_form

COOKIE = "fake_auth"
# 创作中心单独的登录态，只在 two_surfaces 打开时才要求。
CREATOR_COOKIE = "fake_creator"
COOKIE_DAYS = 7
# 发布页「正在上传」至少持续这么久，适配器必须等它结束。测试可以用 upload_delay 调长。
UPLOAD_MIN_MS = 500


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _user(request: Request) -> dict | None:
    if STATE.flags()["logged_out"]:
        return None
    if request.cookies.get(COOKIE) == ME["uid"]:
        return {"uid": ME["uid"], "nickname": ME["nickname"]}
    return None


def _html(body: str) -> HTMLResponse:
    return HTMLResponse(body)


def _json(payload: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status)


def _public_comment(item: dict) -> dict:
    data = dict(item)
    data.pop("_post_id", None)
    return data


def _store_comment(base: str, post_id: str, parent: Any, text: str) -> str:
    parent_id = None if parent in (None, "") else str(parent)
    cid = STATE.next_id("c")
    STATE.add_user_comment(
        {
            "platform_comment_id": cid,
            "parent_comment_id": parent_id,
            "user": user_ref(base, ME["uid"], ME["nickname"]),
            "content": text,
            "created_text": "刚刚",
            "like_count": 0,
            "ip_location": None,
            "extra": {},
            "_post_id": post_id,
        }
    )
    return cid


def _accept(kind: str, text: str, fields: dict, make_id: Callable[[], str], *, image_count: int = 0) -> JSONResponse:
    """写操作的统一出口。silent_drop 收进 outbox，但响应里不给成功凭证。"""
    cleaned = (text or "").strip()
    if not cleaned and image_count <= 0:
        return _json({"error": "内容不能为空"}, 400)
    if not cleaned and image_count > 0:
        cleaned = f"[图片×{image_count}]" if image_count > 1 else "[图片]"
    STATE.bump_submit()
    flags = STATE.flags()
    payload = {**fields, "kind": kind, "text": cleaned, "image_count": image_count}
    if flags["rate_limited"]:
        STATE.add_outbox({**payload, "status": "rejected", "id": None})
        return _json({"error": "操作太频繁"}, 429)
    if flags["fail_send"]:
        STATE.add_outbox({**payload, "status": "failed", "id": None})
        return _json({"error": "发送失败"}, 400)
    if flags["silent_drop"]:
        STATE.add_outbox({**payload, "status": "dropped", "id": None})
        return _json({"ok": True})
    cid = make_id()
    STATE.add_outbox({**payload, "status": "sent", "id": cid})
    return _json({"ok": True, "id": cid, "text": cleaned, "image_count": image_count})


def _toggle(kind: str, key: str, body: dict, fields: dict) -> JSONResponse:
    """点赞、收藏、关注的统一出口，开关的含义和评论、私信一致。每次提交都记进 outbox。

    请求体 {on: bool}（不带按「打开」算）。silent_drop 时返回成功但不带新状态、也不真的改，页面不会有变化。
    """
    want = bool(body.get("on", True))
    STATE.bump_submit()
    flags = STATE.flags()
    entry = {**fields, "kind": kind, "on": want, "text": ""}
    if flags["rate_limited"]:
        STATE.add_outbox({**entry, "status": "rejected", "id": None})
        return _json({"error": "操作太频繁"}, 429)
    if flags["fail_send"]:
        STATE.add_outbox({**entry, "status": "failed", "id": None})
        return _json({"error": "操作失败"}, 400)
    if flags["silent_drop"]:
        STATE.add_outbox({**entry, "status": "dropped", "id": None})
        return _json({"ok": True})
    count = STATE.set_engaged(kind, key, want)
    STATE.add_outbox({**entry, "status": "sent", "id": key})
    return _json({"ok": True, "state": want, "count": count})


async def _body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        body = {}
    return body if isinstance(body, dict) else {}


def _qr_svg(surface: str, number: int) -> str:
    """登录二维码的示意图。中间的格子由面和序号决定，换一张图案就不一样。"""
    digest = hashlib.sha256(f"{surface}:{number}".encode("utf-8")).digest()
    cells = []
    for index in range(36):
        if digest[index // 8] >> (index % 8) & 1:
            x = 72 + (index % 6) * 6
            y = 72 + (index // 6) * 6
            cells.append(f"<rect x='{x}' y='{y}' width='6' height='6' fill='#1f2328'/>")
    return (
        "<svg xmlns='http://www.w3.org/2000/svg' width='180' height='180'>"
        "<rect width='180' height='180' fill='#ffffff'/>"
        "<rect x='18' y='18' width='48' height='48' fill='#1f2328'/>"
        "<rect x='114' y='18' width='48' height='48' fill='#1f2328'/>"
        "<rect x='18' y='114' width='48' height='48' fill='#1f2328'/>"
        f"{''.join(cells)}"
        "</svg>"
    )


def _creator_ok(request: Request) -> bool:
    """创作中心有没有登录态。没开 two_surfaces 时和社区共用一个登录态，开了就只认它自己的那一份。"""
    if STATE.flags()["logged_out"]:
        return False
    if STATE.login_options()["two_surfaces"]:
        return request.cookies.get(CREATOR_COOKIE) == ME["uid"]
    return request.cookies.get(COOKIE) == ME["uid"]


def _file_info(item: dict) -> dict:
    return {"name": item["name"], "size": item["size"], "sha256": item["sha256"]}


def _split_tags(raw: str) -> list[str]:
    """话题输入框里用空格分开；开头的 # 去掉，重复的只留一个。"""
    tags: list[str] = []
    for piece in (raw or "").split():
        tag = piece.lstrip("#＃").strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _post_item(record: dict, base: str) -> dict:
    """把发布页发出来的帖子转成和内置帖子一样的结构，搜索页和帖子页共用。"""
    post_id = record["id"]
    return {
        "platform_item_id": post_id,
        "url": f"{base}/post/{post_id}",
        "title": record["title"],
        "content": record["body"],
        "author_uid": record["uid"],
        "author_name": ME["nickname"],
        "like_count": 0,
        "comment_count": len(STATE.comments_for(post_id)),
        "published_at": record["created_at"],
        "extra": {"published": True},
    }


def _accept_post(record: dict) -> JSONResponse:
    """发布的统一出口，开关的含义和评论、私信一致。每次提交都记进 outbox（kind 为 publish）。

    fail_send 明确拒绝；silent_drop 返回成功但不给帖子编号、也不建帖子；正常时建帖子并返回编号。
    """
    STATE.bump_submit()
    flags = STATE.flags()
    entry = {"kind": "publish", "text": record["title"], "files": len(record["files"])}
    if flags["rate_limited"]:
        STATE.add_outbox({**entry, "status": "rejected", "id": None})
        return _json({"error": "操作太频繁"}, 429)
    if flags["fail_send"]:
        STATE.add_outbox({**entry, "status": "failed", "id": None})
        return _json({"error": "发布失败"}, 400)
    if flags["silent_drop"]:
        STATE.add_outbox({**entry, "status": "dropped", "id": None})
        return _json({"ok": True})
    post_id = STATE.next_id("pub")
    STATE.add_published({**record, "id": post_id, "created_at": iso_now()})
    STATE.add_outbox({**entry, "status": "sent", "id": post_id})
    return _json({"ok": True, "id": post_id})


def _parse_inbound(body: dict) -> dict:
    thread = body.get("thread")
    kind = str(body.get("kind") or "dm")
    uid = str(body.get("uid") or "")
    name = body.get("name")
    post_id = body.get("post_id")
    comment_id = body.get("comment_id")
    title = body.get("title")
    if isinstance(thread, str):
        if thread.startswith("comment:"):
            kind = "comment"
            parts = thread.split(":")
            if len(parts) > 1 and not post_id:
                post_id = parts[1]
            if len(parts) > 2 and not comment_id:
                comment_id = parts[2]
            if len(parts) > 3 and not uid:
                uid = parts[3]
        elif thread.startswith("dm:"):
            kind = "dm"
            uid = uid or thread[3:]
        else:
            uid = uid or thread
    elif isinstance(thread, dict):
        kind = str(thread.get("kind") or kind)
        uid = str(thread.get("uid") or thread.get("platform_uid") or uid)
        name = thread.get("name") or thread.get("nickname") or name
        post_id = thread.get("post_id") or thread.get("platform_item_id") or post_id
        comment_id = thread.get("comment_id") or comment_id
        title = thread.get("title") or title
    if not uid:
        uid = "u-1001"
    return {
        "kind": "comment" if kind == "comment" else "dm",
        "uid": uid,
        "name": name,
        "post_id": post_id,
        "comment_id": comment_id,
        "title": title,
    }


def _page(request: Request, builder: Callable[[dict], str]):
    user = _user(request)
    if user is None:
        return RedirectResponse("/login", status_code=302)
    return _html(builder(user))


def create_app() -> FastAPI:
    app = FastAPI(title="fakesite")

    @app.middleware("http")
    async def no_store(request: Request, call_next: Callable):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/login/qr.svg")
    def qr_svg(n: int = 1, s: str = "web"):
        return Response(_qr_svg(s if s in SURFACES else "web", n), media_type="image/svg+xml")

    @app.get("/avatar/{uid}.svg")
    def avatar_svg(uid: str):
        letter = xml_escape((uid[-1:] or "U").upper())
        svg = (
            "<svg xmlns='http://www.w3.org/2000/svg' width='64' height='64'>"
            "<rect width='64' height='64' fill='#d1d5db'/>"
            f"<text x='32' y='40' text-anchor='middle' font-size='28' fill='#1f2328'>{letter}</text>"
            "</svg>"
        )
        return Response(svg, media_type="image/svg+xml")

    @app.get("/login")
    def login(request: Request):
        flags = STATE.flags()
        show_wall = bool(flags["logged_out"])
        return _html(login_page(captcha=flags["captcha"], show_wall=show_wall, options=STATE.login_options()))

    @app.get("/creator/login")
    def creator_login(request: Request):
        flags = STATE.flags()
        show_wall = bool(flags["logged_out"])
        return _html(login_page(captcha=flags["captcha"], show_wall=show_wall, surface="creator", options=STATE.login_options()))

    @app.get("/api/auth/qr/status")
    def qr_status(surface: str = "web"):
        """登录页轮询：手机端（由 /__control/scan 模拟）扫到哪一步了。"""
        return {"state": STATE.scan_state(surface if surface in SURFACES else "web")}

    @app.post("/api/auth/scan")
    def scan(surface: str = "web"):
        """确认登录，种下登录态。surface=creator 种的是创作中心的那一份。"""
        if STATE.flags()["logged_out"]:
            return _json({"ok": False, "error": "登录态已失效"}, 401)
        surface = surface if surface in SURFACES else "web"
        STATE.set_scan(surface, "waiting")
        resp = _json({"ok": True, "uid": ME["uid"], "nickname": ME["nickname"], "surface": surface})
        name = CREATOR_COOKIE if surface == "creator" else COOKIE
        # 带有效期：关掉浏览器再打开还是登录着的，和真实平台一样（先登录、之后再跑 probe 要靠它）。
        resp.set_cookie(name, ME["uid"], path="/", httponly=False, samesite="lax", max_age=COOKIE_DAYS * 86400)
        return resp

    @app.get("/")
    def home(request: Request):
        return _page(request, lambda user: home_page(user, captcha=STATE.flags()["captcha"]))

    @app.get("/creator")
    def creator(request: Request):
        """创作中心首页。打开了 two_surfaces 时要有创作中心自己的登录态，没有就去它自己的登录页。"""
        if not _creator_ok(request):
            target = "/creator/login" if STATE.login_options()["two_surfaces"] else "/login"
            return RedirectResponse(target, status_code=302)
        user = {"uid": ME["uid"], "nickname": ME["nickname"]}
        return _html(creator_page(user, captcha=STATE.flags()["captcha"]))

    @app.get("/feed")
    def feed(request: Request, topic: str = "", page: int = 1):
        return _page(request, lambda user: feed_page(user, topic, page, captcha=STATE.flags()["captcha"]))

    @app.get("/api/feed")
    def api_feed(request: Request, topic: str = "", page: int = 1):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        if STATE.feed_blocked():
            return _json({"error": "需要安全验证", "captcha": True}, 403)
        posts, has_more = feed_for(topic, page, _base(request))
        STATE.remember_posts(posts)
        return {"items": posts, "page": max(1, page), "has_more": has_more, "topic": topic}

    @app.get("/user/{uid}")
    def user_home(request: Request, uid: str):
        def build(user: dict) -> str:
            target = user_ref(_base(request), uid)
            return user_page(user, target, following=STATE.is_engaged("follow", uid), captcha=STATE.flags()["captcha"])

        return _page(request, build)

    @app.post("/api/posts/{post_id}/like")
    async def api_like(post_id: str, request: Request):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        return _toggle("like", post_id, await _body(request), {"post_id": post_id})

    @app.post("/api/posts/{post_id}/favorite")
    async def api_favorite(post_id: str, request: Request):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        return _toggle("favorite", post_id, await _body(request), {"post_id": post_id})

    @app.post("/api/users/{uid}/follow")
    async def api_follow(uid: str, request: Request):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        return _toggle("follow", uid, await _body(request), {"uid": uid})

    @app.get("/search")
    def search(request: Request, q: str = ""):
        return _page(request, lambda user: search_page(user, q, captcha=STATE.flags()["captcha"]))

    @app.get("/api/search")
    def api_search(request: Request, q: str = "", sort: str = "general"):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        rec = STATE.enter_search(q)
        try:
            delay = STATE.delay()
            if delay > 0:
                time.sleep(delay)
            base = _base(request)
            posts = posts_for(q, base)
            STATE.remember_posts(posts)
            # 发布页发出来的帖子也能搜到：标题、正文或话题里含关键词就算命中。
            mine = [_post_item(record, base) for record in STATE.published_matching(q)]
            if sort == "latest":
                posts = sorted(mine + posts, key=lambda item: item.get("published_at") or "", reverse=True)
            else:
                # 综合排序：自己发的命中帖排在前面（新的在前），内置帖子按点赞数。
                posts = mine + sorted(posts, key=lambda item: item.get("like_count") or 0, reverse=True)
            return {"items": posts, "sort": sort}
        finally:
            STATE.leave_search(rec)

    @app.get("/post/{post_id}")
    def post(request: Request, post_id: str):
        record = STATE.get_published(post_id)
        found = _post_item(record, _base(request)) if record else STATE.get_post(post_id)

        def build(user: dict) -> str:
            flags = STATE.flags()
            if not found:
                return missing_page(user, captcha=flags["captcha"])
            liked = STATE.is_engaged("like", post_id)
            engaged = {
                "liked": liked,
                "favorited": STATE.is_engaged("favorite", post_id),
                "following": STATE.is_engaged("follow", str(found.get("author_uid") or "")),
                "likes": int(found.get("like_count") or 0) + (1 if liked else 0),
            }
            return post_page(user, found, captcha=flags["captcha"], published=record, engaged=engaged)

        return _page(request, build)

    @app.get("/publish")
    def publish(request: Request):
        # 发布属于创作中心：打开了 two_surfaces 而创作中心没登录时，去创作中心自己的登录页。
        if _user(request) is not None and not _creator_ok(request):
            return RedirectResponse("/creator/login", status_code=302)

        def build(user: dict) -> str:
            wait_ms = max(UPLOAD_MIN_MS, int(STATE.upload_wait() * 1000))
            return publish_page(user, captcha=STATE.flags()["captcha"], upload_min_ms=wait_ms)

        return _page(request, build)

    @app.post("/api/publish")
    async def api_publish(request: Request):
        """发布页的提交接口（multipart）。文件边收边算大小和 sha256，内容不保存。"""
        # 先把请求体读完再答复，哪怕马上要拒绝，否则浏览器看到的是连接中断而不是明确的失败。
        try:
            form = await read_form(request)
        except FormError as exc:
            return _json({"error": str(exc)}, 400)
        if _user(request) is None or not _creator_ok(request):
            return _json({"error": "需要登录"}, 401)
        title = form.text("title").strip()
        files = form.files_of("files")
        covers = form.files_of("cover")
        if not title:
            return _json({"error": "标题不能为空"}, 400)
        if not files:
            return _json({"error": "请至少选择一张图片或一个视频"}, 400)
        # 图文可以多张图片；视频一次只能发一个，也不能和图片混着发。
        videos = [item for item in files if item["mime"].startswith("video/")]
        if videos and len(files) > 1:
            return _json({"error": "视频一次只能发一个，也不能和图片一起发"}, 400)
        record = {
            "uid": ME["uid"],
            "title": title,
            "body": form.text("body").replace("\r\n", "\n").replace("\r", "\n").strip(),
            "tags": _split_tags(form.text("tags")),
            "declare_ai": form.text("declare_ai").strip().lower() in {"1", "true", "on", "yes"},
            "files": [_file_info(item) for item in files],
            "cover": _file_info(covers[0]) if covers else None,
        }
        return _accept_post(record)

    @app.get("/api/posts/{post_id}/comments")
    def api_comments(request: Request, post_id: str, page: int = 1):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        # 内置帖子自带一批评论；发布页刚发出来的帖子一开始没有评论，只有后来发上去的。
        rows = [] if STATE.get_published(post_id) else comments_for(post_id, _base(request))
        for item in STATE.comments_for(post_id):
            rows.append(_public_comment(item))
        chunk, has_more = page_slice(rows, page)
        return {"comments": chunk, "has_more": has_more, "page": max(1, page), "total": len(rows)}

    @app.post("/api/posts/{post_id}/comments")
    async def api_add_comment(post_id: str, request: Request):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        content_type = (request.headers.get("content-type") or "").lower()
        text = ""
        parent = None
        image_count = 0
        if "multipart/form-data" in content_type:
            form = await read_form(request)
            text = str(form.text("text") or "")
            parent = form.text("parent_id") or None
            image_count = len(form.files_of("images"))
        else:
            try:
                body = await request.json()
            except Exception:
                body = {}
            if not isinstance(body, dict):
                body = {}
            text = str(body.get("text") or "")
            parent = body.get("parent_id")
            image_count = int(body.get("image_count") or 0)
        base = _base(request)
        cleaned = text.strip()
        stored = cleaned if cleaned else (f"[图片×{image_count}]" if image_count > 1 else ("[图片]" if image_count else ""))
        return _accept(
            "comment",
            text,
            {"post_id": post_id, "parent_id": None if parent in (None, "") else str(parent)},
            lambda: _store_comment(base, post_id, parent, stored),
            image_count=image_count,
        )

    @app.get("/dm/{uid}")
    def dm(request: Request, uid: str):
        return _page(request, lambda user: dm_page(user, uid, captcha=STATE.flags()["captcha"]))

    @app.get("/api/dm/{uid}/messages")
    def api_dm_list(request: Request, uid: str):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        messages: list[dict] = []
        for thread in STATE.threads("dm"):
            peer = thread.get("peer") or {}
            same_peer = peer.get("platform_uid") == uid
            same_id = thread.get("platform_thread_id") == f"dm:{uid}"
            if same_peer or same_id:
                messages = list(thread.get("messages") or [])
                break
        return {"messages": messages, "uid": uid}

    @app.post("/api/dm/{uid}/messages")
    async def api_dm_send(uid: str, request: Request):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        text = str(body.get("text") or "")
        base = _base(request)

        def make_id() -> str:
            message = STATE.add_dm(base=base, uid=uid, name=None, text=text.strip(), direction="out")
            return str(message["platform_msg_id"])

        return _accept("dm", text, {"uid": uid}, make_id)

    @app.get("/inbox")
    def inbox(request: Request):
        return _page(request, lambda user: inbox_page(user, captcha=STATE.flags()["captcha"]))

    @app.get("/notifications")
    def notifications(request: Request):
        return _page(request, lambda user: notifications_page(user, captcha=STATE.flags()["captcha"]))

    @app.get("/api/inbox")
    def api_inbox(request: Request):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        return {"threads": STATE.threads("dm")}

    @app.get("/api/notifications")
    def api_notifications(request: Request):
        if _user(request) is None:
            return _json({"error": "需要登录"}, 401)
        return {"threads": STATE.threads("comment")}

    @app.post("/api/client-probe")
    async def client_probe(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        STATE.set_probe(body)
        return {"ok": True}

    @app.post("/__control/state")
    async def control_state(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        return STATE.update_flags(body)

    @app.get("/__control/outbox")
    def control_outbox():
        items = STATE.outbox_snapshot()
        return {"items": items, "count": len(items)}

    @app.get("/__control/posts")
    def control_posts():
        """发布页发出来的全部帖子（只有真正建成的；被拒绝、被静默丢弃的提交在 outbox 里）。"""
        items = []
        for record in STATE.published_snapshot():
            items.append(
                {
                    "id": record["id"],
                    "uid": record["uid"],
                    "title": record["title"],
                    "body": record["body"],
                    "tags": record["tags"],
                    "declare_ai": record["declare_ai"],
                    "files": record["files"],
                    "cover": record["cover"],
                    "created_at": record["created_at"],
                }
            )
        return {"items": items, "count": len(items)}

    @app.post("/__control/reset")
    def control_reset():
        STATE.reset()
        return {"ok": True}

    @app.post("/__control/scan")
    async def control_scan(request: Request):
        """模拟手机端扫码：{step: scan | confirm | cancel, surface?: web | creator}。登录页会跟着变。"""
        body = await _body(request)
        surface = str(body.get("surface") or "web")
        step = str(body.get("step") or "scan")
        state = {"scan": "scanned", "confirm": "confirmed", "cancel": "waiting"}.get(step)
        if surface not in SURFACES or state not in SCAN_STATES:
            return _json({"error": "step 只能是 scan、confirm、cancel；surface 只能是 web、creator"}, 400)
        STATE.set_scan(surface, state)
        return {"ok": True, "surface": surface, "state": state}

    @app.get("/__control/likes")
    def control_likes():
        """谁给哪条帖子点了赞（这个站只有一个登录用户）。"""
        items = [{"post_id": row["key"], "uid": ME["uid"], "at": row["at"]} for row in STATE.engaged_snapshot("like")]
        return {"items": items, "count": len(items)}

    @app.get("/__control/favorites")
    def control_favorites():
        items = [{"post_id": row["key"], "uid": ME["uid"], "at": row["at"]} for row in STATE.engaged_snapshot("favorite")]
        return {"items": items, "count": len(items)}

    @app.get("/__control/follows")
    def control_follows():
        """谁关注了谁：by 是关注的人，uid 是被关注的人。"""
        items = [{"uid": row["key"], "by": ME["uid"], "at": row["at"]} for row in STATE.engaged_snapshot("follow")]
        return {"items": items, "count": len(items)}

    @app.get("/__control/metrics")
    def control_metrics():
        return STATE.metrics()

    @app.get("/__control/probe")
    def control_probe():
        return STATE.get_probe()

    @app.post("/__control/inbound")
    async def control_inbound(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        parsed = _parse_inbound(body)
        text = str(body.get("text") or "")
        base = _base(request)
        if parsed["kind"] == "comment":
            STATE.add_note(
                base=base,
                uid=parsed["uid"],
                name=parsed["name"],
                text=text,
                post_id=parsed["post_id"],
                comment_id=parsed["comment_id"],
                title=parsed["title"],
            )
        else:
            STATE.add_dm(
                base=base,
                uid=parsed["uid"],
                name=parsed["name"],
                text=text,
                direction="in",
            )
        return {"ok": True}

    return app


app = create_app()
