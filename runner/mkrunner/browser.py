"""每个账号一个持久化浏览器上下文。

有界面是默认（窗口先放在屏幕外）。MK_HEADLESS=1 才无界面。
登录任务把窗口移回屏幕，结束后再移走。MK_SHOW_BROWSER=1 时始终留在屏幕上。
商家要看的时候，就算没有任务也会打开窗口；关掉声音后这个浏览器不再出声。
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mkrunner.config import Settings, account_name

log = logging.getLogger("mkrunner.browser")

ONSCREEN = {"left": 40, "top": 40, "width": 1280, "height": 800}
_OFFSCREEN = {"left": -2400, "top": -2400, "width": 1280, "height": 800}
# 同一个号的窗口弹到前面以后，这么多秒内只要它还在屏幕上，就不再抢一次前台
PRESENT_QUIET_S = 30.0
_BROWSER_EXES = {"chrome.exe", "msedge.exe", "chromium.exe"}
_IDLE_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>脉客助手 · 当前暂无动作</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
    background: linear-gradient(180deg, #f4f7fb 0%, #eaf0f8 100%);
    font-family: "Microsoft YaHei", "PingFang SC", -apple-system, sans-serif; color: #16233a;
  }
  .card {
    width: min(460px, 90vw); padding: 36px 32px; border-radius: 20px; background: #fff;
    box-shadow: 0 12px 36px rgba(22, 35, 58, 0.08); text-align: center;
  }
  .dot {
    width: 48px; height: 48px; margin: 0 auto 16px; border-radius: 50%;
    background: #eef4ff; color: #2b6cb0; display: flex; align-items: center; justify-content: center;
    font-size: 22px; font-weight: 700;
  }
  h1 { margin: 0 0 10px; font-size: 20px; font-weight: 700; }
  p { margin: 0; font-size: 14px; line-height: 1.7; color: #5b6b84; }
</style>
</head>
<body>
  <div class="card">
    <div class="dot">✓</div>
    <h1>当前暂无动作</h1>
    <p>这个账号目前处于待命状态。有新任务（搜索、回复、发布或养号）时，窗口会自动打开对应平台页面并开始执行。</p>
  </div>
</body>
</html>"""


def _audio_script(muted: bool) -> str:
    """页面里立刻静音或恢复。新打开的页面由 init script 做同样的事。"""
    flag = "true" if muted else "false"
    return f"""() => {{
      window.__mkMuted = {flag};
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC && !AC.__mkWrapped) {{
        const Orig = AC;
        const Wrapped = function (...args) {{
          const ctx = new Orig(...args);
          if (window.__mkMuted) {{
            try {{ ctx.suspend(); }} catch (e) {{}}
          }}
          return ctx;
        }};
        Wrapped.prototype = Orig.prototype;
        Wrapped.__mkWrapped = true;
        try {{ window.AudioContext = Wrapped; }} catch (e) {{}}
        try {{ if (window.webkitAudioContext) window.webkitAudioContext = Wrapped; }} catch (e) {{}}
      }}
      const apply = () => {{
        const on = window.__mkMuted === true;
        for (const el of document.querySelectorAll('video, audio')) {{
          if (on) {{
            el.muted = true;
            el.volume = 0;
          }} else {{
            el.muted = false;
            if (el.volume === 0) el.volume = 1;
          }}
        }}
      }};
      apply();
      if (!window.__mkMuteTimer) {{
        window.__mkMuteTimer = setInterval(apply, 800);
        const root = document.documentElement;
        if (root) new MutationObserver(apply).observe(root, {{ childList: true, subtree: true }});
      }}
    }}"""


def _command_uses_profile(command: str, profile: Path) -> bool:
    """命令行里是不是这个账号的浏览器配置目录。"""
    if not command:
        return False
    folded = command.replace("/", "\\").lower()
    needles = [str(profile)]
    try:
        needles.append(str(profile.resolve()))
    except OSError:
        pass
    for needle in needles:
        token = needle.replace("/", "\\").rstrip("\\").lower()
        if token and token in folded:
            return True
    return False


