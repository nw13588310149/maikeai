"""素材、内容、发布记录与生成任务的数据表（契约第 14 节）。

`api/models.py` 末尾导入本模块，保证 `Base.metadata` 完整。
约定同营销域：时间一律为不带时区的 UTC；JSON 列两种库都用 `sqlalchemy.JSON`；
只在契约标了 FK 的列上建外键，其余引用列只存 id。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, false, text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow

ID = BigInteger().with_variant(Integer, "sqlite")

# 同一条内容在同一个账号只发一次（uq_publication_once 的条件）
_ONCE_WHERE = text("state IN ('scheduled', 'queued', 'publishing', 'published', 'uncertain')")


def _now_col(**kw):
    return mapped_column(DateTime, default=utcnow, nullable=False, **kw)


class Asset(Base):
    """素材库里的一个文件：用户上传的、模型生成的，或合成出来的成品。path 相对 MEDIA_DIR。"""

    __tablename__ = "assets"
    __table_args__ = (Index("ix_assets_ws_sha", "workspace_id", "sha256"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID, index=True)
    kind: Mapped[str] = mapped_column(String(8))                                    # image / video / audio
    source: Mapped[str] = mapped_column(String(8), default="upload")                # upload / ai / cover / render / voice
    name: Mapped[str] = mapped_column(String(120), default="")
    path: Mapped[str] = mapped_column(String(255))
    thumb_path: Mapped[str | None] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(60), default="")
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)                          # [str]
    description: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(12), default="ready")                # processing / ready / failed
    meta: Mapped[dict | None] = mapped_column(JSON)                                 # 生成用的提示词、模型等
    # 生成工作台出的结果，还没存进素材库：素材列表默认不显示，30 天后清理（契约第 27 节）
    draft: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = _now_col()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)


class ContentItem(Base):
    """一条待发的内容。图文用 asset_ids（图片顺序），视频用 video_asset_id。"""

    __tablename__ = "content_items"
    __table_args__ = (Index("ix_content_ws_status", "workspace_id", "status"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    workflow_id: Mapped[int | None] = mapped_column(ID)
    topic_id: Mapped[int | None] = mapped_column(ID)
    format: Mapped[str] = mapped_column(String(16))                                 # image_text / mix_cut / ai_video
    origin: Mapped[str] = mapped_column(String(12), default="manual")               # gift / plan / chat / manual
    status: Mapped[str] = mapped_column(String(12), default="generating")
    title: Mapped[str] = mapped_column(String(120), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list] = mapped_column(JSON, default=list)                      # [str]，不带 #
    cover_asset_id: Mapped[int | None] = mapped_column(ID)
    asset_ids: Mapped[list] = mapped_column(JSON, default=list)                     # [int]
    video_asset_id: Mapped[int | None] = mapped_column(ID)
    script: Mapped[dict | None] = mapped_column(JSON)                               # Script
    brief: Mapped[dict] = mapped_column(JSON, default=dict)                         # {topic, angle, pillar, instruction, ...}
    progress: Mapped[list] = mapped_column(JSON, default=list)                      # [{key, label, state}]
    check_result: Mapped[dict | None] = mapped_column(JSON)                         # 接口里的字段名是 check
    ai: Mapped[dict | None] = mapped_column(JSON)                                   # {model, units}
    declare_ai: Mapped[bool] = mapped_column(Boolean, default=False)                # 含 AI 生成的图片或视频
    error: Mapped[str | None] = mapped_column(String(300))
    approved_by: Mapped[int | None] = mapped_column(ID)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class Publication(Base):
    """一条内容发到一个账号的记录。结果只由 api/content/publishing.py 处理。"""

    __tablename__ = "publications"
    __table_args__ = (
        Index(
            "uq_publication_once",
            "content_id",
            "account_id",
            unique=True,
            sqlite_where=_ONCE_WHERE,
            postgresql_where=_ONCE_WHERE,
        ),
        Index("ix_publications_state_at", "state", "scheduled_at"),
    )
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID, index=True)
    content_id: Mapped[int] = mapped_column(ForeignKey("content_items.id"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("platform_accounts.id"))
    platform: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(12), default="scheduled")
    scheduled_at: Mapped[datetime] = mapped_column(DateTime)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    job_id: Mapped[int | None] = mapped_column(ID)
    artifact_id: Mapped[int | None] = mapped_column(ID)
    platform_ref: Mapped[str | None] = mapped_column(String(120))
    url: Mapped[str | None] = mapped_column(String(500))
    error_code: Mapped[str | None] = mapped_column(String(40))
    error: Mapped[str | None] = mapped_column(String(300))
    counted: Mapped[bool] = mapped_column(Boolean, default=False)                   # 是否已计入当日用量
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class RenderJob(Base):
    """媒体进程的任务：produce 制作一条内容，tag 分析一个素材。"""

    __tablename__ = "render_jobs"
    __table_args__ = (Index("ix_render_jobs_status_after", "status", "run_after"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID, index=True)
    content_id: Mapped[int | None] = mapped_column(ID, index=True)
    asset_id: Mapped[int | None] = mapped_column(ID)
    kind: Mapped[str] = mapped_column(String(16))                                   # produce / tag
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")               # queued / running / done / failed / cancelled
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    run_after: Mapped[datetime] = _now_col()
    locked_at: Mapped[datetime | None] = mapped_column(DateTime)
    locked_by: Mapped[str | None] = mapped_column(String(40))
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = _now_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Generation(Base):
    """生成工作台的一条任务（契约第 27 节）。由媒体进程领取执行，locked_by / locked_at 是领取的租约。"""

    __tablename__ = "generations"
    __table_args__ = (
        Index("ix_generations_status_after", "status", "run_after"),
        Index("ix_generations_ws_created", "workspace_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    user_id: Mapped[int | None] = mapped_column(ID)
    kind: Mapped[str] = mapped_column(String(8))                                    # image / video
    mode: Mapped[str] = mapped_column(String(8))                                    # t2i / i2i / t2v / i2v / frames
    prompt: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(40))                                  # media.models 里的 id
    vendor_model: Mapped[str] = mapped_column(String(80), default="")               # 提交时服务商侧的型号名
    ratio: Mapped[str] = mapped_column(String(8))
    resolution: Mapped[str | None] = mapped_column(String(8))
    seconds: Mapped[int | None] = mapped_column(Integer)
    count: Mapped[int] = mapped_column(Integer, default=1)
    ref_ids: Mapped[list] = mapped_column(JSON, default=list)                       # [int]
    last_frame_id: Mapped[int | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(String(12), default="queued")               # queued / running / done / failed / cancelled
    progress: Mapped[int] = mapped_column(Integer, default=0)
    result_ids: Mapped[list] = mapped_column(JSON, default=list)                    # [int]
    units: Mapped[int] = mapped_column(Integer, default=0)                          # 预扣的额度
    error: Mapped[str | None] = mapped_column(String(300))
    demo: Mapped[bool] = mapped_column(Boolean, default=False)
    provider_task_id: Mapped[str | None] = mapped_column(String(128))               # 服务商的任务号（视频）
    message_id: Mapped[int | None] = mapped_column(ID)                              # 从助手对话里发起时的消息
    hold_id: Mapped[int | None] = mapped_column(ID)                                 # 预扣流水 quota_holds.id
    retry_of: Mapped[int | None] = mapped_column(ID)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = _now_col()
    locked_at: Mapped[datetime | None] = mapped_column(DateTime)
    locked_by: Mapped[str | None] = mapped_column(String(40))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)                # 交给服务商的时间
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
