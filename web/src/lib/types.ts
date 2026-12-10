import type { GrantCaps, Grants, Routine } from './automation'
import type { AssetRef } from './studio'

// ───────── 用户与站点 ─────────

export interface User {
  id: number
  phone: string | null
  username: string | null
  nickname: string | null
  role: 'user' | 'support' | 'admin'
  balance_cents: number
  commission_cents: number
  agent_level: number
  invite_code: string | null
  has_parent: boolean
  created_at?: string
  stats?: { unread_messages?: number; unread?: number }
}

export interface SiteInfo {
  brand: { name: string; slogan: string; logo_text: string }
  contact: { wechat: string; qq: string; hours: string; note: string; shop_url?: string }
  announcement: { enabled: boolean; text: string }
  register: { enabled: boolean; require_invite: boolean; captcha: boolean; trial_days?: number; invite_gift_days?: number }
  faq: { q: string; a: string }[]
  features: { icon: string; title: string; desc: string }[]
  agreements: { user: string; privacy: string }
  risk?: { require_ack: boolean; notice: string; version: number }
  version?: string
}

export interface Paged<T> {
  total: number
  page?: number
  items: T[]
}

// ───────── 工作区、订阅与用量 ─────────

export type OutreachMode = 'review' | 'auto'

export interface WorkspaceSettings {
  active_start: string
  active_end: string
  default_mode: OutreachMode
}

export interface WorkspaceSubscription {
  plan_code: string | null
  plan_name: string | null
  tier: number
  expire_at: string | null
  active: boolean
  local_seats: number
  cloud_seats: number
  ai_units: number
  ai_used: number
  seats_used: { local: number; cloud: number }
}

export interface WorkspaceOnboarding {
  runner: boolean
  account: boolean
  product: boolean
  campaign: boolean
}

export interface Workspace {
  id: number
  name: string
  industry: string | null
  settings: WorkspaceSettings
  risk_acked: boolean
  subscription: WorkspaceSubscription | null
  onboarding: WorkspaceOnboarding
  assistant_phase?: 'interview' | 'card' | 'building' | 'ready'
}

/** 后四项是契约第 28.4 节新增的：浏览、点赞、收藏、关注 */
export type PlatformCapability = 'search' | 'comments' | 'reply' | 'comment' | 'dm' | 'inbox' | 'publish' | 'browse' | 'like' | 'favorite' | 'follow'

export interface PlatformLimits {
  daily_reply: number
  daily_comment: number
  daily_dm: number
  daily_publish?: number
  min_gap_s: number
  max_gap_s?: number
  read_per_hour?: number
}

export interface PlatformInfo {
  code: string
  name: string
  enabled: boolean
  capabilities: PlatformCapability[]
  defaults: PlatformLimits
  max: PlatformLimits
  note: string | null
}

export interface Overview {
  today: {
    leads: number
    qualified: number
    drafts_pending: number
    sent: number
    uncertain: number
    failed: number
    replies: number
  }
  accounts: {
    total: number
    active: number
    need_login: number
    risk_paused: number
  }
  runners: {
    total: number
    online: number
  }
  trend: { day: string; leads: number; sent: number; replies: number }[]
}

export interface UsageSummary {
  ai: { quota: number; used: number; period: string }
  daily: { day: string; reply: number; comment: number; dm: number; leads: number }[]
}

// ───────── 执行端 ─────────

export interface Runner {
  id: number
  kind: 'local' | 'cloud'
  name: string
  os: string | null
  version: string | null
  hostname: string | null
  online: boolean
  last_seen_at: string | null
  accounts: number
}

export interface RunnerPairCode {
  code: string
  expires_at: string
  server_url: string
}

export interface RunnerMacDownload {
  arch: 'arm64' | 'x64' | string
  url: string
  size?: number | null
  sha256?: string | null
}

export interface RunnerDownload {
  windows_url: string
  version: string
  notes: string
  /** Apple 芯片是 arm64，Intel 是 x64。没有 Mac 包时是空数组。 */
  mac?: RunnerMacDownload[]
}

// ───────── 平台账号 ─────────

export type AccountState =
  | 'new'
  | 'login_pending'
  | 'active'
  | 'need_login'
  | 'paused'
  | 'risk_paused'
  | 'removed'

