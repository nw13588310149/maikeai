"""适配器协议、上下文、异常，以及页面操作的通用工具。

真实平台适配器只操作页面，并读取页面自己发出的接口响应。
不要自己构造带签名的请求。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from mkrunner.adaptive import ai_supported, semantic_locator, semantic_supported
from mkrunner.config import env_float
from mkrunner.reltime import parse_relative_time
from mkrunner.types import BROWSE_ACTIONS, BROWSE_COUNTERS, BrowseAction, BrowseResult, BrowseTarget, clean_topics

log = logging.getLogger("mkrunner.adapters")

# 读得多（要上千条、或者评论读完全部）时最多翻这么多页；一般先碰到「没有下一页」或任务时限。
READ_PAGES_MAX = 500
# 翻页读取时离任务时限不到这么多秒就不再往下翻，把已经读到的交回去，免得整个任务超时白读。
READ_MARGIN_S = 20.0


def page_cap(want: int, per_page: int, floor: int) -> int:
    """要读 want 条、每页大约 per_page 条时最多翻几页：不少于原来的 floor 页，不超过 READ_PAGES_MAX。"""
    return min(READ_PAGES_MAX, max(floor, -(-max(0, want) // max(1, per_page)) + 2))

# 重新导出，适配器从这里引用。
__all__ = [
    "parse_relative_time",
    "AdapterError",
    "NeedLogin",
    "CaptchaRequired",
    "RateLimited",
    "AccountRestricted",
    "TargetGone",
    "NotAllowed",
    "Rejected",
    "SelectorBroken",
    "Unsupported",
    "BrowserCrashed",
    "CancelledJob",
    "DryRunStop",
    "CAPABILITIES",
    "EXPLICIT_REJECT",
    "PlatformAdapter",
    "AdapterContext",
    "ProbePage",
    "ResponseHub",
    "BrowseRun",
    "find_first",
    "locator_group",
    "first_visible",
    "ai_locator",
    "any_visible",
    "wait_image_preview",
    "UPLOAD_FAILED",
    "wait_visible",
    "wait_for_state",
    "qr_login",
    "safe_text",
    "quick_text",
    "goto",
    "ensure_safe",
]


class AdapterError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class NeedLogin(AdapterError):
    def __init__(self, message: str = "需要重新登录"):
        super().__init__("need_login", message)


class CaptchaRequired(AdapterError):
    def __init__(self, message: str = "出现验证码"):
        super().__init__("captcha", message)


class RateLimited(AdapterError):
    def __init__(self, message: str = "操作太频繁"):
        super().__init__("rate_limited", message)


class AccountRestricted(AdapterError):
    def __init__(self, message: str = "账号被限制"):
        super().__init__("account_restricted", message)


class TargetGone(AdapterError):
    def __init__(self, message: str = "内容不存在或已删除"):
        super().__init__("target_gone", message)


class NotAllowed(AdapterError):
    def __init__(self, message: str = "对方关闭了评论或私信"):
        super().__init__("not_allowed", message)


class Rejected(AdapterError):
    def __init__(self, message: str = "平台拒绝了这条内容"):
        super().__init__("rejected", message)


class SelectorBroken(AdapterError):
    def __init__(self, key: str, message: str | None = None):
        super().__init__("selector_broken", message or f"找不到选择器 {key}")
        self.key = key


class Unsupported(AdapterError):
    def __init__(self, message: str = "当前平台不支持这个操作"):
        super().__init__("unsupported", message)


class BrowserCrashed(AdapterError):
    def __init__(self, message: str = "浏览器意外关闭"):
        super().__init__("browser_crashed", message)


class CancelledJob(AdapterError):
    def __init__(self, message: str = "任务已取消"):
        super().__init__("cancelled", message)


class DryRunStop(AdapterError):
    """命令行试运行（debug ... --dry-run）走到了提交界线：到此为止，什么都没有提交。任务执行路径里不会出现。"""

    def __init__(self, message: str = "试运行：已经走到提交之前，没有提交"):
        super().__init__("dry_run", message)


# 契约第 7、18、28.5 节里的全部能力名。适配器的 capabilities 只能从这里取。
CAPABILITIES = frozenset({
    "search",
    "user_posts",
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

# 点过提交之后，只有这些码表示平台明确拒绝，可以记 failed；其余一律 uncertain（契约第 12.8 节）。
EXPLICIT_REJECT = frozenset({
    "need_login",
    "captcha",
    "rate_limited",
    "account_restricted",
    "not_allowed",
    "target_gone",
    "rejected",
})

# 浏览里某个动作出了这些错，只是这一个对象的问题，记下来接着看；其他任何错（风控、登录失效、页面变了、浏览器没了）整次浏览停下。
BROWSE_CONTINUE = frozenset({"target_gone", "not_allowed", "rejected", "timeout", "network"})
# 一次浏览最多问几次、一次最多报几条（契约第 28.5 节）。
JUDGE_CALLS = 6
JUDGE_BATCH = 12
# 浏览结束后留给收尾和上报的时间（秒）。
BROWSE_MARGIN_S = 20.0

# 一个账号的两个操作面。
SURFACES = ("creator", "web")

# 扫码登录：多久看一次页面；两次回传二维码至少隔多久；多久还找不到二维码就不带图上报。
QR_POLL_S = 0.25
QR_MIN_GAP_S = 0.5
QR_GRACE_S = 4.0
QR_MAX_BYTES = 512 * 1024
# 登录页默认不是扫码时，两次「切到扫码」之间至少隔这么久（点完要等页面换过来）。
QR_SWITCH_GAP_S = 2.5
# 网页版要先点「登录」才弹出扫码框时，两次点击之间至少隔这么久。
QR_OPEN_GAP_S = 4.0
# 按位置盲点登录框右上角最多几次：找不到图标时才用，点多了怕误点别的东西。
QR_BLIND_MAX = 2
# 二维码传不到网页上时给商家的话（适配器可以按平台换成更具体的说法）。
QR_HINT = "二维码没能传到网页上。请到装了脉客助手的电脑上，在弹出的登录窗口里扫码，或者直接用手机号和验证码登录。"
# 扫码前后平台又要验证（滑块、短信验证码）时给商家的话。
VERIFY_HINT = "平台要求再验证一次（滑块或短信验证码），请在装了脉客助手的电脑上、弹出的登录窗口里完成，完成后这里会自动往下走。"


@dataclass
class ProbePage:
    """probe 命令要核对的一个页面（契约第 23.6 节）。

    groups 是键名前缀（"publish" 表示全部 publish.* 键）或完整键名。
    optional 是页面静止时本来就看不到的键（上传中、失败提示之类），不算没命中。
    prepare 是 async (ctx) -> None：打开页面后先做的操作，比如点开回复框。
    """

    name: str
    url: str
    groups: tuple[str, ...]
    surface: str = "web"
    optional: tuple[str, ...] = ()
    prepare: Any = None


class PlatformAdapter:
    """适配器基类。不支持的能力不要放进 capabilities，对应方法保持默认实现即可。"""

    platform: str = ""
    capabilities: frozenset[str] = frozenset()
    selectors_file: Path | None = None

    def is_login_url(self, url: str) -> bool:
        """当前地址是不是登录页。导航后的拦截检查靠它识别「被踢到登录页」，真实平台按自己的地址覆盖。"""
        return is_login_url(url)

    def probe_pages(self) -> list[ProbePage]:
        """probe 命令依次打开哪些页面、每页核对哪些键。没有清单的平台不能校准。"""
        return []

    async def login(self, ctx: "AdapterContext", timeout_s: int):
        raise Unsupported("不支持登录")

    async def check_session(self, ctx: "AdapterContext"):
        raise Unsupported("不支持检查登录态")

    async def search(self, ctx: "AdapterContext", keyword: str, limit: int, sort: str):
        raise Unsupported("不支持搜索")

    async def user_posts(self, ctx: "AdapterContext", url: str, limit: int):
        """打开别人的主页（商家填的对标账号链接，可以是短链），读主页上最近的作品。"""
        raise Unsupported("不支持读对标账号的作品")

    async def fetch_comments(self, ctx: "AdapterContext", item: Any, limit: int, max_age_days: int):
        raise Unsupported("不支持采集评论")

    async def reply_comment(self, ctx: "AdapterContext", item: Any, comment: Any, text: str, images: list | None = None):
        raise Unsupported("不支持回复评论")

    async def comment(self, ctx: "AdapterContext", item: Any, text: str, images: list | None = None):
        raise Unsupported("不支持发表评论")

    async def send_dm(self, ctx: "AdapterContext", user: Any, text: str, item: Any):
        raise Unsupported("不支持发私信")

    async def sync_inbox(self, ctx: "AdapterContext", since: Any, kinds: list[str]):
        raise Unsupported("不支持同步收件箱")

    async def publish(self, ctx: "AdapterContext", post: Any):
        """发布图文或视频，返回 SendResult（能拿到作品地址就填 url）。

        post 是 PublishPost，里面每个 FileRef 的 path 已经是本机文件路径。
        等平台把文件传完再点发布；点发布之前紧挨着调用 ctx.mark_submitted()；之后必须得到正向确认才算发出。
        declare_ai 为真时勾选平台的「内容由 AI 生成」声明，找不到该选项记日志继续。
        """
        raise Unsupported("不支持发布内容")

    async def browse(self, ctx: "AdapterContext", topics: list[str], minutes: int, budget: dict, judge: Any):
        """按话题刷一会儿内容，返回 BrowseResult（契约第 28.5 节）。

        用 BrowseRun 记账：每屏调 run.seen()，把这一屏的标题、作者、摘要交给 run.ask()，
        拿回的动作用 run.act() 去做（它管预算、提交界线、截图上传和出错后停不停）。
        judge 是执行端传进来的回调，适配器不直接调它。
        """
        raise Unsupported("不支持浏览")

    async def like(self, ctx: "AdapterContext", item: Any):
        """给一条内容点赞，返回 SendResult。已经赞过就直接算成功，不能再点（再点一次是取消）。

        写任务：点之前紧挨着调用 ctx.mark_submitted()，之后要看到按钮变成已赞才算成功，不重试。
        """
        raise Unsupported("不支持点赞")

    async def favorite(self, ctx: "AdapterContext", item: Any):
        """收藏一条内容，返回 SendResult。规则同 like。"""
        raise Unsupported("不支持收藏")

    async def follow(self, ctx: "AdapterContext", user: Any, item: Any):
        """关注一个人，返回 SendResult。item 不为空时可以在这条内容的页面上关注作者。规则同 like。"""
        raise Unsupported("不支持关注")


class AdapterContext:
    """一次任务里给适配器的全部依赖。

    写操作在真正点击「发送」之前调用 mark_submitted()。
    在这之前的异常记为失败；之后的未预期异常或超时记为不确定。
    """

    def __init__(
        self,
        *,
        account_id: Any,
        platform: str,
        page: Any,
        context: Any,
        selectors: Any,
        human: Any,
        evidence: Any,
        log: Any,
        remote: bool,
        deadline: float,
        cancel_event: asyncio.Event | None = None,
        reporter: Any = None,
        uploader: Any = None,
        login_url: Any = None,
        dry_run: bool = False,
        surfaces: Any = None,
        tracer: Any = None,
        verify_hook: Any = None,
        ai_resolver: Any = None,
    ):
        self.account_id = account_id
        self.platform = platform
        self.page = page
        self.context = context
        self.selectors = selectors
        self.human = human
        self.evidence = evidence
        self.log = log
        self.remote = remote
        self.deadline = deadline
        self.cancel_event = cancel_event or asyncio.Event()
        # reporter：async (stage, qr_png, surface)，登录进度上报；uploader：async (path) -> artifact_id。
        # 命令行调试时两个都没有，对应的方法什么都不做。
        self.reporter = reporter
        self.uploader = uploader
        self.login_url = login_url
        # 这个账号要用哪几个面（creator 创作面 / web 浏览面，契约第 30.1 节）。空的表示两个面都要。
        self.surfaces = tuple(s for s in (surfaces or ()) if s in SURFACES)
        # tracer：(text) -> None，把「现在在干什么」的一句话交给实时查看（契约第 30.3 节）。命令行调试时没有。
        self.tracer = tracer
        # 只有命令行的 --dry-run 会把它设成真；任务执行路径从不设置。
        self.dry_run = bool(dry_run)
        # 每个键最近一次命中的是第几个候选（从 0 起）。
        self.hits: dict[str, int] = {}
        # 中途出错也要上报的部分结果（浏览任务的 BrowseResult）。
        self.partial: Any = None
        self._submitted = False
        # verify_hook：async (stage, reason)，平台要求验证时叫人来处理（stage 是 start / done / timeout）。
        # 执行端除扫码登录外的任务都有；命令行调试没有，碰到验证码照旧直接报失败。
        self.verify_hook = verify_hook
        # 页面配置和本地语义都找不到时，由执行端按当前页面请求一次 AI 解析。
        self.ai_resolver = ai_resolver
        self.ai_selectors: dict[str, list[str]] = {}

    async def wait_for_human(self, reason: str, blocked: Any) -> bool:
        """平台弹出验证码、短信验证：把浏览器窗口放到最前面、告诉控制面，停在这里等人处理完。

        blocked 是 async () -> bool，验证框还在就返回真。等的这段时间不算进任务时限。
        处理完返回 True，接着把这件事做完；没有人能接手（没有 verify_hook）或等满 VERIFY_WAIT_S 返回 False，由调用方报失败。
        """
        if self.verify_hook is None:
            return False
        started = time.monotonic()
        self.note("平台要求验证，已把浏览器窗口放到最前面，等你处理")
        await self._call_verify_hook("start", reason)
        cleared = False
        try:
            while time.monotonic() - started < VERIFY_WAIT_S:
                self.raise_if_cancelled()
                if page_closed(self.page):
                    break
                try:
                    still = await blocked()
                except Exception:
                    still = True
                if not still:
                    cleared = True
                    break
                await asyncio.sleep(1.0)
        finally:
            self.deadline += time.monotonic() - started
            await self._call_verify_hook("done" if cleared else "timeout", reason)
        self.note("验证已完成，接着做" if cleared else "等了很久没有完成验证，先停下")
        return cleared

    async def _call_verify_hook(self, stage: str, reason: str) -> None:
        try:
            await self.verify_hook(stage, reason)
        except Exception as exc:
            self.log.info("验证进度 %s 没有报上去: %s", stage, exc.__class__.__name__)

    def mark_submitted(self) -> None:
        """提交界线：紧挨着点「发送 / 发布 / 点赞」之前调用。试运行时在这里停下，后面的点击不会发生。"""
        if self.dry_run:
            raise DryRunStop()
        self._submitted = True

    def reset_submitted(self) -> None:
        """浏览任务里一个动作做完之后调用：下一个动作重新以 mark_submitted() 为界，中间可以响应取消。"""
        self._submitted = False

    @property
    def submitted(self) -> bool:
        return self._submitted

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def reading_out_of_time(self) -> bool:
        return self.remaining() < READ_MARGIN_S

    def wants(self, surface: str) -> bool:
        """这个账号要不要用某个面。没有指定（老的控制面）时两个面都要。"""
        return not self.surfaces or surface in self.surfaces

    def note(self, text: str) -> None:
        """记一句给商家看的「现在在干什么」。只说动作和对象，不带二维码、密码、登录凭证之类的东西。"""
        line = " ".join(str(text or "").split())[:200]
        if not line:
            return
        self.log.info("%s", line)
        if self.tracer is None:
            return
        try:
            self.tracer(line)
        except Exception:
            pass

    def raise_if_cancelled(self) -> None:
        if self.cancel_event.is_set() and not self._submitted:
            raise CancelledJob("任务已取消")

    def at_login(self, url: str) -> bool:
        if self.login_url is not None:
            try:
                return bool(self.login_url(url))
            except Exception:
                return False
        return is_login_url(url)

    async def shot(self, name: str):
        return await self.evidence.shot(name)

    async def shot_uploaded(self, name: str) -> Any:
        """截一张图并马上传给控制面，返回 artifact_id。没接控制面或没传上去时返回 None（图留着，任务结束时再传一次）。"""
        path = await self.shot(name)
        if self.uploader is None:
            return None
        artifact = await self.uploader(path)
        if artifact is not None and path in self.evidence.paths:
            self.evidence.paths.remove(path)
        return artifact

    async def progress(
        self, stage: str, *, qr_png: bytes | None = None, surface: str | None = None, reason: str | None = None
    ) -> None:
        """登录过程的进度上报（契约第 28.3 节）。报不上去不影响登录本身；二维码图只经过内存。

        reason 是给商家看的一句话（码传不上来时怎么在电脑上切到扫码、扫完又要验证），网页照原样显示。
        """
        if self.reporter is None:
            return
        try:
            if reason:
                try:
                    await self.reporter(stage, qr_png, surface, reason=reason)
                except TypeError:
                    # 老的回调（测试里的、命令行的）不收 reason
                    await self.reporter(stage, qr_png, surface)
            else:
                await self.reporter(stage, qr_png, surface)
        except Exception as exc:
            self.log.info("进度 %s 没有报上去: %s", stage, exc.__class__.__name__)


def page_closed(page: Any) -> bool:
    try:
        return page.is_closed()
    except Exception:
        return True


async def is_visible(page: Any, selector: str | None) -> bool:
    if not selector:
        return False
    try:
        return await page.locator(selector).first.is_visible()
    except Exception:
        return False


def _note_hit(ctx: AdapterContext, key: str, index: int) -> None:
    """记下命中的是第几个候选。回退到后面的候选说明页面可能改版了，写到普通日志里方便发现。"""
    if ctx.hits.get(key) == index:
        return
    ctx.hits[key] = index
    if index == 0:
        ctx.log.debug("选择器 %s 命中第 1 个候选", key)
    else:
        ctx.log.info("选择器 %s 的前 %s 个候选都没命中，用的是第 %s 个", key, index, index + 1)


def _can_discover(ctx: AdapterContext, key: str) -> bool:
    """没有配置候选时，这个键还能不能靠页面语义或 AI 在页面上找出来。"""
    return semantic_supported(key) or (getattr(ctx, "ai_resolver", None) is not None and ai_supported(key))


async def ai_locator(ctx: AdapterContext, key: str, scope: Any = None, *, visible: bool = True, first: bool = True) -> Any:
    """让控制面根据当前页面重新给出候选选择器，再在本机页面上验证。"""
    resolver = getattr(ctx, "ai_resolver", None)
    if resolver is None or not ai_supported(key):
        return None
    if key not in ctx.ai_selectors:
        try:
            raw = await resolver(key, scope or ctx.page)
            ctx.ai_selectors[key] = [item for item in (raw or []) if isinstance(item, str) and item.strip()]
        except Exception as exc:
            ctx.ai_selectors[key] = []
            ctx.log.info("AI 解析 %s 没有成功：%s", key, exc.__class__.__name__)
    selectors = ctx.ai_selectors.get(key, [])
    target = scope or ctx.page
    for selector in selectors:
        try:
            locator = target.locator(selector)
            if await locator.count() == 0:
                continue
            if not visible:
                return locator.first if first else locator
            for index in range(min(await locator.count(), 30)):
                item = locator.nth(index)
                if await item.is_visible():
                    return item if first else locator
        except Exception:
            continue
    return None


async def first_visible(ctx: AdapterContext, key: str) -> Any:
    """按顺序找这个键第一个看得见的候选，全部失效后尝试页面语义。"""
    candidates = ctx.selectors.candidates(key)
    for index, selector in enumerate(candidates):
        try:
            locator = ctx.page.locator(selector).first
            if await locator.is_visible():
                _note_hit(ctx, key, index)
                return locator
        except Exception:
            continue
    found = await semantic_locator(ctx.page, key)
    if found is not None:
        if ctx.hits.get(key) != -1:
            ctx.hits[key] = -1
            ctx.log.info("选择器 %s 的配置候选未命中，改用页面语义识别", key)
        return found
    found = await ai_locator(ctx, key)
    if found is not None:
        if ctx.hits.get(key) != -2:
            ctx.hits[key] = -2
            ctx.log.info("选择器 %s 的页面语义未命中，改用 AI 解析", key)
        return found
    return None


async def locator_group(ctx: AdapterContext, key: str, *, root: Any = None, visible: bool = False) -> Any:
    """返回一个键对应的元素集合，配置候选失效时使用本地语义发现。"""
    scope = root if root is not None else ctx.page
    for index, selector in enumerate(ctx.selectors.candidates(key)):
        try:
            locator = scope.locator(selector)
            if await locator.count() == 0:
                continue
            if visible and not await locator.first.is_visible():
                continue
            _note_hit(ctx, key, index)
            return locator
        except Exception:
            continue
    found = await semantic_locator(scope, key, visible=visible, first=False)
    if found is not None:
        if ctx.hits.get(key) != -1:
            ctx.hits[key] = -1
            ctx.log.info("选择器 %s 的配置候选未命中，改用页面语义识别", key)
        return found
    found = await ai_locator(ctx, key, scope, visible=visible, first=False)
    if found is not None:
        if ctx.hits.get(key) != -2:
            ctx.hits[key] = -2
            ctx.log.info("选择器 %s 的页面语义未命中，改用 AI 解析", key)
        return found
    return None


async def any_visible(ctx: AdapterContext, key: str) -> bool:
    return await first_visible(ctx, key) is not None


# 选好图片之后最多等多久，评论框里要出现图片预览
UPLOAD_PREVIEW_WAIT = env_float("MK_UPLOAD_PREVIEW_WAIT", 20.0)
# 发评论时平台要求验证，最多等人处理多久（秒）。控制面的租约按这个数多给时间。
VERIFY_WAIT_S = env_float("MK_VERIFY_WAIT", 600.0)
UPLOAD_FAILED = "图片没传上去"


async def wait_image_preview(ctx: AdapterContext, keys: tuple[str, ...], *, timeout: float | None = None) -> Any:
    """等评论框里出现图片预览，返回预览元素。

    等不到就整条失败、不发：附图的话术结尾常说「扫图里的码」，只发出文字反而误事。
    """
    keys = tuple(key for key in keys if ctx.selectors.candidates(key) or _can_discover(ctx, key))
    if not keys:
        raise SelectorBroken("image_preview", f"{UPLOAD_FAILED}：没有配置评论框里图片预览的位置，这条没发")
    wait = UPLOAD_PREVIEW_WAIT if timeout is None else timeout
    deadline = time.monotonic() + max(0.3, min(wait, ctx.remaining()))
    while True:
        for key in keys:
            found = await first_visible(ctx, key)
            if found is not None:
                return found
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            break
        ctx.raise_if_cancelled()
        await asyncio.sleep(0.3)
    raise AdapterError("timeout", f"{UPLOAD_FAILED}：等了 {wait:.0f} 秒评论框里还没出现图片，这条没发，也没有只发文字")


async def find_first(ctx: AdapterContext, key: str, *, timeout: float | None = None):
    """按顺序找这个键第一个看得见的候选，返回定位器（契约第 23.3 节）。

    最长等 timeout 秒，并且不超过任务剩余时间。到时限所有候选都没出现，视为页面结构变了，抛 SelectorBroken(key)。
    """
    ctx.raise_if_cancelled()
    candidates = ctx.selectors.candidates(key)
    if not candidates and not _can_discover(ctx, key):
        raise SelectorBroken(key)
    budget = ctx.remaining() if timeout is None else min(timeout, ctx.remaining())
    if budget <= 0:
        raise AdapterError("timeout", f"等待 {key} 时任务已到时限")
    deadline = time.monotonic() + max(0.3, budget)
    while True:
        locator = await first_visible(ctx, key)
        if locator is not None:
            return locator
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            break
        ctx.raise_if_cancelled()
        await asyncio.sleep(0.1)
    attempted = " | ".join(candidates) if candidates else "页面语义识别"
    raise SelectorBroken(key, f"找不到元素 {key}（{attempted}）")


def is_login_url(url: str) -> bool:
    try:
        path = urlparse(url).path.rstrip("/") or "/"
    except Exception:
        return False
    return path == "/login"


async def login_verify_shown(ctx: AdapterContext) -> bool:
    """页面在要求身份验证（短信验证码之类）。

    登录页自己的手机号表单上也有「获取验证码」「短信」这些字（小红书创作平台默认就是短信登录）：
    手机号表单（login.form）还在时是普通登录页，不算验证。扫码之后弹出的二次验证由 qr_login 按阶段另外判断。
    """
    if not await any_visible(ctx, "login.verify"):
        return False
    return not await any_visible(ctx, "login.form")


async def _verify_needed(ctx: AdapterContext, *, include_login_verify: bool = False) -> bool:
    if await any_visible(ctx, "captcha.mask"):
        return True
    return include_login_verify and await login_verify_shown(ctx)


async def ensure_safe(ctx: AdapterContext, *, allow_login: bool = False) -> None:
    """导航后的拦截检查：验证码/短信验证、登录墙、频繁操作提示、账号受限提示。每个键都按候选链看。

    验证码、短信验证：有人能接手的任务停在这一页等人处理（窗口弹到屏幕最前面），处理完接着做；没人接手才报失败。
    """
    ctx.raise_if_cancelled()
    if await _verify_needed(ctx, include_login_verify=allow_login):
        if not await ctx.wait_for_human(
            "出现验证码或身份验证，请在弹出的浏览器窗口里完成",
            lambda: _verify_needed(ctx, include_login_verify=allow_login),
        ):
            raise CaptchaRequired("出现验证码，需要人工处理")
    if not allow_login and (await any_visible(ctx, "login.wall") or ctx.at_login(ctx.page.url)):
        raise NeedLogin("登录已失效，需要重新登录")
    if await any_visible(ctx, "toast.rate"):
        raise RateLimited("操作太频繁")
    if await any_visible(ctx, "toast.restricted"):
        raise AccountRestricted("账号被平台限制")


def _brief_url(url: str) -> str:
    """给人看的地址：只留域名和路径，查询串不要（里面可能有令牌）。"""
    try:
        parts = urlparse(url)
    except Exception:
        return ""
    text = (parts.netloc + parts.path).rstrip("/")
    return text if len(text) <= 70 else text[:70] + "…"


async def goto(ctx: AdapterContext, url: str, *, allow_login: bool = False):
    ctx.raise_if_cancelled()
    budget = ctx.remaining()
    if budget <= 0:
        raise AdapterError("timeout", "任务已到时限")
    timeout_ms = int(max(1.0, min(25.0, budget)) * 1000)
    ctx.note("打开页面 " + _brief_url(url))
    try:
        await ctx.page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        text = str(exc)
        if "Timeout" in type(exc).__name__ or "Timeout" in text:
            raise AdapterError("timeout", "打开页面超时") from exc
        raise AdapterError("network", "打开页面失败") from exc
    await ensure_safe(ctx, allow_login=allow_login)


async def wait_visible(ctx: AdapterContext, key: str, timeout: float | None = None):
    """等待选择器对应的元素出现（按候选链）。超时视为页面结构变化，抛 SelectorBroken。"""
    return await find_first(ctx, key, timeout=timeout)


async def safe_text(target: Any) -> str:
    try:
        return (await target.inner_text()).strip()
    except Exception:
        return ""


async def quick_text(locator: Any) -> str:
    """元素在就读文字，不在马上返回空串。轮询里用，不能像 inner_text 那样默认等十几秒。"""
    try:
        if await locator.count() == 0:
            return ""
        return (await locator.inner_text(timeout=1000)).strip()
    except Exception:
        return ""


async def wait_enabled(ctx: AdapterContext, locator: Any, key: str) -> None:
    ctx.raise_if_cancelled()
    timeout_ms = int(min(8.0, max(1.0, ctx.remaining())) * 1000)
    try:
        handle = await locator.element_handle()
        await ctx.page.wait_for_function("el => !!el && !el.disabled", arg=handle, timeout=timeout_ms)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        raise SelectorBroken(key, f"元素不可点击: {key}") from exc


async def wait_for_state(
    ctx: AdapterContext,
    ok_key: str,
    *,
    fail_keys: tuple[str, ...] | list[str] = (),
    busy_keys: tuple[str, ...] | list[str] = (),
    timeout: float | None = None,
    silent_s: float | None = None,
    on_fail: Any = None,
    what: str = "页面状态",
    poll: float = 0.15,
):
    """等 ok_key 对应的状态出现，返回它的定位器；等上传、转码这类「页面上有明确完成状态」的事用它。

    fail_keys 里任何一个出现就立刻失败：默认抛 Rejected（带页面上的提示文字），on_fail(key, text) 可以换成别的异常。
    busy_keys 是「还在进行中」的状态，和 silent_s 配合：完成、进行中、失败三样连续 silent_s 秒都看不到，按页面结构变了抛 SelectorBroken。
    最长等 timeout 秒，并且不超过任务剩余时间，到时抛 AdapterError("timeout")；等的过程中响应取消。
    """
    if not ctx.selectors.candidates(ok_key) and not _can_discover(ctx, ok_key):
        raise SelectorBroken(ok_key, f"没有配置选择器 {ok_key}")
    ctx.raise_if_cancelled()
    budget = ctx.remaining() if timeout is None else min(timeout, ctx.remaining())
    if budget <= 0:
        raise AdapterError("timeout", f"等待{what}时任务已到时限")
    deadline = time.monotonic() + budget
    seen = time.monotonic()
    while True:
        ctx.raise_if_cancelled()
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        for key in fail_keys:
            bad = await first_visible(ctx, key)
            if bad is None:
                continue
            text = await quick_text(bad)
            if on_fail is not None:
                raise on_fail(key, text)
            raise Rejected(text or f"{what}失败")
        now = time.monotonic()
        done = await first_visible(ctx, ok_key)
        if done is not None:
            return done
        busy = False
        for key in busy_keys:
            if await any_visible(ctx, key):
                busy = True
                break
        if busy:
            seen = now
        elif silent_s is not None and now - seen > silent_s:
            raise SelectorBroken(ok_key, f"看不到{what}的任何状态")
        if now >= deadline:
            raise AdapterError("timeout", f"等待{what}超时")
        await asyncio.sleep(poll)


async def _qr_png(locator: Any) -> bytes | None:
    """只截二维码这个元素，图留在内存里。截不了返回 None。"""
    try:
        data = await locator.screenshot(type="png", timeout=3000, animations="disabled")
    except Exception:
        return None
    if not data or len(data) > QR_MAX_BYTES:
        return None
    return bytes(data)


async def _click_locator(ctx: AdapterContext, locator: Any, key: str) -> bool:
    try:
        await ctx.human.click(locator)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        ctx.log.info("点击 %s 没有成功: %s", key, exc.__class__.__name__)
        return False
    return True


async def _click_if_visible(ctx: AdapterContext, key: str) -> bool:
    locator = await first_visible(ctx, key)
    if locator is None:
        return False
    return await _click_locator(ctx, locator, key)


# 按形状认二维码：看得见、没被别的东西盖住、方形、边长 96–420 像素，并且名字或旁边的字和扫码有关。
# 只读页面布局，不改页面；返回视口坐标，由执行端只截这一块。
_QR_SHAPE_JS = """
() => {
  const words = /扫码|扫一扫|二维码|qr ?code|scan/i;
  const out = [];
  for (const el of document.querySelectorAll('img, canvas, svg')) {
    const r = el.getBoundingClientRect();
    if (r.width < 96 || r.height < 96 || r.width > 420 || r.height > 420) continue;
    if (Math.abs(r.width - r.height) > Math.max(6, r.width * 0.06)) continue;
    if (r.left < 0 || r.top < 0 || r.right > innerWidth || r.bottom > innerHeight) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) < 0.5) continue;
    const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (top && top !== el && !el.contains(top)) continue;
    let score = 0;
    const name = [el.getAttribute('class') || '', el.getAttribute('alt') || '', el.getAttribute('aria-label') || '', (el.currentSrc || el.getAttribute('src') || '').slice(0, 200)].join(' ');
    if (words.test(name)) score += 3;
    if (el.tagName.toLowerCase() === 'canvas' || (el.getAttribute('src') || '').startsWith('data:image')) score += 1;
    for (let p = el.parentElement, d = 0; p && d < 4; p = p.parentElement, d++) {
      if (words.test((p.innerText || '').slice(0, 300))) { score += 2; break; }
    }
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const ps = getComputedStyle(p);
      if (p.getAttribute('role') === 'dialog' || ps.position === 'fixed') { score += 1; break; }
    }
    out.push({x: r.left, y: r.top, w: r.width, h: r.height, score: score});
  }
  out.sort((a, b) => b.score - a.score);
  return out.length && out[0].score >= 3 ? out[0] : null;
}
"""

# 登录框角上「切到扫码」的小图标：从手机号输入框往外找登录框，在它右上角找一个看得见、没被盖住、14–96 像素的图形
# （img / svg / canvas / 有背景图的元素），离角最近、鼠标是手形的优先。找不到并且允许盲点时，返回登录框右上角往里 22 像素的点。
_QR_CORNER_JS = """
(blind) => {
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return null;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) < 0.1) return null;
    return r;
  };
  const phone = /手机|phone|mobile/i;
  const input = [...document.querySelectorAll('input')].find((i) =>
    (i.type === 'tel' || phone.test((i.placeholder || '') + ' ' + (i.getAttribute('aria-label') || '') + ' ' + (i.name || ''))) && shown(i));
  if (!input) return null;
  const cards = [];
  for (let p = input.parentElement, d = 0; p && p !== document.body && d < 8; p = p.parentElement, d++) {
    const r = shown(p);
    if (!r) continue;
    if (r.width > innerWidth * 0.9 || r.height > innerHeight * 0.95) break;
    if (r.width >= 240 && r.height >= 150) cards.push([p, r]);
  }
  const hint = /扫码|二维码|qr|scan/i;
  for (const [card, cr] of cards) {
    const zoneW = Math.max(80, cr.width * 0.3), zoneH = Math.max(80, cr.height * 0.25);
    let best = null;
    for (const el of card.querySelectorAll('img, svg, canvas, i, span, div, a, button, [role=button]')) {
      if (el.querySelector('input, textarea')) continue;
      const r = shown(el);
      if (!r || r.width < 14 || r.height < 14 || r.width > 96 || r.height > 96) continue;
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      if (cx < cr.right - zoneW || cy > cr.top + zoneH) continue;
      const text = (el.innerText || '').trim();
      if (text.length > 6) continue;
      const tag = el.tagName.toLowerCase();
      const st = getComputedStyle(el);
      if (!['img', 'svg', 'canvas'].includes(tag) && st.backgroundImage === 'none') continue;
      const top = document.elementFromPoint(cx, cy);
      if (top && top !== el && !el.contains(top) && !top.contains(el)) continue;
      const name = text + ' ' + (el.getAttribute('alt') || '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' + (el.getAttribute('class') || '');
      const score = Math.hypot(cr.right - cx, cy - cr.top) - (st.cursor === 'pointer' ? 40 : 0) - (hint.test(name) ? 60 : 0);
      if (!best || score < best.score) best = {x: cx, y: cy, score: score, how: 'icon'};
    }
    if (best) return best;
  }
  if (blind && cards.length) {
    const cr = cards[cards.length - 1][1];
    return {x: cr.right - 22, y: cr.top + 22, how: 'corner'};
  }
  return null;
}
"""


# 候选链命中的元素还要像一张二维码：方形、边长 80–420 像素、看得见。
# 小红书创作平台登录框右上角那个「切到扫码」的小图标本身也是 data: 图片，会被宽松的候选命中，不能当成二维码回传。
# 返回 'ok'（是加载好的二维码）、'loading'（形状对，但图还在加载，比如刚刷新换了图）、'no'（不是）。
_QR_ELEMENT_JS = """
(el) => {
  const r = el.getBoundingClientRect();
  if (r.width < 80 || r.height < 80 || r.width > 420 || r.height > 420) return 'no';
  if (Math.abs(r.width - r.height) > Math.max(6, r.width * 0.06)) return 'no';
  const st = getComputedStyle(el);
  if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) < 0.5) return 'no';
  if (el.tagName.toLowerCase() === 'img' && !(el.complete && el.naturalWidth > 0)) return 'loading';
  return 'ok';
}
"""
# 每个候选最多看这么多个元素（页面上可能有好几个同类图片）。
QR_CANDIDATE_SCAN = 6


async def _qr_by_candidates(ctx: AdapterContext) -> tuple[Any, bool]:
    """按 login.qr 的候选链找一个加载好的、真像二维码的元素。

    返回 (定位器, 是否有二维码正在加载)。找到了返回 (定位器, False)；没找到但有形状对、图还在加载的，返回 (None, True)。
    """
    loading = False
    for index, selector in enumerate(ctx.selectors.candidates("login.qr")):
        try:
            group = ctx.page.locator(selector)
            count = min(await group.count(), QR_CANDIDATE_SCAN)
        except Exception:
            continue
        for nth in range(count):
            item = group.nth(nth)
            try:
                if not await item.is_visible():
                    continue
                verdict = await item.evaluate(_QR_ELEMENT_JS)
            except Exception:
                continue
            if verdict == "ok":
                _note_hit(ctx, "login.qr", index)
                return item, False
            if verdict == "loading":
                loading = True
    return None, loading


async def qr_image(ctx: AdapterContext) -> bytes | None:
    """登录二维码的图，只在内存里。先按 login.qr 的候选链找像二维码的元素截图；都没命中时按形状认，只截那一块。找不到返回 None。

    候选命中的二维码还在加载（刚刷新换图）时这一轮返回 None，等下一轮再取，也不改用形状识别，免得截到半张图。
    """
    qr, loading = await _qr_by_candidates(ctx)
    if qr is not None:
        png = await _qr_png(qr)
        if png:
            return png
    if loading:
        return None
    try:
        box = await ctx.page.evaluate(_QR_SHAPE_JS)
    except Exception:
        return None
    if not isinstance(box, dict):
        return None
    try:
        clip = {"x": float(box["x"]), "y": float(box["y"]), "width": float(box["w"]), "height": float(box["h"])}
        data = await ctx.page.screenshot(type="png", clip=clip, timeout=3000, animations="disabled")
    except Exception:
        return None
    if not data or len(data) > QR_MAX_BYTES:
        return None
    if ctx.hits.get("login.qr") != -3:
        ctx.hits["login.qr"] = -3
        ctx.log.info("选择器 login.qr 的候选都没命中，按形状认出了二维码")
    return bytes(data)


async def switch_to_qr(ctx: AdapterContext, attempt: int, *, allow_blind: bool = True) -> str:
    """登录页默认不是扫码（小红书创作平台默认是手机号短信登录）时切到扫码。返回这次用的办法，什么都没做返回空串。

    三种办法轮流试，上一种点了没切过去，下一次就换一种：
      entry   login.to_qr 的候选链（「扫码登录」页签、配置好的切换图标）
      icon    按位置找登录框右上角的小图标（页面改版、类名变了也认得出）
      corner  找不到图标时直接点登录框右上角（最多 QR_BLIND_MAX 次，由调用方控制）
    页面上既没有 login.to_qr 也没有手机号表单（login.form）时什么都不点，别的页面不乱点。

    小红书的切换图标是来回切的（点一下到扫码，再点一下回到手机号）。所以点过一次以后，只有手机号表单还在
    （说明上次没切过去，或者被切回来了）才再点；表单已经不见了就是已经在扫码模式，二维码只是还没加载出来，不能再点。
    """
    entry = await first_visible(ctx, "login.to_qr")
    form = await any_visible(ctx, "login.form")
    if entry is None and not form:
        return ""
    if attempt > 0 and not form:
        return ""
    order = ("entry", "icon", "corner")
    for step in range(len(order)):
        how = order[(attempt + step) % len(order)]
        if how == "entry":
            if entry is not None and await _click_locator(ctx, entry, "login.to_qr"):
                return how
            continue
        if not form or (how == "corner" and not allow_blind):
            continue
        try:
            point = await ctx.page.evaluate(_QR_CORNER_JS, how == "corner")
        except Exception:
            point = None
        if not isinstance(point, dict) or point.get("how") != how:
            continue
        try:
            await ctx.human.click_at(float(point["x"]), float(point["y"]))
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            ctx.log.info("点登录框右上角没有成功: %s", exc.__class__.__name__)
            continue
        return how
    return ""


async def qr_login(
    ctx: AdapterContext,
    *,
    logged_in: Any,
    timeout_s: float,
    surface: str | None = None,
    url: str | None = None,
    poll: float = QR_POLL_S,
    opener: Any = None,
    hint: str | None = None,
) -> None:
    """在一个登录页上等商家扫码，期间把进度回传给网页（契约第 28.3 节）。登录成功后返回，超时抛 timeout。

    url 不为空时先打开它；为空表示调用方已经停在登录页上。logged_in 是 async () -> bool，由适配器判断这个面登上了没有。
    两个面要分别登录时，每个面调一次，surface 传 creator / web。
    opener 是 async () -> bool：扫码框要先点「登录」才弹出来的页面（网页版），没看到二维码时由它去点开。
    hint 是二维码传不到网页上时给商家的一句话，不给用 QR_HINT。
    按选择器键驱动，除 login.qr 外都可以不配：
      login.qr       二维码元素，只截它；图变了再报一次。候选都没命中时按形状认（qr_image）
      login.scanned  「已扫码，请在手机上确认」的状态
      login.refresh  二维码过期后的「点击刷新」，看到就点
      login.to_qr    默认不是扫码登录时，切到扫码的入口；没配或没命中时按位置找（switch_to_qr）
      login.form     手机号登录表单。它在的时候表单上的「获取验证码」不算平台要求验证
      login.verify   扫码之后平台又要的身份验证（短信验证码）
    平台要求验证（滑块、扫码后的短信验证）时把窗口放到最前面等人处理，并告诉网页；处理完接着等扫码结果。
    找不到二维码时不带图上报并附上 hint，商家照旧到弹出的浏览器窗口里扫码。二维码图不落盘、不进日志。
    """
    await ctx.progress("opening", surface=surface)
    if url:
        await goto(ctx, url, allow_login=True)
    started = time.monotonic()
    deadline = started + min(max(1.0, float(timeout_s)), max(1.0, ctx.remaining()))
    stage = "opening"
    scanned_once = False
    qr_seen = False
    last_digest = ""
    last_sent = 0.0
    last_switch = 0.0
    last_open = 0.0
    switches = 0
    blind = 0

    async def blocked() -> bool:
        if await any_visible(ctx, "captcha.mask"):
            return True
        if scanned_once or qr_seen:
            # 扫码之后弹出来的短信验证里往往也有手机号输入框，这时不看 login.form。
            # 有的页面扫完不显示「扫码成功」、直接跳验证，所以出过二维码就按这个算。
            return await any_visible(ctx, "login.verify")
        return await login_verify_shown(ctx)

    while True:
        ctx.raise_if_cancelled()
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if await logged_in():
            return
        if await blocked():
            ctx.log.warning("登录时平台要求验证，等人在浏览器窗口里处理")
            await ctx.progress("scanned" if scanned_once else "qr", surface=surface, reason=VERIFY_HINT)
            waited_from = time.monotonic()
            cleared = await ctx.wait_for_human(VERIFY_HINT, blocked)
            deadline += time.monotonic() - waited_from
            if not cleared:
                if page_closed(ctx.page):
                    raise BrowserCrashed("浏览器已关闭")
                raise CaptchaRequired("登录时平台要求验证，没有在时限内完成")
            # 验证完可能回到二维码，也可能已经登上：重新报一次当前状态
            stage, last_digest = "opening", ""
            continue
        if await any_visible(ctx, "toast.rate"):
            raise RateLimited("登录太频繁，平台让稍后再试")
        if await any_visible(ctx, "toast.restricted"):
            raise AccountRestricted("账号被平台限制")
        now = time.monotonic()
        if await any_visible(ctx, "login.scanned"):
            scanned_once = True
            if stage != "scanned":
                stage = "scanned"
                await ctx.progress("scanned", surface=surface)
        else:
            if stage == "scanned":
                # 手机上取消了，页面回到二维码：哪怕图没变也要重新报一次，网页才会从「已扫码」退回来。
                last_digest = ""
            await _click_if_visible(ctx, "login.refresh")
            png = await qr_image(ctx)
            if png is None and now - last_switch >= QR_SWITCH_GAP_S:
                how = await switch_to_qr(ctx, switches, allow_blind=blind < QR_BLIND_MAX)
                if how:
                    switches += 1
                    last_switch = now
                    blind += how == "corner"
                    ctx.log.info("登录页默认不是扫码，已尝试切到扫码（第 %s 次，办法 %s）", switches, how)
                elif opener is not None and now - last_open >= QR_OPEN_GAP_S:
                    last_open = now
                    if await opener():
                        ctx.log.info("已点开登录框")
            if png:
                qr_seen = True
                digest = hashlib.sha256(png).hexdigest()
                if digest != last_digest and now - last_sent >= QR_MIN_GAP_S:
                    stage = "qr"
                    last_digest = digest
                    last_sent = now
                    ctx.log.info("登录二维码已回传（%s，%s 字节）", surface or "默认面", len(png))
                    await ctx.progress("qr", qr_png=png, surface=surface)
            elif stage in ("opening", "scanned") and now - started >= QR_GRACE_S * (2 if switches else 1):
                stage = "qr"
                # 之后一旦认出二维码，last_digest 为空，会马上带图再报一次，网页自己切回显示二维码
                last_digest = ""
                ctx.log.warning("登录页上没有找到二维码，请到弹出的浏览器窗口里扫码")
                await ctx.progress("qr", surface=surface, reason=hint or QR_HINT)
        if time.monotonic() >= deadline:
            raise AdapterError("timeout", "等待扫码登录超时")
        await asyncio.sleep(poll)


def failure_bits(exc: BaseException) -> tuple[str, str]:
    """异常 → (错误码, 给人看的原因)。"""
    if isinstance(exc, AdapterError):
        return exc.code, exc.message
    if isinstance(exc, TimeoutError):
        return "timeout", "操作超时"
    return "internal", str(exc) or exc.__class__.__name__


def _short(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


class BrowseRun:
    """一次浏览的账本：时长、预算、问了几次、做了什么。适配器只管页面怎么操作。

    时长按任务给的分钟数算，并且给收尾留出余量；环境变量 MK_BROWSE_MINUTE_S 可以把「一分钟」改短（测试用）。
    构造时就把结果挂到 ctx.partial：浏览中途出错，已经记下的部分照常上报。
    """

    def __init__(self, ctx: AdapterContext, topics: list[str], minutes: int, budget: dict | None, judge: Any):
        self.ctx = ctx
        self.topics = clean_topics(list(topics or []))
        self.minute_s = env_float("MK_BROWSE_MINUTE_S", 60.0)
        self.started = time.monotonic()
        left = ctx.remaining()
        margin = min(BROWSE_MARGIN_S, max(0.0, left) * 0.2)
        self.ends = min(self.started + _count(minutes) * self.minute_s, ctx.deadline - margin)
        self.span = max(0.001, self.ends - self.started)
        self.budget = {name: _count((budget or {}).get(name)) for name in BROWSE_ACTIONS}
        self.used = dict.fromkeys(BROWSE_ACTIONS, 0)
        self.calls = 0
        self._judge = judge
        self.result = BrowseResult(topics=list(self.topics))
        ctx.partial = self.result

    def time_left(self) -> float:
        return self.ends - time.monotonic()

    def expired(self) -> bool:
        return self.time_left() <= 0

    def tick(self) -> None:
        elapsed = max(0.0, time.monotonic() - self.started)
        self.result.minutes = max(1, int(round(elapsed / self.minute_s)))

    def seen(self, count: int) -> None:
        """这一屏看了几条内容。"""
        self.result.viewed += max(0, int(count))
        self.tick()

    def allow(self, action: str) -> bool:
        return action in self.used and self.used[action] < self.budget[action]

    async def dwell(self, low: float = 4.0, high: float = 9.0) -> None:
        """像人一样停一会儿：low 到 high 秒之间随机，不超过剩下的浏览时长，期间响应取消。

        「一分钟」被 MK_BROWSE_MINUTE_S 改短时，停留时间按同样的比例缩短。
        """
        seconds = random.uniform(low, high) * self.minute_s / 60.0
        end = min(time.monotonic() + seconds, self.ends)
        while True:
            self.ctx.raise_if_cancelled()
            left = end - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(min(0.5, left))

    async def ask(self, cards: list[dict]) -> list[dict]:
        """把这一屏的内容交给控制面判断，返回要做的动作 [{index, action, text, reason}]，index 是 cards 里的下标。

        cards 每条带 title、author、summary、kind（post / video）。每屏都可以调：次数（最多 6 次）在整段时长里摊开，
        没轮到、预算已经用完、控制面不可用时返回空清单（只看不动）。返回的动作已经按剩余预算裁过。
        """
        self.tick()
        if self._judge is None or not cards or self.calls >= JUDGE_CALLS:
            return []
        if not any(self.allow(name) for name in BROWSE_ACTIONS):
            return []
        if time.monotonic() - self.started < self.calls * self.span / JUDGE_CALLS:
            return []
        batch = list(cards)[:JUDGE_BATCH]
        items = []
        for index, card in enumerate(batch):
            entry = {
                "ref": str(index + 1),
                "title": _short(card.get("title"), 120),
                "author": _short(card.get("author"), 60),
                "summary": _short(card.get("summary"), 300),
                "kind": "video" if card.get("kind") == "video" else "post",
            }
            url = _short(card.get("url"), 500)
            if url:
                entry["url"] = url
            items.append(entry)
        self.calls += 1
        try:
            raw = await self._judge(items)
        except AdapterError:
            raise
        except Exception as exc:
            self.ctx.log.warning("这一屏没有拿到判断结果，只看不动: %s", exc.__class__.__name__)
            return []
        planned = dict(self.used)
        seen: set[tuple[str, str]] = set()
        picked = []
        for entry in raw or []:
            if not isinstance(entry, dict):
                continue
            ref = str(entry.get("ref") or "")
            action = str(entry.get("action") or "")
            if not ref.isdigit() or not 1 <= int(ref) <= len(batch):
                continue
            if action not in BROWSE_ACTIONS or (ref, action) in seen:
                continue
            text = str(entry.get("text") or "").strip()
            if action == "comment" and not text:
                continue
            # 同一批里也不能超预算。
            if planned[action] >= self.budget[action]:
                continue
            planned[action] += 1
            seen.add((ref, action))
            picked.append(
                {
                    "index": int(ref) - 1,
                    "action": action,
                    "text": text if action == "comment" else None,
                    "reason": _short(entry.get("reason"), 200),
                }
            )
        self.ctx.log.info("浏览：第 %s 次请控制面判断，报了 %s 条内容，要做 %s 个动作", self.calls, len(items), len(picked))
        return picked

    async def act(self, action: str, target: BrowseTarget, reason: str, run: Any, *, text: str | None = None) -> str:
        """做一个写动作并记账，返回 done / failed / uncertain / skipped。

        run 是 async () -> SendResult，里面照写任务的规矩做：点之前 mark_submitted()，之后正向确认，不重试。
        预算用完直接跳过。做完（不管成没成）先截图上传再记一条；成功和不确定都算用掉一次预算。
        风控、登录失效、页面变了、浏览器没了：记下这一条之后把异常抛出去，整次浏览停下。
        """
        ctx = self.ctx
        if not self.allow(action):
            return "skipped"
        ctx.raise_if_cancelled()
        state = "failed"
        error = None
        stop = None
        try:
            send = await run()
            if send.state == "sent":
                state = "done"
            elif send.state == "uncertain":
                state = "uncertain"
            error = send.error
        except CancelledJob:
            raise
        except Exception as exc:
            if not isinstance(exc, AdapterError) and page_closed(ctx.page):
                exc = BrowserCrashed("浏览器意外关闭")
            code, message = failure_bits(exc)
            state = "uncertain" if ctx.submitted and code not in EXPLICIT_REJECT else "failed"
            error = _short(message, 280)
            if code not in BROWSE_CONTINUE:
                stop = exc
        artifact = None
        if not page_closed(ctx.page):
            try:
                artifact = await ctx.shot_uploaded(f"browse-{action}")
            except Exception as exc:
                ctx.log.warning("浏览中的截图没有成功: %s", exc.__class__.__name__)
        if state in ("done", "uncertain"):
            self.used[action] += 1
        if state == "done":
            counter = BROWSE_COUNTERS[action]
            setattr(self.result, counter, getattr(self.result, counter) + 1)
        self.result.actions.append(
            BrowseAction(
                action=action,
                state=state,
                reason=reason or "",
                target=target,
                text=text if action == "comment" else None,
                artifact_id=artifact,
                error=error if state != "done" else None,
            )
        )
        ctx.reset_submitted()
        self.tick()
        ctx.log.info("浏览：%s 的结果是 %s", action, state)
        if stop is not None:
            raise stop
        return state

    def finish(self) -> BrowseResult:
        self.tick()
        self.result.summary = self.result.describe()
        return self.result


def _stream_json(body: str) -> dict | None:
    """抖音搜索的 stream 接口：一行十六进制长度、一行 JSON 交替出现。把各段的 data 合成一份；不是这种格式返回 None。"""
    parts = []
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            parts.append(obj)
    if not parts:
        return None
    merged: dict = {"status_code": 0, "data": [], "has_more": 0}
    for obj in parts:
        code = obj.get("status_code")
        if code not in (None, 0) and not merged["status_code"]:
            merged["status_code"] = code
            merged["status_msg"] = obj.get("status_msg")
        if isinstance(obj.get("data"), list):
            merged["data"].extend(obj["data"])
        if "has_more" in obj:
            merged["has_more"] = obj.get("has_more")
        if "cursor" in obj:
            merged["cursor"] = obj.get("cursor")
    return merged


class ResponseHub:
    """监听页面自己发出的响应并解析 JSON。不要主动发请求。"""

    def __init__(self, page: Any):
        self.page = page
        self.records: list[dict] = []
        self._waiters: list[tuple] = []
        self._lock = asyncio.Lock()
        page.on("response", self._on_response)

    async def _on_response(self, response: Any) -> None:
        try:
            ctype = (response.headers.get("content-type") or "").lower()
            if "json" not in ctype:
                return
            try:
                data = await response.json()
            except Exception:
                data = _stream_json((await response.body()).decode("utf-8", "replace"))
                if data is None:
                    return
            rec = {
                "url": response.url,
                "status": response.status,
                "method": response.request.method,
                "data": data,
            }
        except Exception:
            return
        async with self._lock:
            self.records.append(rec)
            for fut, pred in self._waiters:
                if fut.done():
                    continue
                try:
                    ok = pred(rec)
                except Exception:
                    ok = False
                if ok:
                    fut.set_result(rec)

    def find(self, predicate: Any) -> dict | None:
        """已经收到的响应里有没有符合条件的。不等待，适合和页面状态一起轮询。"""
        for rec in list(self.records):
            try:
                if predicate(rec):
                    return rec
            except Exception:
                continue
        return None

    async def wait(self, predicate: Any, timeout: float) -> dict:
        loop = asyncio.get_running_loop()
        async with self._lock:
            for rec in self.records:
                try:
                    if predicate(rec):
                        return rec
                except Exception:
                    continue
            fut = loop.create_future()
            self._waiters.append((fut, predicate))
        try:
            return await asyncio.wait_for(fut, max(0.2, timeout))
        finally:
            async with self._lock:
                self._waiters = [(f, p) for f, p in self._waiters if f is not fut]

    def detach(self) -> None:
        try:
            self.page.remove_listener("response", self._on_response)
        except Exception:
            pass
