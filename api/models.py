"""脉客星球 M0 数据模型。金额为分，时间为无时区 UTC。"""
from __future__ import annotations
from datetime import datetime
from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .core.db import Base, utcnow
ID = BigInteger().with_variant(Integer, 'sqlite')

def now_col(**kw):
    return mapped_column(DateTime, default=utcnow, nullable=False, **kw)

class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    username: Mapped[str | None] = mapped_column(String(40), unique=True)
    phone: Mapped[str | None] = mapped_column(String(20), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    nickname: Mapped[str | None] = mapped_column(String(60))
    role: Mapped[str] = mapped_column(String(16), default='user')
    status: Mapped[int] = mapped_column(SmallInteger, default=1)
    balance_cents: Mapped[int] = mapped_column(Integer, default=0)
    commission_cents: Mapped[int] = mapped_column(Integer, default=0)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), index=True)
    agent_level: Mapped[int] = mapped_column(SmallInteger, default=0)
    agent_rate_bp: Mapped[int | None] = mapped_column(Integer)
    invite_code: Mapped[str | None] = mapped_column(String(16), unique=True)
    # 注册来源（第一次进站时记下的 utm、来源网址、落地页），见 api/growth/service.py
    signup_source: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = now_col()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_login_ip: Mapped[str | None] = mapped_column(String(45))

class FunnelEvent(Base):
    """首页漏斗事件：打开、开始聊、拿到定位卡、存定位卡图片、注册。每个访客每种事件每天只记一次。"""
    __tablename__ = 'funnel_events'
    __table_args__ = (UniqueConstraint('day', 'visitor_id', 'event', name='uq_funnel_once'), Index('ix_funnel_day_event', 'day', 'event'))
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    day: Mapped[str] = mapped_column(String(10))                 # 北京时间日期
    visitor_id: Mapped[str] = mapped_column(String(40))
    event: Mapped[str] = mapped_column(String(16))
    user_id: Mapped[int | None] = mapped_column(ID)
    path: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[str | None] = mapped_column(String(60))       # 归类后的来源，比如 utm:xhs、ref:baidu.com、direct
    created_at: Mapped[datetime] = now_col()

class UserSession(Base):
    __tablename__ = 'user_sessions'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    device_id: Mapped[str | None] = mapped_column(String(64))
    device_name: Mapped[str | None] = mapped_column(String(80))
    platform: Mapped[str | None] = mapped_column(String(40))
    user_agent: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = now_col()
    last_seen_at: Mapped[datetime] = now_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoke_reason: Mapped[str | None] = mapped_column(String(40))

class Captcha(Base):
    __tablename__ = 'captchas'
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    answer_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)

class Plan(Base):
    __tablename__ = 'plans'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    days: Mapped[int] = mapped_column(Integer)
    price_cents: Mapped[int] = mapped_column(Integer)
    original_cents: Mapped[int | None] = mapped_column(Integer)
    badge: Mapped[str | None] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(String(200))
    limit_per_user: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime)
    tier: Mapped[int] = mapped_column(Integer, default=0)
    local_seats: Mapped[int] = mapped_column(Integer, default=0)
    cloud_seats: Mapped[int] = mapped_column(Integer, default=0)
    ai_units: Mapped[int] = mapped_column(Integer, default=0)
    features: Mapped[list] = mapped_column(JSON, default=list)

class RechargePackage(Base):
    __tablename__ = 'recharge_packages'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    bonus_cents: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

class Workspace(Base):
    __tablename__ = 'workspaces'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    industry: Mapped[str | None] = mapped_column(String(40))
    settings: Mapped[dict] = mapped_column(JSON, default=lambda: {'active_start': '09:00', 'active_end': '22:30', 'default_mode': 'review'})
    status: Mapped[int] = mapped_column(SmallInteger, default=1)
    risk_ack_version: Mapped[int | None] = mapped_column(Integer)
    risk_ack_at: Mapped[datetime | None] = mapped_column(DateTime)
    automation_paused_at: Mapped[datetime | None] = mapped_column(DateTime)   # 总开关：不为空时只停 AI 的自动动作，发布照常
    created_at: Mapped[datetime] = now_col()

class WorkspaceSubscription(Base):
    __tablename__ = 'workspace_subscriptions'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey('workspaces.id', ondelete='CASCADE'), unique=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey('plans.id'))
    tier: Mapped[int] = mapped_column(Integer)
    local_seats: Mapped[int] = mapped_column(Integer)
    cloud_seats: Mapped[int] = mapped_column(Integer)
    ai_units: Mapped[int] = mapped_column(Integer)
    expire_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    remind_stage: Mapped[int] = mapped_column(SmallInteger, default=0)
    trial_used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = now_col()
    updated_at: Mapped[datetime] = now_col(onupdate=utcnow)

class SeatAddon(Base):
    __tablename__ = 'seat_addons'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey('workspaces.id'), index=True)
    kind: Mapped[str] = mapped_column(String(16), default='cloud')
    seats: Mapped[int] = mapped_column(Integer)
    expire_at: Mapped[datetime] = mapped_column(DateTime)
    order_id: Mapped[int | None] = mapped_column(ForeignKey('orders.id'))
    created_at: Mapped[datetime] = now_col()

