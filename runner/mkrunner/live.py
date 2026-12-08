"""实时查看（契约第 30.3 节）：把「账号现在在干什么」的几句话，和有人在看时的页面画面，传给控制面。

只传给商家看的话和压缩过的页面截图。登录任务期间不传画面（登录页上有二维码）。
报不上去不影响任务：话留在内存里的一个短队列里，满了丢最早的；画面丢了就丢了。
控制面没有这个接口（老版本）时自己停掉。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from mkrunner.client import ApiError, AuthRevoked, NetworkError

log = logging.getLogger("mkrunner.live")

MAX_EVENTS = 400
BATCH = 60
# 有任务在跑或者有人在看时多久报一次；空闲时多久问一次（只为了知道商家有没有点「显示浏览器窗口」）。
ACTIVE_S = 2.0
IDLE_S = 8.0
FRAME_MAX_BYTES = 400 * 1024
FRAME_QUALITY = 45
# 这些任务期间不传画面：登录页上有二维码。
NO_FRAME_KINDS = frozenset({"login"})

KIND_LABELS = {
    "login": "扫码登录",
    "check_session": "检查登录状态",
    "search": "搜索关键词",
    "user_posts": "进主页看作品",
    "fetch_comments": "读评论",
    "reply_comment": "回复评论",
    "comment": "发评论",
    "send_dm": "发私信",
    "sync_inbox": "同步消息",
    "publish": "发布作品",
    "browse": "浏览养号",
    "like": "点赞",
    "favorite": "收藏",
    "follow": "关注",
}


def _short(value: Any, limit: int = 24) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def describe(kind: str, payload: Any) -> str:
    """任务开始时的一句话：做什么、对谁做。只取标题、昵称、关键词这些商家本来就看得到的东西。"""
    data = payload if isinstance(payload, dict) else {}
    label = KIND_LABELS.get(kind, kind or "任务")
    item = data.get("item") if isinstance(data.get("item"), dict) else {}
    user = data.get("user") if isinstance(data.get("user"), dict) else {}
    comment = data.get("comment") if isinstance(data.get("comment"), dict) else {}
    bits = []
    if kind == "search" and data.get("keyword"):
        bits.append(f"「{_short(data.get('keyword'))}」")
    if kind == "user_posts":
        # 养号进潜在客户的主页（契约第 30.2 节），或者获客号看对标账号
        who = _short(data.get("name"), 16)
        if data.get("nurture"):
            label = "进潜在客户的主页"
        if who:
            bits.append(who)
    if item.get("title"):
        bits.append(f"作品《{_short(item.get('title'))}》")
    elif item.get("author_name"):
        bits.append(f"{_short(item.get('author_name'), 16)} 的作品")
    if kind == "reply_comment" and isinstance(comment.get("user"), dict) and comment["user"].get("nickname"):
        bits.append(f"回复 {_short(comment['user'].get('nickname'), 16)}")
    if kind in ("follow", "send_dm") and user.get("nickname"):
        bits.append(_short(user.get("nickname"), 16))
    if kind == "browse" and data.get("minutes"):
        bits.append(f"{data.get('minutes')} 分钟")
    if kind == "publish" and data.get("title"):
        bits.append(f"《{_short(data.get('title'))}》")
    return "开始：" + label + ("（" + "，".join(bits) + "）" if bits else "")


def conclude(kind: str, status: str, result: Any, error: str | None) -> tuple[str, str]:
    """任务结束时的一句话和级别（info / warn / error）。"""
    label = KIND_LABELS.get(kind, kind or "任务")
    data = result if isinstance(result, dict) else {}
    if status == "done":
        if kind in ("search", "user_posts"):
            return f"完成：{label}，找到 {len(data.get('items') or [])} 条作品", "info"
        if kind == "fetch_comments":
            return f"完成：{label}，读到 {len(data.get('comments') or [])} 条", "info"
        if kind == "check_session":
            return ("完成：登录状态正常" if data.get("logged_in") else "登录已失效，需要重新扫码"), ("info" if data.get("logged_in") else "warn")
        if kind == "browse" and data.get("summary"):
            return "完成：" + _short(data.get("summary"), 120), "info"
        return f"完成：{label}", "info"
    reason = _short(error or "没有成功", 120)
    if status == "uncertain":
        return f"结果不确定：{label}（{reason}）", "warn"
    return f"没有成功：{label}（{reason}）", "error"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class LiveFeed:
    def __init__(self, client: Any, browsers: Any):
        self.client = client
        self.browsers = browsers
        self.events: deque[dict] = deque(maxlen=MAX_EVENTS)
        self.running: dict[str, dict] = {}
        self.watch: set[str] = set()
        self.show: set[str] = set()
        self._muted: set[str] = set()
        self.supported = True
        self._wake = asyncio.Event()
        self._shown: set[str] = set()
        # 正在等用户处理验证（验证码/短信验证）的账号：期间绝不把窗口藏回屏幕外。
        self._verifying: set[str] = set()
        # 商家自己把「显示」出来的窗口关掉了：这次就不再一关一开。网页上把开关关掉再打开才重新打开。
        self._closed_by_user: set[str] = set()

    # ---- 任务这边调用 ----

    def note(self, account_id: Any, job_id: Any, kind: str, text: str, level: str = "info") -> None:
        if not self.supported or account_id is None:
            return
        self.events.append(
            {
                "account_id": account_id,
                "job_id": job_id,
                "kind": kind,
                "level": level if level in ("info", "warn", "error") else "info",
                "text": str(text or "")[:200],
                "at": now_iso(),
            }
        )
        self._wake.set()

    def tracer(self, account_id: Any, job_id: Any, kind: str) -> Any:
        def trace(text: str) -> None:
            self.note(account_id, job_id, kind, text)

        return trace

    def begin(self, account_id: Any, job_id: Any, kind: str, payload: Any) -> None:
        self.running[str(account_id)] = {"job_id": job_id, "kind": kind, "since": time.monotonic()}
        self.note(account_id, job_id, kind, describe(kind, payload))

    def end(self, account_id: Any, job_id: Any, kind: str, status: str, result: Any, error: str | None) -> None:
        text, level = conclude(kind, status, result, error)
        self.note(account_id, job_id, kind, text, level)
        held = self.running.get(str(account_id))
        if held is not None and str(held.get("job_id")) == str(job_id):
            self.running.pop(str(account_id), None)

    def wants_show(self, account_id: Any) -> bool:
        return str(account_id) in self.show

    # ---- 循环 ----

    def _active(self) -> bool:
        return bool(self.running or self.watch or self.events)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set() and self.supported:
            try:
                await self.tick()
            except AuthRevoked:
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("实时查看上报出错")
            self._wake.clear()
            delay = ACTIVE_S if self._active() else IDLE_S
            waiters = {asyncio.create_task(stop.wait())}
            if not self._active():
                # 空闲时有新的话进来（任务刚开始）马上报，不等到下一轮。
                waiters.add(asyncio.create_task(self._wake.wait()))
            try:
                await asyncio.wait(waiters, timeout=delay, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in waiters:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*waiters, return_exceptions=True)

    def _accounts(self) -> list[dict]:
        rows = []
        open_ids = {str(value) for value in self.browsers.open_account_ids()}
        for key in sorted(open_ids | set(self.running)):
            held = self.running.get(key) or {}
            rows.append(
                {
                    "id": int(key) if key.isdigit() else key,
                    "open": key in open_ids,
                    "job_id": held.get("job_id"),
                    "kind": held.get("kind"),
                }
            )
        return rows

    async def tick(self) -> None:
        batch = [self.events.popleft() for _ in range(min(BATCH, len(self.events)))]
        try:
            data = await self.client.live(events=batch, accounts=self._accounts())
        except ApiError as exc:
            if exc.status in (404, 405):
                self.supported = False
                log.info("控制面没有实时查看接口，不再上报")
            return
        except NetworkError:
            # 没报上去的话放回队首，下一轮再报。
            self.events.extendleft(reversed(batch))
            return
        if not isinstance(data, dict):
            return
        self.watch = {str(value) for value in data.get("watch") or []}
        show = {str(value) for value in data.get("show") or []}
        # 老控制面没有 mute：不动现有的声音开关。有这个字段时先记住，再打开窗口，这样新开的浏览器一开始就是静音的。
        mute_known = "mute" in data
        mute_changed = False
        if mute_known:
            incoming = {str(value) for value in data.get("mute") or []}
            mute_changed = incoming != self._muted
            self._muted = incoming
            setter = getattr(self.browsers, "set_mute_ids", None)
            if setter is not None:
                setter(self._muted)
        await self._apply_show(show)
        if mute_known:
            await self._sync_audio(mute_changed)
        for key in sorted(self.watch):
            await self._frame(key)

    async def _apply_show(self, show: set[str]) -> None:
        """商家点了「显示浏览器窗口」：没开浏览器就打开，再放到屏幕上。取消后移回屏幕外（正在扫码登录的不动）。

        已经摆出来的窗口没在跑任务时不见了，是商家自己关的：不再重新打开，免得一关就又弹出一个空窗口。
        """
        self.show = show
        self._closed_by_user &= show
        for key in sorted(show):
            open_ids = {str(value) for value in self.browsers.open_account_ids()}
            if key not in open_ids:
                if key in self._shown and key not in self.running:
                    log.info("账号 %s 的窗口被关掉了，先不重新打开", key)
                    self._shown.discard(key)
                    self._closed_by_user.add(key)
                    releaser = getattr(self.browsers, "release_view", None)
                    if releaser is not None:
                        result = releaser(key)
                        if asyncio.iscoroutine(result):
                            await result
                    continue
                if key in self._closed_by_user:
                    continue
                opener = getattr(self.browsers, "open_for_view", None)
                if opener is None:
                    continue
                try:
                    opened = await opener(key)
                except Exception:
                    log.exception("打开账号 %s 的浏览器失败", key)
                    continue
                if not opened:
                    continue
            if key in self._shown:
                continue
            ensure = getattr(self.browsers, "ensure_visible", None)
            if ensure is not None:
                shown = await ensure(key, busy=key in self.running)
            else:
                await self.browsers.present(key)
                shown = True
            if shown:
                self._shown.add(key)
        open_ids = {str(value) for value in self.browsers.open_account_ids()}
        for key in list(self._shown):
            if (key in show or key in self._verifying) and key in open_ids:
                continue
            self._shown.discard(key)
            held = self.running.get(key) or {}
            if key in open_ids and held.get("kind") not in NO_FRAME_KINDS:
                await self.browsers.conceal(key)
            releaser = getattr(self.browsers, "release_view", None)
            if releaser is not None:
                result = releaser(key)
                if asyncio.iscoroutine(result):
                    await result

    async def _sync_audio(self, changed: bool) -> None:
        sync = getattr(self.browsers, "sync_audio", None)
        if sync is None:
            return
        keys = {str(value) for value in self.browsers.open_account_ids()}
        if not changed:
            pending = getattr(self.browsers, "audio_pending", None)
            if pending is None:
                return
            keys = {key for key in keys if pending(key, busy=key in self.running)}
        for key in sorted(keys):
            await sync(key, busy=key in self.running)

    def mark_presented(self, account_id: Any) -> None:
        self._shown.add(str(account_id))

    def mark_verifying(self, account_id: Any, active: bool) -> None:
        key = str(account_id)
        if active:
            self._verifying.add(key)
            self._shown.add(key)
        else:
            self._verifying.discard(key)

    async def _frame(self, key: str) -> None:
        """给正在被看的账号截一张压缩过的页面图传上去。只在有非登录任务在跑的时候截。"""
        held = self.running.get(key)
        if held is None or held.get("kind") in NO_FRAME_KINDS:
            return
        page = self.browsers.page_for(key)
        if page is None:
            return
        try:
            data = await page.screenshot(type="jpeg", quality=FRAME_QUALITY, timeout=3000, animations="allow", caret="initial")
        except Exception:
            return
        # 截图期间任务可能已经换成了登录：这张不要了。
        held = self.running.get(key)
        if held is None or held.get("kind") in NO_FRAME_KINDS:
            return
        if not data or len(data) > FRAME_MAX_BYTES:
            return
        try:
            await self.client.live_frame(int(key) if key.isdigit() else key, bytes(data))
        except (ApiError, NetworkError):
            return
