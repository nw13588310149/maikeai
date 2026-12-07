"""假平台适配器，也是后续真实平台适配器的写法范本。

选择器全部来自 selectors.json。导航之后做拦截检查。
写操作只在点击发送前一刻调用 mark_submitted()，并且必须看到页面回执才算成功。
只读页面自己发出的接口响应，不另行构造请求。
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from mkrunner.adapters.base import (
    AccountRestricted,
    AdapterContext,
    AdapterError,
    BrowserCrashed,
    BrowseRun,
    CancelledJob,
    CaptchaRequired,
    NeedLogin,
    NotAllowed,
    PlatformAdapter,
    ProbePage,
    Rejected,
    RateLimited,
    ResponseHub,
    SelectorBroken,
    TargetGone,
    any_visible,
    ensure_safe,
    find_first,
    first_visible,
    goto,
    is_visible,
    page_closed,
    qr_login,
    quick_text,
    safe_text,
    wait_enabled,
    wait_for_state,
    wait_visible,
)
from mkrunner.reltime import parse_iso, parse_relative_time, to_iso
from mkrunner.types import BrowseResult, BrowseTarget, Comment, Item, Profile, PublishPost, SendResult, Thread, UserRef

HERE = Path(__file__).resolve().parent

# 等平台把文件传完最多等这么久（真实平台传大视频要几分钟）；实际还受任务剩余时间限制。
UPLOAD_WAIT_S = 600.0
# 选完文件后这么久还看不到「上传中 / 已完成 / 失败」任何一种状态，按页面结构变了处理。
UPLOAD_SILENT_S = 10.0
# 点发布之后最多等这么久的确认。提交请求里带着文件，大视频会慢。
PUBLISH_CONFIRM_S = 120.0
UNCONFIRMED = "请到平台上核对这条内容有没有发出去"
# 点赞、收藏、关注点下去之后最多等这么久，看按钮有没有变成「已…」。
TOGGLE_CONFIRM_S = 6.0
TOGGLE_UNCONFIRMED = "点了之后页面没有变化，请到平台上核对有没有点上"
# 浏览时在一个话题里连着看几屏再换下一个话题。
SCREENS_PER_VISIT = 3
LOGIN_PATHS = ("/login", "/creator/login")
# 点赞、收藏、关注各自的按钮键、「已…」状态键、页面提交请求的路径结尾。
POST_TOGGLES = {
    "like": ("post.like", "post.liked", "/like"),
    "favorite": ("post.favorite", "post.favorited", "/favorite"),
    "follow": ("post.follow", "post.following", "/follow"),
}


def site_url() -> str:
    raw = os.environ.get("FAKESITE_URL", "http://127.0.0.1:8190").strip()
    return (raw or "http://127.0.0.1:8190").rstrip("/")


def _auto_login() -> bool:
    return os.environ.get("MK_FAKE_AUTOLOGIN", "").strip().lower() in {"1", "true", "yes", "on"}


def _join(path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if not path.startswith("/"):
        path = "/" + path
    return site_url() + path


def _item_url(item: Item) -> str:
    if item.url:
        return item.url
    return _join("/post/" + quote(item.platform_item_id, safe=""))


def _cap(ctx: AdapterContext, seconds: float = 8.0) -> float:
    return min(seconds, max(0.4, ctx.remaining()))


def _query_value(url: str, name: str) -> str | None:
    values = parse_qs(urlsplit(url).query).get(name) or []
    if not values:
        return None
    return values[0]


def _comment_from(raw: dict) -> Comment:
    data = dict(raw or {})
    created = data.get("created_at")
    if not created and data.get("created_text"):
        try:
            created = to_iso(parse_relative_time(str(data.get("created_text"))))
        except ValueError:
            created = None
    data["created_at"] = created
    return Comment.from_dict(data)


def _too_old(comment: Comment, max_age_days: int) -> bool:
    if not max_age_days or not comment.created_at:
        return False
    try:
        moment = parse_iso(comment.created_at)
    except ValueError:
        return False
    from datetime import datetime, timedelta, timezone

    limit = datetime.now(timezone.utc) - timedelta(days=int(max_age_days))
    return moment < limit


def _root(page: Any, comment_id: str) -> Any:
    safe = str(comment_id or "").replace("'", "")
    return page.locator(f"[data-comment-id='{safe}']")


def _error_code(message: str) -> str:
    text = message or ""
    if "不存在" in text or "已删除" in text:
        return "target_gone"
    if "关闭" in text:
        return "not_allowed"
    if "限制" in text:
        return "account_restricted"
    return "rejected"


def _is_submit(rec: dict) -> bool:
    if rec.get("method") != "POST":
        return False
    url = str(rec.get("url") or "")
    if "/comments" in url or "/messages" in url:
        return True
    return False


def _is_publish(rec: dict) -> bool:
    """是不是发布页自己发出的提交请求的响应。"""
    if rec.get("method") != "POST":
        return False
    return urlsplit(str(rec.get("url") or "")).path == "/api/publish"


def _is_feed(rec: dict, topic: str, number: int) -> bool:
    """是不是推荐流页面自己要的这个话题第 number 批内容的响应。"""
    if rec.get("method") != "GET":
        return False
    url = str(rec.get("url") or "")
    if urlsplit(url).path != "/api/feed":
        return False
    return _query_value(url, "page") == str(number) and (_query_value(url, "topic") or "") == topic


def _is_toggle(rec: dict, suffix: str) -> bool:
    """是不是页面自己发出的点赞、收藏、关注请求的响应。"""
    if rec.get("method") != "POST":
        return False
    return urlsplit(str(rec.get("url") or "")).path.endswith(suffix)


def _card(item: Item) -> dict:
    """交给控制面判断的一条内容：标题、作者、摘要、是图文还是视频。"""
    kind = "video" if item.extra.get("kind") == "video" else "post"
    return {"title": item.title, "author": item.author_name, "summary": item.content, "kind": kind, "url": item.url}


def _publish_failure(status: int, message: str) -> AdapterError | None:
    """把页面自己的提交请求或页面提示里的明确失败转成异常；看不出失败时返回 None。"""
    if status == 401 or "登录" in message:
        return NeedLogin(message or "登录已失效")
    if status == 429 or "频繁" in message:
        return RateLimited(message or "操作太频繁")
    if "验证码" in message:
        return CaptchaRequired(message)
    if "限制" in message:
        return AccountRestricted(message)
    if status >= 400 or message:
        return Rejected(message or "平台拒绝了这条内容")
    return None


def _tags_text(hashtags: list[str]) -> str:
    """话题输入框用空格分隔，所以单个话题里面的空白要去掉。"""
    cleaned = []
    for tag in hashtags:
        word = "".join(str(tag).split())
        if word:
            cleaned.append(word)
    return " ".join(cleaned)


_quick_text = quick_text


async def _open_reply_box(ctx: AdapterContext) -> None:
    """probe 用：从搜索结果点进第一条帖子，再点开第一条评论的回复框，这样回复框的键才看得见。"""
    link = await find_first(ctx, "search.link", timeout=8)
    await link.click()
    await find_first(ctx, "comments.item", timeout=8)
    opener = await find_first(ctx, "comment.reply", timeout=8)
    await opener.click()


class FakeAdapter(PlatformAdapter):
    platform = "fake"
    capabilities = frozenset({
        "search",
        "comments",
        "reply",
        "comment",
        "dm",
        "inbox",
        "publish",
        "browse",
        "like",
        "favorite",
        "follow",
    })
    selectors_file = HERE / "selectors.json"

    def is_login_url(self, url: str) -> bool:
        path = urlsplit(url).path.rstrip("/") or "/"
        return path in LOGIN_PATHS

    def probe_pages(self) -> list[ProbePage]:
        # 页面静止时本来就看不到的键，不算没命中。
        upload_states = ("publish.uploading", "publish.upload_done", "publish.upload_error")
        upload_states += ("publish.file_item", "publish.success")
        login_states = ("login.wall", "login.scanned", "login.refresh", "login.to_qr")
        home_states = ("nav.creator", "captcha.mask", "toast.rate", "toast.error")
        post_states = ("post.missing", "post.tag", "post.files", "post.ai", "post.liked", "post.favorited", "post.following")
        post_states += ("comment.mine",)
        # 选图的文件框是隐藏的，预览要传了图才出现
        post_states += ("comment.image_input", "comment.image_preview", "reply.image_input", "reply.image_preview")
        return [
            ProbePage("login", _join("/login"), ("login",), optional=login_states),
            ProbePage("home", _join("/"), ("nav", "captcha", "toast"), optional=home_states),
            ProbePage("creator", _join("/creator"), ("nav.creator",), surface="creator"),
            ProbePage("publish", _join("/publish"), ("publish",), surface="creator", optional=upload_states),
            ProbePage("search", _join("/search?q=" + quote("探店")), ("search",)),
            ProbePage("feed", _join("/feed"), ("feed",), optional=("feed.end",)),
            ProbePage(
                "post",
                _join("/search?q=" + quote("探店")),
                ("post", "comments", "comment", "reply"),
                optional=post_states,
                prepare=_open_reply_box,
            ),
            ProbePage("user", _join("/user/u-1001"), ("user",), optional=("user.following",)),
            ProbePage("dm", _join("/dm/u-1001"), ("dm",), optional=("dm.message", "dm.mine")),
            ProbePage("inbox", _join("/inbox"), ("inbox",), optional=("inbox.thread",)),
            ProbePage("notifications", _join("/notifications"), ("notif",), optional=("notif.item",)),
        ]

    async def login(self, ctx: AdapterContext, timeout_s: int) -> Profile:
        """先登社区（web 面），再看创作中心（creator 面）要不要单独扫码。只登上社区也算登录成功。"""
        deadline = time.monotonic() + max(1, int(timeout_s))

        async def web_ready() -> bool:
            return await any_visible(ctx, "nav.nickname")

        await self._scan_surface(ctx, "web", _join("/login"), deadline, web_ready)
        profile = await self._profile(ctx)
        # 只获客、只养号的账号用不到创作中心（契约第 30.1 节）：不去登。
        creator = await self._login_creator(ctx, deadline) if ctx.wants("creator") else False
        profile.extra = {"surfaces": {"creator": creator, "web": True}}
        return profile

    async def check_session(self, ctx: AdapterContext):
        """两个面分别看。两个面都没有登录态才算没登录。"""
        web = await self._surface_ok(ctx, "/", "nav.nickname")
        profile = await self._profile(ctx) if web else None
        creator = await self._surface_ok(ctx, "/creator", "nav.creator") if ctx.wants("creator") else False
        if profile is None and creator:
            profile = await self._profile(ctx)
        if profile is None:
            return None
        profile.extra = {"surfaces": {"creator": creator, "web": web}}
        return profile

    async def _scan_surface(self, ctx: AdapterContext, surface: str, url: str | None, deadline: float, ready: Any) -> None:
        """在一个面的登录页上等扫码，进度和二维码交给通用流程回传。

        MK_FAKE_AUTOLOGIN 打开时替人点「模拟扫码」：等页面先被看过一轮（二维码已经回传）再点。
        """
        rounds = 0

        async def logged_in() -> bool:
            nonlocal rounds
            if await ready():
                return True
            rounds += 1
            if _auto_login() and rounds == 2:
                await self._auto_scan(ctx)
            return False

        await qr_login(ctx, logged_in=logged_in, timeout_s=deadline - time.monotonic(), surface=surface, url=url)

    async def _auto_scan(self, ctx: AdapterContext) -> None:
        button = await wait_visible(ctx, "login.scan", timeout=_cap(ctx))
        try:
            await ctx.human.click(button)
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            ctx.log.info("点击模拟扫码后页面跳转: %s", exc)

    async def _login_creator(self, ctx: AdapterContext, deadline: float) -> bool:
        """创作中心有没有登录态；被带到它自己的登录页就再扫一次。登不上不算整个登录失败。"""
        try:
            await goto(ctx, _join("/creator"), allow_login=True)
            if self.is_login_url(ctx.page.url):
                if deadline - time.monotonic() <= 1:
                    return False

                async def creator_ready() -> bool:
                    return await any_visible(ctx, "nav.creator")

                await self._scan_surface(ctx, "creator", None, deadline, creator_ready)
            await find_first(ctx, "nav.creator", timeout=_cap(ctx))
            return True
        except (CancelledJob, BrowserCrashed):
            raise
        except AdapterError as exc:
            ctx.log.warning("创作中心没有登上，只有社区这一面可用: %s", exc.message)
            return False

    async def _surface_ok(self, ctx: AdapterContext, path: str, key: str) -> bool:
        try:
            await goto(ctx, _join(path), allow_login=True)
        except NeedLogin:
            return False
        if self.is_login_url(ctx.page.url):
            return False
        await find_first(ctx, key, timeout=_cap(ctx))
        return True

    async def search(self, ctx: AdapterContext, keyword: str, limit: int, sort: str) -> list[Item]:
        hub = ResponseHub(ctx.page)
        try:
            query = urlencode({"q": keyword or "", "sort": sort or "general"})
            await goto(ctx, _join("/search?" + query))
            rec = await self._wait_json(
                ctx,
                hub,
                lambda item: "/api/search" in str(item.get("url") or "") and item.get("method") == "GET",
            )
            await wait_visible(ctx, "search.item", timeout=_cap(ctx))
            found = []
            cap = int(limit or 0)
            rows = (rec.get("data") or {}).get("items") or []
            for raw in rows:
                found.append(Item.from_dict(raw))
                if cap and len(found) >= cap:
                    break
            return found
        finally:
            hub.detach()

    async def fetch_comments(self, ctx: AdapterContext, item: Item, limit: int, max_age_days: int) -> list[Comment]:
        hub = ResponseHub(ctx.page)
        try:
            await goto(ctx, _item_url(item))
            await self._missing(ctx)
            cap = max(0, int(limit or 0))
            if cap == 0:
                return []
            await wait_visible(ctx, "comments.list", timeout=_cap(ctx))
            collected = []
            seen: set[str] = set()
            page_no = 1
            while page_no <= 8 and len(collected) < cap:
                rec = await self._wait_json(ctx, hub, lambda item, number=page_no: self._is_comment_page(item, number))
                for raw in (rec.get("data") or {}).get("comments") or []:
                    comment = _comment_from(raw)
                    if not comment.platform_comment_id or comment.platform_comment_id in seen:
                        continue
                    seen.add(comment.platform_comment_id)
                    if _too_old(comment, max_age_days):
                        continue
                    collected.append(comment)
                    if len(collected) >= cap:
                        break
                has_more = bool((rec.get("data") or {}).get("has_more"))
                if len(collected) >= cap or not has_more:
                    break
                more = await wait_visible(ctx, "comments.more", timeout=_cap(ctx))
                page_no += 1
                await ctx.human.click(more)
            return collected
        finally:
            hub.detach()

    async def reply_comment(self, ctx: AdapterContext, item: Item, comment: Comment, text: str, images=None) -> SendResult:
        hub = ResponseHub(ctx.page)
        try:
            await goto(ctx, _item_url(item))
            await self._missing(ctx)
            root = await self._reveal(ctx, hub, comment.platform_comment_id)
            opener = root.locator(ctx.selectors.sel("comment.reply")).first
            await ctx.human.click(opener)
            field = root.locator(ctx.selectors.sel("reply.input")).first
            submit = root.locator(ctx.selectors.sel("reply.submit")).first
            await self._attach_comment_images(ctx, images or (), prefix="reply", root=root)
            await self._type_and_send(ctx, hub, field, submit, "reply.input", "reply.submit", text, has_images=bool(images))
            return await self._confirm(ctx, hub, text or "[图片]")
        finally:
            hub.detach()

    async def comment(self, ctx: AdapterContext, item: Item, text: str, images=None) -> SendResult:
        hub = ResponseHub(ctx.page)
        try:
            await goto(ctx, _item_url(item))
            await self._missing(ctx)
            return await self._comment_here(ctx, hub, text, images=images)
        finally:
            hub.detach()

    async def _comment_here(self, ctx: AdapterContext, hub: ResponseHub, text: str, *, images=None) -> SendResult:
        """在已经打开的帖子页上发一条评论。"""
        field = await wait_visible(ctx, "comment.input", timeout=_cap(ctx))
        submit = await wait_visible(ctx, "comment.submit", timeout=_cap(ctx))
        await self._attach_comment_images(ctx, images or (), prefix="comment")
        await self._type_and_send(ctx, hub, field, submit, "comment.input", "comment.submit", text, has_images=bool(images))
        return await self._confirm(ctx, hub, text or "[图片]")

    async def _attach_comment_images(self, ctx: AdapterContext, images, *, prefix: str, root: Any = None) -> None:
        paths = [str(getattr(ref, "path", "") or "") for ref in images]
        if not paths:
            return
        key = f"{prefix}.image_input"
        scope = root if root is not None else ctx.page
        locator = scope.locator(ctx.selectors.sel(key)).first
        if await locator.count() == 0 and prefix != "comment":
            locator = ctx.page.locator(ctx.selectors.sel("comment.image_input")).first
        if await locator.count() == 0:
            raise SelectorBroken(key, f"页面上没有 {key}")
        await locator.set_input_files(paths)
        await asyncio.sleep(0.05)

    async def like(self, ctx: AdapterContext, item: Item) -> SendResult:
        return await self._toggle_post(ctx, item, "like")

    async def favorite(self, ctx: AdapterContext, item: Item) -> SendResult:
        return await self._toggle_post(ctx, item, "favorite")

    async def follow(self, ctx: AdapterContext, user: UserRef, item: Item | None) -> SendResult:
        """关注一个人。带着他的帖子来的就在帖子页上关注作者，否则去他的主页。"""
        hub = ResponseHub(ctx.page)
        try:
            on_post = item is not None and bool(item.url or item.platform_item_id)
            if on_post and (not user.platform_uid or item.author_uid == user.platform_uid):
                await self._open_item(ctx, item)
                return await self._press(ctx, hub, *POST_TOGGLES["follow"])
            if not user.platform_uid:
                raise AdapterError("internal", "关注任务的数据不完整：不知道要关注谁")
            await goto(ctx, _join("/user/" + quote(user.platform_uid, safe="")))
            return await self._press(ctx, hub, "user.follow", "user.following", "/follow")
        finally:
            hub.detach()

    async def browse(self, ctx: AdapterContext, topics: list[str], minutes: int, budget: dict, judge: Any) -> BrowseResult:
        """按话题刷推荐流：一屏一屏地看，每屏把内容交给控制面判断，照返回的动作清单去点赞、收藏、关注、评论。

        话题轮着看，每个话题连着看几屏；没有话题就看不分话题的推荐。时长、预算、问几次都由 BrowseRun 管。
        途中出现验证码、登录失效、「操作频繁」就立刻停下，已经做的照常上报。
        """
        run = BrowseRun(ctx, topics, minutes, budget, judge)
        lanes = run.topics or [""]
        # 每个话题已经看到第几批。
        batches = dict.fromkeys(lanes, 0)
        hub = ResponseHub(ctx.page)
        turn = 0
        try:
            while not run.expired():
                topic = lanes[turn % len(lanes)]
                turn += 1
                await self._browse_topic(ctx, run, hub, topic, batches)
        finally:
            hub.detach()
        return run.finish()

    async def _browse_topic(self, ctx: AdapterContext, run: BrowseRun, hub: ResponseHub, topic: str, batches: dict) -> None:
        """在一个话题的推荐流里连着看几屏。做过动作之后人已经在帖子页上，下一屏要重新打开推荐流。"""
        on_feed = False
        for _ in range(SCREENS_PER_VISIT):
            if run.expired():
                return
            number = batches[topic] + 1
            hub.records.clear()
            more = await first_visible(ctx, "feed.more") if on_feed else None
            if more is not None:
                await ctx.human.click(more)
            else:
                await goto(ctx, _join("/feed?" + urlencode({"topic": topic, "page": number})))
            on_feed = True
            items = await self._feed_batch(ctx, hub, topic, number)
            if not items:
                # 这个话题看到底了，下次从头看。
                batches[topic] = 0
                await run.dwell(1, 2)
                return
            batches[topic] = number
            await find_first(ctx, "feed.item", timeout=_cap(ctx))
            run.seen(len(items))
            await ctx.human.scroll(600)
            await run.dwell()
            for plan in await run.ask([_card(item) for item in items]):
                if run.expired():
                    break
                await self._browse_act(ctx, run, hub, items[plan["index"]], plan)
                on_feed = False

    async def _feed_batch(self, ctx: AdapterContext, hub: ResponseHub, topic: str, number: int) -> list[Item]:
        """等推荐流页面自己把这一批内容要回来。等的时候盯着拦截：验证码一出现就停。"""
        deadline = time.monotonic() + min(12.0, max(0.5, ctx.remaining()))
        while True:
            await ensure_safe(ctx)
            rec = hub.find(lambda item: _is_feed(item, topic, number))
            if rec is not None:
                break
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭")
            if time.monotonic() >= deadline:
                raise AdapterError("timeout", "没有等到页面自己的接口响应")
            await asyncio.sleep(0.1)
        data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
        status = int(rec.get("status") or 0)
        if status != 200:
            # 页面拿到拒绝之后才把验证码遮罩画出来，稍等一下让拦截检查看见它。
            until = time.monotonic() + 2.0
            while time.monotonic() < until:
                await ensure_safe(ctx)
                await asyncio.sleep(0.1)
            failure = _publish_failure(status, str(data.get("error") or ""))
            raise failure or AdapterError("network", "推荐内容没有加载出来")
        return [Item.from_dict(raw) for raw in data.get("items") or [] if isinstance(raw, dict)]

    async def _browse_act(self, ctx: AdapterContext, run: BrowseRun, hub: ResponseHub, item: Item, plan: dict) -> None:
        """浏览中对一条内容做一个动作：点开帖子，看一会儿，再动手。记账、截图、出错后停不停都交给 run.act。"""
        action = plan["action"]
        if action == "follow":
            target = BrowseTarget(kind="user", author=item.author_name, url=_join("/user/" + quote(item.author_uid, safe="")))
        else:
            target = BrowseTarget(kind="post", title=item.title, author=item.author_name, url=_item_url(item))

        async def do() -> SendResult:
            hub.records.clear()
            await self._open_item(ctx, item)
            await run.dwell(2, 4)
            if action == "comment":
                return await self._comment_here(ctx, hub, plan["text"])
            return await self._press(ctx, hub, *POST_TOGGLES[action])

        await run.act(action, target, plan["reason"], do, text=plan["text"])

    async def _toggle_post(self, ctx: AdapterContext, item: Item, action: str) -> SendResult:
        hub = ResponseHub(ctx.page)
        try:
            await self._open_item(ctx, item)
            return await self._press(ctx, hub, *POST_TOGGLES[action])
        finally:
            hub.detach()

    async def _open_item(self, ctx: AdapterContext, item: Item) -> None:
        """打开帖子页。哪怕已经停在这一页也重新打开：留在页面上的旧提示、旧遮罩会被当成这一次的结果。"""
        await goto(ctx, _item_url(item))
        await self._missing(ctx)

    async def _press(self, ctx: AdapterContext, hub: ResponseHub, button_key: str, on_key: str, suffix: str) -> SendResult:
        """点一个「点赞 / 收藏 / 关注」按钮，并确认它变成了「已…」。

        按钮点一下是打开、再点一下是取消，所以已经是「已…」的时候不能点，直接算成功。
        """
        button = await find_first(ctx, button_key, timeout=_cap(ctx))
        if await any_visible(ctx, on_key):
            ctx.log.info("%s 已经是打开的状态，不再点", button_key)
            return SendResult(state="sent")
        await ensure_safe(ctx)
        ctx.raise_if_cancelled()
        ctx.mark_submitted()
        await ctx.human.click(button)
        return await self._confirm_toggle(ctx, hub, on_key, suffix)

    async def _confirm_toggle(self, ctx: AdapterContext, hub: ResponseHub, on_key: str, suffix: str) -> SendResult:
        """点了之后的正向确认：按钮变成「已…」才算成功；页面自己的请求或页面提示明确失败算失败；都没有是 uncertain。"""
        deadline = time.monotonic() + min(TOGGLE_CONFIRM_S, max(0.8, ctx.remaining()))
        while time.monotonic() < deadline:
            if await any_visible(ctx, on_key):
                return SendResult(state="sent")
            rec = hub.find(lambda item: _is_toggle(item, suffix))
            if rec is not None:
                data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
                failure = _publish_failure(int(rec.get("status") or 0), str(data.get("error") or ""))
                if failure is not None:
                    raise failure
            failure = await self._page_failure(ctx)
            if failure is not None:
                raise failure
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭")
            await asyncio.sleep(0.1)
        return SendResult(state="uncertain", error_code="timeout", error=TOGGLE_UNCONFIRMED)

    async def send_dm(self, ctx: AdapterContext, user: UserRef, text: str, item: Item | None) -> SendResult:
        del item
        hub = ResponseHub(ctx.page)
        try:
            await goto(ctx, _join("/dm/" + quote(user.platform_uid, safe="")))
            field = await wait_visible(ctx, "dm.input", timeout=_cap(ctx))
            submit = await wait_visible(ctx, "dm.submit", timeout=_cap(ctx))
            await self._type_and_send(ctx, hub, field, submit, "dm.input", "dm.submit", text)
            return await self._confirm(ctx, hub, text)
        finally:
            hub.detach()

    async def sync_inbox(self, ctx: AdapterContext, since: datetime, kinds: list[str]) -> list[Thread]:
        wanted = []
        for kind in kinds or ["dm", "comment"]:
            if kind not in wanted and kind in {"dm", "comment"}:
                wanted.append(kind)
        threads: list[Thread] = []
        if "dm" in wanted:
            threads.extend(await self._pull(ctx, "/inbox", "/api/inbox"))
        if "comment" in wanted:
            threads.extend(await self._pull(ctx, "/notifications", "/api/notifications"))
        return _filter_since(threads, since)

    async def publish(self, ctx: AdapterContext, post: PublishPost) -> SendResult:
        """发布图文或视频。

        打开发布页（导航后做拦截检查）→ 填标题、正文、话题 → 用文件选择框选文件 → 等上传完成
        → 需要时勾选「内容由 AI 生成」→ 截图 → mark_submitted() → 点发布 → 正向确认。
        点发布之前出的任何问题都是 failed；之后只有平台明确拒绝才是 failed，确认不了是 uncertain。
        """
        media = post.media()
        if not media:
            raise AdapterError("internal", "这条内容没有可以上传的图片或视频")
        hub = ResponseHub(ctx.page)
        try:
            await goto(ctx, _join("/publish"))
            title = await wait_visible(ctx, "publish.title", timeout=_cap(ctx))
            await ctx.human.type_text(title, post.title)
            if post.body:
                body = await wait_visible(ctx, "publish.body", timeout=_cap(ctx))
                await ctx.human.type_text(body, post.body)
            tags_text = _tags_text(post.hashtags)
            if tags_text:
                tags = await wait_visible(ctx, "publish.tags", timeout=_cap(ctx))
                await ctx.human.type_text(tags, tags_text)
            await self._choose_files(ctx, "publish.files", [ref.path for ref in media])
            if post.cover is not None:
                await self._choose_files(ctx, "publish.cover", [post.cover.path])
            submit = await self._wait_uploaded(ctx, len(media))
            if post.declare_ai:
                await self._declare_ai(ctx)
            # 点发布是收不回来的动作，点之前再做一次拦截检查并截图留证。
            await ensure_safe(ctx)
            await self._evidence(ctx, "publish-form")
            ctx.raise_if_cancelled()
            ctx.mark_submitted()
            await ctx.human.click(submit)
            return await self._confirm_publish(ctx, hub, post)
        finally:
            hub.detach()

    async def _profile(self, ctx: AdapterContext) -> Profile:
        nick = await wait_visible(ctx, "nav.nickname", timeout=_cap(ctx))
        uid = await safe_text(ctx.page.locator(ctx.selectors.sel("nav.uid")).first)
        avatar = None
        try:
            avatar = await ctx.page.locator(ctx.selectors.sel("nav.avatar")).first.get_attribute("src")
        except Exception:
            avatar = None
        if avatar and avatar.startswith("/"):
            avatar = site_url() + avatar
        return Profile(platform_uid=uid, nickname=await safe_text(nick), avatar_url=avatar or None)

    async def _missing(self, ctx: AdapterContext) -> None:
        try:
            selector = ctx.selectors.sel("post.missing")
        except SelectorBroken:
            return
        if await is_visible(ctx.page, selector):
            raise TargetGone("内容不存在或已删除")

    def _is_comment_page(self, rec: dict, number: int) -> bool:
        if rec.get("method") != "GET":
            return False
        url = str(rec.get("url") or "")
        if "/comments" not in url:
            return False
        return _query_value(url, "page") == str(number)

    async def _wait_json(self, ctx: AdapterContext, hub: ResponseHub, predicate: Any) -> dict:
        timeout = min(12.0, max(0.5, ctx.remaining()))
        try:
            return await hub.wait(predicate, timeout)
        except TimeoutError as exc:
            raise AdapterError("timeout", "没有等到页面自己的接口响应") from exc

    async def _reveal(self, ctx: AdapterContext, hub: ResponseHub, comment_id: str):
        page_no = 1
        while page_no <= 6:
            await self._wait_json(ctx, hub, lambda item, number=page_no: self._is_comment_page(item, number))
            root = _root(ctx.page, comment_id)
            if await root.count() > 0:
                return root
            if not await is_visible(ctx.page, ctx.selectors.sel("comments.more")):
                break
            more = await wait_visible(ctx, "comments.more", timeout=_cap(ctx))
            page_no += 1
            await ctx.human.click(more)
        raise TargetGone("找不到要回复的评论")

    async def _type_and_send(
        self,
        ctx: AdapterContext,
        hub: ResponseHub,
        field: Any,
        submit: Any,
        field_key: str,
        button_key: str,
        text: str,
        *,
        has_images: bool = False,
    ) -> None:
        del hub
        try:
            await field.wait_for(state="visible", timeout=int(_cap(ctx) * 1000))
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            raise SelectorBroken(field_key, f"找不到输入框 {field_key}") from exc
        body = str(text or "").strip()
        if not body and not has_images:
            raise AdapterError("internal", "要发的内容是空的")
        if body:
            await ctx.human.type_text(field, body)
        await wait_enabled(ctx, submit, button_key)
        ctx.mark_submitted()
        await ctx.human.click(submit)

    async def _confirm(self, ctx: AdapterContext, hub: ResponseHub, text: str) -> SendResult:
        timeout = min(6.0, max(0.8, ctx.remaining()))
        try:
            rec = await hub.wait(_is_submit, timeout)
        except TimeoutError:
            rec = None
        if rec is None:
            if await self._poll_text(ctx, text, 2.0):
                return SendResult(state="sent")
            return SendResult(state="uncertain", error="发送后没有得到确认")
        data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
        status = int(rec.get("status") or 0)
        message = str(data.get("error") or "")
        if status == 401:
            raise NeedLogin(message or "登录已失效")
        if status == 429 or "频繁" in message:
            raise RateLimited(message or "操作太频繁")
        if "验证码" in message:
            raise CaptchaRequired(message)
        if "限制" in message:
            raise AccountRestricted(message)
        if "关闭" in message:
            raise NotAllowed(message)
        if "不存在" in message or "已删除" in message:
            raise TargetGone(message or "内容不存在或已删除")
        if status >= 400 or message:
            code = _error_code(message)
            if code == "target_gone":
                raise TargetGone(message or "内容不存在或已删除")
            if code == "not_allowed":
                raise NotAllowed(message or "对方关闭了评论或私信")
            if code == "account_restricted":
                raise AccountRestricted(message or "账号被限制")
            raise Rejected(message or "平台拒绝了这条内容")
        if data.get("ok") and data.get("id"):
            if await self._poll_text(ctx, text, 3.0):
                return SendResult(state="sent", platform_ref=str(data.get("id")))
            key = "dm.mine" if "/messages" in str(rec.get("url") or "") else "comment.mine"
            raise SelectorBroken(key, f"发送后找不到确认元素 {key}")
        if await self._poll_text(ctx, text, 1.0):
            return SendResult(state="sent", platform_ref=str(data.get("id") or "") or None)
        return SendResult(state="uncertain", error="发送后页面没有出现刚发的内容")

    async def _poll_text(self, ctx: AdapterContext, text: str, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if await self._seen(ctx, text):
                return True
            await asyncio.sleep(0.1)
        return False

    async def _seen(self, ctx: AdapterContext, text: str) -> bool:
        for key in ("comment.mine", "dm.mine"):
            try:
                selector = ctx.selectors.sel(key)
            except SelectorBroken:
                continue
            locator = ctx.page.locator(selector)
            try:
                count = await locator.count()
            except Exception:
                continue
            index = 0
            while index < count:
                if text and text in await safe_text(locator.nth(index)):
                    return True
                index += 1
        return False

    async def _pull(self, ctx: AdapterContext, path: str, api: str) -> list[Thread]:
        hub = ResponseHub(ctx.page)
        try:
            await goto(ctx, _join(path))
            rec = await self._wait_json(
                ctx,
                hub,
                lambda item, needle=api: needle in str(item.get("url") or "") and item.get("method") == "GET",
            )
            threads = []
            for raw in (rec.get("data") or {}).get("threads") or []:
                threads.append(Thread.from_dict(raw))
            return threads
        finally:
            hub.detach()

    async def _choose_files(self, ctx: AdapterContext, key: str, paths: list[str]) -> None:
        """用页面上的文件选择框选文件。

        真实平台的文件框常常是隐藏的，所以只等它出现在页面里，不要求看得见。
        传的是本机路径，浏览器自己去读文件，大视频不会经过执行端的内存。
        """
        for path in paths:
            if not path or not Path(path).is_file():
                raise AdapterError("internal", "素材文件不在本机，无法上传")
        ctx.raise_if_cancelled()
        locator = ctx.page.locator(ctx.selectors.sel(key)).first
        try:
            await locator.wait_for(state="attached", timeout=int(_cap(ctx) * 1000))
            await locator.set_input_files(paths)
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            raise SelectorBroken(key, f"无法在 {key} 里选择文件") from exc

    async def _wait_uploaded(self, ctx: AdapterContext, expected: int) -> Any:
        """等页面把文件传完、发布按钮可以点了，返回发布按钮。

        真实平台传大视频要几分钟，所以按任务剩余时间等，期间响应取消。
        页面提示上传失败按平台拒绝处理；这时还没点发布，内容肯定没发出去。
        """
        submit = await wait_visible(ctx, "publish.submit", timeout=_cap(ctx))
        await wait_for_state(
            ctx,
            "publish.upload_done",
            fail_keys=("publish.upload_error",),
            busy_keys=("publish.uploading",),
            timeout=UPLOAD_WAIT_S,
            silent_s=UPLOAD_SILENT_S,
            what="素材上传",
        )
        await wait_enabled(ctx, submit, "publish.submit")
        # 平台有时会悄悄丢掉不认的文件，核对一下页面收下的个数。
        accepted = await ctx.page.locator(ctx.selectors.sel("publish.file_item")).count()
        if accepted != expected:
            raise Rejected(f"选了 {expected} 个文件，页面只收下 {accepted} 个")
        return submit

    async def _declare_ai(self, ctx: AdapterContext) -> None:
        """勾选「内容由 AI 生成」。找不到这个选项只记日志，不算失败（契约第 18 节）。"""
        try:
            selector = ctx.selectors.sel("publish.declare_ai")
        except SelectorBroken:
            ctx.log.warning("没有配置「内容由 AI 生成」选项的选择器，跳过声明继续发布")
            return
        box = ctx.page.locator(selector).first
        try:
            await box.wait_for(state="visible", timeout=2000)
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            ctx.log.warning("发布页上没有找到「内容由 AI 生成」选项，跳过声明继续发布")
            return
        try:
            if await box.is_checked():
                return
            await ctx.human.click(box)
            if not await box.is_checked():
                await box.check(timeout=2000)
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            ctx.log.warning("勾选「内容由 AI 生成」没有成功，继续发布: %s", exc)

    async def _evidence(self, ctx: AdapterContext, name: str) -> None:
        """点发布之前把填好的页面截下来。截图失败只记日志，不拦着发布。"""
        try:
            await ctx.shot(name)
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            ctx.log.warning("发布前截图失败: %s", exc)

    def _published(self, post_id: str) -> SendResult:
        return SendResult(state="sent", platform_ref=post_id, url=_join("/post/" + quote(post_id, safe="")))

    async def _landed(self, ctx: AdapterContext, title: str) -> str | None:
        """是不是已经跳到了帖子页、而且页面上就是这个标题。是的话返回帖子编号。"""
        path = urlsplit(ctx.page.url).path
        if not title or not path.startswith("/post/"):
            return None
        try:
            selector = ctx.selectors.sel("post.title")
        except SelectorBroken:
            return None
        if await _quick_text(ctx.page.locator(selector).first) != title.strip():
            return None
        return unquote(path[len("/post/"):]) or None

    async def _wait_landed(self, ctx: AdapterContext, title: str, seconds: float) -> str | None:
        deadline = time.monotonic() + min(seconds, max(0.3, ctx.remaining()))
        while time.monotonic() < deadline:
            landed = await self._landed(ctx, title)
            if landed:
                return landed
            await asyncio.sleep(0.15)
        return None

    async def _page_failure(self, ctx: AdapterContext) -> AdapterError | None:
        """页面上有没有明确的失败提示（频繁操作、发布失败）。"""
        for key, status in (("toast.rate", 429), ("toast.error", 400)):
            try:
                selector = ctx.selectors.sel(key)
            except SelectorBroken:
                continue
            if await is_visible(ctx.page, selector):
                return _publish_failure(status, await _quick_text(ctx.page.locator(selector).first))
        return None

    async def _confirm_publish(self, ctx: AdapterContext, hub: ResponseHub, post: PublishPost) -> SendResult:
        """点发布之后的正向确认。

        算发出：页面自己的提交请求返回成功并带帖子编号，或者已经跳到帖子页并且页面上就是这个标题。
        算失败：接口或页面给了明确的失败提示。到时限两样都没有：uncertain，交给人核对。
        """
        deadline = time.monotonic() + min(PUBLISH_CONFIRM_S, max(0.8, ctx.remaining()))
        while time.monotonic() < deadline:
            rec = hub.find(_is_publish)
            if rec is not None:
                return await self._publish_outcome(ctx, rec, post)
            landed = await self._landed(ctx, post.title)
            if landed:
                return self._published(landed)
            failure = await self._page_failure(ctx)
            if failure is not None:
                raise failure
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭")
            await asyncio.sleep(0.15)
        return SendResult(state="uncertain", error_code="timeout", error=f"发布后没有得到确认，{UNCONFIRMED}")

    async def _publish_outcome(self, ctx: AdapterContext, rec: dict, post: PublishPost) -> SendResult:
        """按页面自己那次提交请求的响应判定结果。"""
        data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
        failure = _publish_failure(int(rec.get("status") or 0), str(data.get("error") or ""))
        if failure is not None:
            raise failure
        post_id = str(data.get("id") or "")
        if data.get("ok") and post_id:
            # 提交请求已经明确成功。再等一下跳转，让最后那张截图拍到帖子页；等不到也算发出。
            if not await self._wait_landed(ctx, post.title, 6.0):
                ctx.log.info("发布接口已返回成功，但没有等到帖子页")
            return self._published(post_id)
        # 接口说成功却没有给帖子编号：只能看页面有没有跳到帖子页。
        landed = await self._wait_landed(ctx, post.title, 3.0)
        if landed:
            return self._published(landed)
        return SendResult(state="uncertain", error_code="timeout", error=f"发布后页面没有变化，{UNCONFIRMED}")


def _filter_since(threads: list[Thread], since: datetime) -> list[Thread]:
    kept = []
    for thread in threads:
        messages = []
        for message in thread.messages:
            if not message.sent_at:
                messages.append(message)
                continue
            try:
                moment = parse_iso(message.sent_at)
            except ValueError:
                messages.append(message)
                continue
            if moment >= since:
                messages.append(message)
        if not messages:
            continue
        thread.messages = messages
        kept.append(thread)
    return kept


ADAPTER = FakeAdapter()
