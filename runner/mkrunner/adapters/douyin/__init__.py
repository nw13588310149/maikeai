"""抖音适配器（平台代码 douyin）。创作者中心用来发布，网页版用来搜索、读评论、评论、回复、浏览、点赞、收藏、关注。

网页版的页头、登录弹窗、搜索结果、作品页（点赞 / 评论 / 收藏那一排、评论框、评论列表）、用户主页的结构在 2026-12-04 对着真实页面
核对过一遍（只看结构，没有用真实账号点赞、评论）；创作者中心的发布页、回复框、接口返回的字段名还没有核对。
只操作页面、读取页面自己发出的接口响应；不实现、不调用任何签名算法，不自己构造请求，不改浏览器指纹；
验证码、滑块、短信验证出现就停下（CaptchaRequired），交给人处理。

来源：登录（二维码、扫码后跳转、二维码失效后刷新）的流程参考 social-auto-upload（https://github.com/dreammis/social-auto-upload，
提交 ea113097bd14956975129f0008ecccd221d02218，MIT License，Copyright (c) 2023 dreammis）uploader/douyin_uploader/main.py 的
_extract_douyin_qrcode_src、_is_douyin_login_completed、_wait_for_douyin_login，以及 dsh_douyin_tools
（https://github.com/kdcadmin/dsh_douyin_tools，提交 5c3a644d3586d81e9473b14ad76b7776d7137b93，MIT License，
Copyright (c) 2026 TiAmoSS）vendor/douyin-mcp/mcp_server.py 的 _ensure_login_panel、_login_state、_login_poll_core，按基类的
qr_login 重写，有修改（二维码只截元素、只在内存里，不落盘）。selectors.json 的候选初稿取自这两个文件里的选择器
（QR_SELS、PANEL_SELS、AVATAR_SELS、data-e2e 属性、发布页的占位文字和按钮文字），同样遵守上面两个 MIT 许可证。
没有搬私信、续火花，也没有搬任何在页面里自己 fetch 接口或调用签名的代码。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from mkrunner.adapters.base import (
    AdapterContext,
    AdapterError,
    BrowserCrashed,
    CancelledJob,
    DryRunStop,
    NeedLogin,
    PlatformAdapter,
    ProbePage,
    ResponseHub,
    any_visible,
    find_first,
    first_visible,
    goto,
    qr_login,
    quick_text,
)
from mkrunner.adapters.douyin import parse, urls
from mkrunner.adapters.douyin.common import cap, click, wait_either
from mkrunner.adapters.douyin.official_cli import (
    CliUnavailable,
    DouyinOpenCLI,
    cli_check_session,
    cli_login,
    comments_from_cli,
    items_from_cli,
    send_result_from_cli,
)
from mkrunner.adapters.douyin.engage import Engage, first_within
from mkrunner.adapters.douyin.publish import Publisher
from mkrunner.types import BrowseResult, Comment, Item, Profile, PublishPost, SendResult, UserRef

HERE = Path(__file__).resolve().parent
# probe 时用来打开搜索结果页的词。
PROBE_KEYWORD = "美食"
# 二维码传不到网页上时，按面告诉商家在电脑上怎么扫。
QR_HINTS = {
    "creator": "请到装了脉客助手的电脑上，在弹出的抖音创作者中心登录窗口里点「扫码登录」，用抖音扫那里的码，或者用手机号和验证码登录。",
    "web": "请到装了脉客助手的电脑上，在弹出的抖音网页右上角点「登录」，用抖音扫弹出的码，或者用手机号和验证码登录。",
}


async def _probe_post(ctx: AdapterContext) -> None:
    """probe 用：从搜索结果点进第一条作品，展开评论区，再点开第一条评论的回复框，这样评论、回复的键才看得见。"""
    link = await find_first(ctx, "search.link", timeout=10)
    await click(ctx, link)
    await find_first(ctx, "post.like", timeout=10)
    engage = Engage()
    await engage.open_comments(ctx)
    # 评论框平时只是一行占位文字，点一下才有可以打字的编辑框。
    box = await first_visible(ctx, "comment.box")
    if box is not None:
        await click(ctx, box)
    first = await find_first(ctx, "comments.item", timeout=10)
    opener = await first_within(ctx, first, "comment.reply")
    if opener is not None:
        await click(ctx, opener)


async def _probe_login(ctx: AdapterContext) -> None:
    """probe 用：网页版没登录时点一下页头的「登录」，让登录弹窗出来。"""
    button = await first_visible(ctx, "nav.login")
    if button is not None:
        await click(ctx, button)


class DouyinAdapter(PlatformAdapter):
    platform = "douyin"
    # 私信（dm）、收件箱（inbox）这一期不做，不声明。
    capabilities = frozenset({
        "publish",
        "search",
        "user_posts",
        "comments",
        "reply",
        "comment",
        "browse",
        "like",
        "favorite",
        "follow",
    })
    selectors_file = HERE / "selectors.json"

    def __init__(self) -> None:
        self.engage = Engage()
        self.publisher = Publisher()
        self.cli = DouyinOpenCLI()

    def is_login_url(self, url: str) -> bool:
        """只有创作者中心有独立的登录页；网页版的登录是弹窗，靠 login.panel、nav.login 识别。"""
        return urls.is_creator_login(url)

    async def _cli_or_browser(self, ctx: AdapterContext, command: tuple[str, ...], cli_call: Any, browser_call: Any) -> Any:
        """CLI 命令存在且已授权时走官方接口；其他情况回到既有网页流程。"""
        if not self.cli.enabled():
            if self.cli.forced():
                raise AdapterError("unsupported", "已要求使用抖音官方 CLI，但本机没有找到 douyin-open-cli")
            return await browser_call()
        try:
            if not await self.cli.supports(command):
                if self.cli.forced():
                    joined = " ".join(command)
                    raise AdapterError("unsupported", f"当前抖音 CLI 不支持 {joined}")
                return await browser_call()
            return await cli_call()
        except CliUnavailable:
            if self.cli.forced():
                raise AdapterError("unsupported", "本机没有找到 douyin-open-cli")
            return await browser_call()
        except AdapterError as exc:
            # auto 模式下 CLI 尚未扫码时，网页端可能已有独立登录态，继续使用网页流程。
            if not self.cli.forced() and exc.code == "need_login":
                return await browser_call()
            raise

    async def _cli_search(self, keyword: str, limit: int, sort: str) -> list[Item]:
        args = ["search", "video", "--keyword", keyword, "--count", str(max(1, min(30, limit))), "--output", "json"]
        if sort == "latest":
            args += ["--sort-type", "2"]
        elif sort in {"likes", "hot", "popular"}:
            args += ["--sort-type", "1"]
        payload = await self.cli._execute(args, timeout=30.0)
        return items_from_cli(payload.get("data"), limit)

    async def _cli_comments(self, item: Item, limit: int) -> list[Comment]:
        payload = await self.cli._execute(
            ["comment", "list", "--video-id", str(item.platform_item_id), "--page-size", str(max(1, min(100, limit))), "--output", "json"],
            timeout=30.0,
        )
        return comments_from_cli(payload.get("data"), limit)

    async def _cli_reply(self, item: Item, comment: Comment, text: str) -> SendResult:
        payload = await self.cli._execute(
            [
                "comment", "reply", "--video-id", str(item.platform_item_id),
                "--comment-id", str(comment.platform_comment_id), "--text", text, "--yes", "--output", "json",
            ],
            timeout=30.0,
        )
        return send_result_from_cli(payload.get("data"), default_ref=comment.platform_comment_id)

    async def _cli_comment(self, item: Item, text: str) -> SendResult:
        payload = await self.cli._execute(
            ["comment", "publish", "--video-id", str(item.platform_item_id), "--text", text, "--yes", "--output", "json"],
            timeout=30.0,
        )
        return send_result_from_cli(payload.get("data"), default_ref=item.platform_item_id)

    async def _cli_publish(self, ctx: AdapterContext, post: PublishPost) -> SendResult:
        media = post.media()
        if not media:
            raise AdapterError("internal", "这条内容没有可以上传的素材")
        args = ["video", "publish", "--file", media[0].path, "--title", post.title]
        if post.body or post.hashtags:
            description = post.body.strip()
            if post.hashtags:
                description = (description + " " if description else "") + " ".join("#" + tag for tag in post.hashtags)
            args += ["--description", description]
        if ctx.dry_run:
            args += ["--dry-run"]
            await self.cli._execute(args, timeout=30.0)
            raise DryRunStop()
        args += ["--yes", "--output", "json"]
        ctx.mark_submitted()
        payload = await self.cli._execute(args, timeout=900.0)
        data = payload.get("data")
        return send_result_from_cli(data, url="")

    def probe_pages(self) -> list[ProbePage]:
        # 登录页的键只有没登录时才看得见：用一个没登录过的账号标识加 --no-wait 先核对一遍（见 docs/适配器验证记录.md）。
        login_keys = ("login.qr", "login.scanned", "login.refresh", "login.to_qr", "login.form", "login.panel", "login.wall", "login.verify")
        upload_optional = ("publish.video_input", "publish.image_input")
        post_optional = (
            "post.missing",
            # 只有图文作品页才有「评论(数字)」标签
            "post.comment_tab",
            "post.liked",
            "post.favorited",
            "post.following",
            "comment.mine",
            "comments.more",
            "comments.empty",
            # 发送按钮打了字才显示，probe 不打字。
            "comment.submit",
            "reply.submit",
            # 选图的文件框是隐藏的，预览要传了图才出现；由 debug reply --dry-run 带图核对。
            # 图片按钮有的版本没有（文件框直接可用），也算可选。
            "comment.image",
            "reply.image",
            "comment.image_input",
            "comment.image_preview",
            "reply.image_input",
            "reply.image_preview",
        )
        return [
            ProbePage("creator_login", urls.creator_login(), ("login",), surface="creator", optional=login_keys),
            ProbePage(
                "creator_home",
                urls.creator_home(),
                ("nav.creator", "nav.creator_name", "nav.creator_uid", "nav.creator_avatar"),
                surface="creator",
            ),
            ProbePage(
                "upload",
                urls.upload_page(),
                ("publish.tab_image", "publish.video_input", "publish.image_input"),
                surface="creator",
                optional=upload_optional,
            ),
            ProbePage("manage", urls.manage_page(), ("publish.manage_item",), surface="creator", optional=("publish.manage_item",)),
            ProbePage(
                "web_home",
                urls.web_home(),
                ("nav.avatar", "nav.login", "nav.self_link", "login", "captcha", "toast"),
                optional=("nav.login", "captcha.mask") + login_keys + ("toast.rate", "toast.error", "toast.restricted"),
                prepare=_probe_login,
            ),
            ProbePage("search", urls.search_page(PROBE_KEYWORD), ("search",), optional=("search.empty",)),
            ProbePage(
                "post",
                urls.search_page(PROBE_KEYWORD),
                ("post", "comments", "comment", "reply"),
                optional=post_optional,
                prepare=_probe_post,
            ),
            ProbePage(
                "self",
                urls.self_page(),
                ("user",),
                optional=("user.follow", "user.following", "user.missing", "user.post_item", "user.post_link"),
            ),
        ]

    # ---- 登录、检查登录态 ----

    async def login(self, ctx: AdapterContext, timeout_s: int) -> Profile:
        """按账号用途登录；仅在显式 cli 模式且账号只使用创作面时走官方 CLI。"""
        if self.cli.forced() and ctx.wants("creator") and not ctx.wants("web"):
            ctx.note("使用抖音官方 CLI，等待扫码授权")
            return await cli_login(self.cli, ctx, timeout_s)
        deadline = time.monotonic() + max(1, int(timeout_s))
        creator = False
        if ctx.wants("creator"):
            ctx.note("打开抖音创作者中心，等待扫码")
            creator = await self._login_creator(ctx, deadline)
        info = await self._creator_info(ctx) if creator else {}
        web = False
        if ctx.wants("web"):
            ctx.note("打开抖音网页版（普通用户页），等待扫码")
            web = await self._login_web(ctx, deadline)
        if not creator and not web:
            raise AdapterError("timeout", "等待扫码登录超时")
        if web:
            info = self._merge(info, await self._web_info(ctx))
        return self._profile(info, creator, web)

    async def check_session(self, ctx: AdapterContext) -> Profile | None:
        """检查网页会话；只使用创作面的账号在显式 CLI 模式或已有 CLI 授权时可直接检查官方授权。"""
        if ctx.wants("creator") and not ctx.wants("web") and self.cli.enabled():
            try:
                profile = await cli_check_session(self.cli)
            except CliUnavailable:
                profile = None
            except AdapterError as exc:
                if self.cli.forced() or exc.code != "need_login":
                    raise
                profile = None
            if profile is not None:
                return profile
            if self.cli.forced():
                return None
        creator = await self._creator_ok(ctx) if ctx.wants("creator") else False
        info = await self._creator_info(ctx) if creator else {}
        web = await self._web_ok(ctx) if ctx.wants("web") else False
        if web:
            info = self._merge(info, await self._web_info(ctx))
        if not creator and not web:
            return None
        return self._profile(info, creator, web)

    async def _creator_ready(self, ctx: AdapterContext) -> bool:
        if urls.is_creator_login(ctx.page.url):
            return False
        return await any_visible(ctx, "nav.creator")

    async def _creator_ok(self, ctx: AdapterContext) -> bool:
        try:
            await goto(ctx, urls.creator_home(), allow_login=True)
        except NeedLogin:
            return False
        if urls.is_creator_login(ctx.page.url):
            return False
        await find_first(ctx, "nav.creator", timeout=cap(ctx, 10))
        return True

    async def _web_ok(self, ctx: AdapterContext) -> bool:
        try:
            await goto(ctx, urls.web_home(), allow_login=True)
        except NeedLogin:
            return False
        state = await wait_either(ctx, "nav.avatar", "nav.login", 10.0)
        if state is None:
            if await any_visible(ctx, "login.wall") or await any_visible(ctx, "login.qr"):
                return False
            await find_first(ctx, "nav.avatar", timeout=0.5)
        return bool(state)

    async def _login_creator(self, ctx: AdapterContext, deadline: float) -> bool:
        """创作者中心：打开就已经是登录后的页面就不用扫；否则在登录页上等扫码。超时只算这一面没登上。"""
        try:
            await goto(ctx, urls.creator_login(), allow_login=True)
            if await self._creator_ready(ctx):
                return True
            warned = False

            async def ready() -> bool:
                nonlocal warned
                if await self._creator_ready(ctx):
                    return True
                if not warned and await any_visible(ctx, "login.verify"):
                    warned = True
                    ctx.log.warning("扫码后平台要求短信验证，请在弹出的浏览器窗口里完成")
                return False

            await qr_login(ctx, logged_in=ready, timeout_s=deadline - time.monotonic(), surface="creator", hint=QR_HINTS["creator"])
            return True
        except (CancelledJob, BrowserCrashed):
            raise
        except AdapterError as exc:
            if exc.code not in ("timeout", "selector_broken"):
                raise
            ctx.log.warning("创作者中心没有登上: %s", exc.message)
            return False

    async def _login_web(self, ctx: AdapterContext, deadline: float) -> bool:
        """网页版：已经登着就不用扫；否则点页头的「登录」，在弹窗里等扫码。登不上不算整个登录失败。"""
        try:
            await goto(ctx, urls.web_home(), allow_login=True)
            if await any_visible(ctx, "nav.avatar"):
                return True
            if not await any_visible(ctx, "login.qr"):
                state = await wait_either(ctx, "nav.avatar", "nav.login", 10.0)
                if state:
                    return True
                if deadline - time.monotonic() <= 3:
                    return False
                if not await any_visible(ctx, "login.qr"):
                    button = await first_visible(ctx, "nav.login")
                    if button is not None:
                        await click(ctx, button)
            elif deadline - time.monotonic() <= 3:
                return False

            async def ready() -> bool:
                return await any_visible(ctx, "nav.avatar")

            async def opener() -> bool:
                # 登录弹窗被关掉了（商家点了叉、页面刷新）：再点一次页头的「登录」
                if await any_visible(ctx, "login.panel"):
                    return False
                button = await first_visible(ctx, "nav.login")
                if button is None:
                    return False
                await click(ctx, button)
                return True

            await qr_login(
                ctx,
                logged_in=ready,
                timeout_s=deadline - time.monotonic(),
                surface="web",
                opener=opener,
                hint=QR_HINTS["web"],
            )
            return True
        except (CancelledJob, BrowserCrashed):
            raise
        except AdapterError as exc:
            if exc.code not in ("timeout", "selector_broken"):
                raise
            ctx.log.warning("网页版没有登上: %s", exc.message)
            return False

    async def _creator_info(self, ctx: AdapterContext) -> dict:
        """创作者中心页头上的昵称、抖音号、头像。读不到的项留空，不让登录失败。"""
        info: dict = {}
        try:
            if urls.is_creator_login(ctx.page.url) or not urls.on_creator(ctx.page.url):
                await goto(ctx, urls.creator_home())
            name = await first_visible(ctx, "nav.creator_name")
            if name is not None:
                info["nickname"] = await quick_text(name)
            uid = await first_visible(ctx, "nav.creator_uid")
            if uid is not None:
                info["douyin_id"] = parse.douyin_id_from(await quick_text(uid))
            avatar = await first_visible(ctx, "nav.creator_avatar")
            src = str(await avatar.get_attribute("src") or "") if avatar is not None else ""
            if src.startswith(("https://", "http://")):
                info["avatar_url"] = src
        except (CancelledJob, BrowserCrashed):
            raise
        except AdapterError as exc:
            ctx.log.info("创作者中心的账号资料没有读全: %s", exc.message)
        return info

    async def _web_info(self, ctx: AdapterContext) -> dict:
        """网页版自己的主页：优先读页面自己拿到的资料响应，读不到再看主页地址和页面上的昵称。"""
        info: dict = {}
        hub = ResponseHub(ctx.page)
        try:
            await goto(ctx, urls.self_page())
            rec = None
            try:
                rec = await hub.wait(lambda item: parse.matches(item.get("url"), parse.API_SELF), cap(ctx, 3))
            except TimeoutError:
                rec = None
            profile = parse.self_profile(rec.get("data")) if rec else None
            if profile is not None:
                info.update({k: v for k, v in profile.extra.items() if v})
                info["nickname"] = profile.nickname
                info["avatar_url"] = profile.avatar_url
                return info
            sec_uid = urls.sec_uid_from(ctx.page.url)
            if not sec_uid:
                link = await first_visible(ctx, "nav.self_link")
                if link is not None:
                    sec_uid = urls.sec_uid_from(await link.get_attribute("href") or "")
            if sec_uid:
                info["sec_uid"] = sec_uid
                info["profile_url"] = urls.user_page(sec_uid)
            name = await first_visible(ctx, "user.self_name")
            if name is not None:
                info["nickname"] = await quick_text(name)
        except (CancelledJob, BrowserCrashed):
            raise
        except AdapterError as exc:
            ctx.log.info("网页版的账号资料没有读全: %s", exc.message)
        finally:
            hub.detach()
        return info

    def _merge(self, base: dict, extra: dict) -> dict:
        merged = dict(base)
        for key, value in extra.items():
            if value:
                merged[key] = value
        return merged

    def _profile(self, info: dict, creator: bool, web: bool) -> Profile:
        """platform_uid 优先用 sec_uid（主页地址里的那串，评论和作者数据里也用它），拿不到用抖音号。"""
        extra: dict = {"surfaces": {"creator": bool(creator), "web": bool(web)}}
        for key in ("profile_url", "sec_uid", "douyin_id"):
            if info.get(key):
                extra[key] = info[key]
        return Profile(
            platform_uid=str(info.get("sec_uid") or info.get("douyin_id") or ""),
            nickname=str(info.get("nickname") or ""),
            avatar_url=info.get("avatar_url") or None,
            extra=extra,
        )

    # ---- 其余能力：官方 CLI 覆盖到的命令优先，未覆盖时继续走网页适配器 ----

    async def publish(self, ctx: AdapterContext, post: PublishPost) -> SendResult:
        if post.format == "video":
            return await self._cli_or_browser(
                ctx,
                ("video", "publish"),
                lambda: self._cli_publish(ctx, post),
                lambda: self.publisher.publish(ctx, post),
            )
        return await self.publisher.publish(ctx, post)

    async def search(self, ctx: AdapterContext, keyword: str, limit: int, sort: str) -> list[Item]:
        return await self._cli_or_browser(
            ctx,
            ("search", "video"),
            lambda: self._cli_search(keyword, limit, sort),
            lambda: self.engage.search(ctx, keyword, limit, sort),
        )

    async def user_posts(self, ctx: AdapterContext, url: str, limit: int) -> list[Item]:
        return await self.engage.user_posts(ctx, url, limit)

    async def fetch_comments(self, ctx: AdapterContext, item: Item, limit: int, max_age_days: int) -> list[Comment]:
        return await self._cli_or_browser(
            ctx,
            ("comment", "list"),
            lambda: self._cli_comments(item, limit),
            lambda: self.engage.fetch_comments(ctx, item, limit, max_age_days),
        )

    async def reply_comment(self, ctx: AdapterContext, item: Item, comment: Comment, text: str, images=None) -> SendResult:
        # 官方 CLI 当前版本不带图；有附图时一律走网页评论框上传。
        if images:
            return await self.engage.reply_comment(ctx, item, comment, text, images=images)
        return await self._cli_or_browser(
            ctx,
            ("comment", "reply"),
            lambda: (ctx.mark_submitted() or self._cli_reply(item, comment, text)),
            lambda: self.engage.reply_comment(ctx, item, comment, text),
        )

    async def comment(self, ctx: AdapterContext, item: Item, text: str, images=None) -> SendResult:
        if images:
            return await self.engage.comment(ctx, item, text, images=images)
        return await self._cli_or_browser(
            ctx,
            ("comment", "publish"),
            lambda: (ctx.mark_submitted() or self._cli_comment(item, text)),
            lambda: self.engage.comment(ctx, item, text),
        )

    async def like(self, ctx: AdapterContext, item: Item) -> SendResult:
        return await self.engage.toggle_post(ctx, item, "like")

    async def favorite(self, ctx: AdapterContext, item: Item) -> SendResult:
        return await self.engage.toggle_post(ctx, item, "favorite")

    async def follow(self, ctx: AdapterContext, user: UserRef, item: Item | None) -> SendResult:
        return await self.engage.follow(ctx, user, item)

    async def browse(self, ctx: AdapterContext, topics: list[str], minutes: int, budget: dict, judge: Any) -> BrowseResult:
        return await self.engage.browse(ctx, topics, minutes, budget, judge)


ADAPTER = DouyinAdapter()
