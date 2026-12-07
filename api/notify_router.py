from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .core.db import get_db, utcnow
from .core.errors import NotFound
from .core.security import current_user
from .core.util import iso
from .models import Message, User

router = APIRouter(prefix="/api/v1/messages", tags=["messages"])


@router.get("")
def list_messages(unread: bool = False, page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Message).where(Message.user_id == user.id)
    if unread:
        q = q.where(Message.read_at.is_(None))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(Message.id.desc()).offset((page - 1) * size).limit(size))
    return {"total": total, "page": page, "unread": _unread(db, user.id),
            "items": [{"id": m.id, "kind": m.kind, "title": m.title, "body": m.body, "link": m.link,
                       "read": m.read_at is not None, "created_at": iso(m.created_at)} for m in rows]}


def _unread(db: Session, uid: int) -> int:
    return db.scalar(select(func.count()).select_from(Message).where(Message.user_id == uid, Message.read_at.is_(None))) or 0


@router.get("/unread-count")
def unread_count(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"unread": _unread(db, user.id)}


@router.post("/{mid}/read")
def read_one(mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m = db.get(Message, mid)
    if not m or m.user_id != user.id:
        raise NotFound("消息不存在")
    if m.read_at is None:
        m.read_at = utcnow()
        db.commit()
    return {"ok": True, "unread": _unread(db, user.id)}


@router.post("/read-all")
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(update(Message).where(Message.user_id == user.id, Message.read_at.is_(None)).values(read_at=utcnow()))
    db.commit()
    return {"ok": True, "unread": 0}