def _process_command_line(pid: int) -> str:
    """读一个进程的命令行。读不到就返回空字符串，不猜。"""
    if not sys.platform.startswith("win") or pid <= 0:
        return ""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    kernel32.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_bool, ctypes.c_uint]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        length = 1024
        status = 0
        buf = ctypes.create_string_buffer(length)
        while length <= 65536:
            buf = ctypes.create_string_buffer(length)
            status = ntdll.NtQueryInformationProcess(handle, 60, buf, length, None)
            if status == 0:
                break
            if (status & 0xFFFFFFFF) != 0xC0000004:
                return ""
            length *= 2
        if status != 0:
            return ""
        size = int.from_bytes(buf.raw[0:2], "little")
        if size <= 0:
            return ""
        pointer = int.from_bytes(buf.raw[8:16], "little") if ctypes.sizeof(ctypes.c_void_p) == 8 else int.from_bytes(buf.raw[4:8], "little")
        if not pointer:
            return ""
        base = ctypes.addressof(buf)
        if base <= pointer < base + length:
            offset = pointer - base
            return buf.raw[offset : offset + size].decode("utf-16-le", errors="ignore")
        try:
            return ctypes.wstring_at(pointer, size // 2)
        except (OSError, ValueError):
            return ""
    finally:
        kernel32.CloseHandle(handle)


def _pids_for_profile(profile: Path) -> set[int]:
    """找出用这个配置目录启动的 Chrome / Edge 进程。"""
    if not sys.platform.startswith("win"):
        return set()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint),
            ("cntUsage", ctypes.c_uint),
            ("th32ProcessID", ctypes.c_uint),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint),
            ("cntThreads", ctypes.c_uint),
            ("th32ParentProcessID", ctypes.c_uint),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint, ctypes.c_uint]
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return set()
    found: set[int] = set()
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        if not kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            return set()
        while True:
            name = entry.szExeFile.lower()
            if name in _BROWSER_EXES:
                command = _process_command_line(int(entry.th32ProcessID))
                if _command_uses_profile(command, profile):
                    found.add(int(entry.th32ProcessID))
            if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snap)
    return found


def _win32_place(profile: Path | None, bounds: dict, *, move: bool = True, bring_front: bool = False) -> bool:
    """用 Win32 接口挪动或置顶这个 Chrome 的窗口（按配置目录匹配，不动别的 Chrome）。"""
    if profile is None or not sys.platform.startswith("win"):
        return False
    pids = _pids_for_profile(profile)
    if not pids:
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    user32.SetWindowPos.restype = ctypes.c_bool
    user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    touched = 0
    hwnd_topmost = ctypes.c_void_p(-1)
    hwnd_notopmost = ctypes.c_void_p(-2)

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)
    def visit(hwnd, _lparam):
        nonlocal touched
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindowTextLengthW(hwnd) <= 0:
            return True
        pid = ctypes.c_uint()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) not in pids:
            return True
        user32.ShowWindow(hwnd, 9)
        if move:
            user32.SetWindowPos(hwnd, None, int(bounds["left"]), int(bounds["top"]), int(bounds["width"]), int(bounds["height"]), 0x0040)
        if bring_front:
            # 短暂置顶再恢复非置顶，确保能从其他应用后面弹到屏幕最前面
            user32.SetWindowPos(hwnd, hwnd_topmost, 0, 0, 0, 0, 0x0043)
            user32.SetWindowPos(hwnd, hwnd_notopmost, 0, 0, 0, 0, 0x0043)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        touched += 1
        return True

    user32.EnumWindows(visit, 0)
    if touched:
        if move:
            log.info("已用系统接口把浏览器窗口放到 %s,%s", bounds["left"], bounds["top"])
        elif bring_front:
            log.info("已用系统接口把浏览器窗口弹到屏幕最前面")
    return touched > 0


def public_id(value: Any) -> Any:
    text = str(value)
    if text.isdigit():
        return int(text)
    return value


def _fresh(path: Path) -> bool:
    if not path.exists():
        return True
    if (path / "Local State").exists() or (path / "Default").exists():
        return False
    try:
        next(path.iterdir())
    except StopIteration:
        return True
    return False


def _proxy(account: dict) -> dict | None:
    raw = account.get("proxy") if isinstance(account, dict) else None
    if not isinstance(raw, dict):
        return None
    server = str(raw.get("server") or "").strip()
    if not server:
        return None
    proxy = {"server": server}
    if raw.get("username"):
        proxy["username"] = str(raw["username"])
    if raw.get("password"):
        proxy["password"] = str(raw["password"])
    return proxy


