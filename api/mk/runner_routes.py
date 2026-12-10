"""执行端 HTTP 协议。"""

from __future__ import annotations

import asyncio
import base64
import binascii
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..ai import AiBadOutput, AiError
from ..ai.client import chat_json
from ..core import site
from ..core.config import get_settings
from ..core.crypto import random_token, sha256_hex
from ..core.db import get_db, new_session, utcnow
from ..core.errors import AppError, Conflict, NotFound, Unauthorized
from ..core.ratelimit import limiter
from ..core.security import client_ip
from ..core.util import iso
from ..models import Workspace
from . import aiquota, consts, live
from .models import Artifact, Job, PlatformAccount, Runner, RunnerPairCode, SelectorConfig
from .browse import judge_screen
from .queue import lease_jobs
from .results import process_result, selector_versions
from .utils import account_brief, surfaces_of

router = APIRouter(prefix="/api/v1/runner", tags=["runner"])
QR_B64_MAX = (consts.QR_MAX_BYTES * 4) // 3 + 8


class PairIn(BaseModel):
    code: str
    name: str = Field(default="本地执行端", max_length=60)
    os: str | None = Field(default=None, max_length=40)
    version: str | None = Field(default=None, max_length=20)
    hostname: str | None = Field(default=None, max_length=80)


class HeartbeatIn(BaseModel):
    version: str | None = Field(default=None, max_length=20)
    os: str | None = Field(default=None, max_length=40)
    running: list[int] = []
    open_accounts: list[int] = []


class LeaseIn(BaseModel):
    max: int = Field(default=1, ge=1, le=20)
    wait: int = Field(default=0, ge=0, le=25)
    busy_accounts: list[int] = []


class ResultIn(BaseModel):
    lease_token: str
    status: str
    result: dict[str, Any] = {}
    error_code: str | None = None
    error: str | None = None
    artifact_ids: list[int] = []
    duration_ms: int | None = None


def _token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def current_runner(request: Request, db: Session = Depends(get_db)) -> Runner:
    """执行端 Bearer token 鉴权。"""
    token = _token(request)
    if not token:
        raise Unauthorized("执行端未认证")
    runner = db.scalar(select(Runner).where(Runner.token_hash == sha256_hex(token)))
    if not runner or not runner.enabled or runner.revoked_at is not None:
        raise Unauthorized("执行端未认证")
    return runner


def runner_token(request: Request) -> str:
    """只解析执行端 token，不打开数据库会话。"""
    token = _token(request)
    if not token:
        raise Unauthorized("执行端未认证")
    return token


def _runner_id_by_token(token: str) -> int:
    with new_session() as db:
        runner = db.scalar(select(Runner).where(Runner.token_hash == sha256_hex(token)))
        if not runner or not runner.enabled or runner.revoked_at is not None:
            raise Unauthorized("执行端未认证")
        return runner.id


def _normalize_code(code: str) -> str:
    return code.replace("-", "").replace(" ", "").upper()


