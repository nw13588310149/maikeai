"""内容排期。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..core.errors import AppError
from ..mk.models import PlatformAccount
from . import consts
from .models import ContentItem, Publication
from .prefs import get_prefs, publish_accounts

CN = timezone(timedelta(hours=8))


def _cn(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc).astimezone(CN)
    return now.astimezone(CN)


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def schedule_item(
    db: Session,
    item: ContentItem,
    *,
    scheduled_at: datetime | None = None,
    account_ids: Sequence[int] | None = None,
) -> list[Publication]:
    """给确认过的内容在每个发布账号上建一条发布记录。

    不给 `account_ids` 时用有效的发布账号（契约第 22.1 节）；给了就只用这些，其中有不可用的直接拒绝。
    不给 `scheduled_at` 时按时段和每天条数排到该账号最近的空档。一个可用账号都没有时返回空列表，由调度之后补排。
    """
    prefs = get_prefs(db, item.workspace_id)
    usable = {account.id: account for account in publish_accounts(db, item.workspace_id)}
    if account_ids is None:
        accounts = [usable[account_id] for account_id in prefs.account_ids if account_id in usable]
    else:
        wanted = list(dict.fromkeys(int(value) for value in account_ids))
        if not wanted or any(account_id not in usable for account_id in wanted):
            raise AppError("选的账号现在发不了内容，换一个或者先把它连好", code="account_unavailable")
        accounts = [usable[account_id] for account_id in wanted]
    out: list[Publication] = []
    for account in accounts:
        # 会话关了自动 flush：先把前面建的记录写下去，查重和找空档才看得见
        db.flush()
        exists = db.scalar(select(Publication.id).where(Publication.content_id == item.id, Publication.account_id == account.id, Publication.state.in_(consts.PUB_ONCE_STATES)).limit(1))
        if exists:
            continue
        when = _utc(scheduled_at) if scheduled_at is not None else _find_slot(db, account.id, prefs, utcnow())
        if when is None:
            continue
        out.append(new_publication(db, item, account, when))
    return out


def new_publication(db: Session, item: ContentItem, account: PlatformAccount, when: datetime) -> Publication:
    row = Publication(workspace_id=item.workspace_id, content_id=item.id, account_id=account.id, platform=account.platform, state=consts.PUB_SCHEDULED, scheduled_at=when)
    db.add(row)
    db.flush()
    return row


def _find_slot(db: Session, account_id: int, prefs, now: datetime) -> datetime | None:
    """按时段、日上限和一分钟冲突规则寻找未来三十天的第一个空档。

    每天排几条取「工作流设的每天条数」和「这个号那天实际能发几条」里小的那个：新号放量期能发的少，
    排多了到点发不出去，只会越积越多。
    """
    from ..mk.limits import effective_limits, warmup_cap

    account = db.get(PlatformAccount, account_id)
    daily_cap = int(effective_limits(db, account).get("daily_publish") or 0) if account is not None else prefs.per_day
    start = _cn(now) + timedelta(minutes=2)
    for day_offset in range(31):
        day = (start + timedelta(days=day_offset)).date()
        daily_start = datetime.combine(day, time.min, CN)
        daily_end = daily_start + timedelta(days=1)
        per_day = prefs.per_day
        if account is not None:
            per_day = min(per_day, warmup_cap(db, account, daily_cap, now=_utc(daily_start)))
        count = db.scalar(select(func.count()).select_from(Publication).where(Publication.account_id == account_id, Publication.scheduled_at >= _utc(daily_start), Publication.scheduled_at < _utc(daily_end), Publication.state.in_(consts.PUB_ONCE_STATES))) or 0
        if count >= per_day:
            continue
        for slot in prefs.slots:
            hour, minute = (int(item) for item in slot.split(":"))
            candidate = datetime.combine(day, time(hour, minute), CN)
            if candidate <= start:
                continue
            candidate_utc = _utc(candidate)
            conflict = db.scalar(select(Publication.id).where(Publication.account_id == account_id, Publication.scheduled_at >= candidate_utc - timedelta(minutes=1), Publication.scheduled_at <= candidate_utc + timedelta(minutes=1), Publication.state.in_(consts.PUB_ONCE_STATES)).limit(1))
            if conflict is None:
                return candidate_utc
    return None


def reschedule_missed(db: Session, publication: Publication, now: datetime) -> bool:
    """到点没发出去、已经错过时段太久的（当天额度满了、执行端离线等）：顺延到下一个空档，不在随便哪个钟点补发。

    返回 True 表示改了时间，这一轮不要再发它。
    """
    if publication.scheduled_at is None or now - publication.scheduled_at <= timedelta(minutes=consts.PUB_MISSED_GRACE_MINUTES):
        return False
    prefs = get_prefs(db, publication.workspace_id)
    # 先挪开，找空档时不把它自己算进当天的条数
    publication.scheduled_at = now + timedelta(days=400)
    db.flush()
    when = _find_slot(db, publication.account_id, prefs, now)
    publication.scheduled_at = when or (now + timedelta(days=1))
    db.flush()
    return True


def schedule_missing(db: Session, workspace_id: int, now: datetime | None = None) -> int:
    """给 approved 但没有任何发布记录的内容补排期（接入账号之后）。

    只补「从来没排过」的：发布记录失败、被取消之后要不要再发由商家决定（重试），调度不替他重排。
    """
    rows = db.scalars(select(ContentItem).where(ContentItem.workspace_id == workspace_id, ContentItem.status == consts.CONTENT_APPROVED)).all()
    count = 0
    for item in rows:
        if db.scalar(select(Publication.id).where(Publication.content_id == item.id).limit(1)):
            continue
        if schedule_item(db, item):
            count += 1
    db.flush()
    return count
