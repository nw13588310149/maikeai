"""生成工作台（契约第 27 节）：模型清单、建任务、取消、重试、删除、存进素材库、扩写描述。

任务由独立的媒体进程（`api/media_worker.py`）领取执行，这里只管接口要的读写和额度：

- 建任务时先预扣额度（`aiquota.hold`，视频另计当天段数），扣成了才写任务；额度不够时什么都不写。
- 做完按实际张数结算（`aiquota.settle`），失败、取消全部退回（`aiquota.refund`）。结束任务和结算、退回在同一个
  事务里；结算和退回只认还在预扣中的那一笔，所以同一笔不会退两次。
- `media_cleanup` 每小时再对一次账：预扣还挂着、任务却已经结束或者不在了的，补结算或补退回。
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Sequence

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..ai.checking import check_text
from ..ai.gen_prompt import expand_prompt
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError, NotFound
from ..core.util import iso
from ..media import MediaError, cancel_video, is_ark_model, is_kdai_model
from ..mk import aiquota
from ..mk import usage as counters
from ..mk.models import QuotaHold
from ..models import Workspace
from ..workspaces.service import require_active
from . import consts
from .assets import asset_ref
from .defaults import DEFAULT_GEN_MODELS
from .mediacfg import ark_enabled, media_config
from .models import Asset, Generation
from .prefs import brand_brief
from .service import post_risk

log = logging.getLogger("content.generations")

MODE_NAMES = {"t2i": "文字生成", "i2i": "参考图生成", "t2v": "文字生成", "i2v": "图片生成", "frames": "首尾帧"}
KIND_NAMES = {consts.GEN_IMAGE: "图片", consts.GEN_VIDEO: "视频"}
PREFERRED_RATIO = {consts.GEN_IMAGE: "3:4", consts.GEN_VIDEO: "9:16"}
MSG_NOT_OPEN = "还没开通"
MSG_PAUSED = "暂停使用"
QUEUE_SCAN = 500
RECONCILE_AFTER = timedelta(minutes=10)


@dataclass(frozen=True)
class GenParams:
    """校验过的一次生成的参数。model 是后台清单里的那一行（含服务商型号名）。"""

    kind: str
    mode: str
    prompt: str
    model: dict
    ratio: str
    resolution: str | None
    seconds: int | None
    count: int
    ref_ids: tuple[int, ...]
    last_frame_id: int | None
    fake: bool


def _bad(message: str) -> AppError:
    return AppError(message, code="bad_params", status=400)


# ───────── 模型清单 ─────────


def media_settings(db: Session) -> dict:
    return site.get(db, "media") or {}


def clip_limit(db: Session, workspace_id: int | None = None) -> int:
    """每个工作区每天最多做几段 AI 视频（每 5 秒算一段）。返回 0 表示不限制。

    工作区设置里的 `video_clips_per_day` 优先于站点设置；这个键只能由运维改，商家改设置的接口不放它。
    """
    if workspace_id is not None:
        workspace = db.get(Workspace, workspace_id)
        own = (workspace.settings or {}).get("video_clips_per_day") if workspace is not None else None
        if isinstance(own, int) and not isinstance(own, bool) and own >= 0:
            return own
    return max(0, int(media_settings(db).get("video_clips_per_day", 3) or 0))


def model_rows(db: Session) -> list[dict]:
    """后台配置的模型清单（含服务商型号名、调用方式这些内部字段）；后台没改过时用内置清单。"""
    raw = media_settings(db).get("models")
    rows = raw if isinstance(raw, list) and raw else DEFAULT_GEN_MODELS
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("kind") not in consts.GEN_KINDS:
            continue
        ident = str(row.get("id") or "").strip()
        if not ident or ident in seen:
            continue
        seen.add(ident)
        out.append(dict(row, id=ident))
    return out


def _availability(row: dict, cfg: Any, ark_on: bool = True) -> tuple[bool, str]:
    """这个模型现在能不能选。火山方舟停用（ark_on=False）时 doubao- 开头的一律「暂停使用」，演示模式也一样。"""
    note = str(row.get("note") or "")
    if not row.get("enabled", True):
        return False, note or MSG_PAUSED
    vendor_model = str(row.get("vendor_model") or "")
    if not ark_on and is_ark_model(vendor_model):
        return False, MSG_PAUSED
    if cfg.fake:
        return True, note
    if is_kdai_model(vendor_model):
        key = cfg.kdai_api_key
    elif is_ark_model(vendor_model):
        key = cfg.ark_api_key
    else:
        key = cfg.api_key
    if not cfg.enabled or not key:
        return False, MSG_NOT_OPEN
    return True, note


def model_out(row: dict, available: bool, note: str) -> dict:
    """给商家看的 GenModel：不带服务商型号名和调用方式。"""
    kind = row["kind"]
    image = kind == consts.GEN_IMAGE
    return {
        "id": row["id"],
        "name": str(row.get("name") or row["id"]),
        "vendor": str(row.get("vendor") or ""),
        "kind": kind,
        "modes": [mode for mode in row.get("modes") or [] if mode in consts.GEN_MODES[kind]],
        "ratios": [str(value) for value in row.get("ratios") or []],
        "resolutions": [str(value) for value in row.get("resolutions") or []],
        "seconds": [] if image else [int(value) for value in row.get("seconds") or []],
        "max_count": min(consts.GEN_MAX_COUNT, max(1, int(row.get("max_count") or 1))) if image else 1,
        "max_refs": max(0, min(4, int(row.get("max_refs") or 0))),
        "units_each": max(0, int(row.get("units_each") or 0)),
        "note": note,
        "available": available,
    }


def models(db: Session) -> list[tuple[dict, dict]]:
    """（后台清单里的一行，给商家看的那一份）。"""
    cfg = media_config(db)
    ark_on = ark_enabled(media_settings(db))
    pairs: list[tuple[dict, dict]] = []
    for row in model_rows(db):
        available, note = _availability(row, cfg, ark_on)
        pairs.append((row, model_out(row, available, note)))
    return pairs


def preferred(pairs: list[tuple[dict, dict]]) -> list[dict]:
    """挑默认模型时的先后：后台清单里标了 default 的排前面，其余照清单顺序。只用来挑，不改给商家看的顺序。"""
    first = [out for row, out in pairs if row.get("default") is True]
    return first + [out for row, out in pairs if row.get("default") is not True]


def _defaults(public: list[dict], kind: str) -> dict:
    """public 要按 preferred() 排好：同类里先挑标了默认、能用、支持文字生成的。"""
    same = [item for item in public if item["kind"] == kind]
    text_mode = consts.GEN_MODES[kind][0]
    pick = (
        next((item for item in same if item["available"] and text_mode in item["modes"]), None)
        or next((item for item in same if item["available"]), None)
        or (same[0] if same else None)
    )
    prefer = PREFERRED_RATIO[kind]
    video = kind == consts.GEN_VIDEO
    if pick is None:
        return {"mode": text_mode, "model": "", "ratio": prefer, "resolution": None, "seconds": 5 if video else None, "count": 1}
    ratios = pick["ratios"]
    return {
        "mode": text_mode if text_mode in pick["modes"] or not pick["modes"] else pick["modes"][0],
        "model": pick["id"],
        "ratio": prefer if prefer in ratios or not ratios else ratios[0],
        "resolution": pick["resolutions"][0] if pick["resolutions"] else None,
        "seconds": (pick["seconds"][0] if pick["seconds"] else 5) if video else None,
        "count": 1,
    }


def video_today(db: Session, workspace_id: int, now: datetime | None = None) -> dict:
    used = counters.read(db, workspace_id, "video_clips", period=counters.day_period(now or utcnow()))
    return {"used": max(0, int(used or 0)), "limit": clip_limit(db, workspace_id)}


def options(db: Session, workspace_id: int) -> dict:
    """`GET /generations/options`：一个能用的模型都没有时照常返回，前端显示「还没开通」。"""
    pairs = models(db)
    public = [out for _, out in pairs]
    ranked = preferred(pairs)
    return {
        "models": public,
        "defaults": {kind: _defaults(ranked, kind) for kind in consts.GEN_KINDS},
        "units_left": aiquota.remaining(db, workspace_id),
        "video_today": video_today(db, workspace_id),
    }


# ───────── 额度公式（和前端 web/src/lib/gen.ts 的 genUnits 是同一个） ─────────


def clips_for(seconds: int | None) -> int:
    """视频按每 5 秒算一段；秒数没给或不合法时按 5 秒。"""
    secs = int(seconds) if seconds and int(seconds) > 0 else consts.GEN_SECONDS_PER_UNIT
    return math.ceil(secs / consts.GEN_SECONDS_PER_UNIT)


def units_for(kind: str, units_each: int, *, seconds: int | None = None, count: int | None = None) -> int:
    """这次生成用多少额度：图片 = units_each × 张数；视频 = units_each × ceil(秒数 / 5)。张数、秒数没给或不合法时按 1 张、5 秒算。"""
    each = max(0, int(units_each or 0))
    if kind == consts.GEN_VIDEO:
        return each * clips_for(seconds)
    return each * (int(count) if count and int(count) > 0 else 1)


# ───────── 校验 ─────────


def _check_prompt(db: Session, text: str) -> None:
    result = check_text(text, platform="xhs", kind="prompt", risk=post_risk(db))
    blocked = list(dict.fromkeys(hit.word for hit in result.hits if hit.level == "block" and hit.word))
    if blocked:
        raise _bad("描述里有不能用的词：" + "、".join(blocked[:5]) + "，改一下再试")


def _image_of(db: Session, workspace_id: int, asset_id: int, label: str) -> Asset:
    asset = db.get(Asset, int(asset_id))
    if asset is None or asset.workspace_id != workspace_id or asset.deleted_at is not None:
        raise _bad(f"{label}找不到了，可能已经删掉，重新选一张")
    if asset.kind != consts.ASSET_IMAGE:
        raise _bad(f"{label}只能用图片")
    return asset


def _find_model(db: Session, model_id: str, kind: str) -> tuple[dict, bool]:
    cfg = media_config(db)
    ark_on = ark_enabled(media_settings(db))
    for row in model_rows(db):
        if row["id"] != str(model_id or "").strip():
            continue
        if row["kind"] != kind:
            raise _bad(f"这个模型只能生成{KIND_NAMES[row['kind']]}，换一个{KIND_NAMES[kind]}模型")
        available, note = _availability(row, cfg, ark_on)
        if not available:
            name = str(row.get("name") or row["id"])
            raise AppError(f"「{name}」现在用不了：{note}" if note else f"「{name}」现在用不了", code="model_unavailable", status=409)
        return row, bool(cfg.fake)
    raise AppError("没有这个模型，刷新页面后重新选一个", code="model_unavailable", status=409)


def validate(
    db: Session,
    workspace_id: int,
    *,
    kind: str,
    mode: str,
    prompt: str,
    model: str,
    ratio: str,
    resolution: str | None = None,
    seconds: int | None = None,
    count: int | None = None,
    ref_ids: Sequence[int] = (),
    last_frame_id: int | None = None,
) -> GenParams:
    """按所选模型的能力逐项校验，不对的抛 `bad_params`（文案说明是哪一项）或 `model_unavailable`。"""
    if kind not in consts.GEN_KINDS:
        raise _bad("要生成的只能是图片或视频")
    text = " ".join(str(prompt or "").split())
    if not text:
        raise _bad("描述是空的，先写一句想要的画面")
    if len(text) > consts.GEN_PROMPT_MAX:
        raise _bad(f"描述最多 {consts.GEN_PROMPT_MAX} 字，现在有 {len(text)} 字")
    row, fake = _find_model(db, model, kind)
    public = model_out(row, True, "")
    if mode not in public["modes"]:
        can = "、".join(MODE_NAMES.get(item, item) for item in public["modes"]) or "无"
        raise _bad(f"这个模型不支持「{MODE_NAMES.get(mode, mode)}」，可以选：{can}")
    if ratio not in public["ratios"]:
        raise _bad("画面比例只能选：" + "、".join(public["ratios"]))
    resolutions = public["resolutions"]
    level = str(resolution or "").strip().upper() or (resolutions[0] if resolutions else "")
    if resolutions and level not in resolutions:
        raise _bad("清晰度只能选：" + "、".join(resolutions))
    if kind == consts.GEN_VIDEO:
        allowed = public["seconds"]
        secs = int(seconds) if seconds else (allowed[0] if allowed else consts.GEN_SECONDS_PER_UNIT)
        if allowed and secs not in allowed:
            raise _bad("时长只能选：" + "、".join(f"{value} 秒" for value in allowed))
        number = 1
    else:
        secs = None
        number = int(count) if count else 1
        if not 1 <= number <= public["max_count"]:
            raise _bad(f"张数只能是 1 到 {public['max_count']} 张")
    refs = tuple(dict.fromkeys(int(value) for value in ref_ids or ()))
    if mode in ("t2i", "t2v"):
        if refs:
            raise _bad("文字生成不用参考图：去掉参考图，或者换成用图片生成")
    elif mode == "i2i":
        most = max(1, public["max_refs"])
        if not 1 <= len(refs) <= most:
            raise _bad(f"参考图要放 1 到 {most} 张")
    elif len(refs) != 1:
        raise _bad("要放一张图片当开头的画面")
    for asset_id in refs:
        _image_of(db, workspace_id, asset_id, "参考图" if mode == "i2i" else "开头的画面")
    last: int | None = None
    if mode == "frames":
        if not last_frame_id:
            raise _bad("首尾帧还要放一张结尾的画面")
        last = _image_of(db, workspace_id, int(last_frame_id), "结尾的画面").id
    elif last_frame_id:
        raise _bad("只有首尾帧才放结尾的画面")
    _check_prompt(db, text)
    return GenParams(
        kind=kind, mode=mode, prompt=text, model=row, ratio=ratio, resolution=level or None, seconds=secs, count=number,
        ref_ids=refs, last_frame_id=last, fake=fake,
    )


# ───────── 建任务 ─────────


def create(
    db: Session,
    workspace: Workspace,
    user_id: int | None,
    *,
    message_id: int | None = None,
    retry_of: int | None = None,
    **fields: Any,
) -> Generation:
    """校验、预扣额度、写一条排队中的任务。只 flush，提交由调用方做。

    先预扣再写任务：额度不够、当天视频段数用完时直接抛错，库里什么都不留（助手里调用时接住错误还会接着提交）。
    """
    require_active(db, workspace)
    params = validate(db, workspace.id, **fields)
    row = params.model
    units = units_for(params.kind, row.get("units_each"), seconds=params.seconds, count=params.count)
    clips = clips_for(params.seconds) if params.kind == consts.GEN_VIDEO else 0
    now = utcnow()
    held = aiquota.hold(db, workspace.id, units, ref_type=consts.REF_HOLD_GENERATION, clips=clips, clip_limit=clip_limit(db, workspace.id), now=now)
    gen = Generation(
        workspace_id=workspace.id,
        user_id=user_id,
        kind=params.kind,
        mode=params.mode,
        prompt=params.prompt,
        model=row["id"],
        vendor_model=str(row.get("vendor_model") or "")[:80],
        ratio=params.ratio,
        resolution=params.resolution,
        seconds=params.seconds,
        count=params.count,
        ref_ids=list(params.ref_ids),
        last_frame_id=params.last_frame_id,
        status=consts.GEN_QUEUED,
        progress=0,
        result_ids=[],
        units=units,
        demo=params.fake,
        message_id=message_id,
        hold_id=held.id,
        retry_of=retry_of,
        attempts=0,
        run_after=now,
    )
    db.add(gen)
    db.flush()
    held.ref_id = gen.id
    db.flush()
    return gen


def create_for_chat(
    db: Session,
    workspace_id: int,
    *,
    kind: str,
    prompt: str,
    user_id: int | None = None,
    ref_ids: Sequence[int] = (),
) -> int:
    """助手里的 generate 动作（P2 调用）：按默认参数建一条任务，返回任务 id。带了图片时用参考图生成或图片生成。"""
    workspace = db.get(Workspace, workspace_id)
    if workspace is None:
        raise NotFound("工作区不存在")
    kind = consts.GEN_VIDEO if kind == consts.GEN_VIDEO else consts.GEN_IMAGE
    images: list[int] = []
    for asset_id in dict.fromkeys(int(value) for value in ref_ids or ()):
        asset = db.get(Asset, asset_id)
        if asset is not None and asset.workspace_id == workspace_id and asset.deleted_at is None and asset.kind == consts.ASSET_IMAGE:
            images.append(asset.id)
    public = preferred(models(db))
    text_mode = consts.GEN_MODES[kind][0]
    mode = ("i2i" if kind == consts.GEN_IMAGE else "i2v") if images else text_mode
    pick = next((item for item in public if item["kind"] == kind and item["available"] and mode in item["modes"]), None)
    if pick is None and images:
        # 没有能用图片生成的模型：退回文字生成
        mode, images = text_mode, []
        pick = next((item for item in public if item["kind"] == kind and item["available"] and mode in item["modes"]), None)
    if pick is None:
        raise AppError(f"现在没有能用的{KIND_NAMES[kind]}模型", code="model_unavailable", status=409)
    prefer = PREFERRED_RATIO[kind]
    keep = images[: max(1, pick["max_refs"])] if mode == "i2i" else images[:1]
    gen = create(
        db,
        workspace,
        user_id,
        kind=kind,
        mode=mode,
        prompt=prompt,
        model=pick["id"],
        ratio=prefer if prefer in pick["ratios"] or not pick["ratios"] else pick["ratios"][0],
        resolution=pick["resolutions"][0] if pick["resolutions"] else None,
        seconds=(pick["seconds"][0] if pick["seconds"] else consts.GEN_SECONDS_PER_UNIT) if kind == consts.GEN_VIDEO else None,
        count=1,
        ref_ids=keep,
    )
    return gen.id


# ───────── 读 ─────────


def get_generation(db: Session, workspace_id: int, gen_id: int) -> Generation:
    gen = db.get(Generation, gen_id)
    if gen is None or gen.workspace_id != workspace_id:
        raise NotFound("这条生成任务不存在")
    return gen


def queue_positions(db: Session) -> dict[int, int]:
    """排队中的任务在媒体进程的队列里排第几（全站一个队列，先来先做）。"""
    ids = db.scalars(
        select(Generation.id)
        .where(Generation.status == consts.GEN_QUEUED)
        .order_by(Generation.run_after, Generation.id)
        .limit(QUEUE_SCAN)
    ).all()
    return {gen_id: index + 1 for index, gen_id in enumerate(ids)}


def _asset_map(db: Session, gens: Sequence[Generation]) -> dict[int, Asset]:
    ids: set[int] = set()
    for gen in gens:
        ids.update(int(value) for value in gen.ref_ids or [])
        ids.update(int(value) for value in gen.result_ids or [])
        if gen.last_frame_id:
            ids.add(int(gen.last_frame_id))
    if not ids:
        return {}
    return {row.id: row for row in db.scalars(select(Asset).where(Asset.id.in_(ids))).all()}


def generation_out(gen: Generation, assets: dict[int, Asset], queue_pos: int | None = None) -> dict:
    """契约第 27 节的 Generation。没有真实依据的预计时间一律给 null，进度只有服务商给了才不是 0。"""

    def live(asset_id: Any) -> Asset | None:
        asset = assets.get(int(asset_id)) if asset_id else None
        return asset if asset is not None and asset.deleted_at is None else None

    refs = [asset_ref(asset) for asset in (live(value) for value in gen.ref_ids or []) if asset is not None]
    last = live(gen.last_frame_id)
    results = [
        {**asset_ref(asset), "saved": not asset.draft}
        for asset in (live(value) for value in gen.result_ids or [])
        if asset is not None
    ]
    return {
        "id": gen.id,
        "kind": gen.kind,
        "mode": gen.mode,
        "prompt": gen.prompt,
        "model": gen.model,
        "ratio": gen.ratio,
        "resolution": gen.resolution,
        "seconds": gen.seconds if gen.kind == consts.GEN_VIDEO else None,
        "count": int(gen.count or 1),
        "refs": refs,
        "last_frame": asset_ref(last) if last is not None else None,
        "status": gen.status,
        "progress": 100 if gen.status == consts.GEN_DONE else max(0, min(100, int(gen.progress or 0))),
        "queue_pos": queue_pos if gen.status == consts.GEN_QUEUED else None,
        "eta_s": None,
        "results": results,
        "units": int(gen.units or 0),
        "error": gen.error,
        "demo": bool(gen.demo),
        "created_at": iso(gen.created_at),
        "finished_at": iso(gen.finished_at) if gen.finished_at else None,
    }


def generations_out(db: Session, gens: Sequence[Generation]) -> list[dict]:
    assets = _asset_map(db, gens)
    queue = queue_positions(db) if any(gen.status == consts.GEN_QUEUED for gen in gens) else {}
    return [generation_out(gen, assets, queue.get(gen.id)) for gen in gens]


def one_out(db: Session, gen: Generation) -> dict:
    return generations_out(db, [gen])[0]


def list_generations(
    db: Session,
    workspace_id: int,
    *,
    kind: str | None = None,
    status: str | None = None,
    page: int = 1,
    size: int = 20,
) -> dict:
    if kind and kind not in consts.GEN_KINDS:
        raise _bad("类型只能是 image 或 video")
    if status and status not in consts.GEN_STATUSES:
        raise _bad("状态只能是 " + " / ".join(consts.GEN_STATUSES))
    stmt = select(Generation).where(Generation.workspace_id == workspace_id)
    if kind:
        stmt = stmt.where(Generation.kind == kind)
    if status:
        stmt = stmt.where(Generation.status == status)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(Generation.created_at.desc(), Generation.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return {"total": total, "items": generations_out(db, rows)}


# ───────── 结束、取消、重试、删除、保存 ─────────


def close(
    db: Session,
    gen_id: int,
    status: str,
    *,
    error: str | None = None,
    result_ids: Sequence[int] = (),
    used_units: int = 0,
    locked_by: str | None = None,
    now: datetime | None = None,
) -> bool:
    """把一条还在进行中的任务结束掉，并在同一个事务里结算（done）或退回（failed、cancelled）额度。

    已经结束的什么都不做，返回 False。locked_by 给了时只在这条任务还被这个进程领着时才结束
    （媒体进程做完时用：被商家取消了、被别的进程接走了，都不算它的）。只 flush，提交由调用方做。
    """
    now = now or utcnow()
    values: dict[str, Any] = {"status": status, "finished_at": now, "locked_by": None, "locked_at": None, "error": error, "updated_at": now}
    if status == consts.GEN_DONE:
        values.update(progress=100, result_ids=[int(value) for value in result_ids], units=max(0, int(used_units)))
    conditions = [Generation.id == gen_id, Generation.status.in_(consts.GEN_ACTIVE)]
    if locked_by is not None:
        conditions.append(Generation.locked_by == locked_by)
    result = db.execute(update(Generation).where(*conditions).values(**values).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        return False
    gen = db.get(Generation, gen_id)
    if gen is None:
        return False
    db.refresh(gen)
    if gen.hold_id:
        if status == consts.GEN_DONE:
            aiquota.settle(db, gen.hold_id, int(used_units), now=now)
        else:
            aiquota.refund(db, gen.hold_id, now=now)
    db.flush()
    return True


def cancel(db: Session, workspace_id: int, gen_id: int) -> Generation:
    """取消排队中或生成中的任务，预扣的额度全部退回。

    已经交给服务商的视频：请服务商也停下；服务商不让停（已经开始生成）时这边照样算取消、结果不要，额度照样全部退回。
    """
    gen = get_generation(db, workspace_id, gen_id)
    if gen.status not in consts.GEN_ACTIVE:
        raise AppError("这条任务已经结束了，不用取消", code="not_cancellable", status=409)
    task_id, vendor_model = gen.provider_task_id, gen.vendor_model
    if not close(db, gen.id, consts.GEN_CANCELLED):
        raise AppError("这条任务刚刚已经结束了，不用取消", code="not_cancellable", status=409)
    if task_id:
        try:
            cancel_video(media_config(db), task_id, model=vendor_model)
        except MediaError as exc:
            log.warning("请服务商取消视频任务 %s 没成功：%s", task_id, exc)
    db.refresh(gen)
    return gen


def retry(db: Session, workspace: Workspace, user_id: int | None, gen_id: int) -> Generation:
    """用同样的参数再提一条（原来那条留着）。"""
    old = get_generation(db, workspace.id, gen_id)
    if old.status not in (consts.GEN_FAILED, consts.GEN_CANCELLED):
        raise AppError("只有没做出来或已取消的任务可以重试", code="not_retryable", status=409)
    return create(
        db,
        workspace,
        user_id,
        message_id=old.message_id,
        retry_of=old.id,
        kind=old.kind,
        mode=old.mode,
        prompt=old.prompt,
        model=old.model,
        ratio=old.ratio,
        resolution=old.resolution,
        seconds=old.seconds,
        count=old.count,
        ref_ids=list(old.ref_ids or []),
        last_frame_id=old.last_frame_id,
    )


def delete_generation(db: Session, workspace_id: int, gen_id: int) -> None:
    """删除一条任务；还在进行中的先取消（额度退回）；没存进素材库的结果一并删除（软删除，由清理任务删文件）。"""
    gen = get_generation(db, workspace_id, gen_id)
    if gen.status in consts.GEN_ACTIVE:
        cancel(db, workspace_id, gen_id)
    now = utcnow()
    ids = [int(value) for value in gen.result_ids or []]
    if ids:
        for asset in db.scalars(select(Asset).where(Asset.id.in_(ids), Asset.workspace_id == workspace_id)).all():
            if asset.draft and asset.deleted_at is None:
                asset.deleted_at = now
    db.delete(gen)
    db.flush()


def save(
    db: Session,
    workspace_id: int,
    gen_id: int,
    asset_ids: Sequence[int] | None = None,
) -> Generation:
    """把结果存进素材库（draft 改成 false）；不给 asset_ids 就是这条任务的全部结果。"""
    gen = get_generation(db, workspace_id, gen_id)
    results = [int(value) for value in gen.result_ids or []]
    chosen = list(dict.fromkeys(int(value) for value in asset_ids)) if asset_ids else results
    if any(value not in results for value in chosen):
        raise _bad("只能存这条任务做出来的结果")
    if chosen:
        assets = db.scalars(
            select(Asset).where(
                Asset.id.in_(chosen),
                Asset.workspace_id == workspace_id,
                Asset.deleted_at.is_(None),
            )
        ).all()
        for asset in assets:
            asset.draft = False
    db.flush()
    return gen


def expand(
    db: Session,
    workspace: Workspace,
    kind: str,
    text: str,
    *,
    mode: str = "",
    model: str = "",
    seconds: int | None = None,
    ref_ids: Sequence[int] = (),
) -> str:
    """`POST /generations/prompt`：把一句短话编成提示词，计 2 额度。模型出错时不扣。

    提示词由 skill 中间层来写（`api/ai/skills`）。mode、model、seconds、ref_ids 是面板上当前选的生成方式、模型、时长和参考图，
    都可以不给：给了就按那个模型的写法、那个时长的镜头数量来写，参考图有内容说明的一并交给它；认不出的取值当作没给，不报错。
    """
    require_active(db, workspace)
    if kind not in consts.GEN_KINDS:
        raise _bad("要写的只能是图片或视频的描述")
    seed = " ".join(str(text or "").split())
    if not seed:
        raise _bad("先写一句想要的画面，再让我帮你写好")
    if len(seed) > consts.GEN_PROMPT_MAX:
        raise _bad(f"描述最多 {consts.GEN_PROMPT_MAX} 字，现在有 {len(seed)} 字")
    _check_prompt(db, seed)
    aiquota.ensure(db, workspace.id, consts.AI_UNITS_GEN_PROMPT)
    row = next((item for item in model_rows(db) if item["id"] == model and item["kind"] == kind), None)
    out, usage, _model = expand_prompt(
        aiquota.llm_config(db),
        kind,
        seed,
        mode=mode,
        model=str((row or {}).get("vendor_model") or ""),
        seconds=int(seconds or 0),
        brief=brand_brief(db, workspace.id),
        ref_notes=_ref_notes(db, workspace.id, ref_ids),
    )
    aiquota.charge(db, workspace.id, consts.AI_UNITS_GEN_PROMPT, usage)
    return out


def _ref_notes(db: Session, workspace_id: int, ref_ids: Sequence[int]) -> list[str]:
    """参考图的内容说明（素材入库时看图模型写的那一句），按给的先后排；不是本工作区的、没有说明的跳过。"""
    wanted = list(dict.fromkeys(int(value) for value in ref_ids if 0 < int(value) < 2**31))[:4]
    if not wanted:
        return []
    rows = db.scalars(
        select(Asset).where(
            Asset.id.in_(wanted),
            Asset.workspace_id == workspace_id,
            Asset.kind == consts.ASSET_IMAGE,
            Asset.deleted_at.is_(None),
        )
    ).all()
    notes = {row.id: str(row.description or "").strip() for row in rows}
    return [notes[value] for value in wanted if notes.get(value)]


# ───────── 清理与对账（media_cleanup 每小时调用） ─────────


def expire_drafts(db: Session, now: datetime | None = None) -> int:
    """工作台的结果 30 天没存进素材库就删掉（先软删除，过 7 天由清理任务删文件）。"""
    now = now or utcnow()
    cutoff = now - timedelta(days=consts.DRAFT_KEEP_DAYS)
    rows = db.scalars(
        select(Asset).where(
            Asset.draft.is_(True),
            Asset.deleted_at.is_(None),
            Asset.created_at <= cutoff,
        )
    ).all()
    for asset in rows:
        asset.deleted_at = now
    return len(rows)


def reconcile_holds(db: Session, now: datetime | None = None) -> int:
    """对账：预扣还挂着、任务却已经结束或者不在了的，补结算或补退回。返回处理了几笔。"""
    now = now or utcnow()
    rows = db.scalars(
        select(QuotaHold).where(
            QuotaHold.state == aiquota.HOLD_HELD,
            QuotaHold.ref_type == consts.REF_HOLD_GENERATION,
            QuotaHold.created_at <= now - RECONCILE_AFTER,
        )
    ).all()
    count = 0
    for held in rows:
        gen = db.get(Generation, held.ref_id) if held.ref_id else None
        if gen is not None and gen.status in consts.GEN_ACTIVE:
            continue
        if gen is not None and gen.status == consts.GEN_DONE:
            fixed = aiquota.settle(db, held.id, int(gen.units or 0), now=now)
        else:
            fixed = aiquota.refund(db, held.id, now=now)
        count += int(fixed)
    return count
