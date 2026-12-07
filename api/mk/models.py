"""营销域的数据表（契约第 2 节的新增表）。

`workspaces`、`workspace_subscriptions`、`seat_addons` 属于通用底座，在 `api/models.py`。
`api/models.py` 末尾导入本模块，保证 `Base.metadata` 完整。

约定：时间一律为不带时区的 UTC；JSON 列两种库都用 `sqlalchemy.JSON`；
只在契约标了 FK 的列上建外键，其余引用列只存 id。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base, utcnow

ID = BigInteger().with_variant(Integer, "sqlite")

# 同一个人同一种首次触达只做一次（uq_action_once 的条件）
_ONCE_WHERE = text("origin = 'outreach' AND state IN ('draft', 'approved', 'queued', 'sending', 'sent', 'uncertain')")


def _now_col(**kw):
    return mapped_column(DateTime, default=utcnow, nullable=False, **kw)


# ───────────────────────── 执行端 ─────────────────────────
class Runner(Base):
    """执行端。在线 = enabled 且未吊销且 last_seen_at 在 90 秒内。"""

    __tablename__ = "runners"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int | None] = mapped_column(ForeignKey("workspaces.id"), index=True)   # 空 = 云端公共池
    kind: Mapped[str] = mapped_column(String(8), default="local")       # local / cloud
    name: Mapped[str] = mapped_column(String(60))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)    # token 的 sha256，明文只在创建时返回一次
    os: Mapped[str | None] = mapped_column(String(40))
    version: Mapped[str | None] = mapped_column(String(20))
    hostname: Mapped[str | None] = mapped_column(String(80))
    capacity: Mapped[int] = mapped_column(Integer, default=0)           # 云端可同时承载的账号数，本地为 0
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_ip: Mapped[str | None] = mapped_column(String(45))
    state_note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now_col()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)


class RunnerPairCode(Base):
    """配对码：8 位大写字母数字，10 分钟有效，用一次作废。"""

    __tablename__ = "runner_pair_codes"
    code: Mapped[str] = mapped_column(String(12), primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ID, index=True)
    user_id: Mapped[int] = mapped_column(ID)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    runner_id: Mapped[int | None] = mapped_column(ID)
    created_at: Mapped[datetime] = _now_col()


class Proxy(Base):
    """云端账号用的出口代理（M3）。"""

    __tablename__ = "proxies"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(60))
    url_enc: Mapped[str] = mapped_column(Text)                          # crypto.encrypt_json 后的 scheme://user:pass@host:port
    region: Mapped[str | None] = mapped_column(String(40))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    healthy: Mapped[bool] = mapped_column(Boolean, default=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now_col()


# ───────────────────────── 平台账号 ─────────────────────────
class PlatformAccount(Base):
    __tablename__ = "platform_accounts"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    platform: Mapped[str] = mapped_column(String(16))
    runtime: Mapped[str] = mapped_column(String(8), default="local")    # local / cloud
    runner_id: Mapped[int | None] = mapped_column(ForeignKey("runners.id"), index=True)
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxies.id"))
    label: Mapped[str | None] = mapped_column(String(60))               # 用户起的备注名
    platform_uid: Mapped[str | None] = mapped_column(String(80))
    nickname: Mapped[str | None] = mapped_column(String(80))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    state: Mapped[str] = mapped_column(String(16), default="new")       # 契约第 3 节
    status_note: Mapped[str | None] = mapped_column(String(200))
    mode: Mapped[str] = mapped_column(String(8), default="review")      # review 先确认再发 / auto 自动发送
    purpose: Mapped[str] = mapped_column(String(8), default="both", server_default="both")  # publish 运营号 / acquire 获客号 / nurture 养号 / both 都做
    limits: Mapped[dict | None] = mapped_column(JSON)                   # 只存用户改过的键
    session_enc: Mapped[str | None] = mapped_column(Text)               # 仅云端；AAD = "acct:{id}"
    session_at: Mapped[datetime | None] = mapped_column(DateTime)
    warmup_from: Mapped[datetime | None] = mapped_column(DateTime)      # 首次激活时间，新号放量从这天算
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_action_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime)   # 下一次允许发送的时间
    risk_code: Mapped[str | None] = mapped_column(String(40))
    risk_at: Mapped[datetime | None] = mapped_column(DateTime)
    grants: Mapped[dict | None] = mapped_column(JSON)                   # 契约第 28.1 节；只存改过的动作
    routine: Mapped[dict | None] = mapped_column(JSON)                  # 日常互动设置
    profile_url: Mapped[str | None] = mapped_column(String(500))        # 主页地址，登录或会话检查时拿到
    live_watch_until: Mapped[datetime | None] = mapped_column(DateTime)  # 网页上有人在看实时画面，看到什么时候
    show_window: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))  # 让执行端把这个账号的浏览器窗口放到屏幕上
    mute_audio: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))  # 让执行端关掉这个浏览器的声音
    created_at: Mapped[datetime] = _now_col()
    removed_at: Mapped[datetime | None] = mapped_column(DateTime)


# ───────────────────────── 产品档案与获客任务 ─────────────────────────
class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    summary: Mapped[str | None] = mapped_column(String(200))
    selling_points: Mapped[str | None] = mapped_column(Text)
    audience: Mapped[str | None] = mapped_column(Text)
    intent_signals: Mapped[str | None] = mapped_column(Text)            # 什么样的话算有意向
    exclude_signals: Mapped[str | None] = mapped_column(Text)           # 什么样的人不要
    faq: Mapped[list | None] = mapped_column(JSON, default=list)        # [{q, a}]
    banned_words: Mapped[list | None] = mapped_column(JSON, default=list)
    tone: Mapped[str] = mapped_column(String(40), default="真诚自然")
    cta: Mapped[str | None] = mapped_column(String(200))                # 希望对方下一步做什么
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(12), default="draft")    # draft / active / paused / archived
    platforms: Mapped[list] = mapped_column(JSON, default=list)
    keywords: Mapped[list] = mapped_column(JSON, default=list)          # 最多 20 个，每个最长 30 字
    account_ids: Mapped[list] = mapped_column(JSON, default=list)
    benchmarks: Mapped[list | None] = mapped_column(JSON, default=list)  # [{platform, url, name}]，最多 20 个
    targets: Mapped[list] = mapped_column(JSON, default=lambda: ["comment", "post"])
    actions: Mapped[list] = mapped_column(JSON, default=lambda: ["reply"])
    min_score: Mapped[int] = mapped_column(Integer, default=60)
    auto_draft: Mapped[bool] = mapped_column(Boolean, default=True)
    scan_interval_min: Mapped[int] = mapped_column(Integer, default=180)
    max_items: Mapped[int] = mapped_column(Integer, default=10)         # 每个关键词每次扫描取多少条内容
    max_comments: Mapped[int] = mapped_column(Integer, default=50)      # 每条内容取多少评论
    comment_max_age_days: Mapped[int] = mapped_column(Integer, default=30)
    daily_lead_cap: Mapped[int] = mapped_column(Integer, default=200)
    # 契约第 30.2 节：{comment_keywords, ai_filter, nurture_enabled, nurture_actions}。空 = 老任务，按 AI 筛选、不养号处理
    options: Mapped[dict | None] = mapped_column(JSON)
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_scan_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class Item(Base):
    """搜到的帖子或视频。"""

    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("campaign_id", "platform", "platform_item_id", name="uq_item_once"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID, index=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"), index=True)
    platform: Mapped[str] = mapped_column(String(16))
    platform_item_id: Mapped[str] = mapped_column(String(80))
    url: Mapped[str | None] = mapped_column(String(500))
    title: Mapped[str | None] = mapped_column(String(300))
    content: Mapped[str | None] = mapped_column(Text)
    author_uid: Mapped[str | None] = mapped_column(String(80))
    author_name: Mapped[str | None] = mapped_column(String(80))
    like_count: Mapped[int] = mapped_column(Integer, default=0)
    comment_count: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    keyword: Mapped[str | None] = mapped_column(String(60))
    extra: Mapped[dict | None] = mapped_column(JSON)                    # 重新打开该内容需要的参数，原样回传给执行端
    found_at: Mapped[datetime] = _now_col()
    comments_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)


# ───────────────────────── 线索与触达 ─────────────────────────
class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        UniqueConstraint("workspace_id", "platform", "platform_comment_id", name="uq_lead_once"),
        Index("ix_leads_ws_status_score", "workspace_id", "status", "score"),
        Index("ix_leads_person", "workspace_id", "platform", "platform_uid"),
    )
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"), index=True)
    product_id: Mapped[int] = mapped_column(ID)
    platform: Mapped[str] = mapped_column(String(16))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    source: Mapped[str] = mapped_column(String(8), default="comment")   # comment 评论区的人 / post 发帖的人
    platform_comment_id: Mapped[str] = mapped_column(String(120))       # source=post 时为 post:{platform_item_id}
    parent_comment_id: Mapped[str | None] = mapped_column(String(80))
    platform_uid: Mapped[str] = mapped_column(String(80))
    nickname: Mapped[str | None] = mapped_column(String(80))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    user_extra: Mapped[dict | None] = mapped_column(JSON)
    comment_extra: Mapped[dict | None] = mapped_column(JSON)            # 回复该评论需要的参数
    content: Mapped[str] = mapped_column(Text)
    content_at: Mapped[datetime | None] = mapped_column(DateTime)
    like_count: Mapped[int] = mapped_column(Integer, default=0)
    ip_location: Mapped[str | None] = mapped_column(String(40))
    score: Mapped[int | None] = mapped_column(SmallInteger)             # 0–100
    intent: Mapped[str | None] = mapped_column(String(8))               # high / medium / low / none
    reason: Mapped[str | None] = mapped_column(String(300))
    tags: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="new")      # 契约第 3 节
    found_by_account_id: Mapped[int | None] = mapped_column(ID)
    matched: Mapped[list | None] = mapped_column(JSON)                  # 评论里命中了哪些筛选关键词
    nurture_state: Mapped[str | None] = mapped_column(String(12), index=True)  # 养号互动进度，契约第 30.2 节；空 = 还没安排
    nurture_account_id: Mapped[int | None] = mapped_column(ID)
    nurture_at: Mapped[datetime | None] = mapped_column(DateTime)
    nurture_note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now_col()
    scored_at: Mapped[datetime | None] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class Conversation(Base):
    """与某个人的会话（M2）：私信会话，或对方在评论区回复我们的那条线。"""

    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("account_id", "kind", "platform_thread_id", name="uq_conversation_once"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID, index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("platform_accounts.id"))
    platform: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(8))                        # dm / comment
    platform_thread_id: Mapped[str] = mapped_column(String(160))
    peer_uid: Mapped[str | None] = mapped_column(String(80))
    peer_name: Mapped[str | None] = mapped_column(String(80))
    peer_avatar: Mapped[str | None] = mapped_column(String(500))
    lead_id: Mapped[int | None] = mapped_column(ID)
    item_title: Mapped[str | None] = mapped_column(String(300))
    item_url: Mapped[str | None] = mapped_column(String(500))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_message_preview: Mapped[str | None] = mapped_column(String(200))
    unread: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(8), default="open")      # open / closed
    ai_suggestion: Mapped[str | None] = mapped_column(Text)
    ai_suggested_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = _now_col()


class OutreachAction(Base):
    """一次触达：回复评论、发一级评论或发私信。"""

    __tablename__ = "outreach_actions"
    __table_args__ = (
        Index(
            "uq_action_once",
            "workspace_id",
            "platform",
            "target_uid",
            "kind",
            unique=True,
            sqlite_where=_ONCE_WHERE,
            postgresql_where=_ONCE_WHERE,
        ),
        Index("ix_actions_account_state", "account_id", "state"),
        Index("ix_actions_ws_state", "workspace_id", "state"),
    )
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    campaign_id: Mapped[int | None] = mapped_column(ID)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), index=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("platform_accounts.id"))
    platform: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(12))                       # reply 回复评论 / comment 一级评论 / dm 私信
    origin: Mapped[str] = mapped_column(String(12), default="outreach")  # outreach 首次触达 / followup 收件箱跟进
    target_uid: Mapped[str] = mapped_column(String(80))
    target_name: Mapped[str | None] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(Text)
    image_ids: Mapped[list | None] = mapped_column(JSON)                # 评论/回复附图：素材 id 列表，最多 MAX_COMMENT_IMAGES 张
    state: Mapped[str] = mapped_column(String(12), default="draft")     # 契约第 3 节
    check_result: Mapped[dict | None] = mapped_column(JSON)             # 接口字段名 check：{"ok", "hits": [...]}
    ai: Mapped[dict | None] = mapped_column(JSON)                       # {"model", "units"}
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    job_id: Mapped[int | None] = mapped_column(ID)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error: Mapped[str | None] = mapped_column(String(300))
    artifact_id: Mapped[int | None] = mapped_column(ID)
    platform_ref: Mapped[str | None] = mapped_column(String(120))       # 平台返回的评论或消息 id
    target: Mapped[dict | None] = mapped_column(JSON)                   # 浏览里起草的评论：{kind, title, author, url}，没有线索
    approved_by: Mapped[int | None] = mapped_column(ID)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = _now_col(onupdate=utcnow)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (UniqueConstraint("conversation_id", "platform_msg_id", name="uq_message_once"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"), index=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    direction: Mapped[str] = mapped_column(String(4))                   # in / out
    text: Mapped[str] = mapped_column(Text)
    platform_msg_id: Mapped[str] = mapped_column(String(160))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    action_id: Mapped[int | None] = mapped_column(ID)
    created_at: Mapped[datetime] = _now_col()


class BlacklistEntry(Base):
    """黑名单：按平台用户，或按关键词（昵称或内容包含即跳过）。"""

    __tablename__ = "blacklist"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), index=True)
    platform: Mapped[str | None] = mapped_column(String(16))            # 空 = 全部平台
    platform_uid: Mapped[str | None] = mapped_column(String(80))
    keyword: Mapped[str | None] = mapped_column(String(60))
    note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now_col()


# ───────────────────────── 任务队列与留证 ─────────────────────────
class Job(Base):
    """下发给执行端的任务。写任务 max_attempts=1，任何情况下都不自动重试。"""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_runner_status_after", "runner_id", "status", "run_after"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int | None] = mapped_column(ID)
    account_id: Mapped[int | None] = mapped_column(ID, index=True)
    runner_id: Mapped[int] = mapped_column(ForeignKey("runners.id"))
    kind: Mapped[str] = mapped_column(String(24))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")   # 契约第 3 节
    priority: Mapped[int] = mapped_column(SmallInteger, default=5)      # 越小越先：login 1、写操作 3、check/sync 5、采集 7
    run_after: Mapped[datetime] = _now_col()
    lease_seconds: Mapped[int] = mapped_column(Integer, default=180)    # 领取后的租约时长，按任务种类定
    lease_token: Mapped[str | None] = mapped_column(String(32))
    leased_at: Mapped[datetime | None] = mapped_column(DateTime)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=1)
    result: Mapped[dict | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error: Mapped[str | None] = mapped_column(String(300))
    ref_type: Mapped[str | None] = mapped_column(String(16))            # campaign / item / action / account
    ref_id: Mapped[int | None] = mapped_column(ID)
    dedupe_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    progress: Mapped[dict | None] = mapped_column(JSON)                 # 登录进度和二维码，任务结束即清空
    created_at: Mapped[datetime] = _now_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Artifact(Base):
    """执行端上传的截图。path 相对 ARTIFACT_DIR。"""

    __tablename__ = "artifacts"
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int | None] = mapped_column(ID, index=True)
    job_id: Mapped[int | None] = mapped_column(ID, index=True)
    account_id: Mapped[int | None] = mapped_column(ID)
    kind: Mapped[str] = mapped_column(String(16), default="screenshot")
    path: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(40), default="image/jpeg")
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _now_col()


class UsageCounter(Base):
    """用量计数。period 为北京时间的 YYYY-MM-DD 或 YYYY-MM；account_id=0 表示工作区级。"""

    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("workspace_id", "account_id", "period", "metric", name="uq_usage_once"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    account_id: Mapped[int] = mapped_column(ID, default=0)
    period: Mapped[str] = mapped_column(String(10))
    metric: Mapped[str] = mapped_column(String(24))
    value: Mapped[int] = mapped_column(Integer, default=0)


class SelectorConfig(Base):
    """后台下发的选择器配置。每个平台取 enabled 的最大 version。"""

    __tablename__ = "selector_configs"
    __table_args__ = (UniqueConstraint("platform", "version", name="uq_selector_version"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(Integer)
    config: Mapped[dict] = mapped_column(JSON, default=dict)            # {"点分路径": "选择器"}
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[int | None] = mapped_column(ID)
    created_at: Mapped[datetime] = _now_col()


class RemoteSession(Base):
    """云端登录的远程画面会话（M3）。"""

    __tablename__ = "remote_sessions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    account_id: Mapped[int] = mapped_column(ID)
    runner_id: Mapped[int | None] = mapped_column(ID)
    job_id: Mapped[int | None] = mapped_column(ID)
    status: Mapped[str] = mapped_column(String(8), default="pending")   # pending / open / closed
    created_at: Mapped[datetime] = _now_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class QuotaHold(Base):
    """一笔预扣：先把额度（和视频段数）记进 usage_counters，任务结束时结算或退回（`aiquota.hold`）。

    state：held 预扣中 → settled 已结算（按实际用量，多扣的部分已退回）/ refunded 已全部退回。
    状态只用「WHERE state='held'」的条件更新改一次，所以同一笔不会退两次。
    """

    __tablename__ = "quota_holds"
    __table_args__ = (Index("ix_quota_holds_state", "state", "created_at"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID, index=True)
    ref_type: Mapped[str] = mapped_column(String(16))                   # generation
    ref_id: Mapped[int | None] = mapped_column(ID)
    period: Mapped[str] = mapped_column(String(10))                     # 额度记在哪个月（北京时间 YYYY-MM）
    units: Mapped[int] = mapped_column(Integer, default=0)
    day: Mapped[str | None] = mapped_column(String(10))                 # 视频段数记在哪一天（YYYY-MM-DD）
    clips: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[str] = mapped_column(String(10), default="held")
    used_units: Mapped[int | None] = mapped_column(Integer)             # 结算时实际用掉的额度
    used_clips: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _now_col()
    settled_at: Mapped[datetime | None] = mapped_column(DateTime)


class LiveEvent(Base):
    """实时查看里的一句话：账号现在在干什么（契约第 30.3 节）。执行端报上来的，只留几天。"""

    __tablename__ = "live_events"
    __table_args__ = (Index("ix_live_events_account", "account_id", "id"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    account_id: Mapped[int] = mapped_column(ID)
    job_id: Mapped[int | None] = mapped_column(ID)
    kind: Mapped[str | None] = mapped_column(String(24))                # 任务种类
    level: Mapped[str] = mapped_column(String(8), default="info")       # info / warn / error
    text: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now_col()


# ───────────────────────── 账号活动（契约第 28.2 节） ─────────────────────────
class BrowseSession(Base):
    """一次浏览：浏览不逐条留记录，收成一条。"""

    __tablename__ = "browse_sessions"
    __table_args__ = (Index("ix_browse_sessions_ws_started", "workspace_id", "started_at"),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    account_id: Mapped[int] = mapped_column(ID, index=True)
    platform: Mapped[str] = mapped_column(String(16))
    job_id: Mapped[int | None] = mapped_column(ID)
    started_at: Mapped[datetime] = _now_col()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    minutes: Mapped[int] = mapped_column(Integer, default=0)
    viewed: Mapped[int] = mapped_column(Integer, default=0)
    liked: Mapped[int] = mapped_column(Integer, default=0)
    favorited: Mapped[int] = mapped_column(Integer, default=0)
    followed: Mapped[int] = mapped_column(Integer, default=0)
    commented: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(String(300), default="")
    judge_calls: Mapped[int] = mapped_column(Integer, default=0)


class Activity(Base):
    """AI 用账号做的一个动作，或者该做没做的原因（state=skipped）。"""

    __tablename__ = "activities"
    __table_args__ = (
        Index("ix_activities_ws_created", "workspace_id", "created_at"),
        Index("ix_activities_account_created", "account_id", "created_at"),
        UniqueConstraint("dedupe_key", name="uq_activities_dedupe"),
    )
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ID)
    account_id: Mapped[int] = mapped_column(ID)
    platform: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(12))                     # browse / like / favorite / follow / comment / reply / dm / publish
    state: Mapped[str] = mapped_column(String(16))                      # done / failed / uncertain / skipped / pending_review
    target: Mapped[dict | None] = mapped_column(JSON)
    text: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(String(200))
    artifact_id: Mapped[int | None] = mapped_column(ID)
    session_id: Mapped[int | None] = mapped_column(ID)
    job_id: Mapped[int | None] = mapped_column(ID)
    error: Mapped[str | None] = mapped_column(String(300))
    dedupe_key: Mapped[str | None] = mapped_column(String(120))         # 同一账号同一动作同一原因一天只记一条
    repeat: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = _now_col()