def _proxy_key(proxy: dict | None) -> str:
    if not proxy:
        return ""
    parts = [f"{key}={proxy[key]}" for key in sorted(proxy)]
    return "|".join(parts)


def _cookie(item: dict) -> dict | None:
    name = item.get("name")
    if not name:
        return None
    cookie = {"name": str(name), "value": str(item.get("value") or "")}
    if item.get("url"):
        cookie["url"] = str(item["url"])
    if item.get("domain"):
        cookie["domain"] = str(item["domain"])
    if not cookie.get("url") and not cookie.get("domain"):
        return None
    cookie["path"] = str(item.get("path") or "/")
    expires = item.get("expires")
    if isinstance(expires, (int, float)) and expires > 0:
        cookie["expires"] = expires
    if "httpOnly" in item:
        cookie["httpOnly"] = bool(item.get("httpOnly"))
    if "secure" in item:
        cookie["secure"] = bool(item.get("secure"))
    if item.get("sameSite"):
        cookie["sameSite"] = item["sameSite"]
    return cookie


@dataclass
class Session:
    account_id: str
    context: object
    page: object
    proxy_key: str
    proxy: dict | None = None
    profile: Path | None = None
    launched_muted: bool = False
    page_muted: bool | None = None
    last_used: float = field(default_factory=time.monotonic)

    def touch(self) -> None:
        self.last_used = time.monotonic()

    def alive(self) -> bool:
        try:
            if self.page is None or self.page.is_closed():
                return False
            browser = getattr(self.context, "browser", None)
            if browser is not None and not browser.is_connected():
                return False
        except Exception:
            return False
        return True


