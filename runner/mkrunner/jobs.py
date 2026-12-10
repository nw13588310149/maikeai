"""把任务分发给适配器，并把异常收成契约里的状态和错误码。

写任务在 mark_submitted() 之前记 failed；点过发送之后只有平台明确拒绝才记 failed，其余记 uncertain。
写任务无论结果如何都先截图上传，再上报。租约丢失（409）时丢弃，不再上报。
publish、带附图的 comment / reply_comment 也是写任务：分发之前先把素材下载到本机缓存，
下载失败记 failed（network），这时还没碰平台页面。
like、favorite、follow 是写任务，规则同上。browse 是读任务，但里面会做写动作：每个动作各自截图上传，
中途出错时已经做的部分照常上报（契约第 28.5 节）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

from mkrunner.adapters.base import EXPLICIT_REJECT, JUDGE_BATCH, JUDGE_CALLS, VERIFY_WAIT_S, AdapterError, BrowserCrashed, CancelledJob
from mkrunner.assets import AssetCache, AssetError
from mkrunner.client import ApiError, LeaseLost, NetworkError
from mkrunner.config import Settings
from mkrunner.evidence import Evidence
from mkrunner.human import Human
from mkrunner.reltime import parse_iso
from mkrunner.types import BrowseResult, Comment, FileRef, Item, PayloadError, PublishPost, UserRef, clean_topics

log = logging.getLogger("mkrunner.jobs")

WRITE_KINDS = {"reply_comment", "comment", "send_dm", "publish", "like", "favorite", "follow"}
# 这些任务碰到平台验证不停下来等人：扫码登录本身就在等人扫码
NO_VERIFY_KINDS = {"login"}
# 素材下载失败时上报的文案前缀；后面跟一句原因和下一步。
ASSET_FAILED = "素材下载失败"
# 浏览里每个动作的截图当场上传：最多试这么多次，传不上去留到任务结束再传一次，不拖住浏览。
SHOT_TRIES = 3
# 契约第 3 节执行端会上报的全部错误码。
RUNNER_ERROR_CODES = EXPLICIT_REJECT | frozenset({
    "selector_broken",
    "timeout",
    "network",
    "browser_crashed",
    "unsupported",
    "cancelled",
    "internal",
})
KINDS = {
    "login",
    "check_session",
    "search",
    "user_posts",
    "fetch_comments",
    "reply_comment",
    "comment",
    "send_dm",
    "sync_inbox",
    "publish",
    "browse",
    "like",
    "favorite",
    "follow",
}
CAPABILITY = {
    "search": "search",
    "user_posts": "user_posts",
    "fetch_comments": "comments",
    "reply_comment": "reply",
    "comment": "comment",
    "send_dm": "dm",
    "sync_inbox": "inbox",
    "publish": "publish",
    "browse": "browse",
    "like": "like",
    "favorite": "favorite",
    "follow": "follow",
}
CLOSED_TEXT = (
    "target closed",
    "has been closed",
    "browser closed",
    "context closed",
    "connection closed",
)


class DiscardResult(Exception):
    """租约已经不属于我们，结果必须丢掉。"""


def clip(text: str, limit: int = 280) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit]


def send_status(state: str) -> str:
    if state == "sent":
        return "done"
    if state == "uncertain":
        return "uncertain"
    return "failed"


def classify_failure(exc: BaseException, *, kind: str, submitted: bool) -> tuple[str, str, str]:
    """异常 → (status, error_code, error)。

    写任务以 mark_submitted() 为界：之前一律 failed。
    之后只有平台明确拒绝才是 failed，其余保持原来的错误码，但状态记 uncertain。
    """
    write = kind in WRITE_KINDS
    if isinstance(exc, AdapterError):
        code = exc.code
        message = clip(exc.message)
    elif isinstance(exc, TimeoutError):
        code = "timeout"
        message = "任务执行超时"
    else:
        code = "internal"
        message = clip(str(exc) or exc.__class__.__name__)
    if write and submitted and code not in EXPLICIT_REJECT:
        return "uncertain", code, message
    return "failed", code, message


def normalize_browser_error(exc: BaseException) -> BaseException:
    if isinstance(exc, AdapterError):
        return exc
    text = str(exc).lower()
    if any(bit in text for bit in CLOSED_TEXT):
        return BrowserCrashed("浏览器意外关闭")
    return exc


def parse_since(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if value:
        return parse_iso(str(value))
    return datetime(1970, 1, 1, tzinfo=timezone.utc)


def parse_publish(payload: Any) -> PublishPost:
    """解析 publish 任务的载荷。载荷不合规按 internal 报失败，报错里写明是哪个字段。"""
    try:
        return PublishPost.from_payload(payload)
    except PayloadError as exc:
        raise AdapterError("internal", str(exc)) from exc


def parse_browse(payload: Any) -> tuple[list[str], int, dict]:
    """解析 browse 任务的载荷 {topics, minutes, budget}。时长不是正整数按 internal 报失败；预算缺的项按 0（不做）。"""
    data = payload if isinstance(payload, dict) else {}
    try:
        minutes = int(data.get("minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0
    if minutes <= 0:
        raise AdapterError("internal", "浏览任务的数据不正确：minutes 应该是大于 0 的分钟数")
    budget = data.get("budget") if isinstance(data.get("budget"), dict) else {}
    return clean_topics(data.get("topics")), minutes, dict(budget)


def optional_item(payload: dict) -> Item | None:
    raw = payload.get("item")
    return Item.from_dict(raw) if isinstance(raw, dict) else None


def parse_comment_images(payload: Any) -> list[FileRef]:
    """评论/回复载荷里的附图。没有就空列表；写法不对按 PayloadError。"""
    data = payload if isinstance(payload, dict) else {}
    raw = data.get("images")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise PayloadError("评论任务的数据不正确：images 应该是文件引用列表")
    return [FileRef.from_dict(item, f"images[{index}]") for index, item in enumerate(raw)]


async def invoke(
    adapter: Any,
    kind: str,
    ctx: Any,
    payload: dict,
    *,
    post: PublishPost | None = None,
    images: list[FileRef] | None = None,
    judge: Any = None,
) -> Any:
    """按任务种类调用适配器。publish / 带图评论的文件由调用方先备好本机路径再传进来；browse 的 judge 回调也由调用方给。"""
    payload = payload or {}
    if kind == "browse":
        topics, minutes, budget = parse_browse(payload)
        return await adapter.browse(ctx, topics, minutes, budget, judge)
    if kind == "like":
        return await adapter.like(ctx, Item.from_dict(payload.get("item")))
    if kind == "favorite":
        return await adapter.favorite(ctx, Item.from_dict(payload.get("item")))
    if kind == "follow":
        return await adapter.follow(ctx, UserRef.from_dict(payload.get("user")), optional_item(payload))
    if kind == "publish":
        if post is None:
            post = parse_publish(payload)
        # 适配器拿到的每个文件都必须已经在本机；没有本地路径说明素材还没下载，不能去碰发布页。
        if any(not ref.path for ref in post.files()):
            raise AdapterError("internal", "素材还没有下载到本机，无法发布")
        return await adapter.publish(ctx, post)
    if kind == "login":
        return await adapter.login(ctx, int(payload.get("timeout_s") or 60))
    if kind == "check_session":
        return await adapter.check_session(ctx)
    if kind == "search":
        return await adapter.search(
            ctx,
            str(payload.get("keyword") or ""),
            int(payload.get("limit") or 10),
            str(payload.get("sort") or "general"),
        )
    if kind == "user_posts":
        url = str(payload.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise AdapterError("internal", "对标账号任务的数据不完整：没有主页链接")
        return await adapter.user_posts(ctx, url, int(payload.get("limit") or 10))
    if kind == "fetch_comments":
        return await adapter.fetch_comments(
            ctx,
            Item.from_dict(payload.get("item")),
            int(payload.get("limit") or 10),
            int(payload.get("max_age_days") or 0),
        )
    if kind == "reply_comment":
        images = list(images or ())
        if any(not ref.path for ref in images):
            raise AdapterError("internal", "素材还没有下载到本机，无法回复")
        return await adapter.reply_comment(
            ctx,
            Item.from_dict(payload.get("item")),
            Comment.from_dict(payload.get("comment")),
            str(payload.get("text") or ""),
            images=images,
        )
    if kind == "comment":
        images = list(images or ())
        if any(not ref.path for ref in images):
            raise AdapterError("internal", "素材还没有下载到本机，无法评论")
        return await adapter.comment(
            ctx,
            Item.from_dict(payload.get("item")),
            str(payload.get("text") or ""),
            images=images,
        )
    if kind == "send_dm":
        return await adapter.send_dm(
            ctx,
            UserRef.from_dict(payload.get("user")),
            str(payload.get("text") or ""),
            optional_item(payload),
        )
    if kind == "sync_inbox":
        kinds = list(payload.get("kinds") or ["dm", "comment"])
        return await adapter.sync_inbox(ctx, parse_since(payload.get("since")), kinds)
    raise AdapterError("unsupported", f"未知任务 {kind}")


def wrap_result(kind: str, value: Any, *, remote: bool, storage_state: dict | None) -> tuple:
    if kind == "login":
        result = {"profile": value.as_dict()}
        if remote and storage_state:
            result["storage_state"] = storage_state
        return result, "done", None, None
    if kind == "check_session":
        if value is None:
            return {"logged_in": False}, "done", None, None
        return {"logged_in": True, "profile": value.as_dict()}, "done", None, None
    if kind in ("search", "user_posts"):
        return {"items": [item.as_dict() for item in value]}, "done", None, None
    if kind == "fetch_comments":
        return {"comments": [item.as_dict() for item in value]}, "done", None, None
    if kind == "sync_inbox":
        return {"threads": [item.as_dict() for item in value]}, "done", None, None
    if kind == "browse":
        return value.as_dict(), "done", None, None
    if kind == "publish":
        # publish 的结果在 SendResult 之外多带一个 url（作品地址，拿不到为空串）。
        return value.as_publish_dict(), send_status(value.state), value.error_code, value.error
    if kind in WRITE_KINDS:
        return value.as_dict(), send_status(value.state), value.error_code, value.error
    raise AdapterError("unsupported", f"未知任务 {kind}")


def write_result(result: dict, status: str, error_code: str | None, error: str | None, *, kind: str = "") -> dict:
    """写任务的 result 一律是 SendResult 的结构；没走到适配器返回的（异常、取消）在这里补齐。"""
    if isinstance(result, dict) and result.get("state"):
        filled = dict(result)
    else:
        filled = {
            "state": "uncertain" if status == "uncertain" else "failed",
            "platform_ref": None,
            "error_code": error_code,
            "error": error,
        }
    if kind == "publish":
        filled["url"] = str(filled.get("url") or "")
    return filled


class JobRunner:
    def __init__(self, settings: Settings, client: Any, browsers: Any, selectors: Any, registry: dict, live: Any = None):
        self.settings = settings
        # 实时查看（契约第 30.3 节）：任务开始、结束和途中的几句话交给它；没有接（测试、老控制面）就什么都不做。
        self.live = live
        self.client = client
        self.browsers = browsers
        self.selectors = selectors
        self.registry = registry
        self.assets = AssetCache(settings.assets_dir, client)
        self.lock = asyncio.Lock()
        self.events: dict[str, asyncio.Event] = {}
        self.contexts: dict[str, object] = {}
        self.pre_cancelled: set[str] = set()
        # 执行中途（上传截图、问控制面）发现租约已经不是自己的任务：停下来，结果丢弃。
        self.lost: set[str] = set()

    async def request_cancel(self, job_id: Any) -> None:
        key = str(job_id)
        async with self.lock:
            ctx = self.contexts.get(key)
            if ctx is not None and getattr(ctx, "submitted", False):
                log.info("任务 %s 已经点过发送，不取消", key)
                return
            event = self.events.get(key)
            if event is None:
                self.pre_cancelled.add(key)
                return
            event.set()

    async def _take_cancel(self, key: str) -> bool:
        async with self.lock:
            if key in self.pre_cancelled:
                self.pre_cancelled.discard(key)
                return True
            self.events[key] = asyncio.Event()
            return False

    def _budget(self, job: dict) -> float:
        try:
            lease = int(job.get("lease_seconds") or 60)
        except (TypeError, ValueError):
            lease = 60
        return max(5.0, float(lease - 20))

    def _expire_at(self, started: float, job: dict) -> float:
        try:
            lease = int(job.get("lease_seconds") or 60)
        except (TypeError, ValueError):
            lease = 60
        return started + lease + 20

    def _ids(self, job: dict) -> tuple[Any, str]:
        account = job.get("account") if isinstance(job.get("account"), dict) else {}
        account_id = job.get("account_id")
        if account_id is None:
            account_id = account.get("id")
        return account_id, str(job.get("kind") or "")

    def _show_wanted(self, account_id: Any) -> bool:
        return self.live is not None and self.live.wants_show(account_id)

    async def execute(self, job: dict) -> None:
        """执行一个任务并上报。前后各记一句给实时查看。"""
        account_id, kind = self._ids(job)
        job_id = job.get("id")
        if self.live is not None:
            self.live.begin(account_id, job_id, kind, job.get("payload"))
        outcome = None
        try:
            outcome = await self._execute(job)
        finally:
            if self.live is not None:
                status, result, error = outcome or ("failed", {}, "任务中断，结果没有上报")
                self.live.end(account_id, job_id, kind, status, result, error)

    async def _execute(self, job: dict) -> tuple | None:
        started = time.monotonic()
        kind = str(job.get("kind") or "")
        key = str(job.get("id"))
        if await self._take_cancel(key):
            cancelled: dict = {}
            if kind in WRITE_KINDS:
                cancelled = write_result({}, "failed", "cancelled", "任务已取消", kind=kind)
            elif kind == "browse":
                cancelled = BrowseResult().as_dict()
            await self._safe_report(job, "failed", cancelled, "cancelled", "任务已取消", [], started)
            return "failed", cancelled, "任务已取消"
        account = job.get("account") if isinstance(job.get("account"), dict) else {}
        account_id = job.get("account_id")
        if account_id is None:
            account_id = account.get("id")
        platform = str(job.get("platform") or account.get("platform") or "")
        ctx = None
        status = "failed"
        result: dict = {}
        error_code = None
        error = None
        log.info("任务 %s 开始：%s，账号 %s", key, kind, account_id)
        try:
            try:
                outcome = await self._run(job, kind, key, account, account_id, platform)
                ctx, status, result, error_code, error, _pinned = outcome
            except DiscardResult:
                log.warning("任务 %s 租约丢失，丢弃结果", key)
                return None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                held = self.contexts.get(key)
                if held is not None:
                    ctx = held
                log.exception("任务 %s 执行失败", key)
                exc = normalize_browser_error(exc)
                submitted = bool(ctx is not None and ctx.submitted)
                status, error_code, error = classify_failure(exc, kind=kind, submitted=submitted)
                if getattr(exc, "code", None) == "browser_crashed":
                    await self.browsers.drop(account_id)
        finally:
            self.contexts.pop(key, None)
            self.events.pop(key, None)
            if kind == "login" and not self._show_wanted(account_id):
                await self.browsers.conceal(account_id)
            self.browsers.unpin(account_id)
        if key in self.lost:
            self.lost.discard(key)
            log.warning("任务 %s 执行中租约丢失，丢弃结果", key)
            return None
        if kind in WRITE_KINDS:
            result = write_result(result, status, error_code, error, kind=kind)
        elif kind == "browse" and not result:
            # 浏览中途出错：已经看过、做过的部分照常上报，外层状态和错误码说明停在哪。
            partial = getattr(ctx, "partial", None) if ctx is not None else None
            result = partial.as_dict() if isinstance(partial, BrowseResult) else BrowseResult().as_dict()
        artifact_ids = []
        if self._wants_shot(kind, status, error_code):
            try:
                # 浏览正常结束时不补拍，只把之前没传上去的截图再传一次。
                artifact_ids = await self._shots(ctx, job, started, final=not (kind == "browse" and status == "done"))
            except DiscardResult:
                log.warning("任务 %s 上传截图时租约丢失，丢弃结果", key)
                return None
        log.info("任务 %s 结束：%s %s，用时 %.1f 秒", key, status, error_code or "", time.monotonic() - started)
        await self._safe_report(job, status, result, error_code, error, artifact_ids, started)
        return status, result, error

    def _wants_shot(self, kind: str, status: str, error_code: str | None) -> bool:
        """任务结束时要不要截图上传。

        写任务不管结果如何都要；浏览出错时留一张，方便看停在什么页面。
        其他读任务只在「页面变了」（selector_broken）时留一张；登录任务除外，登录页上有二维码，不截。
        """
        if kind in WRITE_KINDS or kind == "browse":
            return True
        return status != "done" and error_code == "selector_broken" and kind != "login"

    async def _run(self, job: dict, kind: str, key: str, account: dict, account_id: Any, platform: str) -> tuple:
        adapter = self.registry.get(platform)
        if kind not in KINDS or adapter is None:
            return None, "failed", {}, "unsupported", "不支持的任务或平台", False
        needed = CAPABILITY.get(kind)
        if needed and needed not in adapter.capabilities:
            return None, "failed", {}, "unsupported", "当前平台不支持这个操作", False
        account = dict(account)
        account["id"] = account_id
        account.setdefault("platform", platform)
        budget = self._budget(job)
        deadline = time.monotonic() + budget
        post = None
        images: list[FileRef] = []
        if kind == "publish":
            # 先解析载荷、把素材下到本机，再开浏览器。下载和后面的页面操作共用同一个任务时限。
            post = parse_publish(job.get("payload"))
            await self._fetch_assets(job, key, post.files(), deadline)
        elif kind in ("comment", "reply_comment"):
            images = parse_comment_images(job.get("payload"))
            if images:
                await self._fetch_assets(job, key, images, deadline)
        self.browsers.pin(account_id)
        page = await self.browsers.acquire(account)
        if kind == "login":
            await self.browsers.present(account_id)
        elif self._show_wanted(account_id):
            # 商家点了「显示浏览器窗口」：任务一开始就把窗口放回屏幕上。
            await self.browsers.present(account_id)
            self.live.mark_presented(account_id)
        left = deadline - time.monotonic()
        if left <= 0:
            raise AdapterError("timeout", "任务已到时限")
        from mkrunner.adapters.base import AdapterContext

        event = self.events.get(key) or asyncio.Event()
        # 碰到平台验证（验证码、短信验证）时停在当前页面等人：把浏览器窗口弹到最前面，总时限多留出等人的时间。
        # 扫码登录期间如果弹出滑块或短信验证同样暂停并置顶窗口，只是不向控制面发 verify 阶段（控制面按登录进度展示）。
        verify = kind not in NO_VERIFY_KINDS
        ctx = AdapterContext(
            account_id=account_id,
            platform=platform,
            page=page,
            context=self.browsers.context_for(account_id),
            selectors=self.selectors.for_platform(platform),
            human=Human(page, self.settings.human_speed),
            evidence=Evidence(page, self.settings.shots_dir),
            log=logging.getLogger(f"mkrunner.adapters.{platform}"),
            remote=str(account.get("runtime") or "") == "cloud",
            deadline=deadline,
            cancel_event=event,
            reporter=self._reporter(job) if kind == "login" else None,
            uploader=self._uploader(job, key, event) if kind == "browse" else None,
            login_url=getattr(adapter, "is_login_url", None),
            surfaces=(job.get("payload") or {}).get("surfaces") if isinstance(job.get("payload"), dict) else None,
            tracer=self.live.tracer(account_id, job.get("id"), kind) if self.live is not None else None,
            verify_hook=self._verify_hook(job, account_id, report_api=verify),
            ai_resolver=self._element_resolver(platform, page),
        )
        self.contexts[key] = ctx
        judge = self._judge(job, key, event, deadline) if kind == "browse" else None
        raw = await asyncio.wait_for(
            invoke(adapter, kind, ctx, job.get("payload") or {}, post=post, images=images, judge=judge),
            timeout=left + VERIFY_WAIT_S,
        )
        storage = None
        if kind == "login" and ctx.remote:
            storage = await self.browsers.storage_state(account_id)
        result, status, error_code, error = wrap_result(
            kind,
            raw,
            remote=ctx.remote,
            storage_state=storage,
        )
        return ctx, status, result, error_code, error, True

    def _reporter(self, job: dict) -> Any:
        """登录任务的进度上报回调。尽力而为：报不上去只记一行日志，日志里不出现请求内容。"""
        job_id = job.get("id")
        token = job.get("lease_token") or ""

        async def report(stage: str, qr_png: bytes | None, surface: str | None, reason: str | None = None) -> None:
            try:
                await self.client.progress(job_id, token, stage, qr_png=qr_png, surface=surface, reason=reason)
            except (NetworkError, ApiError, LeaseLost) as exc:
                log.info("任务 %s 的进度 %s 没有报上去: %s", job_id, stage, exc.__class__.__name__)

        return report

    def _verify_hook(self, job: dict, account_id: Any, *, report_api: bool = True) -> Any:
        """任务碰到平台验证时叫人：把这个号的浏览器窗口放到屏幕最前面，必要时告诉控制面「在等验证」（网页会弹窗提醒）。

        尽力而为：窗口没摆出来、进度没报上去都只记日志，不影响等待本身。
        """
        job_id = job.get("id")
        token = job.get("lease_token") or ""
        stages = {"start": "verify", "done": "verified", "timeout": "verify_timeout"}

        async def hook(stage: str, reason: str) -> None:
            if stage == "start":
                log.warning("任务 %s：平台要求验证，已暂停 AI 并将浏览器窗口弹到屏幕最前面等人处理", job_id)
                try:
                    if self.live is not None:
                        self.live.mark_verifying(account_id, True)
                    await self.browsers.present(account_id)
                except Exception as exc:
                    log.info("任务 %s 没能把浏览器窗口放到前面: %s", job_id, exc.__class__.__name__)
            elif self.live is not None:
                self.live.mark_verifying(account_id, False)
            if not report_api:
                return
            try:
                wait_s = int(VERIFY_WAIT_S) if stage == "start" else None
                await self.client.progress(job_id, token, stages.get(stage, stage), reason=reason, wait_s=wait_s)
            except (NetworkError, ApiError, LeaseLost) as exc:
                log.info("任务 %s 的验证进度 %s 没有报上去: %s", job_id, stage, exc.__class__.__name__)

        return hook

    def _lose(self, key: str, event: asyncio.Event) -> None:
        self.lost.add(key)
        event.set()

    def _uploader(self, job: dict, key: str, event: asyncio.Event) -> Any:
        """浏览任务里每个动作的截图当场上传，返回 artifact_id；传不上去返回 None，图留到任务结束再传。"""

        async def upload(path: Any) -> Any:
            delay = 1.0
            for attempt in range(SHOT_TRIES):
                try:
                    data = await self.client.upload_artifact(job["id"], job.get("lease_token") or "", path)
                except LeaseLost:
                    self._lose(key, event)
                    return None
                except NetworkError as exc:
                    log.warning("截图上传失败（第 %s 次）: %s", attempt + 1, exc)
                    await asyncio.sleep(delay)
                    delay *= 2
                    continue
                except (ApiError, OSError) as exc:
                    log.error("截图上传被放弃: %s", exc)
                    return None
                artifact = data.get("artifact_id") if isinstance(data, dict) else None
                if artifact is not None:
                    try:
                        path.unlink()
                    except OSError:
                        log.info("删除截图失败: %s", path)
                return artifact
            return None

        return upload

    def _element_resolver(self, platform: str, page: Any) -> Any:
        """把当前页面的可读文本、结构和小截图交给控制面，请它返回可在本机验证的候选选择器。"""

        async def resolve(key: str, scope: Any) -> list[str]:
            del scope
            if self.client is None:
                return []
            try:
                body = page.locator("body")
                text = str((await body.inner_text(timeout=2000)) or "")[:8000]
                html = str(
                    (await body.evaluate("element => element.outerHTML")) or ""
                )[:20000]
                screenshot = await page.screenshot(type="jpeg", quality=45, full_page=False)
                data = await self.client.resolve_element(
                    platform=platform,
                    key=key,
                    url=str(page.url or ""),
                    text=text,
                    html=html,
                    screenshot=screenshot,
                )
            except Exception as exc:
                log.info("AI 解析页面元素失败：%s", exc.__class__.__name__)
                return []
            selectors = data.get("selectors") if isinstance(data, dict) else []
            return [item for item in selectors if isinstance(item, str) and item.strip()][:6] if isinstance(selectors, list) else []

        return resolve

    def _judge(self, job: dict, key: str, event: asyncio.Event, deadline: float) -> Any:
        """浏览任务的 judge 回调：把一屏内容报给控制面，拿回动作清单（契约第 28.5 节）。

        一次最多 12 条、一次浏览最多 6 次。控制面没有这个接口、网络不通、返回看不懂：一律当作空清单，只看不动。
        租约丢了（409 lease_lost）：让浏览停下，结果丢弃。其他 409（任务已结束、次数用完）：后面不再问，
        已经做的照常上报，收不收由结果接口决定。
        """
        calls = 0

        async def judge(items: list[dict]) -> list[dict]:
            nonlocal calls
            if calls >= JUDGE_CALLS or not items:
                return []
            calls += 1
            left = deadline - time.monotonic()
            if left <= 1:
                return []
            try:
                return await asyncio.wait_for(
                    self.client.judge(job["id"], job.get("lease_token") or "", list(items)[:JUDGE_BATCH]),
                    timeout=min(60.0, left),
                )
            except LeaseLost:
                self._lose(key, event)
            except ApiError as exc:
                if exc.status == 409:
                    calls = JUDGE_CALLS
                log.warning("任务 %s 的 judge 请求被拒绝，这一屏只看不动: %s", job.get("id"), exc)
            except (NetworkError, TimeoutError) as exc:
                log.warning("任务 %s 的 judge 请求没有成功，这一屏只看不动: %s", job.get("id"), exc.__class__.__name__)
            return []

        return judge

    async def _fetch_assets(self, job: dict, key: str, refs: list[FileRef], deadline: float) -> None:
        """写任务前把引用的全部文件下载到本机缓存，并把本地路径填进各个 FileRef。

        下载发生在提交之前，任何下载失败都报 failed（network）：内容肯定没有发出去，不是 uncertain。
        下载期间响应取消（cancel_event）和任务时限；租约丢了就丢弃结果。
        """
        event = self.events.get(key) or asyncio.Event()
        if event.is_set():
            raise CancelledJob("任务已取消")
        left = deadline - time.monotonic()
        if left <= 0:
            raise AdapterError("network", f"{ASSET_FAILED}：任务已到时限，请稍后重试")
        work = asyncio.create_task(self.assets.ensure_all(job, refs))
        stop = asyncio.create_task(event.wait())
        try:
            await asyncio.wait({work, stop}, timeout=left, return_when=asyncio.FIRST_COMPLETED)
            if work.done():
                work.result()
                return
            if stop.done():
                raise CancelledJob("任务已取消")
            raise AdapterError("network", f"{ASSET_FAILED}：在任务时限内没有下载完，请稍后重试")
        except LeaseLost:
            raise DiscardResult()
        except AssetError as exc:
            raise AdapterError("network", f"{ASSET_FAILED}：{exc.message}") from exc
        finally:
            # 被取消、到时限或者执行端正在退出：停掉还在下的那一份，临时文件由下载方自己清理。
            for task in (work, stop):
                if not task.done():
                    task.cancel()
            await asyncio.gather(work, stop, return_exceptions=True)

    async def _shots(self, ctx: Any, job: dict, started: float, *, final: bool = True) -> list:
        """把任务留下的截图传上去，返回 artifact_id 列表。final 为真时先给当前页面补拍一张。"""
        if ctx is None:
            return []
        if final:
            try:
                await ctx.shot(str(job.get("kind") or "job"))
            except Exception:
                log.exception("任务 %s 截图失败", job.get("id"))
        ids = []
        for path in list(ctx.evidence.paths):
            art = await self._upload(job, path, started)
            if art is not None:
                ids.append(art)
                try:
                    path.unlink()
                except OSError:
                    log.info("删除截图失败: %s", path)
        return ids

    async def _upload(self, job: dict, path: Any, started: float) -> Any:
        delay = 1.0
        while True:
            try:
                data = await self.client.upload_artifact(job["id"], job.get("lease_token") or "", path)
            except LeaseLost:
                raise DiscardResult()
            except NetworkError as exc:
                if time.monotonic() > self._expire_at(started, job):
                    log.error("截图上传失败且租约已过期: %s", exc)
                    return None
                log.warning("截图上传失败，将重试: %s", exc)
                await asyncio.sleep(delay)
                delay = min(30.0, delay * 2)
                continue
            except (ApiError, OSError) as exc:
                log.error("截图上传被放弃: %s", exc)
                return None
            if isinstance(data, dict):
                return data.get("artifact_id")
            return None

    async def _safe_report(
        self,
        job: dict,
        status: str,
        result: dict,
        error_code: str | None,
        error: str | None,
        artifact_ids: list,
        started: float,
    ) -> None:
        try:
            await self._report(job, status, result, error_code, error, artifact_ids, started)
        except DiscardResult:
            log.warning("任务 %s 租约丢失，丢弃结果", job.get("id"))

    async def _report(
        self,
        job: dict,
        status: str,
        result: dict,
        error_code: str | None,
        error: str | None,
        artifact_ids: list,
        started: float,
    ) -> None:
        body = {
            "lease_token": job.get("lease_token") or "",
            "status": status,
            "result": result if isinstance(result, dict) else {},
            "duration_ms": max(0, int((time.monotonic() - started) * 1000)),
        }
        if job.get("kind") in WRITE_KINDS or artifact_ids:
            body["artifact_ids"] = list(artifact_ids or [])
        if status != "done":
            body["error_code"] = error_code or "internal"
            body["error"] = clip(error or "任务失败")
        delay = 1.0
        while True:
            try:
                await self.client.report(job["id"], body)
                return
            except LeaseLost:
                raise DiscardResult()
            except NetworkError as exc:
                if time.monotonic() > self._expire_at(started, job):
                    log.error("上报任务 %s 失败且租约已过期: %s", job.get("id"), exc)
                    return
                log.warning("上报任务 %s 失败，将重试: %s", job.get("id"), exc)
                await asyncio.sleep(delay)
                delay = min(30.0, delay * 2)
            except ApiError as exc:
                log.error("上报任务 %s 被拒绝: %s", job.get("id"), exc)
                return