export type ErrorCode =
  | 'need_login'
  | 'captcha'
  | 'rate_limited'
  | 'account_restricted'
  | 'target_gone'
  | 'not_allowed'
  | 'selector_broken'
  | 'timeout'
  | 'network'
  | 'browser_crashed'
  | 'unsupported'
  | 'cancelled'
  | 'internal'

export interface AccountCaps {
  reply: number
  comment: number
  dm: number
  publish?: number
}

/**
 * 账号用途（契约第 30.1 节）：运营号 publish 发内容；获客号 acquire 去评论区找出潜在客户；
 * 养号 nurture 去和潜在客户互动（进主页、点赞、评论）；both 都做。
 */
export type AccountPurpose = 'publish' | 'acquire' | 'nurture' | 'both'

/** 登录面：creator 是创作者中心（发内容用），web 是普通用户页（找客户、互动用） */
export type LoginSurface = 'creator' | 'web'

/** 账号现在正在跑的任务 */
export interface AccountJob {
  id: number
  kind: string
  since: string | null
  /** 执行端碰到平台验证，停在当前页面等人在浏览器窗口里处理；没有就是没在等。doing 是在做什么（搜索、读评论、回复评论…） */
  /** wait_s：脉客助手会等多少秒；老版本不报，按默认算 */
  verify?: { reason: string; since: string | null; doing?: string; wait_s?: number | null } | null
}

export interface Account {
  id: number
  platform: string
  runtime: 'local' | 'cloud'
  runner_id: number | null
  runner_name: string | null
  runner_online: boolean
  label: string | null
  /** 旧后端没有这个字段，按「都做」算 */
  purpose?: AccountPurpose
  platform_uid: string | null
  nickname: string | null
  avatar_url: string | null
  state: AccountState
  status_note: string | null
  risk_code: string | null
  mode: OutreachMode
  limits: PlatformLimits
  limits_custom: Partial<PlatformLimits> | null
  caps_today: AccountCaps
  used_today: AccountCaps
  /** 刚被平台拦过的减量期到什么时候（契约第 32 节）；不在减量期为 null，老后端没有这个字段 */
  risk_cooldown_until?: string | null
  next_action_at: string | null
  last_action_at: string | null
  created_at: string
  // 契约第 28.1 节新增，旧后端还没有，所以可选
  /** 按动作的 AI 授权；平台不支持的动作不出现 */
  grants?: Grants
  /** 日常互动的设置 */
  routine?: Routine
  /** 每个动作每天的上限和默认值，来自平台设置 */
  grant_caps?: GrantCaps
  /** 这个账号在平台上的主页地址（契约第 28.4 节）；读不到就是 null，有值才显示「在平台上打开」 */
  profile_url?: string | null
  // 契约第 30 节新增，旧后端没有
  /** 按用途要登录哪几个面 */
  surfaces?: LoginSurface[]
  /** 现在正在做的事；没在做事是 null */
  current_job?: AccountJob | null
  /** 商家点了「显示浏览器窗口」 */
  show_window?: boolean
  /** 商家点了「关闭声音」 */
  mute_audio?: boolean
}

/** 实时查看里的一句话（契约第 30.3 节） */
export interface LiveEvent {
  id: number
  job_id: number | null
  kind: string | null
  level: 'info' | 'warn' | 'error'
  text: string
  at: string
}

/** `GET /accounts/{id}/live` */
export interface AccountLive {
  account_id: number
  runner_online: boolean
  job: AccountJob | null
  events: LiveEvent[]
  last_id: number
  /** 最近一张页面画面；fresh 为 false 表示已经是半分钟以前的了 */
  frame: { at: string; fresh: boolean } | null
  show_window: boolean
  /** 这个账号的浏览器是否关掉声音 */
  mute_audio: boolean
}

/** 扫码登录走到哪一步（契约第 28.3 节） */
export type LoginStage = 'opening' | 'qr' | 'scanned' | 'done' | 'failed'

/** 脉客助手回传的二维码。`image` 是图片地址或 data URL，刷新时跟着换；`surface` 是这次扫的是哪个面 */
export interface LoginQr {
  image: string
  surface: 'creator' | 'web'
  expires_at: string
}

