"""内容条目的创建、编辑、确认和状态转换。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import PostDraft, RiskWords, check_post, rewrite_post, risk_words_for
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError, NotFound
from ..core.util import iso
from ..mk.models import PlatformAccount
from ..mk.phase2_service import add_usage, check_ai_quota, llm_config
from . import consts
from .assets import asset_ref, get_asset, thumb_url
from .models import Asset, ContentItem, Publication, RenderJob
from .prefs import brand_brief, get_prefs

# 能改文案、图片的状态之外，重新生成、改脚本还允许「制作失败」的内容
_REDO_STATES = (consts.CONTENT_DRAFT, consts.CONTENT_FAILED, consts.CONTENT_REJECTED)
_PARTS = (consts.PART_TEXT, consts.PART_IMAGES, consts.PART_VIDEO, consts.PART_ALL)
_COVER_UNSET = object()


def _brief_data(format: str, topic: str, angle: str, pillar: str, instruction: str, asset_ids: Sequence[int]) -> dict[str, Any]:
    return {
        "topic": str(topic or "")[:300],
        "angle": str(angle or "")[:300],
        "pillar": str(pillar or "")[:40],
        "instruction": str(instruction or "")[:1000],
        "asset_ids": [int(item) for item in asset_ids][:consts.MAX_IMAGES],
        "format": format,
    }


def _check_data(result: Any) -> dict[str, Any]:
    return {"ok": result.ok, "hits": [hit.__dict__ for hit in result.hits]}


def _has_block(check: dict[str, Any] | None) -> bool:
    return any(hit.get("level") == "block" for hit in (check or {}).get("hits") or ())


def queue_produce(db: Session, item: ContentItem, **payload: Any) -> RenderJob:
    """排一个制作任务，内容回到制作中。"""
    item.status = consts.CONTENT_GENERATING
    item.error = None
    job = RenderJob(workspace_id=item.workspace_id, content_id=item.id, kind=consts.RENDER_PRODUCE, payload={"content_id": item.id, **payload}, max_attempts=consts.RENDER_MAX_ATTEMPTS)
    db.add(job)
    db.flush()
    return job


def is_fixed_video(item: ContentItem) -> bool:
    """是否直接用一段现成视频素材做的内容（不写分镜、不重剪、不重新生成视频）。"""
    return bool((item.brief or {}).get("fixed_video"))


def create_item(
    db: Session,
    workspace_id: int,
    *,
    format: str,
    origin: str,
    topic: str = "",
    angle: str = "",
    pillar: str = "",
    instruction: str = "",
    topic_id: int | None = None,
    asset_ids: Sequence[int] = (),
    video_asset_id: int | None = None,
    draft: PostDraft | None = None,
    user_id: int | None = None,
) -> ContentItem:
    """建一条内容（generating）并排一个 produce 任务。draft 非空时跳过写文案。

    `asset_ids` 是指定要用的素材：图文只收图片（就是这条内容的配图）；混剪收图片和视频（剪辑的原料）；
    AI 视频用不上素材，给了就拒绝。
    `video_asset_id` 是直接拿一段已有视频素材做内容（契约第 27 节）：原样使用这段视频，只写文案和做封面。
    """
    if format not in consts.FORMATS:
        raise AppError("内容形式不支持", code="invalid_format")
    fixed_video: Asset | None = None
    if video_asset_id is not None:
        if format not in consts.VIDEO_FORMATS:
            raise AppError("图文内容不能直接绑定视频素材", code="invalid_asset")
        try:
            fixed_video = get_asset(db, workspace_id, int(video_asset_id))
        except NotFound as exc:
            raise AppError("这段视频不在素材库里，换一段再试", code="invalid_asset") from exc
        if fixed_video.kind != consts.ASSET_VIDEO:
            raise AppError("请选择一段视频素材", code="invalid_asset")
        if fixed_video.draft:
            fixed_video.draft = False
    allowed = {
        consts.FORMAT_IMAGE_TEXT: (consts.ASSET_IMAGE,),
        consts.FORMAT_MIX_CUT: (consts.ASSET_IMAGE, consts.ASSET_VIDEO),
        consts.FORMAT_AI_VIDEO: (),
    }[format]
    valid_assets: list[int] = []
    for asset_id in dict.fromkeys(int(value) for value in asset_ids):
        asset = get_asset(db, workspace_id, asset_id)
        if asset.kind not in allowed:
            message = "图文只能用图片素材" if format == consts.FORMAT_IMAGE_TEXT else "混剪只能用图片和视频素材" if allowed else "AI 视频不用素材，直接说想拍什么就行"
            raise AppError(message, code="invalid_asset")
        if asset.draft:
            asset.draft = False
        valid_assets.append(asset.id)
    if draft is None and origin != consts.ORIGIN_GIFT:
        check_ai_quota(db, workspace_id, consts.AI_UNITS_WRITE)
    brief = _brief_data(format, topic, angle, pillar, instruction, valid_assets)
    if fixed_video is not None:
        brief["fixed_video"] = True
        if fixed_video.description:
            brief["video_description"] = str(fixed_video.description)[:300]
        if fixed_video.tags:
            brief["video_tags"] = [str(tag) for tag in fixed_video.tags][:10]
    prefs = get_prefs(db, workspace_id)
    if prefs.flow_notes:
        brief["flow_notes"] = [dict(note) for note in prefs.flow_notes]
    if draft is not None:
        brief.update(image_prompts=list(draft.image_prompts), cover_text=draft.cover_text)
    steps = consts.FIXED_VIDEO_STEPS if fixed_video is not None else consts.FORMAT_STEPS[format]
    item = ContentItem(
        workspace_id=workspace_id,
        topic_id=topic_id,
        format=format,
        origin=origin,
        status=consts.CONTENT_GENERATING,
        title=(draft.title if draft else "")[:120],
        body=(draft.body if draft else ""),
        hashtags=list(draft.hashtags if draft else ())[:20],
        brief=brief,
        progress=[{"key": key, "label": consts.STEP_LABELS[key], "state": consts.PROGRESS_PENDING} for key in steps],
        check_result=_check_data(draft.check) if draft else None,
        ai={"model": draft.model, "units": consts.AI_UNITS_WRITE} if draft else None,
        asset_ids=valid_assets if format == consts.FORMAT_IMAGE_TEXT else [],
        video_asset_id=fixed_video.id if fixed_video is not None else None,
        declare_ai=bool(fixed_video is not None and fixed_video.source == consts.SOURCE_AI),
    )
    db.add(item)
    db.flush()
    queue_produce(db, item)
    return item


# ───────── 返回结构（契约第 15.6 节） ─────────


def _assets_by_id(db: Session, ids: Sequence[int | None]) -> dict[int, Asset]:
    wanted = {int(value) for value in ids if value}
    if not wanted:
        return {}
    rows = db.scalars(select(Asset).where(Asset.id.in_(wanted), Asset.deleted_at.is_(None))).all()
    return {row.id: row for row in rows}


def script_out(item: ContentItem) -> dict[str, Any] | None:
    """契约的 Script：`{voice, shots: [{source, asset_id, prompt, start_ms, duration_ms, caption, narration}]}`。

    库里的镜头另外存着素材编号的原文、配音、服务商任务号等制作用的字段，不往外给。
    """
    script = item.script
    if not isinstance(script, dict):
        return None
    shots = []
    for shot in script.get("shots") or ():
        shots.append({
            "source": shot.get("source") or "asset",
            "asset_id": shot_asset_id(shot),
            "prompt": str(shot.get("prompt") or ""),
            "start_ms": int(shot.get("start_ms") or 0),
            "duration_ms": int(shot.get("duration_ms") or 0),
            "caption": str(shot.get("caption") or ""),
            "narration": str(shot.get("narration") or ""),
        })
    return {"voice": str(script.get("voice") or ""), "shots": shots}


def shot_asset_id(shot: dict[str, Any]) -> int | None:
    """镜头用的素材：混剪取脚本里写的素材编号，AI 画面取生成出来的那一段。"""
    value = shot.get("asset_id") or shot.get("asset_ref")
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def publication_out(db: Session, row: Publication, *, item: ContentItem | None = None, cover: Asset | None = None) -> dict[str, Any]:
    """契约的 Publication，带上账号和内容的摘要（日历、发布记录列表不用再各查一遍）。"""
    from .publishing import publish_wait_reason

    item = item or db.get(ContentItem, row.content_id)
    if cover is None and item is not None and item.cover_asset_id:
        cover = _assets_by_id(db, [item.cover_asset_id]).get(item.cover_asset_id)
    account = db.get(PlatformAccount, row.account_id)
    return {
        "id": row.id,
        "content_id": row.content_id,
        "account": {"id": row.account_id, "nickname": account.nickname if account else None, "platform": account.platform if account else row.platform},
        "platform": row.platform,
        "state": row.state,
        "scheduled_at": iso(row.scheduled_at),
        "published_at": iso(row.published_at),
        "url": row.url,
        "error_code": row.error_code,
        "error": row.error,
        "wait_reason": publish_wait_reason(db, row),
        "artifact_id": row.artifact_id,
        "content": {
            "id": row.content_id,
            "title": item.title if item else "",
            "format": item.format if item else consts.FORMAT_IMAGE_TEXT,
            "cover_thumb_url": thumb_url(cover) if cover else None,
        },
    }


def content_out(db: Session, item: ContentItem) -> dict[str, Any]:
    """返回契约第 15.6 节的 Content。"""
    publications = db.scalars(select(Publication).where(Publication.content_id == item.id).order_by(Publication.scheduled_at, Publication.id)).all()
    image_ids = [int(value) for value in (item.asset_ids or ())]
    assets = _assets_by_id(db, [*image_ids, item.cover_asset_id, item.video_asset_id])
    cover = assets.get(item.cover_asset_id) if item.cover_asset_id else None
    video = assets.get(item.video_asset_id) if item.video_asset_id else None
    return {
        "id": item.id,
        "format": item.format,
        "origin": item.origin,
        "status": item.status,
        "stage": _stage(item, publications),
        "title": item.title,
        "body": item.body,
        "hashtags": item.hashtags or [],
        "cover": asset_ref(cover) if cover else None,
        "images": [asset_ref(assets[asset_id]) for asset_id in image_ids if asset_id in assets],
        "video": asset_ref(video) if video else None,
        "script": script_out(item),
        "progress": item.progress or [],
        "check": item.check_result,
        "declare_ai": bool(item.declare_ai),
        "error": item.error,
        "topic_id": item.topic_id,
        "platforms": platforms_of(item, publications),
        "publications": [publication_out(db, row, item=item, cover=cover) for row in publications],
        "created_at": iso(item.created_at),
        "updated_at": iso(item.updated_at),
    }


def contents_out(db: Session, items: Sequence[ContentItem]) -> list[dict[str, Any]]:
    """批量转换内容。"""
    return [content_out(db, item) for item in items]


def platforms_of(item: ContentItem, publications: Sequence[Publication]) -> list[str]:
    """这条内容属于哪些平台：做的时候选的目标平台（brief.platforms），加上实际排过、发过的平台（取消的不算）。"""
    out: list[str] = []
    for code in (item.brief or {}).get("platforms") or ():
        if isinstance(code, str) and code and code not in out:
            out.append(code)
    for row in publications:
        if row.state != consts.PUB_CANCELLED and row.platform not in out:
            out.append(row.platform)
    return out


def stage_of(db: Session, item: ContentItem) -> str:
    return _stage(item, db.scalars(select(Publication).where(Publication.content_id == item.id)).all())


def counts(db: Session, workspace_id: int) -> dict[str, int]:
    """返回看板各栏位数量。"""
    rows = db.scalars(select(ContentItem).where(ContentItem.workspace_id == workspace_id, ContentItem.status != consts.CONTENT_ARCHIVED)).all()
    out = {key: 0 for key in consts.BOARD_STAGES}
    for item in rows:
        out[stage_of(db, item)] += 1
    return out


def _stage(item: ContentItem, publications: Sequence[Publication]) -> str:
    """看板栏位（契约第 14.1 节）。

    发布记录按账号只看最新的一条：失败后重试会新建一条，旧的那条算处理过了；被取消的不算数。
    """
    if item.status == consts.CONTENT_GENERATING:
        return consts.STAGE_PRODUCING
    latest: dict[int, Publication] = {}
    for row in publications:
        if row.state == consts.PUB_CANCELLED:
            continue
        if row.account_id not in latest or row.id > latest[row.account_id].id:
            latest[row.account_id] = row
    states = {row.state for row in latest.values()}
    if item.status in (consts.CONTENT_FAILED, consts.CONTENT_REJECTED) or states & set(consts.PUB_PROBLEM_STATES):
        return consts.STAGE_PROBLEM
    if consts.PUB_PUBLISHED in states:
        return consts.STAGE_PUBLISHED
    if item.status == consts.CONTENT_DRAFT:
        return consts.STAGE_REVIEW
    return consts.STAGE_SCHEDULED


# ───────── 编辑 ─────────


def post_risk(db: Session, platform: str = "xhs") -> RiskWords:
    """发布内容用的词表：站点设置 risk_words 里的敏感词、导流词和绝对化用语（缺的键用内置表）。"""
    return risk_words_for(site.get(db, "risk_words"), platform, "post")


def _editable(db: Session, item: ContentItem) -> None:
    """仅 draft，或 approved 且没有已排队、已发布的记录（契约第 15.6 节）。"""
    if item.status == consts.CONTENT_DRAFT:
        return
    if item.status == consts.CONTENT_APPROVED:
        busy = db.scalar(select(Publication.id).where(Publication.content_id == item.id, Publication.state.in_((consts.PUB_QUEUED, consts.PUB_PUBLISHING, consts.PUB_PUBLISHED, consts.PUB_UNCERTAIN))).limit(1))
        if busy is None:
            return
        raise AppError("这条内容已经在发布或发出去了，不能再改", code="invalid_state")
    raise AppError("当前状态不能修改", code="invalid_state")


def update_item(
    db: Session,
    item: ContentItem,
    *,
    title: str | None = None,
    body: str | None = None,
    hashtags: Sequence[str] | None = None,
    image_ids: Sequence[int] | None = None,
    cover_id: int | None | object = _COVER_UNSET,
) -> ContentItem:
    """改文案、图片顺序和封面，只动传了的键；改完重新做文本检查。

    已确认的内容改完仍是已确认；但新文案被检查拦下时退回待确认，并取消还没发出的排期。
    """
    _editable(db, item)
    if title is not None:
        item.title = title.strip()[:120]
    if body is not None:
        item.body = body
    if hashtags is not None:
        item.hashtags = list(dict.fromkeys(str(value).strip().lstrip("#＃")[:60] for value in hashtags if str(value).strip().lstrip("#＃")))[:20]
    if image_ids is not None:
        if item.format != consts.FORMAT_IMAGE_TEXT:
            raise AppError("只有图文可以换图片", code="invalid_format")
        ids = list(dict.fromkeys(int(value) for value in image_ids))[:consts.MAX_IMAGES]
        for asset_id in ids:
            if get_asset(db, item.workspace_id, asset_id).kind != consts.ASSET_IMAGE:
                raise AppError("图文只能用图片素材", code="invalid_asset")
        item.asset_ids = ids
    if cover_id is not _COVER_UNSET:
        if cover_id is None:
            item.cover_asset_id = None
        elif get_asset(db, item.workspace_id, int(cover_id)).kind != consts.ASSET_IMAGE:
            raise AppError("封面要用图片", code="invalid_asset")
        else:
            item.cover_asset_id = int(cover_id)
    result = check_post(item.title, item.body, item.hashtags or (), platform="xhs", risk=post_risk(db))
    item.check_result = _check_data(result)
    if item.status == consts.CONTENT_APPROVED and _has_block(item.check_result):
        item.status = consts.CONTENT_DRAFT
        item.approved_by = None
        cancel_pending(db, item)
    db.flush()
    return item


def cancel_pending(db: Session, item: ContentItem) -> None:
    """取消这条内容还没下发的排期。"""
    for publication in db.scalars(select(Publication).where(Publication.content_id == item.id, Publication.state == consts.PUB_SCHEDULED)).all():
        publication.state = consts.PUB_CANCELLED


def rewrite_text(db: Session, item: ContentItem, instruction: str) -> ContentItem:
    """按额度规则同步改写一条内容。"""
    _editable(db, item)
    if item.origin != consts.ORIGIN_GIFT:
        check_ai_quota(db, item.workspace_id, consts.AI_UNITS_REWRITE)
    draft = rewrite_post(llm_config(db), brand_brief(db, item.workspace_id), title=item.title, body=item.body, hashtags=item.hashtags or (), instruction=instruction, platform="xhs", risk=post_risk(db))
    if item.origin != consts.ORIGIN_GIFT:
        add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_REWRITE)
    item.title = draft.title[:120]
    item.body = draft.body
    item.hashtags = list(draft.hashtags)[:20]
    item.check_result = _check_data(draft.check)
    item.ai = {"model": draft.model, "units": consts.AI_UNITS_REWRITE}
    if item.status == consts.CONTENT_APPROVED and _has_block(item.check_result):
        item.status = consts.CONTENT_DRAFT
        item.approved_by = None
        cancel_pending(db, item)
    db.flush()
    return item


def regenerate(db: Session, item: ContentItem, part: str) -> ContentItem:
    """重新生成：把要重做的那部分清掉再排制作任务，留着的部分制作时会跳过。

    `text` 重写文案（视频是重写脚本，画面跟着重做）；`images` 换配图和封面；`video` 重做画面、配音和成片；`all` 全部重来。
    """
    if part not in _PARTS:
        raise AppError("不认识要重做的部分", code="invalid_part")
    if item.status not in _REDO_STATES:
        raise AppError("当前状态不能重新生成", code="invalid_state")
    video = item.format in consts.VIDEO_FORMATS
    fixed = is_fixed_video(item)
    if fixed and part == consts.PART_VIDEO:
        raise AppError("这段视频是你选好的现成素材，不会重新生成", code="invalid_part")
    if part in (consts.PART_TEXT, consts.PART_ALL):
        item.title = ""
        item.body = ""
        item.hashtags = []
        item.check_result = None
        if video and not fixed:
            item.script = None
    if part in (consts.PART_IMAGES, consts.PART_ALL) or (video and part == consts.PART_TEXT):
        # 配图只清 AI 画的和做出来的封面：商家指定的、从素材库挑的图留着
        kept = [int(value) for value in (item.brief or {}).get("asset_ids") or ()] if item.format == consts.FORMAT_IMAGE_TEXT else []
        item.asset_ids = kept
        item.cover_asset_id = None
    if video and not fixed and part in (consts.PART_VIDEO, consts.PART_TEXT, consts.PART_ALL):
        item.video_asset_id = None
        item.cover_asset_id = None
        if item.script:
            item.script = {**item.script, "shots": [_fresh_shot(shot) for shot in item.script.get("shots") or ()]}
    steps = consts.FIXED_VIDEO_STEPS if fixed else consts.FORMAT_STEPS[item.format]
    item.progress = [{"key": key, "label": consts.STEP_LABELS[key], "state": consts.PROGRESS_PENDING} for key in steps]
    queue_produce(db, item, part=part)
    return item


def _fresh_shot(shot: dict[str, Any]) -> dict[str, Any]:
    """去掉镜头上已经做出来的东西（AI 画面、配音、任务号），留下脚本本身。"""
    out = {key: value for key, value in shot.items() if key not in ("audio_asset_id", "audio_text", "task_id", "task_at")}
    if out.get("source") == "ai":
        out.pop("asset_id", None)
    return out


def set_script(db: Session, item: ContentItem, shots: Sequence[dict[str, Any]]) -> ContentItem:
    """商家手改脚本：按新的镜头重新合成。旁白没变的镜头沿用原来的配音，画面描述没变的 AI 镜头沿用原来的画面。"""
    if item.format not in consts.VIDEO_FORMATS:
        raise AppError("只有视频有脚本", code="invalid_format")
    if is_fixed_video(item):
        raise AppError("这段视频是你选好的现成素材，没有可修改的分镜脚本", code="invalid_state")
    if item.status not in _REDO_STATES:
        raise AppError("当前状态不能修改脚本", code="invalid_state")
    if not shots:
        raise AppError("脚本里至少要有一个镜头", code="invalid_script")
    old = list((item.script or {}).get("shots") or ())
    result: list[dict[str, Any]] = []
    for index, raw in enumerate(shots[:20]):
        source = "ai" if raw.get("source") == "ai" else "asset"
        shot: dict[str, Any] = {
            "source": source,
            "asset_ref": "",
            "prompt": str(raw.get("prompt") or "")[:500],
            "start_ms": max(0, int(raw.get("start_ms") or 0)),
            "duration_ms": min(60000, max(1000, int(raw.get("duration_ms") or 3000))),
            "caption": str(raw.get("caption") or "")[:60],
            "narration": str(raw.get("narration") or "")[:300],
        }
        asset_id = raw.get("asset_id")
        previous = old[index] if index < len(old) else {}
        if source == "asset":
            if not asset_id:
                raise AppError("混剪的镜头要选一个素材", code="invalid_script")
            asset = get_asset(db, item.workspace_id, int(asset_id))
            if asset.kind not in (consts.ASSET_IMAGE, consts.ASSET_VIDEO):
                raise AppError("镜头只能用图片和视频素材", code="invalid_asset")
            shot["asset_ref"] = str(asset.id)
            shot["asset_id"] = asset.id
        elif previous.get("source") == "ai" and previous.get("prompt") == shot["prompt"] and previous.get("asset_id") and asset_id == previous.get("asset_id"):
            shot["asset_id"] = previous["asset_id"]
        if previous.get("audio_asset_id") and previous.get("audio_text") == shot["narration"]:
            shot["audio_asset_id"] = previous["audio_asset_id"]
            shot["audio_text"] = previous["audio_text"]
        result.append(shot)
    item.script = {**(item.script or {}), "shots": result}
    item.video_asset_id = None
    queue_produce(db, item, part=consts.PART_VIDEO)
    return item


# ───────── 确认、驳回、归档 ─────────


def approve_item(
    db: Session,
    item: ContentItem,
    *,
    user_id: int | None = None,
    scheduled_at: datetime | None = None,
    account_ids: Sequence[int] | None = None,
) -> ContentItem:
    """确认内容，并给每个发布账号建一条发布记录。一个账号都没有时照样变已确认，等接入账号后由调度补排。"""
    if item.status != consts.CONTENT_DRAFT:
        raise AppError("只有待确认的内容可以确认", code="invalid_state")
    if _has_block(item.check_result):
        raise AppError("文案里有不能发的内容，改掉之后再确认", code="content_check_failed")
    from .scheduling import schedule_item

    item.status = consts.CONTENT_APPROVED
    item.approved_by = user_id
    item.approved_at = utcnow()
    schedule_item(db, item, scheduled_at=scheduled_at, account_ids=account_ids)
    db.flush()
    return item


def publish_item(
    db: Session,
    item: ContentItem,
    *,
    account_ids: Sequence[int],
    user_id: int | None = None,
    scheduled_at: datetime | None = None,
) -> ContentItem:
    """把内容发到指定账号：待确认的先确认再排；已确认（含已经发过别的平台）的给新账号补排。

    `scheduled_at` 为空时按排期时段找最近的空档；早于现在的按现在算。已经在某个账号上排着或发过的跳过，
    一个新的都没排上时报错，免得用户以为又发了一次。
    """
    from .scheduling import schedule_item

    if not account_ids:
        raise AppError("先选一个要发的账号", code="account_required")
    now = utcnow().replace(microsecond=0)
    if scheduled_at is not None and scheduled_at < now:
        scheduled_at = now
    if scheduled_at is not None and scheduled_at > now + timedelta(days=30):
        raise AppError("定时最多排到 30 天以内", code="invalid_time")
    if item.status == consts.CONTENT_DRAFT:
        before = set(db.scalars(select(Publication.id).where(Publication.content_id == item.id)).all())
        approve_item(db, item, user_id=user_id, scheduled_at=scheduled_at, account_ids=account_ids)
        created = [pid for pid in db.scalars(select(Publication.id).where(Publication.content_id == item.id)).all() if pid not in before]
    elif item.status == consts.CONTENT_APPROVED:
        if _has_block(item.check_result):
            raise AppError("文案里有不能发的内容，改掉之后再发", code="content_check_failed")
        created = [row.id for row in schedule_item(db, item, scheduled_at=scheduled_at, account_ids=account_ids)]
    else:
        raise AppError("这条内容现在不能发布，等它做好、你确认后再发", code="invalid_state")
    if not created:
        raise AppError("选的账号上已经排过或发过这条了", code="already_scheduled", status=409)
    db.flush()
    return item


def auto_approve(db: Session, item: ContentItem) -> bool:
    """工作流设成自动发布时，做好的内容不等人确认（契约第 19 节）。文本检查没过的仍然留给人看。"""
    if item.status != consts.CONTENT_DRAFT or not get_prefs(db, item.workspace_id).review_auto:
        return False
    if not item.check_result or not item.check_result.get("ok") or _has_block(item.check_result):
        return False
    approve_item(db, item)
    return True


def reject_item(db: Session, item: ContentItem) -> ContentItem:
    """驳回：这条不发了。还没下发的排期一起取消。"""
    if item.status not in (consts.CONTENT_DRAFT, consts.CONTENT_APPROVED):
        raise AppError("当前状态不能驳回", code="invalid_state")
    if db.scalar(select(Publication.id).where(Publication.content_id == item.id, Publication.state.in_((consts.PUB_QUEUED, consts.PUB_PUBLISHING))).limit(1)):
        raise AppError("这条内容正在发布，等它发完再处理", code="invalid_state")
    item.status = consts.CONTENT_REJECTED
    cancel_pending(db, item)
    db.flush()
    return item


def archive_item(db: Session, item: ContentItem) -> ContentItem:
    """归档内容并取消尚未发布的排期。"""
    if item.status == consts.CONTENT_ARCHIVED:
        return item
    if db.scalar(select(Publication.id).where(Publication.content_id == item.id, Publication.state.in_((consts.PUB_QUEUED, consts.PUB_PUBLISHING))).limit(1)):
        raise AppError("这条内容正在发布，等它发完再删", code="invalid_state")
    item.status = consts.CONTENT_ARCHIVED
    cancel_pending(db, item)
    db.flush()
    return item


def get_item(db: Session, workspace_id: int, content_id: int) -> ContentItem:
    row = db.get(ContentItem, content_id)
    if not row or row.workspace_id != workspace_id or row.status == consts.CONTENT_ARCHIVED:
        raise NotFound("内容不存在")
    return row
