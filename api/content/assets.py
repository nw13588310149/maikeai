"""素材库入库、读取和软删除。"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import BinaryIO, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError, NotFound
from ..core.util import iso
from ..media import get_storage, make_thumbnail, new_rel_path, probe, sniff
from . import consts
from .models import Asset, ContentItem, Publication, RenderJob


def _limit(kind: str) -> tuple[tuple[str, ...], int]:
    return consts.UPLOAD_LIMITS.get(kind, ((), 0))


def storage_used(db: Session, workspace_id: int) -> int:
    """统计工作区未删除素材的总字节数。"""
    return int(db.scalar(select(func.coalesce(func.sum(Asset.size), 0)).where(Asset.workspace_id == workspace_id, Asset.deleted_at.is_(None))) or 0)


def _extension(filename: str, mime: str) -> str:
    suffix = Path(filename or "").suffix.lower().lstrip(".")
    if suffix:
        return suffix
    return (mimetypes.guess_extension(mime or "") or ".bin").lstrip(".")


def _validate_kind(sniffed: tuple[str, str] | None, filename: str, content_type: str | None) -> tuple[str, str]:
    if not sniffed:
        raise AppError("这个文件不是支持的图片、视频或音频格式", code="invalid_media")
    kind, detected_mime = sniffed
    allowed_mimes, _ = _limit(kind)
    provided = (content_type or "").lower().split(";", 1)[0].strip()
    if detected_mime not in allowed_mimes:
        raise AppError("这个文件不是支持的图片、视频或音频格式", code="invalid_media")
    if provided and provided != detected_mime:
        raise AppError("这个文件不是支持的图片、视频或音频格式", code="invalid_media")
    suffix = Path(filename or "").suffix.lower()
    allowed_suffixes = {
        "image/jpeg": {".jpg", ".jpeg"},
        "image/png": {".png"},
        "image/webp": {".webp"},
        "video/mp4": {".mp4"},
        "video/quicktime": {".mov", ".qt"},
        "audio/mpeg": {".mp3"},
        "audio/wav": {".wav"},
        "audio/x-wav": {".wav"},
        "audio/mp4": {".m4a", ".mp4"},
        "audio/x-m4a": {".m4a", ".mp4"},
    }
    if suffix and suffix not in allowed_suffixes.get(detected_mime, {suffix}):
        raise AppError("这个文件不是支持的图片、视频或音频格式", code="invalid_media")
    return kind, detected_mime


def _mp4_needs_faststart(path: Path | str) -> bool:
    """检查 MP4 的 moov 索引是否排在 mdat 后面（在后面会导致浏览器首播卡顿）。"""
    path = Path(path)
    try:
        size = path.stat().st_size
        pos = 0
        with path.open("rb") as fp:
            while pos + 8 <= size:
                fp.seek(pos)
                header = fp.read(8)
                if len(header) < 8:
                    return False
                atom_size, atom_type = struct.unpack(">I4s", header)
                if atom_size == 1:
                    ext = fp.read(8)
                    if len(ext) < 8:
                        return False
                    atom_size = struct.unpack(">Q", ext)[0]
                elif atom_size == 0:
                    atom_size = size - pos
                if atom_type == b"moov":
                    return False
                if atom_type == b"mdat":
                    return True
                if atom_size < 8:
                    return False
                pos += atom_size
    except OSError:
        return False
    return False


def _faststart_mp4(path: Path | str) -> tuple[int, str] | None:
    """无损把 MP4 的 moov 移到文件头，返回新的 (size, sha256)；不需要或环境无 ffmpeg 时返回 None。"""
    path = Path(path)
    if not _mp4_needs_faststart(path):
        return None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    tmp_out = path.with_suffix(".faststart.mp4")
    try:
        proc = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(path), "-c", "copy", "-movflags", "+faststart", str(tmp_out)],
            capture_output=True,
            timeout=60,
        )
        if proc.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size <= 0:
            tmp_out.unlink(missing_ok=True)
            return None
        os.replace(tmp_out, path)
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as fp:
            while True:
                chunk = fp.read(65536)
                if not chunk:
                    break
                digest.update(chunk)
                total += len(chunk)
        return total, digest.hexdigest()
    except Exception:
        tmp_out.unlink(missing_ok=True)
        return None


def preview_path_for(path: Path | str) -> Path:
    """视频的轻量网页预览文件路径（原片保留用于发布与下载，预览片用于网页流畅播放）。"""
    p = Path(path)
    return p.with_suffix(".preview.mp4")


def _make_video_preview(path: Path | str, *, duration_ms: int = 0) -> Path | None:
    """为高码率视频生成 720p ~1.4Mbps faststart 预览副本；小文件或无 ffmpeg 时跳过。"""
    p = Path(path)
    if not p.exists():
        return None
    size = p.stat().st_size
    # 码率超过 1.8Mbps 或文件大于 2.5MB 时生成预览片
    bitrate = int(size * 8 / max(1.0, duration_ms / 1000.0)) if duration_ms > 0 else 0
    if size <= 2_500_000 and bitrate <= 1_800_000:
        return None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    target = preview_path_for(p)
    tmp_out = p.with_suffix(".preview.tmp.mp4")
    try:
        proc = subprocess.run(
            [
                ffmpeg, "-y", "-v", "error", "-i", str(p),
                "-vf", "scale='min(720,iw)':-2",
                "-c:v", "libx264", "-preset", "superfast", "-crf", "26",
                "-maxrate", "1400k", "-bufsize", "2800k", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "96k",
                "-movflags", "+faststart", "-threads", "2",
                str(tmp_out),
            ],
            capture_output=True,
            timeout=120,
        )
        if proc.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size <= 0:
            tmp_out.unlink(missing_ok=True)
            return None
        # 如果转码后反而没变小，不保留预览副本
        if tmp_out.stat().st_size >= size * 0.85:
            tmp_out.unlink(missing_ok=True)
            return None
        os.replace(tmp_out, target)
        return target
    except Exception:
        tmp_out.unlink(missing_ok=True)
        return None


def _asset_from_file(
    db: Session,
    workspace_id: int,
    source: str,
    filename: str,
    content_type: str,
    temp_path: str,
    size: int,
    sha256: str,
    *,
    description: str = "",
    tags: Iterable[str] = (),
    meta: dict | None = None,
    draft: bool = False,
) -> Asset:
    with open(temp_path, "rb") as handle:
        head = handle.read(64)
    kind, mime = _validate_kind(sniff(head), filename, content_type)
    duplicate = db.scalar(select(Asset).where(Asset.workspace_id == workspace_id, Asset.sha256 == sha256, Asset.deleted_at.is_(None)))
    if duplicate:
        # 同样的文件已经在素材库里：用已有的那个。正式的素材不会因为又生成了一遍就变回草稿
        return duplicate
    storage_mb = int((site.get(db, "media") or {}).get("storage_mb", 2048) or 2048)
    if source == consts.SOURCE_UPLOAD and storage_used(db, workspace_id) + size > storage_mb * 1024 * 1024:
        raise AppError("素材库容量已满，请先删除不用的素材", code="storage_full")
    _, limit = _limit(kind)
    if limit and size > limit:
        raise AppError("文件超过大小限制", code="asset_too_large")
    storage = get_storage()
    rel = new_rel_path(workspace_id, kind, _extension(filename, mime))
    storage.save_file(rel, temp_path)
    if kind == consts.ASSET_VIDEO and mime == "video/mp4":
        fast = _faststart_mp4(storage.local_path(rel))
        if fast is not None:
            size, sha256 = fast
    try:
        info = probe(storage.local_path(rel))
        thumb_rel = None
        if kind in (consts.ASSET_IMAGE, consts.ASSET_VIDEO):
            thumb_rel = new_rel_path(workspace_id, "thumb", "jpg")
            make_thumbnail(storage.local_path(rel), kind, storage.local_path(thumb_rel))
        if kind == consts.ASSET_VIDEO:
            _make_video_preview(storage.local_path(rel), duration_ms=int(info.duration_ms or 0))
    except Exception:
        storage.delete(rel)
        if 'thumb_rel' in locals() and thumb_rel:
            storage.delete(thumb_rel)
        raise AppError("这个文件不是支持的图片、视频或音频格式", code="invalid_media")
    row = Asset(
        workspace_id=workspace_id,
        kind=kind,
        source=source,
        name=(filename or "素材")[:120],
        path=rel,
        thumb_path=thumb_rel,
        mime=info.mime or mime,
        size=int(size),
        width=int(info.width or 0),
        height=int(info.height or 0),
        duration_ms=int(info.duration_ms or 0),
        sha256=sha256,
        tags=[str(item)[:40] for item in tags][:20],
        description=str(description or "")[:300],
        status=consts.ASSET_READY,
        meta=meta,
        draft=bool(draft),
    )
    db.add(row)
    db.flush()
    return row


def create_asset_from_bytes(
    db: Session,
    workspace_id: int,
    data: bytes,
    *,
    filename: str,
    content_type: str,
    source: str = consts.SOURCE_UPLOAD,
    description: str = "",
    tags: Iterable[str] = (),
    meta: dict | None = None,
    draft: bool = False,
) -> Asset:
    """从字节创建素材，生成素材、封面和缩略图后只 flush。draft=True 是生成工作台还没存进素材库的结果。"""
    with tempfile.NamedTemporaryFile(prefix="asset-", suffix=".tmp", delete=False) as handle:
        temp_path = handle.name
        handle.write(data)
    try:
        return _asset_from_file(db, workspace_id, source, filename, content_type, temp_path, len(data), hashlib.sha256(data).hexdigest(), description=description, tags=tags, meta=meta, draft=draft)
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


def create_asset_from_path(
    db: Session,
    workspace_id: int,
    path: str,
    *,
    filename: str,
    content_type: str,
    source: str,
    description: str = "",
    tags: Iterable[str] = (),
    meta: dict | None = None,
) -> Asset:
    """从本地成品文件创建素材。"""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return _asset_from_file(db, workspace_id, source, filename, content_type, path, size, digest.hexdigest(), description=description, tags=tags, meta=meta)


def upload_asset(db: Session, workspace_id: int, file: BinaryIO, *, filename: str, content_type: str) -> Asset:
    """流式接收上传文件，超过种类上限时立即中止并清理临时文件。"""
    with tempfile.NamedTemporaryFile(prefix="asset-upload-", suffix=".tmp", delete=False) as handle:
        temp_path = handle.name
        digest = hashlib.sha256()
        size = 0
        try:
            while True:
                chunk = file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > 300 * 1024 * 1024:
                    raise AppError("文件超过大小限制", code="asset_too_large")
                digest.update(chunk)
                handle.write(chunk)
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise
    try:
        return _asset_from_file(db, workspace_id, source=consts.SOURCE_UPLOAD, filename=filename, content_type=content_type, temp_path=temp_path, size=size, sha256=digest.hexdigest())
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


def file_url(asset: Asset) -> str:
    return f"/api/v1/assets/{asset.id}/file"


def thumb_url(asset: Asset) -> str | None:
    return f"{file_url(asset)}?thumb=1" if asset.thumb_path else None


def asset_out(asset: Asset, *, used: int = 0) -> dict:
    """契约第 15.8 节的 Asset。sha256、删除时间这些内部字段不往外给。"""
    return {
        "id": asset.id,
        "kind": asset.kind,
        "source": asset.source,
        "name": asset.name,
        "mime": asset.mime,
        "size": int(asset.size or 0),
        "width": int(asset.width or 0),
        "height": int(asset.height or 0),
        "duration_ms": int(asset.duration_ms or 0),
        "tags": asset.tags or [],
        "description": asset.description or "",
        "status": asset.status,
        "url": file_url(asset),
        "thumb_url": thumb_url(asset),
        "used": int(used),
        "draft": bool(asset.draft),
        "created_at": iso(asset.created_at),
    }


def asset_ref(asset: Asset) -> dict:
    """契约第 15.6 节的 AssetRef：内容里引用的一个素材。"""
    return {
        "id": asset.id,
        "kind": asset.kind,
        "source": asset.source,
        "url": file_url(asset),
        "thumb_url": thumb_url(asset),
        "width": int(asset.width or 0),
        "height": int(asset.height or 0),
        "duration_ms": int(asset.duration_ms or 0),
    }


def queue_tag(db: Session, asset: Asset) -> None:
    """上传的素材排一个 tag 任务（AI 给描述和标签）；内容相同被去重返回的旧素材不重复排。"""
    if db.scalar(select(RenderJob.id).where(RenderJob.asset_id == asset.id, RenderJob.kind == consts.RENDER_TAG).limit(1)):
        return
    db.add(RenderJob(workspace_id=asset.workspace_id, asset_id=asset.id, kind=consts.RENDER_TAG, payload={"asset_id": asset.id}, max_attempts=consts.RENDER_MAX_ATTEMPTS))
    db.flush()


def update_asset(db: Session, workspace_id: int, asset_id: int, *, name: str | None = None, tags: Iterable[str] | None = None) -> Asset:
    """改名、改标签；只动传了的那一项。标签去掉首尾空白和重复的。"""
    asset = get_asset(db, workspace_id, asset_id)
    if name is not None:
        asset.name = name.strip()[:120]
    if tags is not None:
        asset.tags = list(dict.fromkeys(str(item).strip()[:40] for item in tags if str(item).strip()))[:20]
    db.flush()
    return asset


def get_asset(db: Session, workspace_id: int, asset_id: int, *, include_deleted: bool = False) -> Asset:
    """按工作区读取素材。"""
    row = db.get(Asset, asset_id)
    if not row or row.workspace_id != workspace_id or (row.deleted_at is not None and not include_deleted):
        raise NotFound("素材不存在")
    return row


def _refers(item: ContentItem, asset_id: int) -> bool:
    return asset_id in (item.asset_ids or []) or item.cover_asset_id == asset_id or item.video_asset_id == asset_id


def used_counts(db: Session, workspace_id: int, asset_ids: Iterable[int]) -> dict[int, int]:
    """一批素材各被多少条未归档的内容引用（图片、封面、成片都算）。"""
    counts = {int(asset_id): 0 for asset_id in asset_ids}
    if not counts:
        return counts
    rows = db.scalars(select(ContentItem).where(ContentItem.workspace_id == workspace_id, ContentItem.status != consts.CONTENT_ARCHIVED)).all()
    for row in rows:
        for asset_id in {*(row.asset_ids or []), row.cover_asset_id, row.video_asset_id}:
            if asset_id in counts:
                counts[asset_id] += 1
    return counts


def asset_used(db: Session, asset: Asset) -> int:
    """统计未归档内容对素材的引用次数。"""
    return used_counts(db, asset.workspace_id, [asset.id])[asset.id]


def delete_asset(db: Session, workspace_id: int, asset_id: int) -> None:
    """软删除。正在排期或发布中的内容引用着的素材不让删（删了那条就发不出去了）。"""
    asset = get_asset(db, workspace_id, asset_id)
    pending = db.scalars(
        select(ContentItem).join(Publication, Publication.content_id == ContentItem.id).where(Publication.workspace_id == workspace_id, Publication.state.in_(consts.PUB_PENDING_STATES))
    ).all()
    if any(_refers(item, asset.id) for item in pending):
        raise AppError("素材正在排期或发布中，暂时不能删除", code="asset_in_use")
    asset.deleted_at = utcnow()
    db.flush()