export interface AccountLoginJob {
  job_id: number
  status: 'queued' | 'leased' | 'done' | 'failed' | 'uncertain' | 'cancelled' | 'expired'
  error_code: string | null
  error: string | null
  remote_session_id?: string | null
  // 契约第 28.3 节新增，旧后端没有
  stage?: LoginStage
  /** 回传不了二维码时为 null，界面退回「到那台电脑上扫码」的说法 */
  qr?: LoginQr | null
  /** 脉客助手给商家的一句话（比如「点登录框右上角的小图标切到扫码」「平台要求再验证一次」）。只在任务进行中给，旧后端没有 */
  hint?: string | null
}

export interface AccountDetail extends Account {
  login: AccountLoginJob | null
}

// ───────── 产品档案 ─────────

export interface ProductFaq {
  q: string
  a: string
}

export interface Product {
  id: number
  name: string
  summary: string
  selling_points: string
  audience: string
  intent_signals: string
  exclude_signals: string
  faq: ProductFaq[]
  banned_words: string[]
  tone: string
  cta: string
  archived: boolean
  created_at: string
  updated_at: string
}

export interface ProductAiDraft {
  selling_points: string
  audience: string
  intent_signals: string
  exclude_signals: string
  cta: string
}

// ───────── 获客任务 ─────────

export type CampaignStatus = 'draft' | 'active' | 'paused' | 'archived'
export type CampaignTarget = 'comment' | 'post'
export type CampaignActionKind = 'reply' | 'dm'

export interface CampaignStats {
  items: number
  leads: number
  qualified: number
  contacted: number
  replied: number
}

export interface Campaign {
  id: number
  name: string
  status: CampaignStatus
  product_id: number
  product_name: string
  platforms: string[]
  keywords: string[]
  account_ids: number[]
  targets: CampaignTarget[]
  actions: CampaignActionKind[]
  min_score: number
  auto_draft: boolean
  scan_interval_min: number
  /** 1–1000 */
  max_items: number
  /** 0 = 读完全部，否则 1–1000 */
  max_comments: number
  /** 0 = 不限，否则 1–365 */
  comment_max_age_days: number
  daily_lead_cap: number
  last_scan_at: string | null
  next_scan_at: string | null
  stats: CampaignStats
  created_at: string
}

// ───────── 线索 ─────────

export type LeadStatus =
  | 'new'
  | 'qualified'
  | 'unqualified'
  | 'drafted'
  | 'queued'
  | 'contacted'
  | 'replied'
  | 'won'
  | 'lost'
  | 'ignored'
  | 'duplicate'

export type LeadIntent = 'high' | 'medium' | 'low' | 'none'

export interface LeadItemRef {
  id: number
  title: string
  url: string
  author_name: string | null
}

export interface LeadActionSummary {
  id: number
  kind: ActionKind
  state: ActionState
  text: string
}

/** 养号去互动走到哪一步（契约第 30.2 节）：正在进主页 / 正在点赞评论 / 互动完了 / 跳过了 */
export type NurtureState = 'visiting' | 'engaging' | 'done' | 'skipped'

export interface LeadNurture {
  state: NurtureState
  /** 做了什么，或者为什么跳过 */
  note: string | null
  at: string | null
  account: { id: number; nickname: string | null; platform: string } | null
}

/** `GET /leads/pipeline`：找客户到互动这一圈各有多少人 */
export interface LeadPipeline {
  found: number
  prospects: number
  waiting: number
  visiting: number
  engaging: number
  done: number
  skipped: number
}

export interface Lead {
  id: number
  campaign_id: number
  campaign_name: string
  platform: string
  source: 'comment' | 'post'
  platform_uid: string
  nickname: string
  avatar_url: string | null
  content: string
  content_at: string | null
  like_count: number
  ip_location: string | null
  score: number | null
  intent: LeadIntent | null
  reason: string | null
  tags: string[]
  status: LeadStatus
  item: LeadItemRef | null
  action: LeadActionSummary | null
  created_at: string
  // 契约第 30.2 节新增，旧后端没有
  /** 评论里命中了哪几个筛选词 */
  matched?: string[] | null
  /** 养号那边的进度；还没安排是 null */
  nurture?: LeadNurture | null
}

export interface LeadDetail extends Lead {
  actions: OutreachAction[]
  conversation_id: number | null
}

// ───────── 审核与触达动作 ─────────

