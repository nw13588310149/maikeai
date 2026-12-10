"""商家端营销域接口：平台、执行端、平台账号和留证图片。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core import site
from ..core.config import get_settings
from ..core.crypto import random_code, sha256_hex
from ..core.db import get_db, utcnow
from ..core.errors import AppError, NotFound
from ..core.security import current_user
from ..core.util import iso
from ..dist import latest_package, mac_packages
from ..models import User, Workspace
from ..workspaces.deps import current_workspace
from ..workspaces.service import require_active
from . import consts, live, platforms
from .grants import activity_out, grant_caps, grants_of, routine_of, set_grants, set_routine, today_counts
from .limits import caps_today, effective_limits, platform_defaults, risk_cooldown_until, used_today, validate_custom_limits
from .models import Activity, Artifact, BrowseSession, Job, OutreachAction, PlatformAccount, Runner, RunnerPairCode
from .queue import cancel_jobs, cancel_queued, enqueue
from .utils import is_runner_online, runner_row, surfaces_of

router = APIRouter(prefix="/api/v1", tags=["marketing"])


class RunnerNameIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class AccountIn(BaseModel):
    platform: str
    runtime: Literal["local", "cloud"]
    runner_id: int | None = None
    label: str | None = Field(default=None, max_length=60)
    purpose: Literal["publish", "acquire", "nurture", "both"] = "both"
    risk_ack: bool | None = None


class AccountPatch(BaseModel):
    label: str | None = Field(default=None, max_length=60)
    purpose: Literal["publish", "acquire", "nurture", "both"] | None = None
    mode: Literal["review", "auto"] | None = None
    limits: dict[str, int | None] | None = None
    runner_id: int | None = None


class LoginIn(BaseModel):
    timeout_s: int = Field(default=consts.LOGIN_TIMEOUT_SECONDS, ge=60, le=1800)


def account_out(db: Session, account: PlatformAccount) -> dict[str, Any]:
    """商家端 Account 返回结构。"""
    runner = db.get(Runner, account.runner_id) if account.runner_id else None
    return {
        "id": account.id,
        "platform": account.platform,
        "runtime": account.runtime,
        "runner_id": account.runner_id,
        "runner_name": runner.name if runner else None,
        "runner_online": is_runner_online(runner),
        "label": account.label,
        "purpose": account.purpose or consts.PURPOSE_BOTH,
        # 契约第 30.1 节：这个用途登录的是哪几个面；第 30.3 节：现在在跑什么、窗口要不要显示
        "surfaces": surfaces_of(account),
        "current_job": live.current_job(db, account.id),
        "show_window": bool(account.show_window),
        "mute_audio": bool(account.mute_audio),
        "platform_uid": account.platform_uid,
        "nickname": account.nickname,
        "avatar_url": account.avatar_url,
        "state": account.state,
        "status_note": account.status_note,
        "risk_code": account.risk_code,
        "mode": account.mode,
        "limits": effective_limits(db, account),
        "limits_custom": account.limits or {},
        "caps_today": caps_today(db, account),
        # 刚被平台拦过的减量期到什么时候（契约第 32 节）；不在减量期为 null
        "risk_cooldown_until": iso(risk_cooldown_until(account)),
        "used_today": used_today(db, account),
        "next_action_at": iso(account.next_action_at),
        "last_action_at": iso(account.last_action_at),
        "created_at": iso(account.created_at),
        "grants": grants_of(db, account),
        "routine": routine_of(account),
        "grant_caps": grant_caps(db, account.platform),
        "profile_url": account.profile_url,
    }


def login_out(job: Job) -> dict[str, Any]:
    progress = job.progress or {}
    if job.status == consts.JOB_DONE:
        stage = "done"
    elif job.status in (consts.JOB_QUEUED, consts.JOB_LEASED):
        stage = progress.get("stage") or "opening"
    else:
        stage = "failed"
    qr = None
    if job.status == consts.JOB_LEASED and progress.get("qr"):
        qr = {
            "image": "data:image/png;base64," + progress["qr"],
            "surface": progress.get("surface") or "creator",
            "expires_at": progress.get("qr_expires_at"),
        }
    return {
        "job_id": job.id,
        "status": job.status,
        "error_code": job.error_code,
        "error": job.error,
        "remote_session_id": (job.payload or {}).get("remote_session_id"),
        "stage": stage,
        "qr": qr,
        # 执行端给的一句提示（契约第 28.3 节补充），任务结束后不再显示
        "hint": progress.get("hint") if job.status == consts.JOB_LEASED else None,
    }


def _account(db: Session, workspace_id: int, account_id: int) -> PlatformAccount:
    account = db.get(PlatformAccount, account_id)
    if not account or account.workspace_id != workspace_id or account.state == consts.ACCOUNT_REMOVED:
        raise NotFound("账号不存在")
    return account


def _runner(db: Session, workspace_id: int, runner_id: int) -> Runner:
    runner = db.get(Runner, runner_id)
    if not runner or runner.workspace_id != workspace_id or runner.revoked_at is not None:
        raise NotFound("执行端不存在")
    return runner


@router.get("/platforms")
def list_platforms(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    settings = site.get(db, "limits")
    switch = platforms.switches(db)
    # 库里存的是加发布之前的 limits 时没有发布的上限，这里补上默认的封顶值
    max_values = {**site.DEFAULTS["limits"]["max"], **(settings.get("max") or {})}
    rows = []
    for code, name in consts.PLATFORM_NAMES.items():
        if code == "fake" and not platforms.fake_enabled():
            continue
        declared = consts.PLATFORM_CAPABILITIES.get(code, ())
        caps = list(platforms.capabilities(db, code, switch=switch))
        if caps:
            note = consts.PLATFORM_NOTES.get(code, "")
        else:
            # 写了适配器但开关没开是「即将开放」，连适配器都没有是「即将支持」
            note = "即将开放" if declared else "即将支持"
        rows.append(
            {
                "code": code,
                "name": name,
                "enabled": bool(caps),
                "capabilities": caps,
                "defaults": platform_defaults(settings, code),
                "max": max_values,
                "note": note,
            }
        )
    return rows


@router.get("/runners")
def list_runners(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Runner).where(Runner.workspace_id == ws.id, Runner.revoked_at.is_(None)).order_by(Runner.id.desc())
    ).all()
    return [runner_row(db, row) for row in rows]


@router.post("/runners/pair-codes")
def create_pair_code(ws: Workspace = Depends(current_workspace), user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    code = random_code(8)
    while db.get(RunnerPairCode, code):
        code = random_code(8)
    row = RunnerPairCode(code=code, workspace_id=ws.id, user_id=user.id, expires_at=utcnow() + timedelta(minutes=10))
    db.add(row)
    db.commit()
    return {"code": f"{code[:4]}-{code[4:]}", "expires_at": iso(row.expires_at), "server_url": get_settings().public_base_url}


@router.put("/runners/{runner_id}")
def update_runner(runner_id: int, body: RunnerNameIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    runner = _runner(db, ws.id, runner_id)
    runner.name = body.name.strip()
    db.commit()
    return runner_row(db, runner)


@router.delete("/runners/{runner_id}")
def delete_runner(runner_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    runner = _runner(db, ws.id, runner_id)
    runner.revoked_at = utcnow()
    for account in db.scalars(select(PlatformAccount).where(PlatformAccount.runner_id == runner.id)).all():
        if account.state != consts.ACCOUNT_REMOVED:
            account.state = consts.ACCOUNT_NEED_LOGIN
            account.runner_id = None
            cancel_queued(db, account_id=account.id)
    db.commit()
    return {"ok": True}


@router.get("/runners/download")
def runner_download(db: Session = Depends(get_db)) -> dict:
    info = site.get(db, "runner")
    base = get_settings().public_base_url
    out = {key: info.get(key) or "" for key in ("windows_url", "version", "notes")} | {"size": None, "sha256": None}
    out["mac"] = [
        {"arch": item["arch"], "url": f"{base}/download/{item['file']}", "size": item["size"], "sha256": item["sha256"]}
        for item in mac_packages()
    ]
    if out["windows_url"]:
        # 后台填了地址就用后台的。这时包不一定是本机打出来的那个，大小和校验值不乱报
        return out
    latest = latest_package()
    if latest:
        out.update(
            windows_url=f"{base}/download/{latest['file']}",
            version=out["version"] or latest["version"],
            size=latest["size"],
            sha256=latest["sha256"],
        )
    return out


@router.get("/accounts")
def accounts(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(PlatformAccount).where(
            PlatformAccount.workspace_id == ws.id,
            PlatformAccount.state != consts.ACCOUNT_REMOVED,
        ).order_by(PlatformAccount.id.desc())
    ).all()
    return [account_out(db, row) for row in rows]


@router.post("/accounts")
def create_account(body: AccountIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    sub = require_active(db, ws)
    # 平台没有适配器，或者管理员还没打开开关：接了账号也什么都干不了，直接不让加（契约第 23.5 节）
    if body.platform not in consts.PLATFORM_NAMES or not platforms.is_open(db, body.platform):
        raise AppError("这个平台还没有开放", code="platform_disabled", status=403)
    if body.runtime == consts.RUNTIME_CLOUD:
        raise AppError("云端运行即将开放", code="cloud_not_ready")
    if body.runner_id is None:
        raise AppError("请选择执行端", code="runner_required")
    runner = _runner(db, ws.id, body.runner_id)
    risk = site.get(db, "risk")
    risk_version = int(risk.get("version") or 1)
    if ws.risk_ack_version is None or int(ws.risk_ack_version or 0) < risk_version:
        site.check_risk_ack(db, body.risk_ack)
        ws.risk_ack_version = risk_version
        ws.risk_ack_at = utcnow()
    account = PlatformAccount(
        workspace_id=ws.id,
        platform=body.platform,
        runtime=body.runtime,
        runner_id=runner.id,
        label=(body.label or "").strip() or None,
        purpose=body.purpose,
        state=consts.ACCOUNT_NEW,
        mode=(ws.settings or {}).get("default_mode") or consts.MODE_REVIEW,
    )
    db.add(account)
    db.commit()
    return account_out(db, account)


@router.get("/accounts/{account_id}")
def account_detail(account_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    account = _account(db, ws.id, account_id)
    data = account_out(db, account)
    login = db.scalar(
        select(Job).where(Job.account_id == account.id, Job.kind == consts.KIND_LOGIN).order_by(Job.id.desc()).limit(1)
    )
    data["login"] = None if not login else login_out(login)
    return data


class GrantsIn(BaseModel):
    grants: dict[str, dict[str, Any]] = {}
    risk_ack: bool = False


class RoutineIn(BaseModel):
    enabled: bool | None = None
    topics: list[str] | None = None
    windows: list[dict[str, str]] | None = None
    session_minutes: int | None = None
    sessions_per_day: int | None = None


@router.put("/accounts/{account_id}/grants")
def update_grants(account_id: int, body: GrantsIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    account = _account(db, ws.id, account_id)
    surfaces_before = surfaces_of(account)
    set_grants(db, account, body.grants, body.risk_ack)
    # 打开自动回复作品评论后运营号也要用网页版：马上查一次，网页版没登上就会提示重新登录
    if account.state == consts.ACCOUNT_ACTIVE and account.runner_id and not set(surfaces_of(account)) <= set(surfaces_before):
        try:
            enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account, payload={}, ref_type="account", ref_id=account.id)
        except AppError:
            pass
    db.commit()
    return account_out(db, account)


@router.put("/accounts/{account_id}/routine")
def update_routine(account_id: int, body: RoutineIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    account = _account(db, ws.id, account_id)
    set_routine(db, account, ws, body.model_dump(exclude_none=True))
    db.commit()
    return account_out(db, account)


def _automation_out(db: Session, ws: Workspace) -> dict[str, Any]:
    return {"paused": ws.automation_paused_at is not None, "paused_at": iso(ws.automation_paused_at), "today": today_counts(db, ws.id)}


@router.get("/automation")
def automation(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    return _automation_out(db, ws)


@router.post("/automation/pause")
def automation_pause(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    # 订阅到期后也允许暂停
    if ws.automation_paused_at is None:
        ws.automation_paused_at = utcnow()
        for account_id in db.scalars(select(PlatformAccount.id).where(PlatformAccount.workspace_id == ws.id)).all():
            cancel_jobs(
                db,
                account_id=account_id,
                kinds=[kind for kind, action in consts.JOB_ACTION.items() if action != "publish"],
                statuses=[consts.JOB_QUEUED],
            )
    db.commit()
    return _automation_out(db, ws)


@router.post("/automation/resume")
def automation_resume(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    ws.automation_paused_at = None
    db.commit()
    return _automation_out(db, ws)


def _day_range(day: str | None) -> tuple[Any, Any] | None:
    if not day:
        return None
    try:
        start = datetime.strptime(day, "%Y-%m-%d") - timedelta(hours=8)
    except ValueError as exc:
        raise AppError("日期格式是 YYYY-MM-DD", code="bad_params") from exc
    return start, start + timedelta(days=1)


@router.get("/activities")
def list_activities(
    account_id: int | None = None,
    action: str | None = None,
    state: str | None = None,
    day: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Activity).where(Activity.workspace_id == ws.id)
    if account_id:
        stmt = stmt.where(Activity.account_id == account_id)
    if action:
        stmt = stmt.where(Activity.action == action)
    if state:
        stmt = stmt.where(Activity.state == state)
    span = _day_range(day)
    if span:
        stmt = stmt.where(Activity.created_at >= span[0], Activity.created_at < span[1])
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Activity.created_at.desc(), Activity.id.desc()).offset((page - 1) * size).limit(size)).all()
    return {"total": total, "items": [activity_out(row) for row in rows]}


@router.get("/activities/sessions")
def list_sessions(
    account_id: int | None = None,
    day: str | None = None,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(BrowseSession).where(BrowseSession.workspace_id == ws.id)
    if account_id:
        stmt = stmt.where(BrowseSession.account_id == account_id)
    span = _day_range(day)
    if span:
        stmt = stmt.where(BrowseSession.started_at >= span[0], BrowseSession.started_at < span[1])
    rows = db.scalars(stmt.order_by(BrowseSession.started_at.desc()).limit(200)).all()
    return [
        {
            "id": row.id,
            "account_id": row.account_id,
            "platform": row.platform,
            "started_at": iso(row.started_at),
            "ended_at": iso(row.ended_at),
            "minutes": row.minutes,
            "viewed": row.viewed,
            "liked": row.liked,
            "favorited": row.favorited,
            "followed": row.followed,
            "commented": row.commented,
            "summary": row.summary,
        }
        for row in rows
    ]


@router.put("/accounts/{account_id}")
def update_account(account_id: int, body: AccountPatch, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    account = _account(db, ws.id, account_id)
    if body.mode is not None or body.limits is not None or body.runner_id is not None:
        require_active(db, ws)
    if body.label is not None:
        account.label = body.label.strip() or None
    purpose_changed = body.purpose is not None and body.purpose != account.purpose
    surfaces_before = surfaces_of(account)
    if body.purpose is not None:
        account.purpose = body.purpose
    if body.mode is not None:
        account.mode = body.mode
    if body.limits is not None:
        try:
            custom = validate_custom_limits(db, account.platform, body.limits)
        except ValueError as exc:
            raise AppError(str(exc), code="invalid_limits") from exc
        merged = {**(account.limits or {})}
        for key, value in body.limits.items():
            if value is None:
                merged.pop(key, None)
        merged.update(custom)
        account.limits = merged or None
    if body.runner_id is not None and body.runner_id != account.runner_id:
        runner = _runner(db, ws.id, body.runner_id)
        cancel_queued(db, account_id=account.id)
        account.runner_id = runner.id
        account.state = consts.ACCOUNT_NEED_LOGIN
    if purpose_changed:
        from ..flow.engage import resync

        db.flush()
        resync(db, ws.id)
        # 换了用途之后要用的登录面可能变了（比如运营号改成获客号，要用普通用户页）：马上查一次，没登上就会提示重新登录
        if account.state == consts.ACCOUNT_ACTIVE and account.runner_id and not set(surfaces_of(account)) <= set(surfaces_before):
            try:
                enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account, payload={}, ref_type="account", ref_id=account.id)
            except AppError:
                pass
    db.commit()
    return account_out(db, account)


class WindowIn(BaseModel):
    show: bool | None = None
    mute: bool | None = None


@router.get("/accounts/{account_id}/live")
def account_live(
    account_id: int,
    after: int = Query(0, ge=0),
    watch: bool = Query(False),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict:
    """实时查看（契约第 30.3 节）：这个账号现在在干什么。watch=1 表示面板开着，执行端会接着传画面。"""
    account = _account(db, ws.id, account_id)
    out = live.live_out(db, account, after=after, watch=watch)
    db.commit()
    return out


@router.get("/accounts/{account_id}/live/frame")
def account_live_frame(account_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> FileResponse:
    account = _account(db, ws.id, account_id)
    target = live.frame_path(account.id)
    if not target.exists():
        raise NotFound("还没有画面")
    return FileResponse(target, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/accounts/{account_id}/window")
def account_window(account_id: int, body: WindowIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    """让执行端把这个账号的浏览器窗口放到屏幕上，或者关掉这个浏览器的声音。执行端下一次上报时生效。"""
    if body.show is None and body.mute is None:
        raise AppError("没有要改的内容")
    account = _account(db, ws.id, account_id)
    out: dict[str, bool] = {}
    if body.show is not None:
        account.show_window = body.show
        out["show_window"] = bool(account.show_window)
    if body.mute is not None:
        account.mute_audio = body.mute
        out["mute_audio"] = bool(account.mute_audio)
    db.commit()
    return out


@router.post("/accounts/{account_id}/login")
def login_account(
    account_id: int,
    body: LoginIn | None = None,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict:
    require_active(db, ws)
    account = _account(db, ws.id, account_id)
    runner = db.get(Runner, account.runner_id) if account.runner_id else None
    if not is_runner_online(runner):
        raise AppError("执行端不在线，请先在电脑上打开执行端", code="runner_offline")
    cancel_jobs(
        db,
        account_id=account.id,
        kinds=[consts.KIND_LOGIN],
        statuses=[consts.JOB_QUEUED, consts.JOB_LEASED],
    )
    timeout_s = (body.timeout_s if body else consts.LOGIN_TIMEOUT_SECONDS)
    job = enqueue(
        db,
        kind=consts.KIND_LOGIN,
        account=account,
        payload={"timeout_s": timeout_s},
        ref_type="account",
        ref_id=account.id,
    )
    account.state = consts.ACCOUNT_LOGIN_PENDING
    db.commit()
    return {"job_id": job.id, "remote_session_id": None}


@router.post("/accounts/{account_id}/pause")
def pause_account(account_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    account = _account(db, ws.id, account_id)
    if account.state == consts.ACCOUNT_ACTIVE:
        account.state = consts.ACCOUNT_PAUSED
        cancel_queued(db, account_id=account.id)
    db.commit()
    return account_out(db, account)


@router.post("/accounts/{account_id}/resume")
def resume_account(account_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    account = _account(db, ws.id, account_id)
    if account.state == consts.ACCOUNT_PAUSED:
        account.state = consts.ACCOUNT_ACTIVE
    elif account.state in (consts.ACCOUNT_NEED_LOGIN, consts.ACCOUNT_RISK_PAUSED):
        raise AppError("请先重新登录账号", code="login_required")
    db.commit()
    return account_out(db, account)


@router.post("/accounts/{account_id}/check")
def check_account(account_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    account = _account(db, ws.id, account_id)
    existing = db.scalar(
        select(Job).where(
            Job.account_id == account.id,
            Job.kind == consts.KIND_CHECK_SESSION,
            Job.status == consts.JOB_QUEUED,
        ).order_by(Job.id.desc()).limit(1)
    )
    if existing:
        return {"job_id": existing.id}
    job = enqueue(
        db,
        kind=consts.KIND_CHECK_SESSION,
        account=account,
        payload={},
        ref_type="account",
        ref_id=account.id,
        dedupe_key=None,
    )
    db.commit()
    return {"job_id": job.id}


@router.delete("/accounts/{account_id}")
def delete_account(account_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    account = _account(db, ws.id, account_id)
    account.state = consts.ACCOUNT_REMOVED
    account.removed_at = utcnow()
    account.show_window = False
    account.mute_audio = False
    live.drop_frame(account.id)
    cancel_queued(db, account_id=account.id)
    for action in db.scalars(
        select(OutreachAction).where(
            OutreachAction.account_id == account.id,
            OutreachAction.state.in_([consts.ACTION_DRAFT, consts.ACTION_APPROVED]),
        )
    ).all():
        action.state = consts.ACTION_CANCELLED
    db.commit()
    return {"ok": True}


@router.get("/artifacts/{artifact_id}")
def get_artifact(
    artifact_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    download: bool = Query(False),
) -> FileResponse:
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == user.id))
    artifact = db.get(Artifact, artifact_id)
    if not workspace or not artifact or artifact.workspace_id != workspace.id:
        raise NotFound("截图不存在")
    root = Path(get_settings().artifact_dir).resolve()
    target = (root / artifact.path).resolve()
    if root not in target.parents and target != root:
        raise NotFound("截图不存在")
    if not target.exists():
        raise NotFound("截图不存在")
    return FileResponse(target, media_type=artifact.mime, filename=target.name if download else None)
