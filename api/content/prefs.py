"""读取工作流和品牌定位配置，给内容制作与排期使用。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import BrandBrief
from ..flow.models import BrandProfile, Workflow
from ..flow.workflow import normalize
from ..mk import consts as mk_consts
from ..mk import platforms
from ..mk.models import PlatformAccount


@dataclass(frozen=True)
class Prefs:
    """经过兜底后的工作流配置。`account_ids` 是解析之后的有效发布账号（契约第 22.1 节），不是定义里的原样。"""

    paused: bool = False
    review_auto: bool = False
    account_ids: tuple[int, ...] = ()
    slots: tuple[str, ...] = ("12:00", "20:00")
    per_day: int = 1
    formats: tuple[str, ...] = ("image_text",)
    use_assets: str = "prefer_upload"
    images_per_post: int = 3
    video_seconds: int = 30
    voice: str = ""
    planner_instructions: tuple[str, ...] = ()
    creator_instructions: tuple[str, ...] = ()
    reviewer_instructions: tuple[str, ...] = ()
    publisher_instructions: tuple[str, ...] = ()
    engager_instructions: tuple[str, ...] = ()
    flow_notes: tuple[dict[str, str], ...] = ()

    def custom_instructions(self, role: str) -> tuple[str, ...]:
        return getattr(self, f"{role}_instructions", ())


def _stage(definition: dict[str, Any], name: str) -> dict[str, Any]:
    for stage in definition.get("stages") or ():
        if isinstance(stage, dict) and stage.get("type") == name:
            return stage
    return {}


def publish_accounts(db: Session, workspace_id: int, configured: Sequence[Any] = ()) -> list[PlatformAccount]:
    """有效的发布账号（契约第 22.1 节），按 id 升序。

    `configured` 是定义里 `publish.account_ids` 的原样。先丢掉已经不存在或已移除的；丢完为空表示「用所有可用的
    发布账号」，非空时只用列出的账号里仍然可用的那些。可用 = 状态 `active`、用途不是「只获客」、平台当前开放了发布能力。
    确认内容时的默认账号、补排期、下发、团队面板、启动清单都用这一个结果；获客账号另见 flow.engage.engage_accounts。
    """
    rows = db.scalars(
        select(PlatformAccount)
        .where(PlatformAccount.workspace_id == workspace_id, PlatformAccount.state != mk_consts.ACCOUNT_REMOVED)
        .order_by(PlatformAccount.id)
    ).all()
    existing = {row.id for row in rows}
    wanted: set[int] = set()
    for raw in configured or ():
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in existing:
            wanted.add(raw)
    switch = platforms.switches(db)
    usable = [
        row for row in rows
        if row.state == mk_consts.ACCOUNT_ACTIVE
        and (row.purpose or mk_consts.PURPOSE_BOTH) != mk_consts.PURPOSE_ACQUIRE
        and mk_consts.CAPABILITY_PUBLISH in platforms.capabilities(db, row.platform, switch=switch)
    ]
    return [row for row in usable if row.id in wanted] if wanted else usable


def _custom_instructions(definition: dict[str, Any], role: str) -> tuple[str, ...]:
    rows = definition.get("flows", {}).get(role, {}).get("custom", [])
    return tuple(str(row.get("instruction") or "")[:300] for row in rows if isinstance(row, dict) and row.get("enabled") and row.get("instruction"))


def _flow_notes(definition: dict[str, Any]) -> tuple[dict[str, str], ...]:
    notes = []
    for role in ("planner", "creator", "reviewer", "publisher", "engager"):
        for row in definition.get("flows", {}).get(role, {}).get("custom", []):
            if isinstance(row, dict) and row.get("enabled") and row.get("instruction"):
                notes.append({"role": role, "name": str(row.get("name") or "")[:20], "instruction": str(row["instruction"])[:300]})
    return tuple(notes)


def get_prefs(db: Session, workspace_id: int) -> Prefs:
    """读取工作流配置，手工修改过的非法值回退到安全默认值。"""
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace_id))
    definition = normalize(workflow.definition if workflow and isinstance(workflow.definition, dict) else {})
    create = _stage(definition, "create")
    publish = _stage(definition, "publish")
    review = _stage(definition, "review")

    def integer(key: str, default: int, minimum: int, maximum: int) -> int:
        try:
            value = int(create.get(key, default))
        except (TypeError, ValueError):
            return default
        return max(minimum, min(maximum, value))

    slots = []
    for raw in publish.get("slots") or ():
        text = str(raw)
        if len(text) == 5 and text[2] == ":" and text[:2].isdigit() and text[3:].isdigit():
            hour, minute = int(text[:2]), int(text[3:])
            if hour < 24 and minute < 60 and text not in slots:
                slots.append(text)
    slots.sort()
    if not slots:
        slots = ["12:00", "20:00"]
    formats = tuple(item for item in (create.get("formats") or ("image_text",)) if item in ("image_text", "mix_cut", "ai_video"))
    if not formats:
        formats = ("image_text",)
    account_ids = [account.id for account in publish_accounts(db, workspace_id, publish.get("account_ids") or ())]
    use_assets = create.get("use_assets") if create.get("use_assets") in ("prefer_upload", "upload_only", "ai_only") else "prefer_upload"
    per_day = publish.get("per_day", 1)
    try:
        per_day = max(1, min(5, int(per_day)))
    except (TypeError, ValueError):
        per_day = 1
    return Prefs(
        paused=not workflow or workflow.status != "active",
        review_auto=review.get("mode") == "auto",
        account_ids=tuple(account_ids),
        slots=tuple(slots),
        per_day=per_day,
        formats=formats,
        use_assets=use_assets,
        images_per_post=integer("images_per_post", 3, 1, 9),
        video_seconds=integer("video_seconds", 30, 10, 60),
        voice=str(create.get("voice") or "")[:40],
        planner_instructions=_custom_instructions(definition, "planner"),
        creator_instructions=_custom_instructions(definition, "creator"),
        reviewer_instructions=_custom_instructions(definition, "reviewer"),
        publisher_instructions=_custom_instructions(definition, "publisher"),
        engager_instructions=_custom_instructions(definition, "engager"),
        flow_notes=_flow_notes(definition),
    )


def brand_brief(db: Session, workspace_id: int) -> BrandBrief:
    """把品牌定位表转换为 AI 写稿使用的定位对象。"""
    profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))
    workspace_name = ""
    if not profile:
        from ..models import Workspace

        workspace = db.get(Workspace, workspace_id)
        workspace_name = workspace.name if workspace else ""
    return BrandBrief(
        brand_name=(profile.brand_name if profile else workspace_name) or "",
        industry=(profile.industry if profile else "") or "",
        offering=(profile.offering if profile else "") or "",
        audience=(profile.audience if profile else "") or "",
        selling_points=(profile.selling_points if profile else "") or "",
        tone=(profile.tone if profile else "") or "真诚自然",
        goal=(profile.goal if profile else "") or "",
        platforms=tuple(profile.platforms or ()) if profile else (),
        region=(profile.region if profile else "") or "",
    )
