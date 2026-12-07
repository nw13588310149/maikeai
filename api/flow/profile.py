"""品牌定位字段与定位卡的读写。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import BrandBrief
from ..core.util import iso
from .models import BrandProfile, ChatSession

PROFILE_KEYS = (
    "brand_name",
    "industry",
    "offering",
    "audience",
    "selling_points",
    "tone",
    "goal",
    "platforms",
    "region",
)
PROFILE_LIMITS = {
    "brand_name": 60,
    "industry": 40,
    "offering": 2000,
    "audience": 2000,
    "selling_points": 2000,
    "tone": 40,
    "goal": 200,
    "region": 40,
}


def brief_from_profile(profile: dict[str, Any] | None) -> BrandBrief:
    """把会话 JSON 转成 AI 模块使用的 BrandBrief。"""
    value = profile or {}
    platforms = value.get("platforms") or ()
    if not isinstance(platforms, (list, tuple)):
        platforms = ()
    return BrandBrief(
        **{
            key: tuple(platforms) if key == "platforms" else str(value.get(key) or "")
            for key in PROFILE_KEYS
        }
    )


def profile_fields(brief: BrandBrief) -> dict[str, Any]:
    """把 BrandBrief 转为可存储的定位字段。"""
    return {
        key: list(getattr(brief, key)) if key == "platforms" else getattr(brief, key)
        for key in PROFILE_KEYS
    }


def clean_profile(fields: dict[str, Any] | None) -> dict[str, Any]:
    """按品牌定位表的列宽收敛用户输入。"""
    out: dict[str, Any] = {}
    for key in PROFILE_KEYS:
        value = fields.get(key) if isinstance(fields, dict) else None
        if key == "platforms":
            values = value if isinstance(value, (list, tuple)) else []
            out[key] = list(dict.fromkeys(str(item).strip() for item in values if str(item).strip()))
            continue
        if value is not None:
            out[key] = str(value).strip()[:PROFILE_LIMITS[key]]
    return out


def session_profile(session: ChatSession) -> dict[str, Any]:
    """返回会话里的定位字段和定位卡。"""
    value = dict(session.profile or {})
    for key in PROFILE_KEYS:
        value.setdefault(key, [] if key == "platforms" else "")
    value.setdefault("card", None)
    return value


def apply_session_profile(session: ChatSession, brief: BrandBrief, card: dict | None = None) -> None:
    """更新会话定位，保留已经生成的卡片除非调用方明确传入新卡。"""
    value = session_profile(session)
    value.update(profile_fields(brief))
    if card is not None:
        value["card"] = card
    session.profile = value


def get_brand_profile(db: Session, workspace_id: int) -> BrandProfile | None:
    return db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))


def save_brand_profile(db: Session, workspace_id: int, value: dict[str, Any], card: dict | None = None) -> BrandProfile:
    """保存工作区定位字段，供搭建与获客联动复用。"""
    row = get_brand_profile(db, workspace_id)
    if row is None:
        row = BrandProfile(workspace_id=workspace_id)
        db.add(row)
    clean = clean_profile(value)
    for key in PROFILE_KEYS:
        if key in clean:
            setattr(row, key, clean[key])
    if card is not None:
        row.card = card
    db.flush()
    return row


def profile_out(row: BrandProfile | None, session: ChatSession | None = None) -> dict[str, Any] | None:
    """生成契约中的 Profile 返回结构。"""
    if row is None and session is None:
        return None
    value = dict(session_profile(session)) if session is not None else {}
    if row is not None:
        for key in PROFILE_KEYS:
            value[key] = getattr(row, key) or ([] if key == "platforms" else "")
        value["card"] = row.card
        updated_at = row.updated_at
    else:
        updated_at = None
    value["updated_at"] = iso(updated_at)
    return value


def profile_snapshot(row: BrandProfile | None) -> dict[str, Any]:
    """生成版本快照里的定位部分。"""
    if row is None:
        return {}
    return {key: getattr(row, key) for key in PROFILE_KEYS} | {"card": row.card}
