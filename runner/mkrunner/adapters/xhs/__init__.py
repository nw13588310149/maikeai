"""小红书适配器（平台代码 xhs）。创作服务平台用来发布，网页版用来浏览、搜索、评论和互动。

只操作页面、读取页面自己发出的接口响应：不实现、不调用任何签名算法，不自己构造请求，不改浏览器指纹，
遇到验证码和滑块就停下交给人（契约第 23.1 节）。选择器全部在 selectors.json，都是没有用真实账号校准过的初稿；
平台开关默认关闭，校准通过之前不对商家开放（契约第 23.5 节，校准记录见 docs/适配器验证记录.md）。

登录流程参考 xiaohongshu-mcp（https://github.com/xpzouying/xiaohongshu-mcp，提交 795641f9ef051d8514b0ded54caf5a1658ce01b2，
Apache-2.0，Copyright xpzouying）login.go 和 social-auto-upload（https://github.com/dreammis/social-auto-upload，
提交 ea113097bd14956975129f0008ecccd221d02218，MIT，Copyright (c) 2023 dreammis）uploader/xiaohongshu_uploader/main.py 里
「创作平台默认是短信登录，要先切到扫码」的做法。本文件有修改：用 Python 重写，二维码只截元素、经通用流程回传，不落盘。
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any

from mkrunner.adapters.base import (
    AdapterContext,
    AdapterError,
    BrowserCrashed,
    CancelledJob,
    CaptchaRequired,
    NeedLogin,
    PlatformAdapter,
    ProbePage,
    ResponseHub,
    any_visible,
    find_first,
    first_visible,
    goto,
    login_verify_shown,
    page_closed,
    qr_login,
    quick_text,
)
from mkrunner.adapters.xhs import engage, parse, publish, read, urls
from mkrunner.adapters.xhs.common import cap, wait_api, wait_either
from mkrunner.types import BrowseResult, Comment, Item, Profile, PublishPost, SendResult, Thread, UserRef

HERE = Path(__file__).resolve().parent

# 两个面都要扫码时，先扫的创作面最多占用剩余登录时间的这么多，给浏览面留出时间。
CREATOR_SHARE = 0.6
# 检查一个面有没有登录态时，最多等页面这么久。
SURFACE_CHECK_S = 10.0
# 录入登录结果时等页面自己要回「当前用户」最多这么久。
ME_WAIT_S = 3.0
# probe 时用来找笔记的搜索词（只看页面结构，不做任何操作）。
PROBE_KEYWORD = "咖啡"
# 二维码传不到网页上时，按面告诉商家在电脑上怎么扫（创作平台默认是手机号登录，要先切到扫码）。
QR_HINTS = {
    "creator": "小红书创作平台默认是手机号登录。请到装了脉客助手的电脑上，在弹出的登录窗口里点登录框右上角的二维码小图标切到扫码，"
    "或者直接用手机号和验证码登录。",
    "web": "请到装了脉客助手的电脑上，在弹出的小红书网页里点左侧的「登录」，用小红书扫弹出的码，或者用手机号和验证码登录。",
}


async def _probe_search_filter(ctx: AdapterContext) -> None:
    """probe 用：把鼠标移到「筛选」上，「最新」才会出现。"""
    trigger = await find_first(ctx, "search.filter", timeout=8)
    await trigger.hover(timeout=3000)


async def _probe_open_note(ctx: AdapterContext) -> None:
    """probe 用：从搜索结果点进第一条笔记，再点开第一条评论的「回复」，回复框的键才看得见。只看不发。"""
    link = await find_first(ctx, "search.link", timeout=10)
    await ctx.human.click(link)
    first = await find_first(ctx, "comments.item", timeout=10)
    for selector in ctx.selectors.candidates("comment.reply"):
        opener = first.locator(selector).first
        if await opener.count() > 0:
            await ctx.human.click(opener)
            return


async def _probe_open_author(ctx: AdapterContext) -> None:
    """probe 用：从搜索结果点进第一条笔记，再点作者进他的主页。"""
    link = await find_first(ctx, "search.link", timeout=10)
    await ctx.human.click(link)
    author = await find_first(ctx, "post.author", timeout=10)
    await ctx.human.click(author)
    await find_first(ctx, "user.name", timeout=10)


class XhsAdapter(PlatformAdapter):
    platform = "xhs"
    # 小红书不声明私信（dm）：和后端一致，平台本身也不支持对陌生人发起私信。
    capabilities = frozenset({
        "search",
        "user_posts",
        "comments",
        "reply",
        "comment",
        "inbox",
        "publish",
        "browse",
        "like",
        "favorite",
        "follow",
    })
    selectors_file = HERE / "selectors.json"

    def is_login_url(self, url: str) -> bool:
        return urls.is_login_url(url)

    def probe_pages(self) -> list[ProbePage]:
        """校准时逐页核对的键（契约第 23.6 节）。

        登录相关的键只有没登录的账号才看得见，所以在这里都算可选；校准时另用一个没登录的配置目录跑一次（见验证记录）。
        发布页上的标题、正文、发布按钮要先传了文件才出现，由 debug publish --dry-run 核对。
        """
        login_keys = ("login.qr", "login.scanned", "login.refresh", "login.to_qr", "login.form", "login.wall", "login.modal", "nav.login")
        quiet = ("captcha.mask", "toast.rate", "toast.restricted", "toast.error")
        publish_later = (
            "publish.files_image",
            "publish.files_video",
            "publish.file_item",
            "publish.uploading",
            "publish.upload_done",
            "publish.upload_error",
            "publish.title",
            "publish.body",
            "publish.topic_item",
            "publish.topic_name",
            "publish.declare_open",
            "publish.declare_ai",
            "publish.declare_done",
            "publish.title_over",
            "publish.body_over",
            "publish.cover_open",
            "publish.cover_tab",
            "publish.cover_input",
            "publish.cover_confirm",
            "publish.guide_close",
            "publish.submit",
            "publish.success",
        )
        note_states = (
            "post.missing",
            "post.liked",
            "post.favorited",
            "post.follow",
            "post.following",
            "comments.by_id",
            "comments.end",
            "comments.empty",
            "comments.expand",
            "comment.open",
            "comment.mine",
            "comment.image",
            "reply.image",
            "comment.image_input",
            "comment.image_preview",
            "reply.image_input",
            "reply.image_preview",
        )
        search_url = urls.search(PROBE_KEYWORD)
        return [
            ProbePage("creator-login", urls.creator(urls.CREATOR_LOGIN_PATH), ("login",), surface="creator", optional=login_keys),
            ProbePage("creator-publish", urls.publish(), ("nav.creator", "nav.creator_name", "publish"), surface="creator",
                      optional=("nav.creator_name",) + publish_later),
            ProbePage("web-home", urls.home(), ("nav.profile", "nav.login", "feed", "captcha", "toast", "login"),
                      optional=quiet + login_keys + ("feed.end",)),
            ProbePage("search", search_url, ("search",), prepare=_probe_search_filter),
            ProbePage("note", search_url, ("post", "comments", "comment", "reply"), optional=note_states, prepare=_probe_open_note),
            ProbePage("user", search_url, ("user",), optional=("user.follow", "user.following"), prepare=_probe_open_author),
            ProbePage("notification", urls.notifications(), ("inbox",), optional=("inbox.item", "inbox.tab_comment_active")),
        ]

    # ---------- 登录 ----------

    async def login(self, ctx: AdapterContext, timeout_s: int) -> Profile:
        """先登创作面（发布用），再登浏览面（网页版）。已经有登录态的面不再扫码。只登上一个面也算登录成功。"""
        deadline = time.monotonic() + max(1, int(timeout_s))
        # 按账号的用途只登要用的面（契约第 30.1 节）：运营号登创作面，获客号、养号登网页版；没指定就两个面都登。
        want_creator, want_web = ctx.wants("creator"), ctx.wants("web")
        creator = await self._creator_ok(ctx) if want_creator else False
        web = await self._web_ok(ctx) if want_web else False
        if want_creator and not creator:
            ctx.note("打开小红书创作服务平台，等待扫码")
            share = deadline if (web or not want_web) else time.monotonic() + (deadline - time.monotonic()) * CREATOR_SHARE
            creator = await self._scan(ctx, "creator", share)
            if creator and want_web and not web:
                # 创作平台登上之后，网页版有时直接就是登录状态。
                web = await self._web_ok(ctx)
        if want_web and not web:
            ctx.note("打开小红书网页版，等待扫码")
            web = await self._scan(ctx, "web", deadline)
        if not creator and not web:
            raise AdapterError("timeout", "等待扫码登录超时，两个码都没有扫")
        return await self._profile(ctx, creator=creator, web=web)

    async def _scan(self, ctx: AdapterContext, surface: str, until: float) -> bool:
        """在一个面的登录页上等扫码。超时只算这个面没登上，不算整个登录失败。"""
        left = until - time.monotonic()
        if left <= 1:
            return False
        if surface == "creator":
            url = urls.creator(urls.CREATOR_LOGIN_PATH)

            async def ready() -> bool:
                return not page_closed(ctx.page) and urls.on_creator(ctx.page.url) and not urls.is_login_url(ctx.page.url)
        else:
            url = urls.home()

            async def ready() -> bool:
                return await any_visible(ctx, "nav.profile") and not await any_visible(ctx, "login.modal")
        try:
            await qr_login(
                ctx,
                logged_in=ready,
                timeout_s=left,
                surface=surface,
                url=url,
                opener=None if surface == "creator" else (lambda: self._open_web_login(ctx)),
                hint=QR_HINTS[surface],
            )
        except AdapterError as exc:
            if exc.code != "timeout":
                raise
            ctx.log.warning("%s 这一面在时限内没有扫码", "创作服务平台" if surface == "creator" else "网页版")
            return False
        if surface == "web":
            return True
        if await any_visible(ctx, "nav.creator"):
            return True
        return await self._creator_ok(ctx)

    async def _open_web_login(self, ctx: AdapterContext) -> bool:
        """网页版的扫码框没自己弹出来时，点侧边栏的「登录」把它打开。已经弹着就不点。"""
        if await any_visible(ctx, "login.modal"):
            return False
        button = await first_visible(ctx, "nav.login")
        if button is None:
            return False
        try:
            await ctx.human.click(button)
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            return False
        return True

    async def _creator_ok(self, ctx: AdapterContext) -> bool:
        """创作面有没有登录态：打开发布页，没被带到登录页并且看得见上传区。"""
        try:
            await goto(ctx, urls.publish(), allow_login=True)
        except NeedLogin:
            return False
        if urls.is_login_url(ctx.page.url):
            return False
        try:
            found = await wait_either(ctx, ("nav.creator", "login.qr", "login.form", "login.to_qr"), SURFACE_CHECK_S, surface="creator",
                                      broken="nav.creator")
        except NeedLogin:
            return False
        return found == "nav.creator" and not urls.is_login_url(ctx.page.url)

    async def _web_ok(self, ctx: AdapterContext) -> bool:
        """浏览面有没有登录态：打开首页，侧边栏有「我」的主页入口并且没有弹出登录框。"""
        try:
            await goto(ctx, urls.home(), allow_login=True)
        except NeedLogin:
            return False
        if urls.is_login_url(ctx.page.url):
            return False
        deadline = time.monotonic() + cap(ctx, SURFACE_CHECK_S)
        while time.monotonic() < deadline:
            ctx.raise_if_cancelled()
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭")
            if urls.is_captcha_url(ctx.page.url) or await any_visible(ctx, "captcha.mask") or await login_verify_shown(ctx):
                async def _blocked() -> bool:
                    return (
                        urls.is_captcha_url(ctx.page.url)
                        or await any_visible(ctx, "captcha.mask")
                        or await login_verify_shown(ctx)
                    )

                if not await ctx.wait_for_human("小红书要求安全验证，请在电脑上的浏览器窗口里人工处理", _blocked):
                    raise CaptchaRequired("小红书要求安全验证，请在电脑上的浏览器窗口里人工处理")
                deadline = time.monotonic() + cap(ctx, SURFACE_CHECK_S)
                continue
            # 「我」的主页链接只有登录后才有；页面上别处的二维码图片（下载 App 之类）不能当成登录框
            if await any_visible(ctx, "nav.profile"):
                return True
            for key in ("login.modal", "login.qr", "nav.login", "login.form"):
                if await any_visible(ctx, key):
                    return False
            await ctx.page.wait_for_timeout(150)
        ctx.log.info("网页版首页上既没有「我」的入口也没有登录框，按没有登录处理")
        return False

    async def check_session(self, ctx: AdapterContext) -> Profile | None:
        """只看这个账号要用的面（没指定就两个面都看）。要用的面都没有登录态才算没登录。"""
        creator = await self._creator_ok(ctx) if ctx.wants("creator") else False
        web = await self._web_ok(ctx) if ctx.wants("web") else False
        if not creator and not web:
            return None
        return await self._profile(ctx, creator=creator, web=web)

    async def _profile(self, ctx: AdapterContext, *, creator: bool, web: bool) -> Profile:
        """读账号资料。网页版登上了就从网页版读（能拿到主页地址），否则从创作平台读。读不全不算登录失败。"""
        info: dict = {}
        if web:
            info = await self._web_me(ctx)
        if not info.get("uid") and creator:
            info = {**await self._creator_me(ctx), **{k: v for k, v in info.items() if v}}
        extra: dict = {"surfaces": {"creator": bool(creator), "web": bool(web)}}
        if info.get("uid") and web:
            extra["profile_url"] = urls.profile(info["uid"])
        if not info.get("uid"):
            ctx.log.warning("没有读到小红书账号编号，登录结果里账号编号为空")
        return Profile(
            platform_uid=str(info.get("uid") or ""),
            nickname=str(info.get("nickname") or ""),
            avatar_url=info.get("avatar") or None,
            extra=extra,
        )

    async def _web_me(self, ctx: AdapterContext) -> dict:
        """网页版：编号从侧边栏「我」的链接里取，昵称、头像取页面自己要回来的「当前用户」。"""
        hub = ResponseHub(ctx.page)
        info: dict = {}
        try:
            link = await first_visible(ctx, "nav.profile")
            if link is None:
                await goto(ctx, urls.home())
                link = await find_first(ctx, "nav.profile", timeout=cap(ctx))
                try:
                    rec = await wait_api(ctx, hub, urls.API_ME, timeout=ME_WAIT_S, check=False)
                    info.update({k: v for k, v in (parse.me(rec.get("data")) or {}).items() if v})
                except AdapterError as exc:
                    if exc.code != "timeout":
                        raise
            info["uid"] = urls.uid_from(await link.get_attribute("href") or "")
            if info.get("uid") and not info.get("nickname"):
                await goto(ctx, urls.profile(info["uid"]))
                name = await first_visible(ctx, "user.name")
                info["nickname"] = await quick_text(name) if name is not None else ""
        except (CancelledJob, BrowserCrashed):
            raise
        except AdapterError as exc:
            ctx.log.warning("网页版的账号资料没有读全: %s", exc.message)
        finally:
            hub.detach()
        return info

    async def _creator_me(self, ctx: AdapterContext) -> dict:
        hub = ResponseHub(ctx.page)
        info: dict = {}
        try:
            if urls.on_creator(ctx.page.url) and not urls.is_login_url(ctx.page.url):
                name = await first_visible(ctx, "nav.creator_name")
                if name is not None:
                    nickname = await quick_text(name)
                    if nickname:
                        info["nickname"] = nickname
                        return info
            await goto(ctx, urls.publish())
            try:
                rec = await wait_api(ctx, hub, urls.API_CREATOR_ME, surface="creator", timeout=ME_WAIT_S, check=False)
                info = parse.me(rec.get("data")) or {}
            except AdapterError as exc:
                if exc.code != "timeout":
                    raise
            if not info.get("nickname"):
                name = await first_visible(ctx, "nav.creator_name")
                if name is not None:
                    info["nickname"] = await quick_text(name)
        except (CancelledJob, BrowserCrashed):
            raise
        except AdapterError as exc:
            ctx.log.warning("创作平台的账号资料没有读全: %s", exc.message)
        finally:
            hub.detach()
        return info

    # ---------- 读 ----------

    async def search(self, ctx: AdapterContext, keyword: str, limit: int, sort: str) -> list[Item]:
        return await read.search(ctx, keyword, limit, sort)

    async def user_posts(self, ctx: AdapterContext, url: str, limit: int) -> list[Item]:
        return await read.user_posts(ctx, url, limit)

    async def fetch_comments(self, ctx: AdapterContext, item: Item, limit: int, max_age_days: int) -> list[Comment]:
        return await read.fetch_comments(ctx, item, limit, max_age_days)

    async def sync_inbox(self, ctx: AdapterContext, since: datetime, kinds: list[str]) -> list[Thread]:
        return await read.sync_inbox(ctx, since, kinds)

    # ---------- 写 ----------

    async def publish(self, ctx: AdapterContext, post: PublishPost) -> SendResult:
        return await publish.publish(ctx, post)

    async def comment(self, ctx: AdapterContext, item: Item, text: str, images=None) -> SendResult:
        return await engage.comment(ctx, item, text, images=images)

    async def reply_comment(self, ctx: AdapterContext, item: Item, comment: Comment, text: str, images=None) -> SendResult:
        return await engage.reply_comment(ctx, item, comment, text, images=images)

    async def like(self, ctx: AdapterContext, item: Item) -> SendResult:
        return await engage.toggle(ctx, item, "like")

    async def favorite(self, ctx: AdapterContext, item: Item) -> SendResult:
        return await engage.toggle(ctx, item, "favorite")

    async def follow(self, ctx: AdapterContext, user: UserRef, item: Item | None) -> SendResult:
        return await engage.follow(ctx, user, item)

    async def browse(self, ctx: AdapterContext, topics: list[str], minutes: int, budget: dict, judge: Any) -> BrowseResult:
        return await engage.browse(ctx, topics, minutes, budget, judge)


ADAPTER = XhsAdapter()
