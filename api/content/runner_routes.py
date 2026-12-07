"""执行端取发布素材（契约第 18 节）。路径挂在 `/api/v1/runner` 下，用执行端的令牌。

营销域不认识素材表（`mk` 不导入 `content`），所以这条路由放在内容域。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import Conflict, NotFound
from ..media import get_storage
from ..mk import consts as mk_consts
from ..mk.models import Job, Runner
from ..mk.runner_routes import current_runner
from .models import Asset
from .publishing import payload_asset_ids

router = APIRouter(prefix="/api/v1/runner", tags=["runner"])


@router.get("/assets/{asset_id}")
def runner_asset(
    asset_id: int,
    job_id: int,
    lease_token: str,
    runner: Runner = Depends(current_runner),
    db: Session = Depends(get_db),
) -> FileResponse:
    """只能取这个写任务载荷里引用的素材，而且任务必须正被这个执行端租着。

    允许发布、评论、回复评论（载荷里带了 FileRef 的那些）。别的执行端的任务、
    不是这些种类的，一律说任务不存在；租约对不上或任务已经结束，返回 409 `lease_lost`。
    """
    job = db.get(Job, job_id)
    allowed = {mk_consts.KIND_PUBLISH, mk_consts.KIND_COMMENT, mk_consts.KIND_REPLY_COMMENT}
    if not job or job.runner_id != runner.id or job.kind not in allowed:
        raise NotFound("任务不存在")
    if job.status != mk_consts.JOB_LEASED or not job.lease_token or job.lease_token != lease_token:
        raise Conflict("任务租约已失效", code="lease_lost")
    if asset_id not in payload_asset_ids(job.payload):
        raise NotFound("素材不存在")
    asset = db.get(Asset, asset_id)
    storage = get_storage()
    # 确认之后被商家删掉的素材（软删除）文件还在，这条内容照样要能发出去
    if not asset or asset.workspace_id != job.workspace_id or not storage.exists(asset.path):
        raise NotFound("素材不存在")
    return FileResponse(storage.local_path(asset.path), media_type=asset.mime or "application/octet-stream", filename=asset.name)
