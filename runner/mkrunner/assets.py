"""发布用素材的本机缓存。

文件放在 <数据目录>/cache/assets/，文件名是 sha256 加原扩展名。
缓存里已有且校验通过的不重复下载；校验不过的删掉重下一次，仍不对就算下载失败。
任务结束后不删缓存（重试和多账号发布会复用）；每次启动时清掉 7 天没用过的文件。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

from mkrunner.client import ApiError, AuthRevoked, LeaseLost, NetworkError
from mkrunner.types import FileRef

log = logging.getLogger("mkrunner.assets")

CACHE_DAYS = 7
PART_SUFFIX = ".part"
# 没下完的临时文件：发布任务的租约最长也就半小时，放了一小时的肯定是上次异常退出留下的。
STALE_PART_S = 3600
# 每个文件最多下两次：第一次校验不过或网络出错，删掉重下一次。
ATTEMPTS = 2
RETRY_PAUSE_S = 1.0
HASH_CHUNK = 1024 * 1024

_EXT = re.compile(r"\.[0-9a-z]{1,8}")
MIME_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}

REASON_TEXT = {
    "network": "网络不通或服务器暂时没有响应，请稍后重试",
    "not_found": "服务器上取不到这个素材，可能已被删除，请检查内容里的素材",
    "checksum": "下载到的文件和原文件对不上，请稍后重试",
    "disk": "本机缓存目录写不进去，请检查磁盘空间",
    "auth": "执行端的登录凭证已失效，请重新配对",
}


class AssetError(Exception):
    """素材没能下载到本机。reason 是内部分类，message 是给用户看的原因。"""

    def __init__(self, reason: str, detail: str = ""):
        self.reason = reason
        self.message = REASON_TEXT.get(reason) or REASON_TEXT["network"]
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


def extension_of(name: str, mime: str) -> str:
    """缓存文件的扩展名：优先用原文件名的；原文件名没有就按 mime 给；都没有就不带。

    平台的上传框和浏览器都靠扩展名认文件类型，所以尽量保留。原文件名不可信，只取扩展名这一段。
    """
    suffix = PurePosixPath(str(name or "").replace("\\", "/")).suffix.lower()
    if _EXT.fullmatch(suffix):
        return suffix
    return MIME_EXT.get(str(mime or "").split(";")[0].strip().lower(), "")


def cache_name(ref: FileRef) -> str:
    return ref.sha256 + extension_of(ref.name, ref.mime)


def file_digest(path: Path) -> tuple[int, str]:
    """分块读文件，返回（字节数，sha256）。"""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(HASH_CHUNK)
            if not chunk:
                break
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def verify_file(path: Path, size: int, sha256: str) -> bool:
    """本机文件的大小和 sha256 是否都对得上。先比大小，省得白算一遍摘要。"""
    try:
        if path.stat().st_size != size:
            return False
        return file_digest(path)[1] == sha256
    except OSError:
        return False


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        log.warning("删除缓存文件失败 %s: %s", path.name, exc)


def _touch(path: Path) -> None:
    """把修改时间改成现在，当作「最近用过」的记号（Windows 上访问时间不可靠）。"""
    try:
        os.utime(path, None)
    except OSError:
        log.info("更新缓存文件时间失败: %s", path.name)


def sweep_cache(directory: Path, *, max_age_days: float = CACHE_DAYS, now: float | None = None) -> int:
    """删掉超过 max_age_days 天没用过的缓存文件，以及上次没下完留下的临时文件。返回删掉的个数。"""
    if not directory.is_dir():
        return 0
    moment = time.time() if now is None else now
    removed = 0
    for path in directory.iterdir():
        try:
            if not path.is_file():
                continue
            age = moment - path.stat().st_mtime
        except OSError:
            continue
        limit = STALE_PART_S if path.name.endswith(PART_SUFFIX) else max_age_days * 86400
        if age <= limit:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError as exc:
            log.warning("清理缓存文件失败 %s: %s", path.name, exc)
    return removed


class AssetCache:
    """把任务引用的素材下载到本机缓存目录，并把本地路径填进 FileRef.path。"""

    def __init__(self, directory: Path, client: Any):
        self.directory = directory
        self.client = client
        # 同一个文件同一时刻只下一份：多个账号同时发同一条内容时，后来的等前面的下完直接用。
        self.locks: dict[str, asyncio.Lock] = {}

    def path_for(self, ref: FileRef) -> Path:
        return self.directory / cache_name(ref)

    async def ensure_all(self, job: dict, refs: list[FileRef]) -> None:
        """依次备好全部文件。任何一个失败就抛 AssetError，前面已经下好的留在缓存里。"""
        for ref in refs:
            await self.ensure(job, ref)

    async def ensure(self, job: dict, ref: FileRef) -> Path:
        """保证这个文件在本机缓存里并且校验通过，返回本地路径。

        缓存命中：大小和 sha256 都对才算，对不上的删掉重下。
        下载：先写临时文件，校验通过后改名成正式文件，别的任务不会读到写了一半的内容。
        """
        name = cache_name(ref)
        target = self.directory / name
        lock = self.locks.setdefault(name, asyncio.Lock())
        async with lock:
            try:
                self.directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise AssetError("disk", str(exc)) from exc
            if target.exists():
                if await asyncio.to_thread(verify_file, target, ref.size, ref.sha256):
                    _touch(target)
                    ref.path = str(target)
                    return target
                log.warning("缓存里的素材 %s 校验不过，删掉重新下载", name)
                _remove(target)
            await self._download(job, ref, target)
            ref.path = str(target)
            return target

    async def _download(self, job: dict, ref: FileRef, target: Path) -> None:
        last = AssetError("network")
        for attempt in range(1, ATTEMPTS + 1):
            if attempt > 1:
                await asyncio.sleep(RETRY_PAUSE_S)
            part = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}{PART_SUFFIX}")
            try:
                size, digest = await self.client.download_asset(
                    ref.asset_id,
                    job.get("id"),
                    str(job.get("lease_token") or ""),
                    part,
                    limit=ref.size,
                )
                if size == ref.size and digest == ref.sha256:
                    os.replace(part, target)
                    log.info("素材 %s 已下载到缓存（%s 字节）", target.name, size)
                    return
                log.warning("素材 %s 第 %s 次下载校验不过（收到 %s 字节，应为 %s）", ref.asset_id, attempt, size, ref.size)
                last = AssetError("checksum", f"asset {ref.asset_id}")
            except LeaseLost:
                raise
            except AuthRevoked as exc:
                raise AssetError("auth", str(exc)) from exc
            except NetworkError as exc:
                log.warning("素材 %s 第 %s 次下载失败: %s", ref.asset_id, attempt, exc)
                last = AssetError("network", str(exc))
            except ApiError as exc:
                # 4xx 是确定的答复（素材不存在、无权读取），重试也不会变。
                log.warning("素材 %s 取不到: HTTP %s %s", ref.asset_id, exc.status, exc.code)
                raise AssetError("not_found", f"HTTP {exc.status} {exc.code}") from exc
            except OSError as exc:
                log.error("素材 %s 写入缓存失败: %s", ref.asset_id, exc)
                raise AssetError("disk", str(exc)) from exc
            finally:
                # 改名成功后临时文件已经不在了；其余情况（包括被取消）都不留半截文件。
                _remove(part)
        raise last
