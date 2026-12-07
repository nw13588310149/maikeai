"""团队面板、启动清单用的内容统计。`flow` 只通过这里取内容域的数字。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.util import iso
from ..mk.models import PlatformAccount
from ..mk.usage import read
from . import consts
from .models import ContentItem, Publication
from .prefs import get_prefs


def first_published(db: Session, workspace_id: int) -> dict[str, Any] | None:
    """本工作区最早发出去的那条发布记录（契约第 22.2 节的 FirstPublished）；没有时为 None。"""
    row = db.scalar(
        select(Publication)
        .where(Publication.workspace_id == workspace_id, Publication.state == consts.PUB_PUBLISHED, Publication.published_at.is_not(None))
        .order_by(Publication.published_at, Publication.id)
        .limit(1)
    )
    if row is None:
        return None
    item = db.get(ContentItem, row.content_id)
    account = db.get(PlatformAccount, row.account_id)
    return {
        "publication_id": row.id,
        "content_id": row.content_id,
        "title": item.title if item else "",
        "platform": row.platform,
        "account_nickname": account.nickname if account else None,
        "published_at": iso(row.published_at),
        "url": row.url,
        "artifact_id": row.artifact_id,
    }


def team_stats(db: Session, workspace_id: int, now: datetime | None = None) -> dict:
    """返回团队面板和启动清单使用的统计。"""

    def count(model, *where) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(model.workspace_id == workspace_id, *where)) or 0)

    pending = (consts.PUB_SCHEDULED, consts.PUB_QUEUED, consts.PUB_PUBLISHING)
    next_row = db.execute(
        select(Publication, ContentItem)
        .join(ContentItem, Publication.content_id == ContentItem.id)
        .where(Publication.workspace_id == workspace_id, Publication.state.in_(pending))
        .order_by(Publication.scheduled_at, Publication.id)
        .limit(1)
    ).first()
    next_publication = None
    if next_row:
        publication, item = next_row
        account = db.get(PlatformAccount, publication.account_id)
        next_publication = {
            "id": publication.id,
            "content_id": item.id,
            "title": item.title,
            "platform": publication.platform,
            "account_name": account.nickname if account else None,
            "scheduled_at": iso(publication.scheduled_at),
        }
    return {
        "producing": count(ContentItem, ContentItem.status == consts.CONTENT_GENERATING),
        "review_waiting": count(ContentItem, ContentItem.status == consts.CONTENT_DRAFT),
        "produced_today": read(db, workspace_id, "produced", now=now),
        "produced_total": count(ContentItem, ContentItem.status != consts.CONTENT_ARCHIVED),
        "scheduled_pending": count(Publication, Publication.state.in_(pending)),
        "publishing": count(Publication, Publication.state == consts.PUB_PUBLISHING),
        "published_today": read(db, workspace_id, "published", now=now),
        "published_total": count(Publication, Publication.state == consts.PUB_PUBLISHED),
        "problem": count(ContentItem, ContentItem.status == consts.CONTENT_FAILED),
        "next_publication": next_publication,
        "first_published": first_published(db, workspace_id),
        # 有内容被确认过就算（之后删掉、驳回也不退回）
        "has_approved": bool(db.scalar(select(ContentItem.id).where(ContentItem.workspace_id == workspace_id, ContentItem.approved_at.is_not(None)).limit(1))),
        # 有效的发布账号数（契约第 22.1 节）
        "accounts_ready": len(get_prefs(db, workspace_id).account_ids),
    }
