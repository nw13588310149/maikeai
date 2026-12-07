"""对话、品牌定位、工作流与选题的数据表（契约第 14 节）。

`api/models.py` 末尾导入本模块，保证 `Base.metadata` 完整。
约定同营销域：时间一律为不带时区的 UTC；JSON 列两种库都用 `sqlalchemy.JSON`；
只在契约标了 FK 的列上建外键，其余引用列只存 id。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, false
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow

ID = BigInteger().with_variant(Integer, "sqlite")

# 每个工作区只有一条主对话（uq_chat_main 的条件）；另开的对话不受限
_MAIN_WHERE = sql_text("kind = 'main'")


def _now_col(**kw):
    return mapped_column(DateTime, default=utcnow, nullable=False, **kw)


class ChatSession(Base):
    """一段对话。未注册会话 workspace_id 为空、靠令牌识别；每个工作区只有一条 main 会话，另开的对话是 thread。"""

    __tablename__ = "chat_sessions"
    __table_args__ = (Index("uq_chat_main", "workspace_id", unique=True, sqlite_where=_MAIN_WHERE, postgresql_where=_MAIN_WHERE),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int | None] = mapped_column(ID, index=True)                # 空 = 未注册会话
    kind: Mapped[str] = mapped_column(String(8), default="main")                    # guest / main / thread
    title: Mapped[str] = mapped_column(String(30), default="", server_default="")
    title_set: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # 标题手动改过：之后不再跟着第一句话变
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)         # 未注册会话令牌的 sha256
    phase: Mapped[str] = mapped_column(String(16), default="interview")             # interview / card / building / ready
    profile: Mapped[dict] = mapped_column(JSON, default=dict)                       # 访谈中逐步填的定位字段，另含 card
    turns: Mapped[int] = mapped_column(Integer, default=0)                          # 用户发言数
    ip: Mapped[str | None] = mapped_column(String(45))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class ChatMessage(Base):
    """对话里的一条消息。cards 是给界面渲染的结构化卡片。"""

    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id"), index=True)
    role: Mapped[str] = mapped_column(String(12))                                   # user / assistant
    text: Mapped[str] = mapped_column(Text, default="")
    cards: Mapped[list] = mapped_column(JSON, default=list)
    usage: Mapped[dict | None] = mapped_column(JSON)                                # {model, units, tokens_in, tokens_out}
    # 契约第 25.2 节。旧消息这几列为空，输出时按空列表处理
    attachments: Mapped[list | None] = mapped_column(JSON)                          # 用户消息带的素材 id
    steps: Mapped[list | None] = mapped_column(JSON)                                # [{key, label, state}]
    suggestions: Mapped[list | None] = mapped_column(JSON)                          # 建议的下一句话，最多 3 条
    stopped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = _now_col()


class BrandProfile(Base):
    """品牌定位。每个工作区一条，访谈结束、用户点搭建时写入。"""

    __tablename__ = "brand_profiles"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), unique=True)
    brand_name: Mapped[str] = mapped_column(String(60), default="")
    industry: Mapped[str] = mapped_column(String(40), default="")
    offering: Mapped[str] = mapped_column(Text, default="")                         # 卖什么
    audience: Mapped[str] = mapped_column(Text, default="")                         # 卖给谁
    selling_points: Mapped[str] = mapped_column(Text, default="")
    tone: Mapped[str] = mapped_column(String(40), default="")
    goal: Mapped[str] = mapped_column(String(200), default="")
    platforms: Mapped[list] = mapped_column(JSON, default=list)                     # [平台代码]
    region: Mapped[str] = mapped_column(String(40), default="")
    card: Mapped[dict | None] = mapped_column(JSON)                                 # BrandCard
    product_id: Mapped[int | None] = mapped_column(ID)                              # 对应的产品档案
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class Workflow(Base):
    """工作流。每个工作区一条，五个阶段固定，definition 见契约第 14.2 节。"""

    __tablename__ = "workflows"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="active")               # active / paused
    revision: Mapped[int] = mapped_column(Integer, default=1)
    definition: Mapped[dict] = mapped_column(JSON, default=dict)
    gift_state: Mapped[str] = mapped_column(String(12), default="none")             # none / running / done
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class WorkflowRevision(Base):
    """工作流的一个版本。snapshot 存当时完整的定义和定位字段，撤销时照它恢复。"""

    __tablename__ = "workflow_revisions"
    __table_args__ = (UniqueConstraint("workflow_id", "revision", name="uq_workflow_revision"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workflow_id: Mapped[int] = mapped_column(ForeignKey("workflows.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)                      # {definition, profile}
    ops: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(12), default="system")               # system / ai / user / undo
    message_id: Mapped[int | None] = mapped_column(ID)
    created_by: Mapped[int | None] = mapped_column(ID)
    created_at: Mapped[datetime] = _now_col()


class Topic(Base):
    """一个选题。planned_date 是北京时间的日期。"""

    __tablename__ = "topics"
    __table_args__ = (Index("ix_topics_ws_date", "workspace_id", "planned_date"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    workflow_id: Mapped[int | None] = mapped_column(ID)
    pillar: Mapped[str] = mapped_column(String(40), default="")
    title: Mapped[str] = mapped_column(String(120))
    angle: Mapped[str] = mapped_column(String(300), default="")
    format: Mapped[str] = mapped_column(String(16), default="image_text")
    planned_date: Mapped[str] = mapped_column(String(10))                           # YYYY-MM-DD
    status: Mapped[str] = mapped_column(String(12), default="planned")              # planned / used / skipped
    content_id: Mapped[int | None] = mapped_column(ID)
    origin: Mapped[str] = mapped_column(String(12), default="ai")                   # ai / user / gift
    created_at: Mapped[datetime] = _now_col()
