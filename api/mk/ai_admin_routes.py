"""第二阶段 AI 管理端接口。"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import test_connection
from ..core import site
from ..core.crypto import decrypt_json, encrypt_json
from ..core.db import get_db
from ..core.errors import NotFound
from ..core.security import require_admin, require_staff
from ..models import SiteSetting, User, Workspace, WorkspaceSubscription
from .aiquota import llm_config
from .models import UsageCounter

router = APIRouter(prefix="/api/v1/admin", tags=["admin-ai"])


class LlmIn(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    model_score: str | None = None
    model_draft: str | None = None
    # 对话模型、看图模型（契约第 20 节）。传空串是清掉：对话回退到起草模型，看图则没有这项能力
    model_chat: str | None = Field(default=None, max_length=80)
    model_vision: str | None = Field(default=None, max_length=80)
    timeout: float | None = None
    enabled: bool | None = None


@router.get("/llm")
def get_llm(staff: User = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    llm = site.get(db, "llm")
    key = ""
    if llm.get("api_key_enc"):
        try:
            key = decrypt_json(llm["api_key_enc"])
        except Exception:
            key = ""
    return {
        "base_url": llm.get("base_url") or "",
        "api_key_set": bool(key),
        "api_key_hint": ("*" * max(0, len(key) - 4) + key[-4:]) if key else "",
        "model_score": llm.get("model_score") or "",
        "model_draft": llm.get("model_draft") or "",
        "model_chat": llm.get("model_chat") or "",
        "model_vision": llm.get("model_vision") or "",
        "timeout": llm.get("timeout") or 30,
        "enabled": llm.get("enabled", True),
    }


@router.put("/llm")
def put_llm(body: LlmIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict[str, Any]:
    llm = site.get(db, "llm")
    data = body.model_dump(exclude_unset=True)
    if "api_key" in data:
        key = data.pop("api_key") or ""
        llm["api_key_enc"] = encrypt_json(key) if key else ""
    llm.update({key: value for key, value in data.items() if value is not None})
    row = db.get(SiteSetting, "llm")
    encoded = json.dumps(llm, ensure_ascii=False)
    if row is None:
        db.add(SiteSetting(key="llm", value=encoded))
    else:
        row.value = encoded
    db.commit()
    return get_llm(admin, db)


@router.post("/llm/test")
def test_llm(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    return test_connection(llm_config(db))


@router.get("/ai-usage")
def ai_usage(month: str, staff: User = Depends(require_staff), db: Session = Depends(get_db)) -> dict:
    rows = db.execute(
        select(UsageCounter.workspace_id, UsageCounter.metric, UsageCounter.value).where(
            UsageCounter.period == month,
            UsageCounter.metric.in_(["ai_units", "ai_tokens_in", "ai_tokens_out"]),
        )
    ).all()
    grouped: dict[int, dict[str, int]] = {}
    for workspace_id, metric, value in rows:
        grouped.setdefault(workspace_id, {"units": 0, "tokens_in": 0, "tokens_out": 0})
        if metric == "ai_units":
            grouped[workspace_id]["units"] += value
        elif metric == "ai_tokens_in":
            grouped[workspace_id]["tokens_in"] += value
        elif metric == "ai_tokens_out":
            grouped[workspace_id]["tokens_out"] += value
    items = []
    for workspace_id, data in grouped.items():
        workspace = db.get(Workspace, workspace_id)
        sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_id))
        if workspace:
            items.append(
                {
                    "workspace_id": workspace.id,
                    "workspace_name": workspace.name,
                    "units": data["units"],
                    "tokens_in": data["tokens_in"],
                    "tokens_out": data["tokens_out"],
                    "quota": sub.ai_units if sub else 0,
                }
            )
    total = {
        "units": sum(item["units"] for item in items),
        "tokens_in": sum(item["tokens_in"] for item in items),
        "tokens_out": sum(item["tokens_out"] for item in items),
    }
    return {"total": total, "items": items}