class Order(Base):
    __tablename__ = 'orders'
    __table_args__ = (Index('ix_orders_status_created', 'status', 'created_at'),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(String(40), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    workspace_id: Mapped[int | None] = mapped_column(ForeignKey('workspaces.id'), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(80))
    plan_id: Mapped[int | None] = mapped_column(ForeignKey('plans.id'))
    days: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[dict | None] = mapped_column(JSON)
    amount_cents: Mapped[int] = mapped_column(Integer)
    bonus_cents: Mapped[int] = mapped_column(Integer, default=0)
    paid_cents: Mapped[int] = mapped_column(Integer, default=0)
    refunded_cents: Mapped[int] = mapped_column(Integer, default=0)
    pay_channel: Mapped[str | None] = mapped_column(String(20))
    pay_method: Mapped[str | None] = mapped_column(String(24))
    merchant_id: Mapped[int | None] = mapped_column(ForeignKey('merchants.id'))
    scene: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[int] = mapped_column(SmallInteger, default=0)
    channel_trade_no: Mapped[str | None] = mapped_column(String(80))
    pay_action: Mapped[str | None] = mapped_column(Text)
    transfer_code: Mapped[str | None] = mapped_column(String(12), index=True)
    claimed_paid_at: Mapped[datetime | None] = mapped_column(DateTime)
    amount_mismatch: Mapped[bool] = mapped_column(Boolean, default=False)
    client_ip: Mapped[str | None] = mapped_column(String(45))
    remark: Mapped[str | None] = mapped_column(String(255))
    expire_at: Mapped[datetime] = mapped_column(DateTime)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_query_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = now_col()

class PayNotify(Base):
    __tablename__ = 'pay_notifies'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(20))
    merchant_id: Mapped[int | None] = mapped_column(Integer)
    order_no: Mapped[str | None] = mapped_column(String(40), index=True)
    raw_body: Mapped[str | None] = mapped_column(Text)
    headers: Mapped[str | None] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    handled: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(String(255))
    received_at: Mapped[datetime] = now_col()

class Refund(Base):
    __tablename__ = 'refunds'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    refund_no: Mapped[str] = mapped_column(String(40), unique=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(200))
    to_balance: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[int] = mapped_column(SmallInteger, default=0)
    channel_refund_no: Mapped[str | None] = mapped_column(String(80))
    error: Mapped[str | None] = mapped_column(String(255))
    admin_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = now_col()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

class Merchant(Base):
    __tablename__ = 'merchants'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(60))
    config_enc: Mapped[str] = mapped_column(Text)
    public_hint: Mapped[str | None] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    sandbox: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    time_start: Mapped[str | None] = mapped_column(String(5))
    time_end: Mapped[str | None] = mapped_column(String(5))
    min_cents: Mapped[int] = mapped_column(Integer, default=0)
    max_cents: Mapped[int] = mapped_column(Integer, default=0)
    methods: Mapped[str | None] = mapped_column(String(200))
    remark: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = now_col()
    updated_at: Mapped[datetime] = now_col(onupdate=utcnow)

class WalletLedger(Base):
    __tablename__ = 'wallet_ledger'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    delta_cents: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    idem_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    ref: Mapped[str | None] = mapped_column(String(60))
    remark: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = now_col()

class CardKey(Base):
    __tablename__ = 'card_keys'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    kind: Mapped[str] = mapped_column(String(10))
    plan_id: Mapped[int | None] = mapped_column(ForeignKey('plans.id'))
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)
    batch_no: Mapped[str] = mapped_column(String(40), index=True)
    used_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'))
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    expire_at: Mapped[datetime | None] = mapped_column(DateTime)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = now_col()

class AgentRate(Base):
    __tablename__ = 'agent_rates'
    level: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    rate_bp: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(20))

class Commission(Base):
    __tablename__ = 'commissions'
    __table_args__ = (UniqueConstraint('order_id', 'agent_id', name='uq_commission_order_agent'),)
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    from_user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), index=True)
    level: Mapped[int] = mapped_column(SmallInteger)
    rate_bp: Mapped[int] = mapped_column(Integer)
    base_cents: Mapped[int] = mapped_column(Integer)
    amount_cents: Mapped[int] = mapped_column(Integer)
    status: Mapped[int] = mapped_column(SmallInteger, default=1)
    settle_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = now_col()

class Withdrawal(Base):
    __tablename__ = 'withdrawals'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    amount_cents: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(16), default='alipay')
    account: Mapped[str] = mapped_column(String(120))
    real_name: Mapped[str] = mapped_column(String(60))
    status: Mapped[int] = mapped_column(SmallInteger, default=0)
    admin_id: Mapped[int | None] = mapped_column(Integer)
    remark: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = now_col()
    handled_at: Mapped[datetime | None] = mapped_column(DateTime)

class SiteSetting(Base):
    __tablename__ = 'site_settings'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = now_col(onupdate=utcnow)

class Message(Base):
    __tablename__ = 'messages'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(80))
    body: Mapped[str] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(200))
    dedupe_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = now_col()

class AuditLog(Base):
    __tablename__ = 'audit_logs'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    actor_id: Mapped[int | None] = mapped_column(Integer, index=True)
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str | None] = mapped_column(String(80))
    detail: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = now_col(index=True)

class CronLock(Base):
    __tablename__ = 'cron_locks'
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner: Mapped[str] = mapped_column(String(80))
    expires_at: Mapped[datetime] = mapped_column(DateTime)

class CronLog(Base):
    __tablename__ = 'cron_logs'
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True)
    job: Mapped[str] = mapped_column(String(40), index=True)
    ok: Mapped[bool] = mapped_column(Boolean)
    rows: Mapped[int] = mapped_column(Integer, default=0)
    detail: Mapped[str | None] = mapped_column(Text)
    cost_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = now_col()


# 营销域模型通过固定入口注册到同一份元数据。
from .mk import models as _mk_models  # noqa: E402,F401

# 运营工作台（对话与工作流、内容与素材）的模型同样通过固定入口注册。
from .content import models as _content_models  # noqa: E402,F401
from .flow import models as _flow_models  # noqa: E402,F401