@router.post("/pair")
def pair(body: PairIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    limiter.hit(f"runner-pair:{client_ip(request)}", 20, 60, "配对尝试太频繁")
    code = _normalize_code(body.code)
    row = db.get(RunnerPairCode, code)
    if not row or row.used_at is not None or row.expires_at <= utcnow():
        raise AppError("配对码无效或已过期", code="pair_code_invalid")
    token = random_token()
    runner = Runner(
        workspace_id=row.workspace_id,
        kind=consts.RUNTIME_LOCAL,
        name=body.name.strip() or "本地执行端",
        token_hash=sha256_hex(token),
        os=body.os,
        version=body.version,
        hostname=body.hostname,
        last_seen_at=utcnow(),
        last_ip=client_ip(request),
    )
    db.add(runner)
    db.flush()
    row.used_at = utcnow()
    row.runner_id = runner.id
    workspace = db.get(Workspace, row.workspace_id)
    db.commit()
    return {"runner_id": runner.id, "token": token, "workspace_name": workspace.name if workspace else ""}


@router.post("/heartbeat")
def heartbeat(
    body: HeartbeatIn,
    request: Request,
    runner: Runner = Depends(current_runner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    now = utcnow()
    runner.last_seen_at = now
    runner.last_ip = client_ip(request)
    if body.version is not None:
        runner.version = body.version
    if body.os is not None:
        runner.os = body.os
    cancel: list[int] = []
    for job_id in body.running:
        job = db.get(Job, job_id)
        if not job or job.runner_id != runner.id or job.status != consts.JOB_LEASED:
            cancel.append(job_id)
            continue
        min_expire = now + timedelta(seconds=60)
        max_expire = (job.leased_at or now) + timedelta(seconds=job.lease_seconds * 2)
        if (job.progress or {}).get("verify_seen"):
            # 停下来等人验证过：执行端会多等 VERIFY_WAIT_SECONDS，租约跟着放宽
            max_expire += timedelta(seconds=consts.VERIFY_WAIT_SECONDS)
        if job.lease_expires_at is None or job.lease_expires_at < min_expire:
            job.lease_expires_at = min(min_expire, max_expire)
    runner_setting = site.get(db, "runner")
    db.commit()
    return {
        "ok": True,
        "server_time": iso(now),
        "min_version": runner_setting.get("min_version") or "",
        "latest_version": runner_setting.get("version") or "",
        "download_url": runner_setting.get("windows_url") or "",
        "selectors": selector_versions(db),
        "cancel": cancel,
    }


def _lease_once(runner_id: int, max_jobs: int, busy_accounts: list[int]) -> list[dict[str, Any]]:
    with new_session() as db:
        jobs = lease_jobs(db, runner_id=runner_id, max_jobs=max_jobs, busy_accounts=busy_accounts)
        out = [_job_payload(db, job) for job in jobs]
        db.commit()
        return out


@router.post("/jobs/lease")
async def jobs_lease(body: LeaseIn, token: str = Depends(runner_token)) -> dict[str, Any]:
    runner_id = await run_in_threadpool(_runner_id_by_token, token)
    deadline = asyncio.get_running_loop().time() + min(body.wait, 25)
    while True:
        jobs = await run_in_threadpool(_lease_once, runner_id, body.max, body.busy_accounts)
        if jobs or asyncio.get_running_loop().time() >= deadline:
            return {"jobs": jobs}
        await asyncio.sleep(2)


def _job_payload(db: Session, job: Job) -> dict[str, Any]:
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    payload = dict(job.payload or {})
    # 登录和会话检查只碰这个账号用得上的面（契约第 30.1 节）。领任务时按当时的用途算，改了用途不用重新下发
    if account is not None and job.kind in (consts.KIND_LOGIN, consts.KIND_CHECK_SESSION):
        payload["surfaces"] = surfaces_of(account)
    return {
        "id": job.id,
        "kind": job.kind,
        "account_id": job.account_id,
        "platform": account.platform if account else None,
        "payload": payload,
        "lease_token": job.lease_token,
        "lease_seconds": job.lease_seconds,
        "account": account_brief(account),
    }


@router.post("/jobs/{job_id}/result")
def job_result(job_id: int, body: ResultIn, runner: Runner = Depends(current_runner), db: Session = Depends(get_db)) -> dict:
    if body.status not in (consts.JOB_DONE, consts.JOB_FAILED, consts.JOB_UNCERTAIN):
        raise AppError("任务状态不正确")
    job = db.get(Job, job_id)
    if not job or job.runner_id != runner.id:
        raise NotFound("任务不存在")
    same = job.result == body.result and job.error_code == body.error_code and job.error == body.error and job.status == body.status
    if job.status in (consts.JOB_DONE, consts.JOB_FAILED, consts.JOB_UNCERTAIN) and same:
        return {"ok": True}
    late_write = job.status == consts.JOB_UNCERTAIN and job.kind in consts.WRITE_KINDS and job.lease_token == body.lease_token
    if job.lease_token != body.lease_token or (job.status != consts.JOB_LEASED and not late_write):
        raise Conflict("任务租约已失效", code="lease_lost")
    process_result(
        db,
        job,
        status=body.status,
        result=body.result,
        error_code=body.error_code,
        error=body.error,
        artifact_ids=body.artifact_ids,
    )
    db.commit()
    return {"ok": True}


class ProgressIn(BaseModel):
    lease_token: str
    stage: Literal["opening", "qr", "scanned", "verify", "verified", "verify_timeout"]
    qr_png_base64: str | None = Field(default=None, max_length=QR_B64_MAX)
    surface: Literal["creator", "web"] | None = None
    reason: str | None = Field(default=None, max_length=200)
    # 等人验证最多等多少秒：新版执行端在 stage=verify 时带上，网页按它倒计时；老版没有
    wait_s: int | None = Field(default=None, ge=1, le=86400)


class JudgeItem(BaseModel):
    ref: str = Field(max_length=8)
    title: str = ""
    author: str = ""
    summary: str = ""
    kind: str = "post"
    url: str = ""


class JudgeIn(BaseModel):
    lease_token: str
    items: list[JudgeItem] = []


class ResolveElementIn(BaseModel):
    platform: str = Field(default="", max_length=40)
    key: str = Field(max_length=80)
    url: str = Field(default="", max_length=500)
    text: str = Field(default="", max_length=20000)
    html: str = Field(default="", max_length=70000)
    screenshot_base64: str | None = Field(default=None, max_length=900000)


def _leased_job(db: Session, runner: Runner, job_id: int, lease_token: str) -> Job:
    job = db.get(Job, job_id)
    if not job or job.runner_id != runner.id or job.lease_token != lease_token:
        raise Conflict("任务租约已失效", code="lease_lost")
    return job


@router.post("/jobs/{job_id}/progress")
def job_progress(job_id: int, body: ProgressIn, runner: Runner = Depends(current_runner), db: Session = Depends(get_db)) -> dict:
    """登录进度和二维码；发评论、回复、私信时平台要求验证（等人在浏览器窗口里处理）。

    二维码图只在任务进行中保存，任务结束即清空，不进日志。
    """
    job = _leased_job(db, runner, job_id, body.lease_token)
    if job.status != consts.JOB_LEASED:
        raise Conflict("任务已经结束", code="job_finished")
    now = utcnow()
    if body.stage in consts.VERIFY_STAGES:
        if job.kind == consts.KIND_LOGIN:
            raise Conflict("扫码登录不走这个", code="bad_stage")
        _verify_progress(db, job, body.stage, body.reason or "", now, body.wait_s)
        db.commit()
        return {"ok": True}
    if job.kind != consts.KIND_LOGIN:
        raise Conflict("任务已经结束", code="job_finished")
    progress: dict[str, Any] = {"stage": body.stage, "surface": body.surface or (job.progress or {}).get("surface") or "creator"}
    if body.reason and body.reason.strip():
        # 给商家的一句话，只在这一阶段有效：码传不上来时怎么在那台电脑上切到扫码、扫完平台又要短信验证之类
        progress["hint"] = " ".join(body.reason.split())[:200]
    if body.qr_png_base64:
        try:
            data = base64.b64decode(body.qr_png_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise AppError("二维码图片格式不正确", code="bad_params") from exc
        if len(data) > consts.QR_MAX_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AppError("二维码图片格式不正确", code="bad_params")
        progress["qr"] = body.qr_png_base64
        progress["qr_expires_at"] = iso(now + timedelta(seconds=consts.QR_TTL_SECONDS))
    elif body.stage == "scanned" and (job.progress or {}).get("qr"):
        progress["qr"] = None
    job.progress = progress
    db.commit()
    return {"ok": True}


def _doing(kind: str) -> str:
    return consts.VERIFY_DOING.get(kind, "做事")


def _verify_progress(db: Session, job: Job, stage: str, reason: str, now, wait_s: int | None = None) -> None:
    """记下「这条在等人验证」：网页据此弹窗；第一次碰到时给商家发一条通知。租约在心跳里按等验证放宽。"""
    progress = dict(job.progress or {})
    progress["stage"] = stage
    if stage == "verify":
        progress["verify_reason"] = reason[:200] or "平台要求验证"
        progress["verify_since"] = iso(now)
        progress["verify_wait_s"] = wait_s
        progress["verify_seen"] = True
        account = db.get(PlatformAccount, job.account_id) if job.account_id else None
        if account is not None:
            from .results import _notify_account

            _notify_account(
                db,
                account,
                "需要你验证一下",
                f"账号「{account.nickname or account.id}」{_doing(job.kind)}时，平台弹出了验证。请到运行脉客助手的电脑上，在弹到最前面的浏览器窗口里完成验证，验证完会接着做。",
                f"verify:{job.id}",
            )
    job.progress = progress


@router.post("/jobs/{job_id}/judge")
def job_judge(job_id: int, body: JudgeIn, runner: Runner = Depends(current_runner), db: Session = Depends(get_db)) -> dict:
    """浏览时判断这一屏要做什么（契约第 28.5 节）。"""
    job = _leased_job(db, runner, job_id, body.lease_token)
    if job.kind != consts.KIND_BROWSE or job.status != consts.JOB_LEASED:
        raise Conflict("任务已经结束", code="job_finished")
    progress = dict(job.progress or {})
    calls = int(progress.get("judge_calls") or 0)
    if calls >= consts.JUDGE_CALLS:
        raise Conflict("这次浏览已经问满了", code="judge_limit")
    progress["judge_calls"] = calls + 1
    job.progress = progress
    db.commit()
    actions = judge_screen(db, job, [item.model_dump() for item in body.items[: consts.JUDGE_BATCH]])
    db.commit()
    return {"actions": actions}


@router.post("/artifacts")
async def upload_artifact(
    job_id: int = Form(...),
    lease_token: str = Form(...),
    kind: str = Form("screenshot"),
    file: UploadFile = File(...),
    runner: Runner = Depends(current_runner),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    job = db.get(Job, job_id)
    if not job or job.runner_id != runner.id or job.lease_token != lease_token:
        raise Conflict("任务租约已失效", code="lease_lost")
    if kind != "screenshot":
        raise AppError("截图类型不正确", code="invalid_artifact")
    if file.content_type not in ("image/jpeg", "image/jpg"):
        raise AppError("只支持 JPEG 截图", code="invalid_artifact")
    data = await file.read()
    if not data.startswith(b"\xff\xd8"):
        raise AppError("截图文件不是有效的 JPEG", code="invalid_artifact")
    if len(data) > 2 * 1024 * 1024:
        raise AppError("截图不能超过 2 MB", code="artifact_too_large")
    now = utcnow()
    subdir = now.strftime("%Y%m")
    root = Path(get_settings().artifact_dir)
    target_dir = root / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    name = f"{job.id}-{now.strftime('%d%H%M%S')}-{len(data)}.jpg"
    (target_dir / name).write_bytes(data)
    row = Artifact(
        workspace_id=job.workspace_id,
        job_id=job.id,
        account_id=job.account_id,
        kind=kind,
        path=f"{subdir}/{name}",
        mime="image/jpeg",
        size=len(data),
    )
    db.add(row)
    db.commit()
    return {"artifact_id": row.id}


class LiveEventIn(BaseModel):
    account_id: int
    job_id: int | None = None
    kind: str | None = Field(default=None, max_length=40)
    level: str = Field(default="info", max_length=8)
    text: str = Field(default="", max_length=400)
    at: str | None = Field(default=None, max_length=40)


class LiveAccountIn(BaseModel):
    id: int
    open: bool = False
    job_id: int | None = None
    kind: str | None = Field(default=None, max_length=40)


class LiveIn(BaseModel):
    events: list[LiveEventIn] = Field(default_factory=list, max_length=live.EVENTS_PER_CALL)
    accounts: list[LiveAccountIn] = Field(default_factory=list, max_length=200)


@router.post("/live")
def live_report(body: LiveIn, runner: Runner = Depends(current_runner), db: Session = Depends(get_db)) -> dict[str, Any]:
    """实时查看（契约第 30.3 节）：执行端报「账号现在在干什么」，拿回哪些账号有人在看、哪些要显示窗口。"""
    out = live.record(db, runner, [event.model_dump() for event in body.events])
    db.commit()
    return out


@router.post("/live/frame")
async def live_frame(
    account_id: int = Form(...),
    file: UploadFile = File(...),
    runner: Runner = Depends(current_runner),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """有人在看的账号的页面画面，每个账号只留最新一张。没人看时不收。"""
    data = await file.read(consts.LIVE_FRAME_MAX_BYTES + 1)
    return {"ok": live.save_frame(db, runner, account_id, data)}


def _element_selectors(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("selectors"), list):
        raise AiBadOutput("AI 返回的元素选择器格式不对")
    selectors: list[str] = []
    for raw in value["selectors"]:
        selector = str(raw or "").strip()
        if not selector or len(selector) > 500 or any(token in selector.lower() for token in ("javascript:", "fetch(", "http://", "https://", "=>")):
            continue
        if selector not in selectors:
            selectors.append(selector)
    if not selectors:
        raise AiBadOutput("AI 没有找到可验证的元素选择器")
    return {"selectors": selectors[:6]}


@router.post("/resolve-element")
def resolve_element(body: ResolveElementIn, runner: Runner = Depends(current_runner), db: Session = Depends(get_db)) -> dict[str, Any]:
    """页面配置和本地语义都失效时，用当前页面快照生成候选选择器，再由执行端本地验证。"""
    try:
        aiquota.ensure(db, runner.workspace_id, 1)
        cfg = aiquota.llm_config(db)
        model = cfg.model_vision or cfg.model_chat or cfg.model_draft or cfg.model_score
        if not model:
            return {"available": False, "selectors": []}
        screenshot = body.screenshot_base64 or ""

        def prompt() -> tuple[str, Any]:
            system = (
                "你是网页自动化元素定位器。根据当前页面的 HTML、可见文字和截图，为指定的语义键返回最多 6 个可验证的 CSS 或 XPath 选择器。"
                "优先使用 data-*、aria-*、role、稳定的 id 和语义属性，避免随机 class、位置 nth-child 和整页宽泛选择器。"
                "只返回 JSON，格式是 {\"selectors\":[\"...\"]}。不要返回 JavaScript、代码、解释或 get_by_role 调用。"
            )
            details = f"平台：{body.platform}\n语义键：{body.key}\n页面地址：{body.url}\n可见文字：\n{body.text}\nHTML：\n{body.html}"
            if screenshot:
                return system, [
                    {"type": "text", "text": details},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + screenshot}},
                ]
            return system, details

        result, usage, _ = chat_json(cfg, model=model, prompt=prompt, parse=_element_selectors)
    except Exception as exc:
        if isinstance(exc, AiError):
            return {"available": False, "selectors": [], "reason": str(exc)}
        return {"available": False, "selectors": []}
    aiquota.charge(db, runner.workspace_id, 1, usage)
    db.commit()
    return {"available": True, **result}


@router.get("/selectors/{platform}")
def selector(platform: str, have: int = 0, runner: Runner = Depends(current_runner), db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.scalar(
        select(SelectorConfig).where(
            SelectorConfig.platform == platform,
            SelectorConfig.enabled.is_(True),
            SelectorConfig.version > have,
        ).order_by(SelectorConfig.version.desc()).limit(1)
    )
    if not row:
        current = db.scalar(
            select(SelectorConfig).where(
                SelectorConfig.platform == platform,
                SelectorConfig.enabled.is_(True),
            ).order_by(SelectorConfig.version.desc()).limit(1)
        )
        return {"version": current.version if current else have, "config": None}
    return {"version": row.version, "config": row.config}
