"""调用 ffmpeg / ffprobe 的公共部分：找可执行文件、带超时运行、整理报错。

所有外部命令都用参数列表调用（不经过 shell）并带超时。
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess

from .types import MediaFailed, MediaUnavailable

MSG_NO_FFMPEG = "服务器没有安装 ffmpeg，暂时处理不了音视频"

# 报错里出现的本机路径只留文件名（Windows 盘符路径、UNC 路径、Unix 绝对路径）
_WINDOWS_PATH_RE = re.compile(r"(?:[A-Za-z]:|\\\\[^\\/\s]+)[\\/](?:[^\\/'\":|\r\n]+[\\/])*")
_UNIX_PATH_RE = re.compile(r"(?<![\w.:\-])/(?:[^/\s'\":]+/)+")
_TAIL_LINES = 3
_TAIL_CHARS = 400


def ffmpeg_bin() -> str:
    return os.environ.get("FFMPEG_BIN", "").strip() or "ffmpeg"


def ffprobe_bin() -> str:
    return os.environ.get("FFPROBE_BIN", "").strip() or "ffprobe"


@functools.lru_cache(maxsize=32)
def _which(name: str, search_path: str) -> str:
    # search_path 只用来做缓存的键：PATH 变了要重新找
    return shutil.which(name) or ""


def _found(name: str) -> bool:
    return bool(_which(name, os.environ.get("PATH", "")))


def ffmpeg_available() -> bool:
    """ffmpeg 和 ffprobe 是否都能找到（FFMPEG_BIN / FFPROBE_BIN，缺省从 PATH 找）。"""
    return _found(ffmpeg_bin()) and _found(ffprobe_bin())


def ffprobe_available() -> bool:
    return _found(ffprobe_bin())


def require_ffmpeg(message: str = MSG_NO_FFMPEG) -> None:
    if not ffmpeg_available():
        raise MediaUnavailable(message)


def run(
    args: list[str],
    *,
    timeout: float,
    cwd: str | None = None,
    what: str = "音视频处理",
    check: bool = True,
) -> subprocess.CompletedProcess:
    """运行一条 ffmpeg / ffprobe 命令，返回执行结果（stdout、stderr 都是字节）。

    命令找不到抛 MediaUnavailable；超时或退出码非零抛 MediaFailed，detail 只留 stderr 最后几行并去掉本机路径。
    check=False 时退出码非零不抛异常，由调用方自己看 returncode。
    """
    options: dict = {}
    if os.name == "nt":
        # 服务以后台方式运行时不要弹出控制台窗口
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(  # noqa: S603 - 参数列表调用，不经过 shell
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            cwd=cwd,
            check=False,
            **options,
        )
    except FileNotFoundError as exc:
        raise MediaUnavailable(MSG_NO_FFMPEG) from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaFailed(f"{what}超时了，请稍后重试", detail=error_tail(exc.stderr or b"")) from exc
    except OSError as exc:
        raise MediaUnavailable(MSG_NO_FFMPEG) from exc
    if check and result.returncode != 0:
        raise MediaFailed(f"{what}失败", detail=error_tail(result.stderr))
    return result


def error_tail(stderr: bytes | str | None, *, lines: int = _TAIL_LINES) -> str:
    """ffmpeg 报错只留最后几行，并把本机路径去掉（只留文件名）。"""
    if not stderr:
        return ""
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    kept = [line.strip() for line in text.replace("\r", "\n").split("\n") if line.strip()]
    tail = " | ".join(kept[-lines:])
    tail = _WINDOWS_PATH_RE.sub("", tail)
    tail = _UNIX_PATH_RE.sub("", tail)
    if len(tail) > _TAIL_CHARS:
        tail = "…" + tail[-_TAIL_CHARS:]
    return tail


@functools.lru_cache(maxsize=8)
def _filters(binary: str, resolved: str) -> frozenset:
    # resolved 只用来做缓存的键：换了一个 ffmpeg 要重新查
    try:
        result = run([binary, "-hide_banner", "-filters"], timeout=30, check=False)
    except (MediaFailed, MediaUnavailable):
        return frozenset()
    names = set()
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 3 and "->" in parts[2]:
            names.add(parts[1])
    return frozenset(names)


def has_filter(name: str) -> bool:
    """本机的 ffmpeg 是否带某个滤镜（例如 subtitles 需要编译时启用 libass）。"""
    binary = ffmpeg_bin()
    return name in _filters(binary, _which(binary, os.environ.get("PATH", "")))
