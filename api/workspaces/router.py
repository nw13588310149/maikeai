from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..core.db import get_db
from ..core.util import iso
from ..flow.models import ChatSession
from ..mk import hooks
from ..models import Plan, Workspace
from .deps import current_workspace
from .service import is_active, subscription_of
router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


def workspace_out(db: Session, ws: Workspace) -> dict:
    sub = subscription_of(db, ws.id)
    usage = hooks.workspace_usage(db, ws.id)
    phase = db.scalar(select(ChatSession.phase).where(ChatSession.workspace_id == ws.id, ChatSession.kind == "main"))
    s = None
    if sub:
        p = db.get(Plan, sub.plan_id)
        s = {
            "plan_code": p.code if p else None,
            "plan_name": p.name if p else None,
            "tier": sub.tier,
            "expire_at": iso(sub.expire_at),
            "active": is_active(sub),
            "local_seats": sub.local_seats,
            "cloud_seats": sub.cloud_seats,
            "ai_units": sub.ai_units,
            "ai_used": usage["ai_used"],
            "seats_used": usage["seats_used"],
        }
    return {
        "id": ws.id,
        "name": ws.name,
        "industry": ws.industry,
        "settings": ws.settings,
        "risk_acked": ws.risk_ack_version is not None,
        "subscription": s,
        "onboarding": usage["onboarding"],
        # 主对话走到哪一步了（契约第 15.10 节）；还没开过口的工作区按访谈算
        "assistant_phase": phase or "interview",
    }

@router.get('')
def get_workspace(ws: Workspace=Depends(current_workspace), db: Session=Depends(get_db)):
    return workspace_out(db, ws)

class WorkspaceIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    industry: str | None = Field(default=None, max_length=40)
    settings: dict | None = None

@router.put('')
def update_workspace(body: WorkspaceIn, ws: Workspace=Depends(current_workspace), db: Session=Depends(get_db)):
    if body.name is not None:
        ws.name = body.name.strip()
    if body.industry is not None:
        ws.industry = body.industry.strip() or None
    if body.settings is not None:
        allowed = {k: v for k, v in body.settings.items() if k in {'active_start', 'active_end', 'default_mode'}}
        ws.settings = {**(ws.settings or {}), **allowed}
    db.commit()
    return workspace_out(db, ws)
