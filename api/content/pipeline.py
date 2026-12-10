"""媒体进程使用的内容制作流水线（契约第 19 节「媒体进程」）。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import AiError, AssetNote, CheckResult, ScriptDraft, Shot, Usage, describe_asset, optimize_image_prompt, optimize_video_prompt, revise_script, write_post, write_script
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError
from ..media import ComposeSpec, Segment, compose, download, extract_frames, generate_image, get_storage, new_rel_path, poll_video, probe, render_cover, start_video, synthesize_speech
from ..mk import aiquota
from ..mk.phase2_service import add_usage, check_ai_quota, llm_config
from ..mk.usage import read as read_usage
from . import consts
from .assets import create_asset_from_bytes, create_asset_from_path
from .mediacfg import media_config
from .models import Asset, ContentItem
from .prefs import brand_brief, get_prefs
from .service import auto_approve, post_risk, queue_produce, shot_asset_id


class StillWorking(Exception):
    """这一轮没做完，但不是出错：视频画面还在服务商那边生成。

    调用方（`media_produce`）把任务放回队列，过几秒再来查一次；内容保持制作中，不算一次失败的尝试。
    这样一段视频要等几分钟也不会把调度的主循环卡住。
    """


def produce_item(db: Session, content_id: int) -> ContentItem:
    """按内容形式执行所有制作步骤，失败时保留已经生成的产物。视频画面没生成完时抛 `StillWorking`。"""
    item = db.get(ContentItem, content_id)
    if not item:
        raise AppError("内容不存在", code="not_found")
    try:
        if item.format == consts.FORMAT_IMAGE_TEXT:
            _produce_image_text(db, item)
        elif item.format in consts.VIDEO_FORMATS:
            _produce_video(db, item)
        else:
            raise AppError("内容形式不支持", code="invalid_format")
        item.status = consts.CONTENT_DRAFT
        item.error = None
        add_usage(db, item.workspace_id, "produced", 1)
        if item.format in consts.VIDEO_FORMATS:
            add_usage(db, item.workspace_id, "produced_video", 1)
        # 工作流设成自动发布、文本检查也过了：不等人确认，直接排期
        auto_approve(db, item)
        db.commit()
    except StillWorking:
        db.commit()
        raise
    except Exception as exc:
        db.rollback()
        item = db.get(ContentItem, content_id)
        if item is not None:
            item.status = consts.CONTENT_FAILED
            item.error = _user_error(exc)
            _fail_running_step(item)
            db.commit()
        raise
    return item


def tag_asset(db: Session, asset_id: int) -> Asset:
    """分析一个素材：补探测信息，让看图模型给一句描述和几个标签；模型用不了时按文件名给标签，素材照样可用。"""
    asset = db.get(Asset, asset_id)
    if not asset:
        raise AppError("素材不存在", code="not_found")
    path = get_storage().local_path(asset.path)
    if not (asset.width or asset.height or asset.duration_ms):
        info = probe(path)
        asset.width, asset.height, asset.duration_ms = int(info.width or 0), int(info.height or 0), int(info.duration_ms or 0)
    note: dict[str, Any] | None = None
    if asset.kind in (consts.ASSET_IMAGE, consts.ASSET_VIDEO) and aiquota.remaining(db, asset.workspace_id) >= consts.AI_UNITS_TAG:
        try:
            frames = extract_frames(path, 3) if asset.kind == consts.ASSET_VIDEO else [Path(path).read_bytes()]
            note, usage = describe_asset(llm_config(db), kind=asset.kind, name=asset.name, frames=frames)
            aiquota.charge(db, asset.workspace_id, consts.AI_UNITS_TAG, usage)
        except Exception as exc:
            # 没配看图模型、模型报错、抽帧失败：都不影响素材入库
            if not isinstance(exc, AiError) and getattr(exc, "code", "") not in ("media_unavailable", "media_failed"):
                raise
            note = None
    if note:
        if not asset.description:
            asset.description = str(note.get("description") or "")[:300]
        if not asset.tags:
            asset.tags = [str(tag)[:40] for tag in note.get("tags") or ()][:20]
    if not asset.tags:
        asset.tags = _name_tags(asset.name)
    asset.status = consts.ASSET_READY
    db.commit()
    return asset


def _name_tags(name: str) -> list[str]:
    stem = Path(name or "素材").stem
    for mark in "_-·，,。.()（）[]【】":
        stem = stem.replace(mark, " ")
    return [word[:40] for word in stem.split() if word][:8] or ["素材"]


def recut(db: Session, item: ContentItem, instruction: str) -> ContentItem:
    """一句话重剪：让模型按要求改脚本，再重新合成（契约第 15.6 节，5 额度）。"""
    if item.format not in consts.VIDEO_FORMATS:
        raise AppError("只有视频可以重剪", code="invalid_format")
    if (item.brief or {}).get("fixed_video"):
        raise AppError("这段视频是你选好的现成素材，不能重剪", code="invalid_state")
    if item.status not in (consts.CONTENT_DRAFT, consts.CONTENT_FAILED, consts.CONTENT_REJECTED) or not item.script:
        raise AppError("当前状态不能重剪", code="invalid_state")
    script = item.script
    old_shots = list(script.get("shots") or ())
    draft = ScriptDraft(
        title=str(script.get("title") or item.title),
        body=str(script.get("body") or item.body),
        hashtags=tuple(script.get("hashtags") or item.hashtags or ()),
        cover_text=str(script.get("cover_text") or ""),
        shots=tuple(
            Shot(
                source=str(shot.get("source") or "asset"),
                asset_ref=str(shot.get("asset_ref") or ""),
                prompt=str(shot.get("prompt") or ""),
                start_ms=int(shot.get("start_ms") or 0),
                duration_ms=int(shot.get("duration_ms") or 0),
                caption=str(shot.get("caption") or ""),
                narration=str(shot.get("narration") or ""),
            )
            for shot in old_shots
        ),
        check=CheckResult(ok=True, hits=()),
        usage=Usage(),
        model="",
    )
    if item.origin != consts.ORIGIN_GIFT:
        check_ai_quota(db, item.workspace_id, consts.AI_UNITS_REWRITE)
    assets = _script_assets(db, item) if item.format == consts.FORMAT_MIX_CUT else []
    try:
        revised = revise_script(llm_config(db), brand_brief(db, item.workspace_id), script=draft, instruction=instruction, mode=item.format, assets=_notes(assets), risk=post_risk(db, "douyin"))
    except AiError as exc:
        raise AppError(str(exc) or "重剪没有完成，请稍后再试", code=getattr(exc, "code", "ai_error")) from exc
    if item.origin != consts.ORIGIN_GIFT:
        add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_REWRITE)
    # 画面描述没变的 AI 镜头沿用已经生成的那一段，不重新花钱
    generated = {shot.get("prompt"): shot.get("asset_id") for shot in old_shots if shot.get("source") == "ai" and shot.get("asset_id")}
    shots = []
    for shot in revised.shots:
        data = dict(shot.__dict__)
        if data["source"] == "ai" and generated.get(data["prompt"]):
            data["asset_id"] = generated[data["prompt"]]
        shots.append(data)
    item.script = {**script, "title": revised.title, "body": revised.body, "hashtags": list(revised.hashtags), "cover_text": revised.cover_text, "shots": shots}
    item.check_result = {"ok": revised.check.ok, "hits": [hit.__dict__ for hit in revised.check.hits]}
    item.video_asset_id = None
    queue_produce(db, item, part=consts.PART_VIDEO)
    return item


# ───────── 图文 ─────────


def _review_notes(prefs) -> list[dict[str, str]]:
    return [{"role": "reviewer", "instruction": instruction} for instruction in prefs.reviewer_instructions]


def _creator_instruction(item: ContentItem, prefs) -> str:
    notes = [note.get("instruction", "") for note in (item.brief or {}).get("flow_notes", ()) if note.get("role") == "creator"]
    return "\n".join(notes) or "\n".join(prefs.creator_instructions)


def _produce_image_text(db: Session, item: ContentItem) -> None:
    prefs = get_prefs(db, item.workspace_id)
    brief = brand_brief(db, item.workspace_id)
    if not item.title or not item.body:
        _step_start(db, item, consts.STEP_WRITE)
        if item.origin != consts.ORIGIN_GIFT:
            check_ai_quota(db, item.workspace_id, consts.AI_UNITS_WRITE)
        data = item.brief or {}
        draft = write_post(
            llm_config(db), brief, topic=data.get("topic", ""), angle=data.get("angle", ""), pillar=data.get("pillar", ""),
            n_images=prefs.images_per_post, instruction=data.get("instruction", ""), platform="xhs", risk=post_risk(db),
            workflow_instruction=_creator_instruction(item, prefs),
        )
        item.title = draft.title[:120]
        item.body = draft.body
        item.hashtags = list(draft.hashtags)[:20]
        item.brief = {**data, "image_prompts": list(draft.image_prompts), "cover_text": draft.cover_text}
        item.check_result = {"ok": draft.check.ok, "hits": [hit.__dict__ for hit in draft.check.hits], "notes": [{"role": "reviewer", "text": instruction} for instruction in prefs.reviewer_instructions]}
        item.ai = {"model": draft.model, "units": consts.AI_UNITS_WRITE}
        if item.origin != consts.ORIGIN_GIFT:
            add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_WRITE)
        _step_done(db, item, consts.STEP_WRITE)
    else:
        _step_skip(db, item, consts.STEP_WRITE)
    _images(db, item, prefs)
    _cover(db, item)


def _images(db: Session, item: ContentItem, prefs) -> None:
    image_ids = [int(value) for value in (item.asset_ids or ()) if _alive(db, int(value))]
    target = prefs.images_per_post
    if len(image_ids) >= target:
        item.asset_ids = image_ids[:consts.MAX_IMAGES]
        _step_skip(db, item, consts.STEP_IMAGES)
        return
    _step_start(db, item, consts.STEP_IMAGES)
    if prefs.use_assets in ("prefer_upload", "upload_only"):
        available = db.scalars(select(Asset).where(Asset.workspace_id == item.workspace_id, Asset.kind == consts.ASSET_IMAGE, Asset.source == consts.SOURCE_UPLOAD, Asset.status == consts.ASSET_READY, Asset.deleted_at.is_(None)).order_by(Asset.id).limit(80)).all()
        # 和这条内容最相关的排前面；分数一样的按上传顺序
        ranked = sorted(((_asset_score(item, asset), index, asset) for index, asset in enumerate(available)), key=lambda row: (-row[0], row[1]))
        for score, _, asset in ranked:
            if len(image_ids) >= target:
                break
            # 「优先用素材」只拿对得上的，剩下的再画；「只用素材」对不上的也拿来补齐，不画图
            if asset.id not in image_ids and (score > 0 or prefs.use_assets == "upload_only"):
                image_ids.append(asset.id)
    if prefs.use_assets == "upload_only" and not image_ids:
        raise AppError("素材库里没有合适的图片", code="asset_required")
    prompts = list((item.brief or {}).get("image_prompts") or ())
    cfg = media_config(db)
    industry = brand_brief(db, item.workspace_id).industry
    while len(image_ids) < target and prefs.use_assets != "upload_only":
        if item.origin != consts.ORIGIN_GIFT:
            check_ai_quota(db, item.workspace_id, consts.AI_UNITS_IMAGE)
        raw_prompt = prompts[len(image_ids)] if len(image_ids) < len(prompts) else item.title
        # 提示词中间层：按出图模型的写法补全；排第一的图是封面的底图，要给标题留位置
        prompt = optimize_image_prompt(
            raw_prompt,
            title=item.title,
            topic=(item.brief or {}).get("topic", ""),
            angle=(item.brief or {}).get("angle", ""),
            pillar=(item.brief or {}).get("pillar", ""),
            platform="xhs",
            model=cfg.image_model,
            index=len(image_ids),
            industry=industry,
        )
        result = generate_image(cfg, prompt)
        asset = create_asset_from_bytes(db, item.workspace_id, result.data, filename=f"ai-{item.id}-{len(image_ids) + 1}.jpg", content_type=result.mime, source=consts.SOURCE_AI, meta={"prompt": prompt, "model": result.model})
        if asset.id in image_ids:
            # 服务商回了一张和前面一模一样的图（按内容去重后是同一个素材）：不重复放，也不为它再试
            break
        image_ids.append(asset.id)
        item.declare_ai = True
        if item.origin != consts.ORIGIN_GIFT:
            add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_IMAGE)
        # 每张图落一次库：后面的步骤失败时，已经画好的图重新生成时不用再画
        item.asset_ids = image_ids[:consts.MAX_IMAGES]
        db.commit()
    item.asset_ids = image_ids[:consts.MAX_IMAGES]
    _step_done(db, item, consts.STEP_IMAGES)


def _cover(db: Session, item: ContentItem) -> None:
    if item.cover_asset_id and _alive(db, item.cover_asset_id):
        _step_skip(db, item, consts.STEP_COVER)
        return
    _step_start(db, item, consts.STEP_COVER)
    storage = get_storage()
    background = None
    first = db.get(Asset, int(item.asset_ids[0])) if item.asset_ids else None
    if first is not None and first.kind == consts.ASSET_IMAGE:
        background = Path(storage.local_path(first.path)).read_bytes()
    elif item.video_asset_id:
        video = db.get(Asset, int(item.video_asset_id))
        if video is not None and video.thumb_path:
            thumb_file = Path(storage.local_path(video.thumb_path))
            if thumb_file.exists():
                background = thumb_file.read_bytes()
    text = (item.brief or {}).get("cover_text") or (item.script or {}).get("cover_text") or item.title
    data = render_cover(text, background=background, seed=str(item.id))
    cover = create_asset_from_bytes(db, item.workspace_id, data, filename=f"cover-{item.id}.jpg", content_type="image/jpeg", source=consts.SOURCE_COVER, meta={"content_id": item.id})
    # 封面单独记，不混进配图里；发布时由载荷把它排到第一张
    item.cover_asset_id = cover.id
    _step_done(db, item, consts.STEP_COVER)


# ───────── 视频 ─────────


def _write_fixed_video_copy(db: Session, item: ContentItem, prefs) -> None:
    """直接用现成视频素材做内容：不写分镜、不重剪，只给这段视频写标题、正文、话题和封面字。"""
    if item.title and item.body:
        _step_skip(db, item, consts.STEP_WRITE)
        return
    _step_start(db, item, consts.STEP_WRITE)
    if item.origin != consts.ORIGIN_GIFT:
        check_ai_quota(db, item.workspace_id, consts.AI_UNITS_WRITE)
    data = item.brief or {}
    hints: list[str] = []
    if data.get("instruction"):
        hints.append(str(data["instruction"]))
    if data.get("video_description"):
        hints.append("视频画面：" + str(data["video_description"]))
    if data.get("video_tags"):
        hints.append("视频标签：" + "、".join(str(t) for t in data["video_tags"]))
    draft = write_post(
        llm_config(db),
        brand_brief(db, item.workspace_id),
        topic=data.get("topic", ""),
        angle=data.get("angle", ""),
        pillar=data.get("pillar", ""),
        n_images=0,
        instruction="\n".join(hints),
        platform="douyin",
        risk=post_risk(db, "douyin"),
        workflow_instruction=_creator_instruction(item, prefs),
    )
    item.title = draft.title[:120]
    item.body = draft.body
    item.hashtags = list(draft.hashtags)[:20]
    item.brief = {**data, "cover_text": draft.cover_text}
    item.check_result = {
        "ok": draft.check.ok,
        "hits": [hit.__dict__ for hit in draft.check.hits],
        "notes": [{"role": "reviewer", "text": instruction} for instruction in prefs.reviewer_instructions],
    }
    item.ai = {"model": draft.model, "units": consts.AI_UNITS_WRITE}
    if item.origin != consts.ORIGIN_GIFT:
        add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_WRITE)
    _step_done(db, item, consts.STEP_WRITE)


def _produce_video(db: Session, item: ContentItem) -> None:
    prefs = get_prefs(db, item.workspace_id)
    if item.video_asset_id and _alive(db, item.video_asset_id):
        if (item.brief or {}).get("fixed_video"):
            _write_fixed_video_copy(db, item, prefs)
        else:
            for key in consts.FORMAT_STEPS[item.format][:-1]:
                _step_skip(db, item, key)
    else:
        _script(db, item, prefs)
        if item.format == consts.FORMAT_AI_VIDEO:
            _clips(db, item)
        _voice(db, item, prefs)
        _compose(db, item)
    _cover(db, item)


def _script_assets(db: Session, item: ContentItem) -> list[Asset]:
    """混剪能用的原料：商家新建时指定了素材就只用那些，没指定就取最近上传的图片和视频。"""
    chosen = [int(value) for value in (item.brief or {}).get("asset_ids") or ()]
    base = select(Asset).where(Asset.workspace_id == item.workspace_id, Asset.status == consts.ASSET_READY, Asset.kind.in_((consts.ASSET_IMAGE, consts.ASSET_VIDEO)), Asset.deleted_at.is_(None))
    if chosen:
        rows = {row.id: row for row in db.scalars(base.where(Asset.id.in_(chosen))).all()}
        return [rows[asset_id] for asset_id in chosen if asset_id in rows]
    return list(db.scalars(base.where(Asset.source == consts.SOURCE_UPLOAD).order_by(Asset.created_at.desc()).limit(12)).all())


def _notes(assets: list[Asset]) -> tuple[AssetNote, ...]:
    return tuple(AssetNote(ref=str(asset.id), kind=asset.kind, description=asset.description, tags=tuple(asset.tags or ()), duration_ms=asset.duration_ms) for asset in assets)


def _script(db: Session, item: ContentItem, prefs) -> None:
    if item.script and (item.script.get("shots") or ()):
        _step_skip(db, item, consts.STEP_SCRIPT)
        return
    _step_start(db, item, consts.STEP_SCRIPT)
    assets: list[Asset] = []
    if item.format == consts.FORMAT_MIX_CUT:
        assets = _script_assets(db, item)
        if not assets:
            raise AppError("还没有可用的视频或图片素材，先去素材库上传几段", code="asset_required")
    if item.origin != consts.ORIGIN_GIFT:
        check_ai_quota(db, item.workspace_id, consts.AI_UNITS_WRITE)
    data = item.brief or {}
    draft = write_script(
        llm_config(db), brand_brief(db, item.workspace_id), topic=data.get("topic") or item.title, angle=data.get("angle", ""), mode=item.format,
        seconds=prefs.video_seconds, assets=_notes(assets), instruction=data.get("instruction", ""), platform="douyin", risk=post_risk(db, "douyin"),
        workflow_instruction=_creator_instruction(item, prefs),
    )
    shots = list(draft.shots)
    if item.format == consts.FORMAT_AI_VIDEO:
        shots = [shot for shot in shots if shot.source == "ai"][:3]
    item.title = draft.title[:120]
    item.body = draft.body
    item.hashtags = list(draft.hashtags)[:20]
    item.script = {"voice": prefs.voice, "title": draft.title, "body": draft.body, "hashtags": list(draft.hashtags), "cover_text": draft.cover_text, "shots": [dict(shot.__dict__) for shot in shots]}
    item.check_result = {"ok": draft.check.ok, "hits": [hit.__dict__ for hit in draft.check.hits], "notes": [{"role": "reviewer", "text": instruction} for instruction in prefs.reviewer_instructions]}
    item.ai = {"model": draft.model, "units": consts.AI_UNITS_WRITE}
    if item.origin != consts.ORIGIN_GIFT:
        add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_WRITE)
    _step_done(db, item, consts.STEP_SCRIPT)


def _save_shots(db: Session, item: ContentItem, shots: list[dict[str, Any]]) -> None:
    """镜头存在 JSON 列里，原地改不会被发现：换一个新对象再提交。"""
    item.script = {**(item.script or {}), "shots": [dict(shot) for shot in shots]}
    db.commit()


def _clips(db: Session, item: ContentItem, now: datetime | None = None) -> None:
    """AI 视频的画面：每个镜头在服务商那边起一个任务，之后每轮只查一次状态，不在这里等。

    任务号记在镜头上（落库），进程重启后接着查。全部生成完才往下走；有没完成的就抛 `StillWorking`。
    """
    now = now or utcnow()
    shots = [dict(shot) for shot in (item.script or {}).get("shots") or ()]
    todo = [shot for shot in shots if shot.get("source") == "ai" and not shot.get("asset_id")]
    if not todo:
        _step_skip(db, item, consts.STEP_CLIPS)
        return
    _step_start(db, item, consts.STEP_CLIPS)
    cfg = media_config(db)
    charge = item.origin != consts.ORIGIN_GIFT
    from .generations import clip_limit

    limit = clip_limit(db, item.workspace_id)
    industry = brand_brief(db, item.workspace_id).industry
    for shot in todo:
        if shot.get("task_id"):
            continue
        if charge:
            # 每个工作区每天的段数上限（契约第 13.4 节）：已经做完的加上正在生成的。0 表示不限制。
            running = sum(1 for other in shots if other.get("task_id") and not other.get("asset_id"))
            if limit > 0 and read_usage(db, item.workspace_id, "video_clips", now=now) + running >= limit:
                raise AppError(f"今天的 AI 视频已经做满 {limit} 段，明天再做，或者改用混剪", code="video_daily_limit")
            check_ai_quota(db, item.workspace_id, consts.AI_UNITS_VIDEO_CLIP * (running + 1))
        seconds = max(1, int(int(shot.get("duration_ms") or 5000) / 1000))
        prompt = optimize_video_prompt(
            shot.get("prompt") or item.title,
            title=item.title,
            topic=(item.brief or {}).get("topic", ""),
            angle=(item.brief or {}).get("angle", ""),
            platform="douyin",
            model=cfg.video_model,
            seconds=seconds,
            industry=industry,
        )
        shot["task_id"] = start_video(cfg, prompt, seconds=seconds)
        shot["task_at"] = now.isoformat()
        _save_shots(db, item, shots)
    pending = 0
    for index, shot in enumerate(shots):
        if shot.get("source") != "ai" or shot.get("asset_id") or not shot.get("task_id"):
            continue
        state = poll_video(cfg, shot["task_id"])
        if state.state == "done":
            data = download(state.url, max_bytes=300 * 1024 * 1024, timeout=cfg.timeout)
            asset = create_asset_from_bytes(db, item.workspace_id, data, filename=f"video-{item.id}-{index + 1}.mp4", content_type="video/mp4", source=consts.SOURCE_AI, meta={"prompt": shot.get("prompt", "")})
            shot["asset_id"] = asset.id
            item.declare_ai = True
            if charge:
                add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_VIDEO_CLIP)
                add_usage(db, item.workspace_id, "video_clips", 1)
            _save_shots(db, item, shots)
        elif state.state == "failed":
            # 任务号清掉：重新生成时这一段重新起任务
            shot.pop("task_id", None)
            shot.pop("task_at", None)
            _save_shots(db, item, shots)
            raise AppError("视频画面生成失败，请稍后重试", code="media_failed")
        elif _started(shot) is not None and now - _started(shot) > timedelta(seconds=consts.VIDEO_TASK_TIMEOUT_SECONDS):
            shot.pop("task_id", None)
            shot.pop("task_at", None)
            _save_shots(db, item, shots)
            raise AppError("视频画面生成超时，请稍后重试", code="media_unavailable")
        else:
            pending += 1
    if pending:
        raise StillWorking()
    _step_done(db, item, consts.STEP_CLIPS)


def _started(shot: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(str(shot.get("task_at")))
    except ValueError:
        return None


def _voice(db: Session, item: ContentItem, prefs) -> None:
    shots = [dict(shot) for shot in (item.script or {}).get("shots") or ()]
    # 旁白没变的镜头沿用已有的配音
    todo = [shot for shot in shots if shot.get("narration") and not (shot.get("audio_asset_id") and shot.get("audio_text") == shot.get("narration") and _alive(db, shot["audio_asset_id"]))]
    if not todo:
        _step_skip(db, item, consts.STEP_VOICE)
        return
    _step_start(db, item, consts.STEP_VOICE)
    charge = item.origin != consts.ORIGIN_GIFT
    if charge:
        check_ai_quota(db, item.workspace_id, consts.AI_UNITS_VOICE)
    cfg = media_config(db)
    voice = str((item.script or {}).get("voice") or prefs.voice or "")
    for index, shot in enumerate(shots):
        if shot not in todo:
            continue
        text = shot["narration"]
        try:
            result = synthesize_speech(cfg, text, voice=voice)
        except Exception as exc:
            if getattr(exc, "code", "") == "media_unavailable":
                # 没配配音服务：出一条没有配音的视频，不算失败
                _save_shots(db, item, shots)
                _step_skip(db, item, consts.STEP_VOICE)
                return
            raise
        asset = create_asset_from_bytes(db, item.workspace_id, result.data, filename=f"voice-{item.id}-{index + 1}.wav", content_type=result.mime, source=consts.SOURCE_VOICE, meta={"text": text})
        shot["audio_asset_id"] = asset.id
        shot["audio_text"] = text
    if charge:
        add_usage(db, item.workspace_id, "ai_units", consts.AI_UNITS_VOICE)
    _save_shots(db, item, shots)
    _step_done(db, item, consts.STEP_VOICE)


def _compose(db: Session, item: ContentItem) -> None:
    _step_start(db, item, consts.STEP_COMPOSE)
    storage = get_storage()
    segments = []
    for shot in (item.script or {}).get("shots") or ():
        asset_id = shot_asset_id(shot)
        asset = db.get(Asset, asset_id) if asset_id else None
        if not asset or asset.deleted_at is not None:
            continue
        audio = db.get(Asset, shot.get("audio_asset_id")) if shot.get("audio_asset_id") else None
        segments.append(Segment(path=storage.local_path(asset.path), kind=asset.kind, start_ms=int(shot.get("start_ms") or 0), duration_ms=int(shot.get("duration_ms") or asset.duration_ms or 3000), caption=str(shot.get("caption") or ""), audio=storage.local_path(audio.path) if audio else ""))
    if not segments:
        raise AppError("没有可用的素材片段，无法合成视频", code="asset_required")
    out_path = storage.local_path(new_rel_path(item.workspace_id, "render", "mp4"))
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    compose(ComposeSpec(segments=tuple(segments)), out_path)
    try:
        video = create_asset_from_path(db, item.workspace_id, out_path, filename=f"video-{item.id}.mp4", content_type="video/mp4", source=consts.SOURCE_RENDER, meta={"content_id": item.id})
    finally:
        # 成品已经复制进素材库，合成用的这个文件不留
        Path(out_path).unlink(missing_ok=True)
    item.video_asset_id = video.id
    _step_done(db, item, consts.STEP_COMPOSE)


# ───────── 进度 ─────────


def _alive(db: Session, asset_id: int) -> bool:
    asset = db.get(Asset, asset_id)
    return asset is not None and asset.deleted_at is None


def _asset_score(item: ContentItem, asset: Asset) -> int:
    """素材和这条内容有多相关。中文标题没有空格，不能按词切：看素材的标签和文件名有没有出现在标题、选题、角度里。
    整个标签出现算 3 分，只对上标签里的两个字（比如标签「城战设置」对上标题里的「城战」）算 1 分。"""
    brief = item.brief or {}
    text = f"{item.title or ''} {brief.get('topic', '')} {brief.get('angle', '')}".lower()
    if not text.strip():
        return 1
    labels = [str(tag).lower() for tag in (asset.tags or []) if tag]
    stem = Path(asset.name or "").stem.lower()
    labels += [part for part in re.split(r"[\s_\-·,，。.()（）\[\]【】]+", stem) if part]
    score = 0
    for label in {label.strip() for label in labels if len(label.strip()) >= 2}:
        if label in text:
            score += 3
        elif any(label[i : i + 2] in text for i in range(len(label) - 1) if label[i : i + 2] not in _GENERIC_PAIRS):
            score += 1
    return score


# 几乎每张截图、每个标题都有的两个字，对上了也说明不了相关
_GENERIC_PAIRS = {"游戏", "界面", "截图", "手机", "页面", "中文", "功能", "设置", "托管", "管理", "信息", "列表", "移动", "应用", "app"}


def _step_start(db: Session, item: ContentItem, key: str) -> None:
    _set_step(item, key, consts.PROGRESS_RUNNING)
    db.commit()


def _step_done(db: Session, item: ContentItem, key: str) -> None:
    _set_step(item, key, consts.PROGRESS_DONE)
    db.commit()


def _step_skip(db: Session, item: ContentItem, key: str) -> None:
    # 这一次制作里前几轮已经做完的步骤（等视频时任务会跑好几轮）保持「完成」，不改写成「跳过」
    if any(row.get("key") == key and row.get("state") == consts.PROGRESS_DONE for row in item.progress or ()):
        return
    _set_step(item, key, consts.PROGRESS_SKIPPED)
    db.commit()


def _fail_running_step(item: ContentItem) -> None:
    for row in item.progress or ():
        if row.get("state") == consts.PROGRESS_RUNNING:
            _set_step(item, row["key"], consts.PROGRESS_FAILED)


def _set_step(item: ContentItem, key: str, state: str) -> None:
    progress = [dict(row) for row in item.progress or ()]
    for row in progress:
        if row.get("key") == key:
            row["state"] = state
            break
    else:
        progress.append({"key": key, "label": consts.STEP_LABELS.get(key, key), "state": state})
    item.progress = progress


def _user_error(exc: Exception) -> str:
    code = getattr(exc, "code", "")
    if code == "ai_quota_exceeded":
        return "本月的 AI 额度用完了"
    if code == "subscription_required":
        return "套餐到期了，续费之后再重新生成"
    if isinstance(exc, AppError):
        return exc.message[:300]
    if code in ("media_unavailable", "media_failed"):
        return "媒体服务暂时不可用，请稍后重试"
    if isinstance(exc, AiError):
        return "AI 服务暂时不可用，请稍后重试"
    return "内容制作失败，请稍后重试"
