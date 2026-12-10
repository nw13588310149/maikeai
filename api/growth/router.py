from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.ratelimit import limiter
from ..core.security import client_ip, require_admin
from ..models import User
from . import service

router = APIRouter(prefix="/api/v1/track", tags=["growth"])
admin_router = APIRouter(prefix="/api/v1/admin/growth", tags=["admin"])


class TrackIn(BaseModel):
    event: str = Field(max_length=16)
    visitor_id: str = Field(max_length=40)
    path: str = Field(default="", max_length=200)
    source: dict | None = None


@router.post("", status_code=204)
def track(body: TrackIn, request: Request, db: Session = Depends(get_db)):
    """首页漏斗打点。不登录也能调；不认识的事件、格式不对的访客编号直接忽略，不报错（打点失败不能影响页面）。"""
    limiter.hit(f"track:{client_ip(request)}", 120, 600, "请求太频繁")
    visitor = service.clean_visitor(body.visitor_id)
    # 注册这一步只认注册接口自己记的，前端传来的不算
    if visitor and body.event in service.EVENTS and body.event != "register":
        source = service.clean_source(body.source, request.headers.get("host", ""))
        if service.record(db, body.event, visitor, path=body.path, source=source):
            db.commit()
    return Response(status_code=204)


@admin_router.get("/funnel")
def funnel(days: int = Query(30, ge=1, le=90), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return service.funnel(db, days)
