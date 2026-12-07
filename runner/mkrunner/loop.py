"""领任务、心跳、并发和退出。网络断开时退避重连，不把进程打崩。"""

from __future__ import annotations

import asyncio
import logging
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from mkrunner import __version__
from mkrunner.adapters import get_registry
from mkrunner.assets import sweep_cache
from mkrunner.browser import BrowserPool, public_id
from mkrunner.client import AuthRevoked, NetworkError, RunnerClient
from mkrunner.config import Settings, now_iso, update_runtime, version_lt, write_runtime
from mkrunner.jobs import JobRunner
from mkrunner.live import LiveFeed
from mkrunner.selectors import SelectorStore

log = logging.getLogger("mkrunner.loop")

_configured = False


def setup_logging(logs_dir: Path) -> None:
    global _configured
    if _configured:
        return
    _configured = True
    logs_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    # 安装好的脉客助手用 pythonw 启动，没有控制台，标准错误是 None：这时日志只写文件。
    if sys.stderr is not None:
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        root.addHandler(stream)
    try:
        handler = TimedRotatingFileHandler(
            logs_dir / "runner.log",
            when="midnight",
            backupCount=14,
            encoding="utf-8",
        )
        handler.setFormatter(fmt)
        root.addHandler(handler)
    except OSError:
        log.warning("无法创建日志文件")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def say(message: str) -> None:
    print(message, flush=True)
    log.info("%s", message)


def _account_key(job: dict) -> str:
    account = job.get("account") if isinstance(job.get("account"), dict) else {}
    value = job.get("account_id")
    if value is None:
        value = account.get("id")
    return str(value)