export type ActionKind = 'reply' | 'comment' | 'dm'
export type ActionOrigin = 'outreach' | 'followup'
export type ActionState =
  | 'draft'
  | 'approved'
  | 'queued'
  | 'sending'
  | 'sent'
  | 'failed'
  | 'uncertain'
  | 'rejected'
  | 'cancelled'

export interface TextCheckHit {
  word: string
  kind: 'banned' | 'sensitive' | 'diversion' | 'contact' | 'own_link' | 'length' | string
  level: 'block' | 'warn'
}

export interface TextCheck {
  ok: boolean
  hits: TextCheckHit[]
}

export interface OutreachAction {
  id: number
  kind: ActionKind
  origin: ActionOrigin
  platform: string
  state: ActionState
  text: string
  /** 评论/回复附图的素材 id；私信为空 */
  image_ids?: number[]
  /** 附图详情（素材库 AssetRef），方便预览 */
  images?: AssetRef[]
  check: TextCheck | null
  edited: boolean
  account: { id: number; nickname: string | null; platform: string }
  lead: {
    id: number
    nickname: string
    content: string
    score: number | null
    item_title: string | null
    item_url: string | null
  } | null
  target_name: string | null
  /** 浏览时起草的评论（契约第 28.4 节）：没有客人，只有要评论的那条内容和作者；reason 是 AI 为什么想评论 */
  target?: { title: string; author: string; url: string; reason: string | null } | null
  error_code: string | null
  error: string | null
  /** 已批准但先留着不发的原因（契约第 31.2 节）：time_range = 它回的评论不在互动时间范围里；老后端没有这个字段 */
  held?: 'time_range' | null
  artifact_id: number | null
  approved_at: string | null
  sent_at: string | null
  created_at: string
}

export interface BatchResult {
  ok: number
  failed: { id: number; message: string }[]
}

// ───────── 黑名单 ─────────

export interface BlacklistEntry {
  id: number
  platform: string | null
  platform_uid: string | null
  keyword: string | null
  note: string | null
  created_at: string
}

// ───────── 套餐、订单、钱包、消息与设备 ─────────

export interface Plan {
  id: number
  code: string
  name: string
  days: number
  price_cents: number
  original_cents: number | null
  badge: string | null
  description: string | null
  limit_per_user: number
  per_day_cents: number
  tier: number
  local_seats: number
  cloud_seats: number
  ai_units: number
  features: string[]
  limit_reached?: boolean
  starts_at?: string | null
  ends_at?: string | null
}

export interface PayAction {
  type: 'qrcode' | 'redirect' | 'form' | 'jsapi' | 'app' | 'offline' | 'manual_qr' | 'guide' | 'mock' | 'paid'
  code?: string
  url?: string
  html?: string
  params?: Record<string, string>
  info?: Record<string, string>
  message?: string
  method?: string
}

export interface Order {
  order_no: string
  kind: 'plan' | 'recharge' | 'addon'
  title: string
  amount_cents: number
  bonus_cents: number
  paid_cents: number
  refunded_cents: number
  status: 0 | 1 | 2 | 3 | 4
  status_text: string
  pay_channel: string | null
  pay_method: string | null
  days: number
  workspace_id?: number | null
  meta?: Record<string, unknown> | null
  created_at: string
  paid_at: string | null
  expire_at: string
  closed_at: string | null
  pay_action?: PayAction
  transfer_code?: string | null
  claimed_paid_at?: string | null
}

export interface PayOption {
  type: 'alipay' | 'wechat' | 'bank' | 'balance'
  name: string
  available: boolean
  reason?: string
  guide?: string
  mock?: boolean
  manual?: boolean
  balance_cents?: number
}

export interface LedgerItem {
  id: number
  delta_cents: number
  balance_after: number
  kind: string
  ref: string | null
  remark: string | null
  created_at: string
}

export interface Message {
  id: number
  kind: string
  title: string
  body: string
  link: string | null
  read: boolean
  created_at: string
}

export interface DeviceSession {
  id: number
  device_name: string | null
  platform: string | null
  ip: string | null
  created_at: string
  last_seen_at: string | null
  current: boolean
}

/** `GET /runners/download` 在契约 24.6 里多了安装包大小和校验值。 */
export interface RunnerDownloadFile extends RunnerDownload {
  size?: number | null
  sha256?: string | null
}
