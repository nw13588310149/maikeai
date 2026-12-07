"""营销域管理端接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core.crypto import random_token, sha256_hex
from ..core.db import get_db, utcnow
from ..core.errors import AppError, NotFound
from ..core.security import audit, client_ip, require_admin, require_staff
from ..core.util import iso
from ..models import User
from . import consts
from .merchant_routes import account_out
from .models import Job, PlatformAccount, Runner, SelectorConfig
from .utils import is_runner_online, job_row, runner_row

router = APIRouter(prefix="/api/v1/admin", tags=["admin-marketing"])


class CloudRunnerIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    capacity: int = Field(default=1, ge=1, le=500)


class RunnerPatch(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    capacity: int | None = Field(default=None, ge=0, le=500)
    enabled: bool | None = None


class SelectorIn(BaseModel):
    platform: str
    config: dict[str, Any]
    note: str | None = Field(default=None, max_length=200)


def _page(db: Session, stmt, page: int, size: int):
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    return total, rows


@router.get("/runners")
def admin_runners(
    kind: str | None = None,
    q: str = "",
    online: bool | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Runner).where(Runner.revoked_at.is_(None))
    if kind:
        stmt = stmt.where(Runner.kind == kind)
    if q:
        stmt = stmt.where(or_(Runner.name.ilike(f"%{q}%"), Runner.hostname.ilike(f"%{q}%")))
    total, rows = _page(db, stmt.order_by(Runner.id.desc()), page, size)
    items = [runner_row(db, row) for row in rows]
    if online is not None:
        items = [item for item in items if item["online"] is online]
    return {"total": total, "items": items}


@router.post("/runners")
def create_cloud_runner(body: CloudRunnerIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    token = random_token()
    row = Runner(kind=consts.RUNTIME_CLOUD, name=body.name.strip(), token_hash=sha256_hex(token), capacity=body.capacity)
    db.add(row)
    db.flush()
    audit(db, admin.id, "mk.runner.create", f"runner:{row.id}", {"kind": "cloud"}, client_ip(request))
    db.commit()
    data = runner_row(db, row)
    data["token"] = token
    return data


@router.put("/runners/{runner_id}")
def update_cloud_runner(
    runner_id: int,
    body: RunnerPatch,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    row = db.get(Runner, runner_id)
    if not row or row.revoked_at is not None:
        raise NotFound("执行端不存在")
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is not None:
            setattr(row, key, value)
    audit(db, admin.id, "mk.runner.update", f"runner:{row.id}", changes, client_ip(request))
    db.commit()
    return runner_row(db, row)


@router.delete("/runners/{runner_id}")
def delete_cloud_runner(runner_id: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    row = db.get(Runner, runner_id)
    if not row or row.revoked_at is not None:
        raise NotFound("执行端不存在")
    row.revoked_at = utcnow()
    audit(db, admin.id, "mk.runner.delete", f"runner:{row.id}", None, client_ip(request))
    db.commit()
    return {"ok": True}


@router.get("/platform-accounts")
def platform_accounts(
    platform: str | None = None,
    state: str | None = None,
    runtime: str | None = None,
    q: str = "",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(PlatformAccount).where(PlatformAccount.state != consts.ACCOUNT_REMOVED)
    if platform:
        stmt = stmt.where(PlatformAccount.platform == platform)
    if state:
        stmt = stmt.where(PlatformAccount.state == state)
    if runtime:
        stmt = stmt.where(PlatformAccount.runtime == runtime)
    if q:
        stmt = stmt.where(or_(PlatformAccount.label.ilike(f"%{q}%"), PlatformAccount.nickname.ilike(f"%{q}%")))
    total, rows = _page(db, stmt.order_by(PlatformAccount.id.desc()), page, size)
    return {"total": total, "items": [account_out(db, row) | {"workspace_id": row.workspace_id} for row in rows]}


@router.get("/jobs")
def jobs(
    status: str | None = None,
    kind: str | None = None,
    runner_id: int | None = None,
    account_id: int | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Job)
    if status:
        stmt = stmt.where(Job.status == status)
    if kind:
        stmt = stmt.where(Job.kind == kind)
    if runner_id:
        stmt = stmt.where(Job.runner_id == runner_id)
    if account_id:
        stmt = stmt.where(Job.account_id == account_id)
    total, rows = _page(db, stmt.order_by(Job.id.desc()), page, size)
    return {"total": total, "items": [_admin_job_row(db, row) for row in rows]}


def _admin_job_row(db: Session, job: Job) -> dict:
    item = job_row(job)
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    runner = db.get(Runner, job.runner_id) if job.runner_id else None
    item.update(
        payload=job.payload or {},
        result=job.result,
        platform=account.platform if account else None,
        account_nickname=account.nickname if account else None,
        account_label=account.label if account else None,
        runner_name=runner.name if runner else None,
    )
    return item


@router.get("/selectors")
def selectors(platform: str | None = None, staff: User = Depends(require_staff), db: Session = Depends(get_db)) -> dict:
    stmt = select(SelectorConfig)
    if platform:
        stmt = stmt.where(SelectorConfig.platform == platform)
    rows = db.scalars(stmt.order_by(SelectorConfig.platform, SelectorConfig.version.desc())).all()
    return {
        "items": [
            {
                "id": row.id,
                "platform": row.platform,
                "version": row.version,
                "config": row.config,
                "enabled": row.enabled,
                "note": row.note,
                "created_by": row.created_by,
                "created_at": iso(row.created_at),
            }
            for row in rows
        ]
    }


@router.post("/selectors")
def create_selector(body: SelectorIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    if body.platform not in consts.PLATFORM_NAMES:
        raise AppError("平台不存在")
    current = db.scalar(
        select(func.max(SelectorConfig.version)).where(SelectorConfig.platform == body.platform)
    ) or 0
    row = SelectorConfig(
        platform=body.platform,
        version=int(current) + 1,
        config=body.config,
        enabled=True,
        note=body.note,
        created_by=admin.id,
    )
    db.add(row)
    db.flush()
    audit(db, admin.id, "mk.selector.create", f"selector:{row.id}", {"platform": body.platform}, client_ip(request))
    db.commit()
    return {"id": row.id, "version": row.version, "enabled": row.enabled}


@router.post("/selectors/{selector_id}/enable")
def enable_selector(selector_id: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    row = db.get(SelectorConfig, selector_id)
    if not row:
        raise NotFound("选择器不存在")
    row.enabled = True
    audit(db, admin.id, "mk.selector.enable", f"selector:{row.id}", None, client_ip(request))
    db.commit()
    return {"ok": True}


@router.post("/selectors/{selector_id}/disable")
def disable_selector(selector_id: int, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    row = db.get(SelectorConfig, selector_id)
    if not row:
        raise NotFound("选择器不存在")
    row.enabled = False
    audit(db, admin.id, "mk.selector.disable", f"selector:{row.id}", None, client_ip(request))
    db.commit()
    return {"ok": True}