class RunnerApp:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.stop_event = asyncio.Event()
        self.client: RunnerClient | None = None
        self.browsers: BrowserPool | None = None
        self.jobs: JobRunner | None = None
        self.selectors: SelectorStore | None = None
        self.live: LiveFeed | None = None
        self.hold_new = False
        self.upgrade_note = ""
        self.auth_dead = False
        self._said_auth = False
        self.tasks: set[asyncio.Task] = set()
        self.queue: list[dict] = []
        self.busy_ids: dict[str, object] = {}
        self.running_ids: list = []
        self.beat_backoff = 1.0
        self.lease_backoff = 1.0

    def request_stop(self) -> None:
        self.stop_event.set()

    def _revoke(self) -> None:
        self.auth_dead = True
        self.stop_event.set()
        if not self._said_auth:
            self._said_auth = True
            say("登录凭证已失效，请重新配对。")

    async def run(self) -> int:
        if not self.settings.paired:
            print(
                "尚未配对，无法领取任务。请先执行：python -m mkrunner pair --server <控制面地址> --code <配对码>",
                flush=True,
            )
            return 2
        setup_logging(self.settings.logs_dir)
        self._sweep_assets()
        self.client = RunnerClient(self.settings.server, self.settings.token)
        registry = get_registry()
        self.selectors = SelectorStore(self.settings.selectors_dir, registry)
        self.browsers = BrowserPool(self.settings)
        self.live = LiveFeed(self.client, self.browsers)
        self.jobs = JobRunner(self.settings, self.client, self.browsers, self.selectors, registry, live=self.live)
        try:
            await self._beat_once()
            if self.auth_dead:
                return 2
            beat = asyncio.create_task(self._heartbeat_loop())
            watch = asyncio.create_task(self.live.run(self.stop_event))
            try:
                await self._lease_loop()
                await self._drain()
            finally:
                beat.cancel()
                watch.cancel()
                await asyncio.gather(beat, watch, return_exceptions=True)
            return 2 if self.auth_dead else 0
        finally:
            await self._cleanup()

    def _sweep_assets(self) -> None:
        """每次启动时清掉 7 天没用过的素材缓存。清理出错不影响领任务。"""
        try:
            removed = sweep_cache(self.settings.assets_dir)
        except OSError as exc:
            log.warning("清理素材缓存失败: %s", exc)
            return
        if removed:
            log.info("已清理 %s 个过期的素材缓存文件", removed)

    async def _cleanup(self) -> None:
        if self.browsers is not None:
            try:
                await self.browsers.close_all()
            except Exception:
                log.exception("关闭浏览器失败")
        if self.client is not None:
            try:
                await self.client.aclose()
            except Exception:
                log.exception("关闭协议客户端失败")
            self.client = None

    async def _pause(self, seconds: float) -> bool:
        try:
            await asyncio.wait_for(self.stop_event.wait(), timeout=seconds)
        except TimeoutError:
            return False
        return True

    async def _backoff(self, name: str) -> None:
        delay = float(getattr(self, name))
        setattr(self, name, min(60.0, max(1.0, delay * 2)))
        await self._pause(delay)

    async def _heartbeat_loop(self) -> None:
        while not self.stop_event.is_set() and not self.auth_dead:
            if await self._pause(self.settings.heartbeat_interval):
                return
            await self._beat_once()

    async def _beat_once(self) -> None:
        if self.client is None or self.browsers is None:
            return
        try:
            data = await self.client.heartbeat(
                version=__version__,
                os_name=self.settings.os_name,
                running=list(self.running_ids),
                open_accounts=self.browsers.open_account_ids(),
            )
        except AuthRevoked:
            self._note_error("登录凭证已失效，请重新配对")
            self._revoke()
            return
        except NetworkError as exc:
            log.warning("心跳失败，将重试: %s", exc)
            self._note_error("连不上服务器，正在重试")
            await self._backoff("beat_backoff")
            return
        except Exception:
            log.exception("心跳出现未预期错误")
            self._note_error("心跳出错，正在重试")
            await self._backoff("beat_backoff")
            return
        self.beat_backoff = 1.0
        if isinstance(data, dict):
            await self._apply(data)

    def _note_error(self, message: str) -> None:
        """把最近一次心跳的错误写进运行时文件，status --json 和状态窗口读它。写不进去不影响运行。"""
        try:
            update_runtime(self.settings.home, {"last_error": message, "updated_at": now_iso()})
        except OSError:
            log.info("写运行时文件失败")

    def _channel(self) -> str:
        """实际启动的浏览器通道；还没开过浏览器时是配置里的值。"""
        launched = self.browsers.channel if self.browsers is not None else ""
        return launched or self.settings.browser_channel or "auto"

    async def _apply(self, data: dict) -> None:
        minimum = str(data.get("min_version") or "")
        if version_lt(__version__, minimum):
            self.hold_new = True
            self.upgrade_note = (
                f"本地版本 {__version__} 低于服务器要求的 {minimum}，已停止领取新任务。请升级后再运行。"
            )
            log.warning("%s", self.upgrade_note)
        else:
            self.hold_new = False
            self.upgrade_note = ""
        moment = now_iso()
        write_runtime(
            self.settings.home,
            {
                "version": __version__,
                "server": self.settings.server,
                "name": self.settings.name,
                "upgrade": self.upgrade_note,
                "min_version": minimum,
                "last_heartbeat_at": moment,
                "last_error": "",
                "browser_channel": self._channel(),
                "updated_at": moment,
            },
        )
        if self.jobs is not None:
            for job_id in data.get("cancel") or []:
                await self.jobs.request_cancel(job_id)
        advertised = data.get("selectors") or {}
        if not isinstance(advertised, dict) or not advertised or self.selectors is None or self.client is None:
            return
        try:
            await self.selectors.sync(self.client, advertised)
        except AuthRevoked:
            self._revoke()
        except NetworkError as exc:
            log.warning("拉取选择器失败: %s", exc)
        except Exception:
            log.exception("拉取选择器出现未预期错误")

    async def _lease_loop(self) -> None:
        while not self.stop_event.is_set() and not self.auth_dead:
            await self._start_queued()
            if self.hold_new:
                if await self._pause(0.4):
                    break
                continue
            jobs = await self._next_jobs()
            if jobs is None:
                break
            self.queue.extend(jobs)
            await self._start_queued()
        await self._start_queued()

    async def _next_jobs(self) -> list | None:
        if self.client is None:
            return None
        free = self.settings.max_parallel - len(self.tasks)
        if free <= 0:
            await self._pause(0.2)
            return []
        if self.stop_event.is_set() or self.auth_dead:
            return None
        lease_task = asyncio.create_task(
            self.client.lease(
                max_jobs=free,
                wait=self.settings.lease_wait,
                busy_accounts=list(self.busy_ids.values()),
            )
        )
        stop_task = asyncio.create_task(self.stop_event.wait())
        await asyncio.wait({lease_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
        if not stop_task.done():
            stop_task.cancel()
        if not lease_task.done():
            lease_task.cancel()
            await asyncio.gather(lease_task, stop_task, return_exceptions=True)
            return None
        await asyncio.gather(stop_task, return_exceptions=True)
        try:
            data = lease_task.result()
        except AuthRevoked:
            self._revoke()
            return None
        except NetworkError as exc:
            log.warning("领取任务失败，将重试: %s", exc)
            await self._backoff("lease_backoff")
            return []
        except Exception:
            log.exception("领取任务出现未预期错误")
            await self._backoff("lease_backoff")
            return []
        self.lease_backoff = 1.0
        if not isinstance(data, dict):
            return []
        jobs = data.get("jobs") or []
        if not isinstance(jobs, list):
            return []
        return jobs

    async def _start_queued(self) -> None:
        if self.jobs is None:
            return
        kept = []
        for job in self.queue:
            if len(self.tasks) >= self.settings.max_parallel:
                kept.append(job)
                continue
            key = _account_key(job)
            if key in self.busy_ids:
                kept.append(job)
                continue
            self.busy_ids[key] = public_id(key)
            self.running_ids.append(job.get("id"))
            task = asyncio.create_task(self._wrap(job, key))
            self.tasks.add(task)
        self.queue = kept

    async def _wrap(self, job: dict, key: str) -> None:
        try:
            await self.jobs.execute(job)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("任务 %s 没有被正常上报", job.get("id"))
        finally:
            self.busy_ids.pop(key, None)
            jid = job.get("id")
            self.running_ids = [item for item in self.running_ids if item != jid]
            current = asyncio.current_task()
            if current is not None:
                self.tasks.discard(current)

    async def _drain(self) -> None:
        if not self.tasks:
            return
        _done, pending = await asyncio.wait(set(self.tasks), timeout=60)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
