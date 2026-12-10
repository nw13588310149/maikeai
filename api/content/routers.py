"""内容、素材、发布和战报路由（契约第 15.6–15.9 节）。

创建内容只建立真实的 RenderJob，媒体制作由 worker 处理。接口不会把排队中的任务伪装成已完成。
写接口需要有效订阅；订阅到期后仍允许：读、删除素材、驳回和删除内容、取消发布。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import site
from ..core.db import get_db, utcnow
from ..core.errors import AppError, NotFound
from ..core.security import current_user
from ..flow import consts as flow_consts
from ..flow.models import Topic
from ..media import get_storage
from ..models import User, Workspace
from ..workspaces.deps import current_workspace
from ..workspaces.service import require_active
from . import consts
from .assets import asset_out, delete_asset, get_asset, preview_path_for, queue_tag, storage_used, update_asset, upload_asset, used_counts
from .models import Asset, ContentItem, Publication
from .pipeline import recut
from .publishing import cancel_publication, reschedule_publication, resolve_publication, retry_publication
from .report import day_report, recent_reports
from .gen_routes import router as gen_router
from .runner_routes import router as runner_router
from ..mk import consts as mk_consts
from .service import _COVER_UNSET, approve_item, archive_item, content_out, counts, create_item, get_item, platforms_of, publication_out, publish_item, regenerate, reject_item, rewrite_text, set_script, stage_of, update_item

router = APIRouter(prefix="/api/v1", tags=["content"])


class ContentIn(BaseModel):
    format: str = Field(default=consts.FORMAT_IMAGE_TEXT)
    topic: str = Field(default="", max_length=300)
    angle: str = Field(default="", max_length=300)
    pillar: str = Field(default="", max_length=40)
    brief: str = Field(default="", max_length=1000)
    topic_id: int | None = None
    asset_ids: list[int] = Field(default_factory=list, max_length=20)
    video_asset_id: int | None = None
    # 打算发到哪些平台（平台代码），会按平台的习惯写文案，内容页也按它分组；可以不给
    platforms: list[str] = Field(default_factory=list, max_length=8)


class PublishIn(BaseModel):
    account_ids: list[int] = Field(min_length=1, max_length=50)
    # 不给按排期时段排到最近的空档；给了就在这个时间发（早于现在的按现在算）
    scheduled_at: datetime | None = None


class ContentEditIn(BaseModel):
    """只传要改的键（契约第 15.6 节）。"""

    title: str | None = Field(default=None, min_length=1, max_length=120)
    body: str | None = Field(default=None, max_length=2000)
    hashtags: list[str] | None = Field(default=None, max_length=20)
    image_ids: list[int] | None = Field(default=None, max_length=consts.MAX_IMAGES)
    cover_id: int | None = None


class InstructionIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=300)


class RegenerateIn(BaseModel):
    part: str = Field(default=consts.PART_ALL)


class ShotIn(BaseModel):
    source: str = "asset"
    asset_id: int | None = None
    prompt: str = Field(default="", max_length=500)
    start_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=3000, ge=0)
    caption: str = Field(default="", max_length=60)
    narration: str = Field(default="", max_length=300)


class ScriptIn(BaseModel):
    shots: list[ShotIn] = Field(min_length=1, max_length=20)


class ApproveIn(BaseModel):
    account_ids: list[int] | None = Field(default=None, max_length=50)
    scheduled_at: datetime | None = None


class RescheduleIn(BaseModel):
    scheduled_at: datetime


class ResolveIn(BaseModel):
    result: str
    url: str | None = Field(default=None, max_length=500)


class AssetEditIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tags: list[str] | None = Field(default=None, max_length=20)


def _naive_utc(value: datetime) -> datetime:
    """库里的时间一律是不带时区的 UTC；请求里不带时区的也按 UTC 处理。"""
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def _publication(db: Session, ws_id: int, publication_id: int) -> Publication:
    row = db.get(Publication, publication_id)
    if not row or row.workspace_id != ws_id:
        raise NotFound("发布记录不存在")
    return row


# ───────── 内容 ─────────


PLATFORM_NONE = "none"  # 内容页「还没定平台」那一栏


def _platform_rows(db: Session, rows: Sequence[ContentItem], platform: str | None) -> list[ContentItem]:
    """按平台筛：`none` 是没选目标平台、也没排过任何账号的。"""
    if not platform:
        return list(rows)
    ids = [row.id for row in rows]
    pubs: dict[int, list[Publication]] = {}
    if ids:
        for pub in db.scalars(select(Publication).where(Publication.content_id.in_(ids))).all():
            pubs.setdefault(pub.content_id, []).append(pub)
    out = []
    for row in rows:
        codes = platforms_of(row, pubs.get(row.id, ()))
        if (platform == PLATFORM_NONE and not codes) or platform in codes:
            out.append(row)
    return out


def _clean_platforms(values: Sequence[str]) -> list[str]:
    out: list[str] = []
    for raw in values:
        code = str(raw or "").strip()
        if code not in mk_consts.PLATFORM_NAMES:
            raise AppError("选的平台不支持", code="invalid_platform", fields={"platforms": "选的平台不支持"})
        if code not in out:
            out.append(code)
    return out


@router.get("/contents")
def list_contents(
    stage: str | None = None,
    format: str | None = None,
    platform: str | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ContentItem).where(ContentItem.workspace_id == ws.id, ContentItem.status != consts.CONTENT_ARCHIVED)
    if format:
        stmt = stmt.where(ContentItem.format == format)
    rows = db.scalars(stmt.order_by(ContentItem.updated_at.desc(), ContentItem.id.desc())).all()
    needle = (q or "").strip().lower()
    if needle:
        rows = [row for row in rows if needle in f"{row.title} {row.body} {' '.join(row.hashtags or [])}".lower()]
    rows = _platform_rows(db, rows, platform)
    if stage:
        # 栏位要结合发布记录算，只能逐条看；一个工作区的内容是几百条的量级
        rows = [row for row in rows if stage_of(db, row) == stage]
    start = (page - 1) * size
    return {"total": len(rows), "page": page, "items": [content_out(db, row) for row in rows[start:start + size]]}


@router.get("/contents/counts")
def content_counts(
    platform: str | None = None, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)
) -> dict[str, int]:
    if not platform:
        return counts(db, ws.id)
    rows = db.scalars(select(ContentItem).where(ContentItem.workspace_id == ws.id, ContentItem.status != consts.CONTENT_ARCHIVED)).all()
    out = {key: 0 for key in consts.BOARD_STAGES}
    for row in _platform_rows(db, rows, platform):
        out[stage_of(db, row)] += 1
    return out


@router.get("/contents/platforms")
def content_platform_counts(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, int]:
    """内容页的平台分栏：每个平台有几条，`none` 是还没定平台的，`all` 是全部。"""
    rows = db.scalars(select(ContentItem).where(ContentItem.workspace_id == ws.id, ContentItem.status != consts.CONTENT_ARCHIVED)).all()
    pubs: dict[int, list[Publication]] = {}
    ids = [row.id for row in rows]
    if ids:
        for pub in db.scalars(select(Publication).where(Publication.content_id.in_(ids))).all():
            pubs.setdefault(pub.content_id, []).append(pub)
    out: dict[str, int] = {"all": len(rows), PLATFORM_NONE: 0}
    for row in rows:
        codes = platforms_of(row, pubs.get(row.id, ()))
        if not codes:
            out[PLATFORM_NONE] += 1
        for code in codes:
            out[code] = out.get(code, 0) + 1
    return out


@router.get("/contents/{content_id}")
def content_detail(content_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    return content_out(db, get_item(db, ws.id, content_id))


@router.post("/contents")
def create_content(body: ContentIn, ws: Workspace = Depends(current_workspace), user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    topic = None
    if body.topic_id:
        topic = db.get(Topic, body.topic_id)
        if topic is None or topic.workspace_id != ws.id:
            raise NotFound("选题不存在")
        if topic.status == flow_consts.TOPIC_USED:
            raise AppError("这个选题已经做成内容了", code="topic_used", status=409)
    targets = _clean_platforms(body.platforms)
    instruction = body.brief
    if targets:
        names = "、".join(mk_consts.PLATFORM_NAMES[code] for code in targets)
        note = f"这条要发到{names}，标题、正文和话题按{names}的习惯写。"
        instruction = f"{note}\n{instruction}" if instruction else note
    item = create_item(
        db,
        ws.id,
        format=body.format,
        origin=consts.ORIGIN_MANUAL,
        topic=body.topic or (topic.title if topic else ""),
        angle=body.angle or (topic.angle if topic else ""),
        pillar=body.pillar or (topic.pillar if topic else ""),
        instruction=instruction[:1000],
        topic_id=body.topic_id,
        asset_ids=body.asset_ids,
        video_asset_id=body.video_asset_id,
        user_id=user.id,
    )
    if targets:
        item.brief = {**(item.brief or {}), "platforms": targets}
    if topic is not None:
        topic.status = flow_consts.TOPIC_USED
        topic.content_id = item.id
    db.commit()
    return content_out(db, item)


@router.put("/contents/{content_id}")
def edit_content(content_id: int, body: ContentEditIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    fields_set = getattr(body, "model_fields_set", getattr(body, "__fields_set__", set()))
    cover_id = body.cover_id if "cover_id" in fields_set else _COVER_UNSET
    item = update_item(db, get_item(db, ws.id, content_id), title=body.title, body=body.body, hashtags=body.hashtags, image_ids=body.image_ids, cover_id=cover_id)
    db.commit()
    return content_out(db, item)


@router.post("/contents/{content_id}/rewrite")
def rewrite_content(content_id: int, body: InstructionIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    item = rewrite_text(db, get_item(db, ws.id, content_id), body.instruction)
    db.commit()
    return content_out(db, item)


@router.post("/contents/{content_id}/regenerate")
def regenerate_content(content_id: int, body: RegenerateIn | None = None, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    item = regenerate(db, get_item(db, ws.id, content_id), body.part if body else consts.PART_ALL)
    db.commit()
    return content_out(db, item)


@router.put("/contents/{content_id}/script")
def edit_script(content_id: int, body: ScriptIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    item = set_script(db, get_item(db, ws.id, content_id), [shot.model_dump() for shot in body.shots])
    db.commit()
    return content_out(db, item)


@router.post("/contents/{content_id}/recut")
def recut_content(content_id: int, body: InstructionIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    item = recut(db, get_item(db, ws.id, content_id), body.instruction)
    db.commit()
    return content_out(db, item)


@router.post("/contents/{content_id}/approve")
def approve_content(content_id: int, body: ApproveIn | None = None, ws: Workspace = Depends(current_workspace), user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    body = body or ApproveIn()
    item = approve_item(
        db,
        get_item(db, ws.id, content_id),
        user_id=user.id,
        scheduled_at=_naive_utc(body.scheduled_at) if body.scheduled_at else None,
        account_ids=body.account_ids,
    )
    db.commit()
    return content_out(db, item)


@router.post("/contents/{content_id}/publish")
def publish_content(content_id: int, body: PublishIn, ws: Workspace = Depends(current_workspace), user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """发到选定的账号：现在发、定时发，或者给已经发过的内容再发到别的平台。"""
    require_active(db, ws)
    item = publish_item(
        db,
        get_item(db, ws.id, content_id),
        account_ids=body.account_ids,
        user_id=user.id,
        scheduled_at=_naive_utc(body.scheduled_at) if body.scheduled_at else None,
    )
    db.commit()
    return content_out(db, item)


@router.post("/contents/{content_id}/reject")
def reject_content(content_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    item = reject_item(db, get_item(db, ws.id, content_id))
    db.commit()
    return content_out(db, item)


@router.delete("/contents/{content_id}")
def delete_content(content_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, bool]:
    archive_item(db, get_item(db, ws.id, content_id))
    db.commit()
    return {"ok": True}


# ───────── 发布记录 ─────────


def _day(value: str | None, name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise AppError(f"{name} 要写成 YYYY-MM-DD", code="invalid_date") from exc


@router.get("/publications")
def list_publications(
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    state: str | None = None,
    account_id: int | None = None,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """按 `scheduled_at` 所在的北京时间日期筛选，最长 62 天；不给日期时取今天前后各一个月。"""
    span = timedelta(days=consts.PUBLICATION_RANGE_DAYS)
    start, end = _day(from_, "from"), _day(to, "to")
    if start is None and end is None:
        start = (utcnow() + timedelta(hours=8)).date() - span / 2
    if start is None:
        start = end - span
    if end is None:
        end = start + span
    if end < start or end - start > span:
        raise AppError(f"日期范围最长 {consts.PUBLICATION_RANGE_DAYS} 天", code="invalid_range")
    # 北京时间的一天换成库里的 UTC 边界
    lower = datetime.combine(start, datetime.min.time()) - timedelta(hours=8)
    upper = datetime.combine(end, datetime.min.time()) + timedelta(hours=16)
    stmt = select(Publication).where(Publication.workspace_id == ws.id, Publication.scheduled_at >= lower, Publication.scheduled_at < upper)
    # 内容删掉（归档）之后详情是 404，它的发布记录也不再出现在日历上，免得点进去打不开
    stmt = stmt.join(ContentItem, ContentItem.id == Publication.content_id).where(ContentItem.status != consts.CONTENT_ARCHIVED)
    if account_id:
        stmt = stmt.where(Publication.account_id == account_id)
    if state:
        stmt = stmt.where(Publication.state.in_([item for item in state.split(",") if item]))
    rows = db.scalars(stmt.order_by(Publication.scheduled_at, Publication.id)).all()
    return [publication_out(db, row) for row in rows]


@router.put("/publications/{publication_id}")
def move_publication(publication_id: int, body: RescheduleIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    row = reschedule_publication(db, _publication(db, ws.id, publication_id), _naive_utc(body.scheduled_at))
    db.commit()
    return publication_out(db, row)


@router.post("/publications/{publication_id}/now")
def publish_now(publication_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    row = reschedule_publication(db, _publication(db, ws.id, publication_id), utcnow().replace(microsecond=0))
    db.commit()
    return publication_out(db, row)


@router.post("/publications/{publication_id}/cancel")
def cancel_publish(publication_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    row = cancel_publication(db, _publication(db, ws.id, publication_id))
    db.commit()
    return publication_out(db, row)


@router.post("/publications/{publication_id}/retry")
def retry_publish(publication_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    row = retry_publication(db, _publication(db, ws.id, publication_id))
    db.commit()
    return publication_out(db, row)


@router.post("/publications/{publication_id}/resolve")
def resolve_publish(publication_id: int, body: ResolveIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    row = resolve_publication(db, _publication(db, ws.id, publication_id), body.result, body.url)
    db.commit()
    return publication_out(db, row)


# ───────── 战报 ─────────


@router.get("/report")
def report(day: str | None = None, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    chosen = _day(day, "day") or (utcnow() + timedelta(hours=8)).date()
    return day_report(db, ws.id, chosen.isoformat())


@router.get("/report/recent")
def report_recent(days: int = Query(7, ge=1, le=31), ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return recent_reports(db, ws.id, days)


# ───────── 素材库 ─────────


@router.get("/assets")
def list_assets(
    kind: str | None = None,
    source: str | None = None,
    q: str | None = None,
    draft: bool = False,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    # 生成工作台没存进素材库的结果（draft）默认不出现；draft=1 时只看它们
    stmt = select(Asset).where(Asset.workspace_id == ws.id, Asset.deleted_at.is_(None), Asset.draft.is_(bool(draft)))
    if kind:
        stmt = stmt.where(Asset.kind == kind)
    if source:
        stmt = stmt.where(Asset.source == source)
    rows = db.scalars(stmt.order_by(Asset.created_at.desc(), Asset.id.desc())).all()
    needle = (q or "").strip().lower()
    if needle:
        # 搜名称、标签、描述。标签在 JSON 列里，两种库的写法不一样，就在这里比
        rows = [row for row in rows if needle in f"{row.name} {row.description} {' '.join(str(tag) for tag in row.tags or [])}".lower()]
    start = (page - 1) * size
    chosen = rows[start:start + size]
    used = used_counts(db, ws.id, [row.id for row in chosen])
    return {"total": len(rows), "page": page, "items": [asset_out(row, used=used[row.id]) for row in chosen]}


@router.get("/assets/usage")
def asset_usage(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, int]:
    media = site.get(db, "media") or {}
    quota = int(media.get("storage_mb", 2048) or 2048) * 1024 * 1024
    return {"used_bytes": storage_used(db, ws.id), "quota_bytes": quota}


# `/assets/upload` 是改名之前的路径，保留一个版本给还没更新的调用方
@router.post("/assets")
@router.post("/assets/upload", include_in_schema=False)
def upload_asset_route(file: UploadFile = File(...), ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    row = upload_asset(db, ws.id, file.file, filename=file.filename or "素材", content_type=file.content_type or "")
    # 入库之后排一个分析任务：AI 给描述和标签（契约第 15.8 节）
    queue_tag(db, row)
    db.commit()
    return asset_out(row, used=used_counts(db, ws.id, [row.id])[row.id])


@router.put("/assets/{asset_id}")
def edit_asset(asset_id: int, body: AssetEditIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    row = update_asset(db, ws.id, asset_id, name=body.name, tags=body.tags)
    db.commit()
    return asset_out(row, used=used_counts(db, ws.id, [row.id])[row.id])


@router.delete("/assets/{asset_id}")
def remove_asset(asset_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, bool]:
    delete_asset(db, ws.id, asset_id)
    db.commit()
    return {"ok": True}


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: int, thumb: int = 0, preview: int = 0, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> FileResponse:
    """返回素材文件。鉴权除了请求头也认 `?access_token=`（图片、视频标签带不了请求头）；支持 Range。"""
    asset = get_asset(db, ws.id, asset_id)
    use_thumb = bool(thumb) and bool(asset.thumb_path)
    storage = get_storage()
    rel = asset.thumb_path if use_thumb else asset.path
    if not storage.exists(rel):
        raise NotFound("素材文件不存在")
    file_path = storage.local_path(rel)
    media_type = "image/jpeg" if use_thumb else asset.mime
    if not use_thumb and preview and asset.kind == consts.ASSET_VIDEO:
        prev = preview_path_for(file_path)
        if prev.exists():
            file_path = str(prev)
            media_type = "video/mp4"
    # 缩略图一律是 JPEG，不能沿用原文件的类型；素材内容按 ID 不可变，允许浏览器本地缓存 1 天减少重复缓冲
    return FileResponse(
        file_path,
        media_type=media_type,
        filename=None if use_thumb else asset.name,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=86400"},
    )


all_routers = [router, runner_router, gen_router]
