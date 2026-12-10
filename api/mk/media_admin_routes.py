"""媒体生成和生成任务的管理端接口（契约第 20、27 节）。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..content import consts
from ..content.defaults import DEFAULT_GEN_MODELS
from ..content.generations import model_rows
from ..content.mediacfg import ark_enabled, media_config
from ..content.models import Generation
from ..core import site
from ..core.crypto import decrypt_json, encrypt_json
from ..core.db import get_db
from ..core.errors import AppError, NotFound
from ..core.security import require_admin, require_staff
from ..core.util import CN_TZ, iso
from ..media import test_connection
from ..mk.models import QuotaHold
from ..models import SiteSetting, User, Workspace

router = APIRouter(prefix="/api/v1/admin", tags=["admin-media"])


class MediaIn(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    ark_base_url: str | None = None
    ark_api_key: str | None = None
    ark_enabled: bool | None = None
    kdai_base_url: str | None = None
    kdai_api_key: str | None = None
    image_model: str | None = None
    image_size: str | None = None
    tts_model: str | None = None
    tts_voice: str | None = None
    video_model: str | None = None
    video_i2v_model: str | None = None
    video_resolution: str | None = None
    video_seconds: int | None = Field(default=None, ge=1, le=120)
    enabled: bool | None = None
    storage_mb: int | None = Field(default=None, ge=1, le=1024 * 1024)
    video_clips_per_day: int | None = Field(default=None, ge=0, le=1000)
    models: list[dict[str, Any]] | None = None


class MediaTestIn(BaseModel):
    kind: str


class AdminGenerationQuery(BaseModel):
    pass


def _key_info(media: dict, field: str = "api_key_enc") -> tuple[bool, str]:
    key = ""
    if media.get(field):
        try:
            key = str(decrypt_json(media[field]) or "")
        except Exception:
            key = ""
    return bool(key), ("*" * max(0, len(key) - 4) + key[-4:]) if key else ""


def _validate_models(value: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    output: list[dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            raise AppError("模型清单里有一项格式不对", code="bad_params")
        row = dict(raw)
        ident = str(row.get("id") or "").strip()
        if not ident:
            raise AppError("模型编号不能为空", code="bad_params")
        if ident in seen:
            raise AppError(f"模型编号重复：{ident}", code="bad_params")
        seen.add(ident)
        kind = str(row.get("kind") or "")
        if kind not in consts.GEN_KINDS:
            raise AppError(f"模型 {ident} 的类型只能是 image 或 video", code="bad_params")
        modes = [str(item) for item in row.get("modes") or []]
        allowed = set(consts.GEN_MODES[kind])
        if any(item not in allowed for item in modes):
            raise AppError(f"模型 {ident} 的生成方式不属于 {kind} 的可选范围", code="bad_params")
        row.update(
            id=ident,
            name=str(row.get("name") or ident).strip(),
            vendor=str(row.get("vendor") or "").strip(),
            modes=modes,
            ratios=[str(item) for item in row.get("ratios") or []],
            resolutions=[str(item) for item in row.get("resolutions") or []],
            seconds=[int(item) for item in row.get("seconds") or []],
            max_count=max(1, min(consts.GEN_MAX_COUNT, int(row.get("max_count") or 1))),
            max_refs=max(0, min(4, int(row.get("max_refs") or 0))),
            units_each=max(0, int(row.get("units_each") or 0)),
            note=str(row.get("note") or "")[:300],
            enabled=bool(row.get("enabled", True)),
            vendor_model=str(row.get("vendor_model") or "").strip(),
            api=str(row.get("api") or ("image" if kind == consts.GEN_IMAGE else "video")),
            default=row.get("default") is True,
        )
        if row["api"] not in ("image", "video"):
            raise AppError(f"模型 {ident} 的调用方式不对", code="bad_params")
        output.append(row)
    return output


def _public_model(row: dict) -> dict:
    return {
        "id": row.get("id", ""),
        "name": row.get("name", ""),
        "vendor": row.get("vendor", ""),
        "kind": row.get("kind", ""),
        "modes": list(row.get("modes") or []),
        "ratios": list(row.get("ratios") or []),
        "resolutions": list(row.get("resolutions") or []),
        "seconds": list(row.get("seconds") or []),
        "max_count": int(row.get("max_count") or 1),
        "max_refs": int(row.get("max_refs") or 0),
        "units_each": int(row.get("units_each") or 0),
        "note": row.get("note", ""),
        "enabled": bool(row.get("enabled", True)),
        "vendor_model": row.get("vendor_model", ""),
        "api": row.get("api", ""),
        "default": row.get("default") is True,
    }


def _media_out(db: Session) -> dict[str, Any]:
    media = site.get(db, "media") or {}
    configured, hint = _key_info(media)
    ark_configured, ark_hint = _key_info(media, "ark_api_key_enc")
    kdai_configured, kdai_hint = _key_info(media, "kdai_api_key_enc")
    current = model_rows(db)
    return {
        "base_url": media.get("base_url") or "",
        "api_key_set": configured,
        "api_key_hint": hint,
        "ark_base_url": media.get("ark_base_url") or "",
        "ark_api_key_set": ark_configured,
        "ark_api_key_hint": ark_hint,
        "ark_enabled": ark_enabled(media),
        "kdai_base_url": media.get("kdai_base_url") or "",
        "kdai_api_key_set": kdai_configured,
        "kdai_api_key_hint": kdai_hint,
        "image_model": media.get("image_model") or "",
        "image_size": media.get("image_size") or "",
        "tts_model": media.get("tts_model") or "",
        "tts_voice": media.get("tts_voice") or "",
        "video_model": media.get("video_model") or "",
        "video_i2v_model": media.get("video_i2v_model") or "",
        "video_resolution": media.get("video_resolution") or "",
        "video_seconds": int(media.get("video_seconds") or 5),
        "enabled": bool(media.get("enabled", True)),
        "storage_mb": int(media.get("storage_mb") or 2048),
        "video_clips_per_day": 3 if media.get("video_clips_per_day") is None else int(media.get("video_clips_per_day")),
        "models": [_public_model(row) for row in current],
        "models_custom": isinstance(media.get("models"), list),
        "default_models": [_public_model(row) for row in DEFAULT_GEN_MODELS],
    }


def _save_media(db: Session, media: dict) -> None:
    row = db.get(SiteSetting, "media")
    encoded = json.dumps(media, ensure_ascii=False)
    if row is None:
        db.add(SiteSetting(key="media", value=encoded))
    else:
        row.value = encoded


@router.get("/media")
def get_media(staff: User = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _media_out(db)


@router.put("/media")
def put_media(body: MediaIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    media = site.get(db, "media") or {}
    if "api_key" in values:
        key = str(values.pop("api_key") or "").strip()
        if key:
            media["api_key_enc"] = encrypt_json(key)
    if "ark_api_key" in values:
        key = str(values.pop("ark_api_key") or "").strip()
        if key:
            media["ark_api_key_enc"] = encrypt_json(key)
    if "kdai_api_key" in values:
        key = str(values.pop("kdai_api_key") or "").strip()
        if key:
            media["kdai_api_key_enc"] = encrypt_json(key)
    if "models" in values:
        if values["models"] is None:
            media["models"] = None
        else:
            media["models"] = _validate_models(values["models"])
        values.pop("models")
    for key, value in values.items():
        if value is not None:
            media[key] = value
    _save_media(db, media)
    db.commit()
    return _media_out(db)


@router.post("/media/test")
def test_media(body: MediaTestIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.kind not in ("image", "video", "tts"):
        raise AppError("测试类型只能是 image、video 或 tts", code="bad_params")
    return test_connection(media_config(db), body.kind)


def _date_boundary(value: str | None, end: bool = False) -> datetime | None:
    if not value:
        return None
    try:
        day = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise AppError("日期格式应为 YYYY-MM-DD", code="bad_params") from exc
    if end:
        day += timedelta(days=1)
    return (day.replace(tzinfo=CN_TZ).astimezone(timezone.utc).replace(tzinfo=None))


def _admin_generation_row(db: Session, row: Generation) -> dict[str, Any]:
    workspace = db.get(Workspace, row.workspace_id)
    hold = db.get(QuotaHold, row.hold_id) if row.hold_id else None
    hold_out = None
    stuck = False
    if hold is not None:
        hold_out = {
            "id": hold.id,
            "state": hold.state,
            "units": int(hold.units or 0),
            "clips": int(hold.clips or 0),
            "used_units": hold.used_units,
            "used_clips": hold.used_clips,
            "created_at": iso(hold.created_at),
            "settled_at": iso(hold.settled_at) if hold.settled_at else None,
        }
        stuck = hold.state == "held" and row.status not in consts.GEN_ACTIVE
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "workspace_name": workspace.name if workspace else None,
        "user_id": row.user_id,
        "kind": row.kind,
        "mode": row.mode,
        "model": row.model,
        "vendor_model": row.vendor_model,
        "status": row.status,
        "units": int(row.units or 0),
        "count": int(row.count or 1),
        "seconds": row.seconds,
        "error": row.error,
        "provider_task_id": row.provider_task_id,
        "attempts": int(row.attempts or 0),
        "created_at": iso(row.created_at),
        "finished_at": iso(row.finished_at) if row.finished_at else None,
        "hold": hold_out,
        "stuck": stuck,
    }


@router.get("/generations")
def admin_generations(
    workspace_id: int | None = None,
    status: str | None = None,
    kind: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Generation)
    if workspace_id is not None:
        stmt = stmt.where(Generation.workspace_id == workspace_id)
    if status:
        stmt = stmt.where(Generation.status == status)
    if kind:
        stmt = stmt.where(Generation.kind == kind)
    start = _date_boundary(date_from)
    end = _date_boundary(date_to, end=True)
    if start is not None:
        stmt = stmt.where(Generation.created_at >= start)
    if end is not None:
        stmt = stmt.where(Generation.created_at < end)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(Generation.created_at.desc(), Generation.id.desc()).offset((page - 1) * size).limit(size)).all()
    return {"total": total, "page": page, "items": [_admin_generation_row(db, row) for row in rows]}


@router.get("/generations/{generation_id}")
def admin_generation_detail(generation_id: int, staff: User = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(Generation, generation_id)
    if row is None:
        raise NotFound("生成任务不存在")
    return _admin_generation_row(db, row)
