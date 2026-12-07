"""抖音开放平台官方 CLI 的可选桥接。

官方 CLI 是独立安装的闭源可执行文件，授权和请求由它自己管理。本模块只通过
子进程调用 CLI 并消费它输出的 JSON，不复制接口、签名或令牌处理逻辑。

默认模式是 auto：CLI 已安装且支持某个命令、并且 CLI 已授权时才使用它；其余
能力继续走现有网页适配器。设置 MK_DOUYIN_CLI_MODE=cli 可强制使用 CLI，设置
为 browser 或 off 可关闭桥接。
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mkrunner.adapters.base import AdapterError, NeedLogin, RateLimited, Rejected
from mkrunner.types import Comment, Item, Profile, SendResult, UserRef
from mkrunner.adapters.douyin import urls


class CliUnavailable(Exception):
    """本机没有安装官方 CLI。"""


class CliUnsupported(Exception):
    """当前 CLI 版本没有某个命令。"""


class CliCommandError(AdapterError):
    """官方 CLI 返回了失败结果。"""


class DouyinOpenCLI:
    """对官方 CLI 做最小封装，并保留命令版本兼容性。"""

    KNOWN_COMMANDS = {
        ("auth", "status"),
        ("auth", "login"),
        ("auth", "logout"),
        ("video", "list"),
        ("video", "text"),
        ("video", "parse"),
        ("user", "favorites"),
    }

    def __init__(self) -> None:
        self._command_cache: dict[tuple[str, ...], bool] = {}

    @property
    def mode(self) -> str:
        value = os.environ.get("MK_DOUYIN_CLI_MODE", "auto").strip().lower()
        return value if value in {"auto", "cli", "browser", "off"} else "auto"

    def path(self) -> str | None:
        configured = os.environ.get("MK_DOUYIN_CLI_PATH", "").strip()
        if configured:
            return configured
        found = shutil.which("douyin-open-cli")
        if found:
            return found
        if sys.platform == "win32":
            default = Path(os.environ.get("LOCALAPPDATA", "")) / "douyin-open-cli" / "bin" / "douyin-open-cli.exe"
            if default.is_file():
                return str(default)
        return None

    def enabled(self) -> bool:
        return self.mode in {"auto", "cli"} and self.path() is not None

    def forced(self) -> bool:
        return self.mode == "cli"

    async def _execute(self, args: list[str], *, timeout: float = 20.0) -> dict[str, Any]:
        executable = self.path()
        if not executable:
            raise CliUnavailable()
        command = [executable, *args]
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=max(1.0, timeout))
        except FileNotFoundError as exc:
            raise CliUnavailable() from exc
        except asyncio.TimeoutError as exc:
            try:
                process.kill()
            except Exception:
                pass
            await process.communicate()
            raise CliCommandError("timeout", "抖音官方 CLI 执行超时") from exc
        except OSError as exc:
            raise CliCommandError("network", "无法启动抖音官方 CLI") from exc

        raw_out = stdout.decode("utf-8", errors="replace").strip()
        raw_err = stderr.decode("utf-8", errors="replace").strip()
        payload = _json_payload(raw_out)
        if payload is None:
            message = _short(raw_err or raw_out or f"退出码 {process.returncode}")
            raise self._error(message, process.returncode or 0)
        if payload.get("ok") is False:
            error = payload.get("error")
            if isinstance(error, dict):
                message = str(error.get("message") or error.get("code") or "抖音 CLI 返回失败")
                code = str(error.get("code") or "")
            else:
                message = str(error or "抖音 CLI 返回失败")
                code = ""
            raise self._error(message, process.returncode or 0, code=code)
        if process.returncode not in (0, None):
            raise self._error(_short(raw_err or "抖音 CLI 执行失败"), process.returncode or 0)
        return payload

    async def supports(self, command: tuple[str, ...]) -> bool:
        if not self.enabled():
            return False
        if command in self._command_cache:
            return self._command_cache[command]
        if command in self.KNOWN_COMMANDS:
            self._command_cache[command] = True
            return True
        supported = await self._probe_command(command)
        self._command_cache[command] = supported
        return supported

    async def _probe_command(self, command: tuple[str, ...]) -> bool:
        if not command:
            return False
        parent = list(command[:-1]) + ["--help"]
        try:
            payload = await self._execute(parent, timeout=5.0)
        except (CliUnavailable, CliCommandError):
            # --help 输出有些版本不是 JSON，直接用一个不抛异常的进程检查。
            executable = self.path()
            if not executable:
                return False
            try:
                process = await asyncio.create_subprocess_exec(
                    executable,
                    *parent,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=5.0)
            except Exception:
                return False
            text = (stdout + stderr).decode("utf-8", errors="replace")
        else:
            text = json.dumps(payload, ensure_ascii=False)
        name = re.escape(command[-1])
        return bool(re.search(rf"^\s{{2,}}{name}\s+", text, re.MULTILINE))

    async def auth_status(self) -> dict[str, Any]:
        payload = await self._execute(["auth", "status", "--output", "json"])
        return _as_dict(payload.get("data"))

    async def auth_login_begin(self) -> dict[str, Any]:
        payload = await self._execute(["auth", "login", "--begin", "--output", "json"], timeout=30.0)
        return _as_dict(payload.get("data"))

    async def auth_login_complete(self) -> dict[str, Any]:
        payload = await self._execute(["auth", "login", "--complete", "--output", "json"], timeout=30.0)
        return _as_dict(payload.get("data"))

    async def video_list(self, count: int, *, min_time: int | None = None, max_time: int | None = None) -> Any:
        args = ["video", "list", "--count", str(max(1, min(30, int(count)))), "--output", "json"]
        if min_time is not None:
            args += ["--min-time", str(int(min_time))]
        if max_time is not None:
            args += ["--max-time", str(int(max_time))]
        payload = await self._execute(args, timeout=30.0)
        return payload.get("data")

    async def video_text(self, video_id: str) -> Any:
        payload = await self._execute(["video", "text", "--video-id", str(video_id), "--output", "json"], timeout=30.0)
        return payload.get("data")

    async def user_favorites(self, count: int) -> Any:
        payload = await self._execute(["user", "favorites", "--count", str(max(1, min(30, int(count)))), "--output", "json"], timeout=30.0)
        return payload.get("data")

    @staticmethod
    def _error(message: str, status: int, *, code: str = "") -> CliCommandError:
        lower = f"{code} {message}".lower()
        if any(bit in lower for bit in ("auth_required", "unauthorized", "未登录", "登录", "credential")):
            return CliCommandError("need_login", message or "抖音官方 CLI 尚未授权")
        if status == 429 or any(bit in lower for bit in ("rate", "频繁", "限流")):
            return RateLimited(message or "抖音官方 CLI 请求过于频繁")
        if any(bit in lower for bit in ("forbidden", "permission", "权限", "拒绝")):
            return Rejected(message or "抖音官方 CLI 请求被拒绝")
        return CliCommandError("internal", message or "抖音官方 CLI 执行失败")


def _json_payload(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        # 某些发行版在 JSON 前会写一行提示，取最后一个完整对象。
        starts = [index for index, char in enumerate(text) if char == "{"]
        for start in reversed(starts):
            try:
                value = json.loads(text[start:])
            except json.JSONDecodeError:
                continue
            return value if isinstance(value, dict) else None
    return None


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _short(value: Any, limit: int = 280) -> str:
    return " ".join(str(value or "").split())[:limit]


def _int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return int(str(value or "0").replace(",", "").replace("，", ""))
    except (TypeError, ValueError):
        return 0


def _value(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if row.get(key) not in (None, ""):
            return row[key]
    return None


_VIDEO_KEYS = ("videos", "video_list", "aweme_list", "items", "list", "results", "data")
_COMMENT_KEYS = ("comments", "comment_list", "items", "list", "results", "data")


def _container_rows(value: Any, keys: tuple[str, ...] = _VIDEO_KEYS) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if not isinstance(value, dict):
        return []
    for key in keys:
        if key not in value:
            continue
        rows = _container_rows(value.get(key), keys)
        if rows:
            return rows
    return []


def _nested(row: dict[str, Any], *keys: str) -> dict[str, Any]:
    for key in keys:
        value = row.get(key)
        if isinstance(value, dict):
            return value
    return {}


def _time_iso(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, str) and ("-" in value or "T" in value):
        return value
    stamp = _int(value)
    if not stamp:
        return None
    if stamp > 10_000_000_000_000:
        stamp //= 1000
    elif stamp > 10_000_000_000:
        stamp //= 1000
    try:
        return datetime.fromtimestamp(stamp, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def items_from_cli(value: Any, limit: int = 10) -> list[Item]:
    """把官方 CLI 的作品列表映射到执行端现有 Item 契约。"""
    items: list[Item] = []
    seen: set[str] = set()
    for row in _container_rows(value):
        video_id = str(_value(row, "video_id", "item_id", "aweme_id", "videoId", "itemId", "id") or "").strip()
        if not video_id or video_id in seen:
            continue
        seen.add(video_id)
        author = _nested(row, "author", "user", "creator", "author_info")
        stats = _nested(row, "statistics", "stats", "engagement", "data")
        title = str(_value(row, "title", "desc", "description", "name") or "").strip()
        text = str(_value(row, "high_quality_text", "text", "content", "desc", "description") or title).strip()
        author_uid = str(_value(author, "sec_uid", "user_id", "uid", "id") or _value(row, "author_uid", "user_id") or "")
        author_name = str(_value(author, "nickname", "name", "user_name") or _value(row, "author_name", "nickname") or "")
        kind_value = str(_value(row, "type", "media_type", "mediaType", "kind") or "").lower()
        kind = "note" if any(bit in kind_value for bit in ("image", "note", "slide", "图文")) else "video"
        item_url = str(_value(row, "url", "share_url", "shareUrl", "video_url") or "").strip()
        if not item_url:
            item_url = urls.item_page(video_id, kind)
        items.append(
            Item(
                platform_item_id=video_id,
                url=item_url,
                title=(title or (text.splitlines()[0][:300] if text else "")),
                content=text,
                author_uid=author_uid,
                author_name=author_name,
                like_count=_int(_value(stats, "digg_count", "like_count", "likes", "digg")),
                comment_count=_int(_value(stats, "comment_count", "comments")),
                published_at=_time_iso(_value(row, "create_time", "publish_time", "published_at", "created_at")),
                extra={"source": "official_cli", "kind": kind},
            )
        )
        if len(items) >= max(0, int(limit)):
            break
    return items


def profile_from_cli(value: Any) -> Profile:
    data = _as_dict(value)
    user = _nested(data, "user", "profile", "account", "creator") or data
    uid = str(_value(user, "platform_uid", "sec_uid", "user_id", "uid", "id") or "")
    nickname = str(_value(user, "nickname", "name", "user_name") or "")
    avatar = _value(user, "avatar_url", "avatar", "avatar_uri")
    avatar_url = str(avatar) if isinstance(avatar, str) and avatar.startswith(("http://", "https://")) else None
    extra: dict[str, Any] = {"surfaces": {"creator": True, "web": False}, "source": "official_cli"}
    if uid:
        extra["sec_uid"] = uid
        extra["profile_url"] = urls.user_page(uid)
    return Profile(platform_uid=uid, nickname=nickname, avatar_url=avatar_url, extra=extra)


def qr_bytes(value: Any) -> bytes | None:
    """读取 CLI 登录返回的二维码文件或 data URI；凭据本身不会被读取。"""
    data = _as_dict(value)
    candidate = _value(data, "qr_path", "qr_file", "qr_image", "path")
    if isinstance(candidate, str):
        path = Path(candidate).expanduser()
        if path.is_file():
            try:
                raw = path.read_bytes()
            except OSError:
                raw = b""
            return raw if raw.startswith(b"\x89PNG\r\n\x1a\n") else None
    encoded = _value(data, "qr_base64", "qr_code")
    if isinstance(encoded, str):
        if encoded.startswith("data:image/png;base64,"):
            encoded = encoded.split(",", 1)[1]
        try:
            raw = base64.b64decode(encoded, validate=True)
        except Exception:
            return None
        return raw if raw.startswith(b"\x89PNG\r\n\x1a\n") else None
    return None


def comments_from_cli(value: Any, limit: int = 10) -> list[Comment]:
    """把官方 CLI 的评论列表映射到执行端现有 Comment 契约。"""
    rows = _container_rows(value, _COMMENT_KEYS)
    comments: list[Comment] = []
    seen: set[str] = set()
    for row in rows:
        comment_id = str(_value(row, "comment_id", "cid", "id") or "").strip()
        if not comment_id or comment_id in seen:
            continue
        seen.add(comment_id)
        user = _nested(row, "user", "author", "creator")
        parent_raw = _value(row, "parent_comment_id", "reply_id", "parent_id")
        parent = None if str(parent_raw or "").strip() in {"", "0"} else str(parent_raw).strip()
        comments.append(
            Comment(
                platform_comment_id=comment_id,
                parent_comment_id=parent,
                user=UserRef(
                    platform_uid=str(_value(user, "platform_uid", "sec_uid", "user_id", "uid", "id") or ""),
                    nickname=str(_value(user, "nickname", "name", "user_name") or _value(row, "author_name") or ""),
                    avatar_url=_value(user, "avatar_url", "avatar"),
                ),
                content=str(_value(row, "text", "content", "comment") or ""),
                created_at=_time_iso(_value(row, "create_time", "created_at", "published_at")),
                like_count=_int(_value(row, "like_count", "digg_count", "likes")),
                ip_location=str(_value(row, "ip_location", "ip_label") or "") or None,
                extra={"source": "official_cli"},
            )
        )
        if len(comments) >= max(0, int(limit)):
            break
    return comments


def send_result_from_cli(value: Any, *, default_ref: str | None = None, url: str = "") -> SendResult:
    """读取官方 CLI 的写操作回执，不猜测成功状态。"""
    data = _as_dict(value)
    ref = _value(data, "video_id", "item_id", "aweme_id", "comment_id", "cid", "id") or default_ref
    if data.get("submitted") is False:
        return SendResult(state="uncertain", platform_ref=str(ref) if ref else None, error="抖音官方 CLI 没有提交这次操作", url=url)
    state = str(_value(data, "state", "status", "result") or "sent").lower()
    if state in {"failed", "error", "rejected"}:
        return SendResult(state="uncertain", platform_ref=str(ref) if ref else None, error="抖音官方 CLI 未返回成功确认", url=url)
    return SendResult(state="sent", platform_ref=str(ref) if ref else None, url=url)


async def cli_check_session(cli: DouyinOpenCLI) -> Profile | None:
    status = await cli.auth_status()
    if not bool(status.get("logged_in")):
        return None
    return profile_from_cli(status)


async def cli_login(cli: DouyinOpenCLI, ctx: Any, timeout_s: int) -> Profile:
    started = time.monotonic()
    begin = await cli.auth_login_begin()
    png = qr_bytes(begin)
    await ctx.progress("qr", qr_png=png, surface="creator")
    while time.monotonic() - started < max(1, int(timeout_s)):
        ctx.raise_if_cancelled()
        result = await cli.auth_login_complete()
        if bool(result.get("logged_in")) or str(result.get("status") or "").lower() in {"success", "completed", "authorized"}:
            return profile_from_cli(result)
        png = qr_bytes(result)
        if png:
            await ctx.progress("qr", qr_png=png, surface="creator")
        await asyncio.sleep(1.0)
    raise AdapterError("timeout", "等待抖音官方 CLI 扫码登录超时")
