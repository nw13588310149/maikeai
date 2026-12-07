"""生成工作台路由（契约第 27 节）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.security import current_user
from ..models import User, Workspace
from ..workspaces.deps import current_workspace
from . import generations as service

router = APIRouter(prefix="/api/v1", tags=["generations"])


class GenerationIn(BaseModel):
    kind: str
    mode: str
    prompt: str = Field(default="", max_length=2000)
    model: str
    ratio: str
    resolution: str | None = None
    seconds: int | None = None
    count: int | None = None
    ref_ids: list[int] = Field(default_factory=list, max_length=4)
    last_frame_id: int | None = None


class PromptIn(BaseModel):
    kind: str
    text: str = Field(default="", max_length=800)
    # 面板上当前选的方式、模型、时长和参考图：都可以不给，给了提示词就按它们来写
    mode: str = Field(default="", max_length=20)
    model: str = Field(default="", max_length=80)
    seconds: int | None = None
    ref_ids: list[int] = Field(default_factory=list, max_length=4)


class SaveIn(BaseModel):
    asset_ids: list[int] | None = Field(default=None, max_length=4)


@router.get("/generations/options")
def generation_options(
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.options(db, ws.id)


@router.get("/generations")
def list_generations(
    kind: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.list_generations(db, ws.id, kind=kind or None, status=status or None, page=page, size=size)


@router.post("/generations")
def create_generation(
    body: GenerationIn,
    ws: Workspace = Depends(current_workspace),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.create(db, ws, user.id, **body.model_dump())
    db.commit()
    return service.one_out(db, row)


@router.post("/generations/prompt")
def expand_generation_prompt(
    body: PromptIn,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    text = service.expand(db, ws, body.kind, body.text, mode=body.mode, model=body.model, seconds=body.seconds, ref_ids=body.ref_ids)
    db.commit()
    return {"text": text}


@router.get("/generations/{generation_id}")
def generation_detail(
    generation_id: int,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.one_out(db, service.get_generation(db, ws.id, generation_id))


@router.post("/generations/{generation_id}/cancel")
def cancel_generation(
    generation_id: int,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.cancel(db, ws.id, generation_id)
    db.commit()
    return service.one_out(db, row)


@router.post("/generations/{generation_id}/retry")
def retry_generation(
    generation_id: int,
    ws: Workspace = Depends(current_workspace),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.retry(db, ws, user.id, generation_id)
    db.commit()
    return service.one_out(db, row)


@router.delete("/generations/{generation_id}")
def delete_generation(
    generation_id: int,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    service.delete_generation(db, ws.id, generation_id)
    db.commit()
    return {"ok": True}


@router.post("/generations/{generation_id}/save")
def save_generation(
    generation_id: int,
    body: SaveIn,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = service.save(db, ws.id, generation_id, body.asset_ids)
    db.commit()
    return service.one_out(db, row)