class BrowserPool:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.sessions: dict[str, Session] = {}
        self.pinned: set[str] = set()
        self.job_pins: set[str] = set()
        self.viewing: set[str] = set()
        self.muted: set[str] = set()
        self._relaunch_tried: set[str] = set()
        # 每个号的窗口上一次被弹到前面是什么时候（time.monotonic），用来避免前后脚反复抢前台
        self._presented_at: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._ensure_lock = asyncio.Lock()
        self.playwright = None
        self.channel = ""

    def _lock(self, account_id: str) -> asyncio.Lock:
        lock = self._locks.get(account_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[account_id] = lock
        return lock

    def open_account_ids(self) -> list:
        found = []
        for key, sess in self.sessions.items():
            if sess.alive():
                found.append(public_id(key))
        return found

    def context_for(self, account_id: Any) -> Any:
        sess = self.sessions.get(str(account_id))
        if sess is None:
            return None
        return sess.context

    def page_for(self, account_id: Any) -> Any:
        """这个账号当前开着的页面；浏览器没开或者已经关了返回 None。"""
        sess = self.sessions.get(str(account_id))
        if sess is None or not sess.alive():
            return None
        return sess.page

    def pin(self, account_id: Any) -> None:
        key = str(account_id)
        self.job_pins.add(key)
        self.pinned.add(key)

    def unpin(self, account_id: Any) -> None:
        """任务结束。商家还开着窗口时不放开，避免空闲一会儿就把正在看的浏览器关掉。"""
        key = str(account_id)
        self.job_pins.discard(key)
        if key not in self.viewing:
            self.pinned.discard(key)

    def release_view(self, account_id: Any) -> None:
        key = str(account_id)
        self.viewing.discard(key)
        self._relaunch_tried.discard(key)
        if key not in self.job_pins:
            self.pinned.discard(key)

    def set_mute_ids(self, ids: set[str]) -> None:
        self.muted = {str(item) for item in ids}

    def audio_pending(self, account_id: Any, *, busy: bool) -> bool:
        """已经开着的浏览器，声音状态还没跟上开关。忙着干活时只补页面静音，不重启。"""
        key = str(account_id)
        sess = self.sessions.get(key)
        if sess is None or not sess.alive():
            return False
        want = key in self.muted
        if sess.page_muted != want:
            return True
        return sess.launched_muted != want and not busy

    async def _ensure(self) -> None:
        if self.playwright is not None:
            return
        async with self._ensure_lock:
            if self.playwright is not None:
                return
            from patchright.async_api import async_playwright

            self.playwright = await async_playwright().start()

    def _channels(self) -> list[str | None]:
        chosen = (self.settings.browser_channel or "").strip().lower()
        if chosen in {"", "auto"}:
            return ["chrome", "msedge", None]
        if chosen in {"chromium", "bundled"}:
            return [None]
        return [chosen]

    def _launch_args(self, account_id: str) -> list[str]:
        args = [
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
        ]
        if sys.platform.startswith("linux"):
            args.append("--no-sandbox")
            args.append("--disable-dev-shm-usage")
        if not self.settings.headless:
            if self.settings.show_browser or account_id in self.viewing:
                args.append("--window-position=40,40")
            else:
                args.append("--window-position=-2400,-2400")
                args.append("--disable-features=CalculateNativeWinOcclusion")
            args.append("--window-size=1280,800")
        if account_id in self.muted:
            args.append("--mute-audio")
        return args

    async def _open_context(self, profile: Path, proxy: dict | None, account_id: str) -> Any:
        last = None
        headed = not self.settings.headless
        for channel in self._channels():
            kwargs = {
                "user_data_dir": str(profile),
                "headless": self.settings.headless,
                "args": self._launch_args(account_id),
            }
            if proxy:
                kwargs["proxy"] = proxy
            if channel:
                kwargs["channel"] = channel
            if headed:
                kwargs["no_viewport"] = True
            else:
                kwargs["viewport"] = {"width": 1280, "height": 800}
            label = channel or "chromium"
            try:
                context = await self.playwright.chromium.launch_persistent_context(**kwargs)
            except Exception as exc:
                last = exc
                log.warning("浏览器通道 %s 启动失败: %s", label, exc)
                continue
            self.channel = label
            log.info("已启动浏览器通道 %s", label)
            context.set_default_timeout(15000)
            context.set_default_navigation_timeout(20000)
            return context
        if last is not None:
            # 原始错误是一串英文（已经逐个记进日志），给商家看的说成人话
            raise RuntimeError("这台电脑上的 Chrome 和 Edge 都没能打开。请确认装了其中一个、没有被安全软件拦住，并且没有在它刚弹出来时把窗口关掉。") from last
        raise RuntimeError("没有可用的浏览器")

    async def _restore(self, context: Any, page: Any, state: dict) -> None:
        cookies = []
        for item in state.get("cookies") or []:
            if isinstance(item, dict):
                cookie = _cookie(item)
                if cookie is not None:
                    cookies.append(cookie)
        if cookies:
            try:
                await context.add_cookies(cookies)
            except Exception:
                log.exception("批量恢复 cookies 失败，改为逐条尝试")
                for cookie in cookies:
                    try:
                        await context.add_cookies([cookie])
                    except Exception:
                        log.info("跳过无法恢复的 cookie %s", cookie.get("name"))
        for origin in state.get("origins") or []:
            if not isinstance(origin, dict):
                continue
            url = str(origin.get("origin") or "")
            items = origin.get("localStorage") or []
            if not url or not items:
                continue
            payload = []
            for item in items:
                if isinstance(item, dict) and item.get("name") is not None:
                    payload.append({"name": str(item.get("name")), "value": str(item.get("value") or "")})
            if not payload:
                continue
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                await page.evaluate(
                    "(items) => { for (const it of items) localStorage.setItem(it.name, it.value); }",
                    payload,
                )
            except Exception:
                log.exception("恢复 localStorage 失败")

    async def acquire(self, account: dict):
        await self._ensure()
        await self.close_idle()
        account_id = str(account.get("id"))
        proxy = _proxy(account)
        key = _proxy_key(proxy)
        async with self._lock(account_id):
            sess = self.sessions.get(account_id)
            if sess is not None and (not sess.alive() or sess.proxy_key != key):
                log.info("账号 %s 的浏览器已失效，重新启动", account_id)
                await self._close_session(account_id)
                sess = None
            if sess is None:
                profile = self.settings.profiles_dir / account_name(str(account_id))
                fresh = _fresh(profile)
                context = await self._open_context(profile, proxy, account_id)
                page = context.pages[0] if context.pages else await context.new_page()
                state = account.get("storage_state")
                if fresh and isinstance(state, dict):
                    await self._restore(context, page, state)
                muted_now = account_id in self.muted
                sess = Session(
                    account_id=account_id,
                    context=context,
                    page=page,
                    proxy_key=key,
                    proxy=proxy,
                    profile=profile,
                    launched_muted=muted_now,
                    page_muted=muted_now,
                )
                self.sessions[account_id] = sess
                if not self.settings.headless and not self.settings.show_browser and account_id not in self.viewing:
                    await self.conceal(account_id)
                await self._evict()
            sess.touch()
            return sess.page

    async def storage_state(self, account_id: Any) -> dict | None:
        sess = self.sessions.get(str(account_id))
        if sess is None or not sess.alive():
            return None
        try:
            return await sess.context.storage_state()
        except Exception:
            log.exception("导出登录态失败")
            return None

    async def window_bounds(self, account_id: Any) -> dict | None:
        sess = self.sessions.get(str(account_id))
        if sess is None or not sess.alive():
            return None
        try:
            session = await sess.context.new_cdp_session(sess.page)
            info = await session.send("Browser.getWindowForTarget")
            try:
                await session.detach()
            except Exception:
                pass
            bounds = info.get("bounds") if isinstance(info, dict) else None
            return dict(bounds) if isinstance(bounds, dict) else None
        except Exception:
            log.info("读取窗口位置失败")
            return None

    async def _show_idle_if_blank(self, page: Any) -> None:
        try:
            url = str(getattr(page, "url", "") or "")
            if url in ("", "about:blank"):
                await page.set_content(_IDLE_HTML, wait_until="domcontentloaded")
        except Exception:
            log.info("写入空闲提示页失败，已忽略")

    async def open_for_view(self, account_id: Any) -> bool:
        """商家要看、浏览器还没开：用这个账号的配置目录打开，并留在屏幕上。"""
        key = str(account_id)
        self.viewing.add(key)
        self.pinned.add(key)
        if self.page_for(key) is None:
            log.info("商家要看账号 %s，打开浏览器", key)
            try:
                await self.acquire({"id": public_id(key), "runtime": "local"})
            except Exception:
                log.exception("为查看打开账号 %s 的浏览器失败", key)
                return False
        page = self.page_for(key)
        if page is not None:
            await self._show_idle_if_blank(page)
        return page is not None

    async def ensure_visible(self, account_id: Any, *, busy: bool = False) -> bool:
        """把窗口放到屏幕上。浏览器接口报了成功但窗口还在屏幕外时，用系统接口再挪一次；空闲时重开一次。"""
        if self.settings.headless:
            return True
        key = str(account_id)
        await self.present(key)
        if await self._placement(key) != "off":
            self._relaunch_tried.discard(key)
            return True
        if busy or key in self._relaunch_tried:
            log.info("账号 %s 的窗口还在屏幕外", key)
            return key in self._relaunch_tried
        self._relaunch_tried.add(key)
        log.info("账号 %s 的窗口移不动，重新打开到屏幕上", key)
        await self._relaunch(key)
        await self.present(key)
        return await self._placement(key) != "off"

    async def sync_audio(self, account_id: Any, *, busy: bool) -> None:
        """让已经开着的浏览器跟上「关闭声音」。页面里马上静音；进程级静音要空闲时重开才生效。"""
        key = str(account_id)
        want = key in self.muted
        sess = self.sessions.get(key)
        if sess is None or not sess.alive():
            return
        try:
            if sess.page_muted != want:
                await self._apply_page_audio(sess, want)
                sess.page_muted = want
            if sess.launched_muted != want and not busy:
                await self._relaunch(key)
                if key in self.viewing or self.settings.show_browser:
                    await self.present(key)
        except Exception:
            log.exception("设置账号 %s 的声音失败", key)

    async def _apply_page_audio(self, sess: Session, muted: bool) -> None:
        script = _audio_script(muted)
        try:
            await sess.context.add_init_script(script)
        except Exception:
            log.info("注册静音脚本失败，已忽略")
        try:
            pages = list(sess.context.pages)
        except Exception:
            pages = [sess.page]
        for page in pages:
            try:
                if page.is_closed():
                    continue
                await page.evaluate(script)
            except Exception:
                log.info("设置页面声音失败，已忽略")

    async def _relaunch(self, account_id: str) -> None:
        sess = self.sessions.get(account_id)
        proxy = sess.proxy if sess is not None else None
        await self._close_session(account_id)
        account: dict[str, Any] = {"id": public_id(account_id), "runtime": "local"}
        if proxy:
            account["proxy"] = proxy
        await self.acquire(account)

    async def present(self, account_id: Any) -> None:
        """把这个号的窗口放到屏幕上、弹到最前面。

        登录、等人验证、实时查看可能前后脚各叫一次：窗口刚弹出来过、现在还在屏幕上，就不再抢一次前台，
        免得人正在干别的活时被反复打断。窗口被收到屏幕外面以后再叫，照常弹出来。
        """
        if self.settings.headless:
            return
        key = str(account_id)
        now = time.monotonic()
        last = self._presented_at.get(key)
        if last is not None and now - last < PRESENT_QUIET_S and await self._placement(key) == "on":
            return
        self._presented_at[key] = now
        await self._move(account_id, ONSCREEN)

    async def conceal(self, account_id: Any) -> None:
        if self.settings.headless or self.settings.show_browser:
            return
        await self._move(account_id, dict(_OFFSCREEN))

    async def _placement(self, account_id: Any) -> str:
        """on 在屏幕上，off 明确在屏幕外，unknown 读不到。"""
        bounds = await self.window_bounds(account_id)
        if not isinstance(bounds, dict):
            return "unknown"
        try:
            left = int(bounds.get("left", -9999))
            top = int(bounds.get("top", -9999))
        except (TypeError, ValueError):
            return "unknown"
        if left > -200 and top > -200:
            return "on"
        return "off"

    async def _move(self, account_id: Any, bounds: dict) -> None:
        sess = self.sessions.get(str(account_id))
        if sess is None or not sess.alive():
            return
        moved = False
        session = None
        try:
            session = await sess.context.new_cdp_session(sess.page)
            info = await session.send("Browser.getWindowForTarget")
            await session.send(
                "Browser.setWindowBounds",
                {
                    "windowId": info["windowId"],
                    "bounds": {
                        "left": bounds["left"],
                        "top": bounds["top"],
                        "width": bounds["width"],
                        "height": bounds["height"],
                        "windowState": "normal",
                    },
                },
            )
            moved = True
        except Exception:
            log.info("移动浏览器窗口失败，已忽略")
        finally:
            if session is not None:
                try:
                    await session.detach()
                except Exception:
                    pass
        want_on = int(bounds["left"]) >= 0
        if want_on:
            place = await self._placement(account_id)
            need_move = place == "off" or (place == "unknown" and not moved)
            _win32_place(sess.profile, bounds, move=need_move, bring_front=True)
            try:
                await sess.page.bring_to_front()
            except Exception:
                log.info("把浏览器窗口切到前面失败，已忽略")
        elif not moved:
            _win32_place(sess.profile, bounds)

    async def close_idle(self) -> None:
        limit = self.settings.idle_close_s
        now = time.monotonic()
        stale = []
        for key, sess in self.sessions.items():
            if key in self.pinned:
                continue
            if now - sess.last_used >= limit:
                stale.append(key)
        for key in stale:
            log.info("关闭空闲浏览器 %s", key)
            await self._close_session(key)

    async def _evict(self) -> None:
        cap = self.settings.max_parallel + 1
        if len(self.sessions) <= cap:
            return
        ordered = sorted(self.sessions.items(), key=lambda item: item[1].last_used)
        for key, _sess in ordered:
            if len(self.sessions) <= cap:
                return
            if key in self.pinned:
                continue
            log.info("打开的浏览器超过上限，关闭最久未用的 %s", key)
            await self._close_session(key)

    async def drop(self, account_id: Any) -> None:
        await self._close_session(str(account_id))

    async def _close_session(self, account_id: str) -> None:
        sess = self.sessions.pop(str(account_id), None)
        if sess is None:
            return
        try:
            await sess.context.close()
        except Exception:
            log.info("关闭账号 %s 的浏览器时出错，已忽略", account_id)

    async def close_all(self) -> None:
        for key in list(self.sessions):
            await self._close_session(key)
        if self.playwright is not None:
            try:
                await self.playwright.stop()
            except Exception:
                log.info("停止浏览器驱动时出错，已忽略")
            self.playwright = None
