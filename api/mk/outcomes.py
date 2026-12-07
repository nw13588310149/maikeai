"""触达结果的唯一处理入口（契约第 9 节「任务结果的处理」、第 12.8 节、第 12.9 节）。

执行端上报的结果、租约过期、人工核对，都只通过这里改 `outreach_actions` 和对应线索的状态，
别处不直接写 `action.state = sent / failed / uncertain`。

函数签名由总控定，实现归「结果处理」任务；签名需要调整时在交付说明里提出。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from .models import Job, OutreachAction

SENT = "sent"
FAILED = "failed"
UNCERTAIN = "uncertain"


def record_outcome(
    db: Session,
    action: OutreachAction,
    outcome: str,
    *,
    job: Job | None = None,
    error_code: str | None = None,
    error: str | None = None,
    platform_ref: str | None = None,
    artifact_ids: list[int] | None = None,
    now: datetime | None = None,
) -> None:
    """记下一条触达动作的结果。`outcome` 取 SENT / FAILED / UNCERTAIN。

    - SENT、UNCERTAIN：线索 `contacted`；账号当日该种类计数加一、工作区 `sent` 加一；写账号的
      `last_action_at`；`artifact_ids` 里第一个属于这个任务的截图记到 `action.artifact_id`。
      UNCERTAIN 另给工作区所有者发站内信提醒核对。
    - 同一条动作只在第一次进入 SENT / UNCERTAIN 时计数，之后再调用（迟到的明确结果）不重复加。
    - FAILED：`target_gone` / `not_allowed` → 线索 `lost`；其他 → 线索退回 `qualified`。
      动作此前已经是 UNCERTAIN（已计数）再变 FAILED 时，计数不回退。
    - 账号已移除时，动作照常记结果，不再改账号。
    """
    raise NotImplementedError


def resolve_uncertain(db: Session, action: OutreachAction, result: str, *, now: datetime | None = None) -> None:
    """人工核对一条「不确定」的动作。`result` 取 SENT 或 FAILED；动作不是 UNCERTAIN 时抛 AppError。

    SENT → 动作 `sent`（`sent_at` 为空时填现在）；FAILED → 动作 `failed`、线索退回 `qualified`。计数不变。
    """
    raise NotImplementedError
