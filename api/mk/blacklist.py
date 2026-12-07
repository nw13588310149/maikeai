"""黑名单的匹配与拉黑（契约第 2 节 `blacklist` 表、第 9 节、第 12.9 节）。

函数签名由总控定，实现归「结果处理」任务；签名需要调整时在交付说明里提出。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import BlacklistEntry


def matches(
    db: Session,
    workspace_id: int,
    platform: str,
    *,
    platform_uid: str | None,
    nickname: str | None = None,
    content: str | None = None,
) -> bool:
    """这个人或这段内容是否命中工作区的黑名单。

    按用户：条目的 `platform_uid` 相同，且条目的 `platform` 为空（全部平台）或相同。
    按关键词：条目的 `keyword` 出现在昵称或内容里（不区分大小写），平台规则同上。
    采集评论时一次要判断几十条，实现时每次调用不要都重新查全表（可以提供一个预先载入的匹配器供批量使用）。
    """
    rows = db.scalars(
        select(BlacklistEntry).where(
            BlacklistEntry.workspace_id == workspace_id,
            (BlacklistEntry.platform.is_(None)) | (BlacklistEntry.platform == platform),
        )
    ).all()
    haystack = f"{nickname or ''}\n{content or ''}".lower()
    for row in rows:
        if row.platform_uid and platform_uid and row.platform_uid == platform_uid:
            return True
        if row.keyword and row.keyword.lower() in haystack:
            return True
    return False


def block_person(db: Session, workspace_id: int, platform: str, platform_uid: str, *, note: str | None = None) -> bool:
    """把一个平台用户加入黑名单，并清理与他有关的待办。返回这次是否新加了条目（已在黑名单里则为 False）。

    同时：他名下还没发出的动作（`draft`、`approved`，以及任务还没被领取的 `queued`）改成 `cancelled`；
    他的线索里还在流程中的（`new / qualified / unqualified / drafted / queued`）记 `ignored`。
    """
    raise NotImplementedError
