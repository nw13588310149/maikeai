export type Role = 'user' | 'support' | 'admin'

export interface Me {
  id: number
  phone: string | null
  username: string | null
  nickname: string | null
  role: Role
}

export interface Paged<T> { total: number; items: T[] }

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
  enabled: boolean
  sort_order: number
  starts_at: string | null
  ends_at: string | null
  tier: number
  local_seats: number
  cloud_seats: number
  ai_units: number
  features: string[]
}

export type OrderKind = 'plan' | 'recharge' | 'addon'

export interface Order {
  order_no: string
  kind: OrderKind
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
  workspace_id: number | null
  meta?: { seats?: number; [k: string]: unknown } | null
  created_at: string
  paid_at: string | null
  closed_at: string | null
  transfer_code?: string | null
  claimed_paid_at?: string | null
}

export interface UserWorkspaceSummary {
  id: number
  name: string
  plan_name: string | null
  expire_at: string | null
  active?: boolean
}

export interface AdminUser {
  id: number
  phone: string | null
  username: string | null
  nickname: string | null
  role: Role
  status: number
  balance_cents: number
  commission_cents: number
  agent_level: number
  agent_rate_bp: number | null
  effective_rate_bp: number
  parent_id: number | null
  invite_code: string | null
  created_at: string
  last_login_at: string | null
  last_login_ip: string | null
  /** 工作区摘要（同时兼容嵌套对象和扁平字段） */
  workspace?: UserWorkspaceSummary | null
  workspace_id?: number | null
  workspace_name?: string | null
  plan_name?: string | null
  expire_at?: string | null
  subscription_active?: boolean
}

export interface WorkspaceRow {
  id: number
  name: string
  owner: { id: number; phone: string | null; nickname: string | null }
  plan_name: string | null
  tier: number | null
  expire_at: string | null
  active: boolean
  accounts: number
  runners_online: number
  ai_used: number
  ai_units: number
  status: number
  created_at: string
}

export interface WorkspaceSubscriptionInfo {
  plan_id?: number | null
  plan_code?: string | null
  plan_name: string | null
  tier: number
  expire_at: string | null
  active: boolean
  local_seats: number
  cloud_seats: number
  ai_units: number
  ai_used?: number
  seats_used?: { local: number; cloud: number }
}

export interface WorkspaceAccountItem {
  id: number
  platform: string
  runtime: 'local' | 'cloud'
  runner_id: number | null
  runner_name?: string | null
  label: string | null
  nickname: string | null
  platform_uid?: string | null
  state: string
  status_note?: string | null
  risk_code?: string | null
  last_action_at: string | null
  created_at?: string
}

export interface WorkspaceRunnerItem {
  id: number
  kind: 'local' | 'cloud'
  name: string
  os: string | null
  version: string | null
  hostname?: string | null
  online: boolean
  enabled?: boolean
  accounts?: number
  last_seen_at: string | null
}

export interface WorkspaceActionItem {
  id: number
  platform: string
  kind: 'reply' | 'comment' | 'dm' | string
  origin?: 'outreach' | 'followup' | string
  target_name: string | null
  text: string
  state: string
  error_code: string | null
  error: string | null
  sent_at: string | null
  created_at: string
}

export interface WorkspaceDetail {
  id: number
  name: string
  industry?: string | null
  status: number
  settings?: { active_start?: string; active_end?: string; default_mode?: string } | null
  risk_ack_version?: number | null
  risk_ack_at?: string | null
  risk_acked?: boolean
  owner: { id: number; phone: string | null; nickname: string | null }
  plan_name?: string | null
  tier?: number | null
  expire_at?: string | null
  active?: boolean
  ai_used?: number
  ai_units?: number
  local_seats?: number
  cloud_seats?: number
  subscription?: WorkspaceSubscriptionInfo | null
  created_at?: string | null
  accounts: WorkspaceAccountItem[]
  runners: WorkspaceRunnerItem[]
  actions: WorkspaceActionItem[]
}

export interface AdminRunner {
  id: number
  workspace_id: number | null
  workspace_name?: string | null
  kind: 'local' | 'cloud'
  name: string
  os: string | null
  version: string | null
  hostname?: string | null
  capacity: number
  accounts: number
  online: boolean
  enabled: boolean
  last_seen_at: string | null
  last_ip?: string | null
  state_note?: string | null
  created_at?: string
}

export interface AdminPlatformAccount {
  id: number
  workspace_id: number
  workspace_name?: string | null
  platform: string
  runtime: 'local' | 'cloud'
  runner_id: number | null
  runner_name?: string | null
  runner_online?: boolean
  label: string | null
  platform_uid: string | null
  nickname: string | null
  avatar_url?: string | null
  state: string
  status_note: string | null
  risk_code: string | null
  risk_at?: string | null
  mode?: 'review' | 'auto'
  used_today?: { reply?: number; comment?: number; dm?: number } | number | null
  sent_today?: number | null
  last_action_at: string | null
  created_at?: string
}

export interface AdminJob {
  id: number
  workspace_id: number | null
  workspace_name?: string | null
  account_id: number | null
  account_nickname?: string | null
  platform?: string | null
  runner_id: number | null
  runner_name?: string | null
  kind: string
  status: string
  priority?: number
  attempts: number
  max_attempts?: number
  payload?: unknown
  result?: unknown
  error_code: string | null
  error: string | null
  ref_type?: string | null
  ref_id?: number | null
  created_at: string
  leased_at?: string | null
  finished_at: string | null
}

export interface SelectorVersion {
  id: number
  platform: string
  version: number
  config: Record<string, string>
  enabled: boolean
  note: string | null
  created_by?: number | null
  created_at: string
}

export interface LlmConfigOut {
  base_url: string
  api_key_set: boolean
  api_key_hint: string | null
  model_score: string
  model_draft: string
  model_chat: string
  model_vision: string
  timeout: number
  enabled: boolean
}

export interface LlmTestOut {
  ok: boolean
  model: string | null
  latency_ms: number | null
  error: string | null
}

/** 生成工作台的一个型号（后台视角，含服务商型号名和调用方式） */
export type GenKind = 'image' | 'video'

export interface AdminGenModel {
  id: string
  name: string
  vendor: string
  kind: GenKind
  modes: string[]
  ratios: string[]
  resolutions: string[]
  seconds: number[]
  max_count: number
  max_refs: number
  units_each: number
  note: string
  enabled: boolean
  vendor_model: string
  api: GenKind
  /** 同类里默认选它（工作台、助手） */
  default?: boolean
}

export interface MediaConfigOut {
  base_url: string
  api_key_set: boolean
  api_key_hint: string
  ark_base_url: string
  ark_api_key_set: boolean
  ark_api_key_hint: string
  /** 火山方舟（doubao- 开头的型号）能不能用；关着时这些型号在工作台上选不了 */
  ark_enabled: boolean
  kdai_base_url: string
  kdai_api_key_set: boolean
  kdai_api_key_hint: string
  image_model: string
  image_size: string
  tts_model: string
  tts_voice: string
  video_model: string
  video_i2v_model: string
  video_resolution: string
  video_seconds: number
  enabled: boolean
  storage_mb: number
  video_clips_per_day: number
  models: AdminGenModel[]
  models_custom: boolean
  default_models: AdminGenModel[]
}

export type MediaTestKind = 'image' | 'video' | 'tts'

export interface MediaTestOut {
  ok: boolean
  model: string
  latency_ms: number
  error: string | null
}

export type HoldState = 'held' | 'settled' | 'refunded'

export interface GenHold {
  id: number
  state: HoldState
  units: number
  clips: number
  used_units: number | null
  used_clips: number | null
  created_at: string
  settled_at: string | null
}

export type GenStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface AdminGeneration {
  id: number
  workspace_id: number
  workspace_name: string | null
  user_id: number | null
  kind: GenKind
  mode: string
  model: string
  vendor_model: string | null
  status: GenStatus | string
  units: number
  count: number | null
  seconds: number | null
  error: string | null
  provider_task_id: string | null
  attempts: number
  created_at: string
  finished_at: string | null
  hold: GenHold | null
  stuck: boolean
}

export const GEN_STATUS: Record<string, { text: string; color: string }> = {
  queued: { text: '排队中', color: 'default' },
  running: { text: '生成中', color: 'processing' },
  done: { text: '已完成', color: 'green' },
  failed: { text: '失败', color: 'red' },
  cancelled: { text: '已取消', color: 'default' },
}

export const GEN_KIND_TEXT: Record<string, string> = { image: '图片', video: '视频' }

export const GEN_MODE_TEXT: Record<string, string> = {
  t2i: '文生图',
  i2i: '参考图生图',
  t2v: '文生视频',
  i2v: '图生视频',
  frames: '首尾帧',
}

export const HOLD_STATE: Record<HoldState, { text: string; color: string }> = {
  held: { text: '预扣中', color: 'orange' },
  settled: { text: '已结算', color: 'green' },
  refunded: { text: '已退回', color: 'blue' },
}

export function genStatusMeta(status: string | null | undefined): { text: string; color: string } {
  if (!status) return { text: '未知状态', color: 'default' }
  return GEN_STATUS[status] ?? { text: '未知状态', color: 'default' }
}

export interface AiUsageItem {
  workspace_id: number
  workspace_name: string
  units: number
  tokens_in: number
  tokens_out: number
  quota: number
}

export interface AiUsageOut {
  total: { units: number; tokens_in: number; tokens_out: number }
  items: AiUsageItem[]
}

export interface PlatformLimitItem {
  daily_reply: number
  daily_comment: number
  daily_dm: number
  min_gap_s: number
  max_gap_s: number
  read_per_hour: number
}

export interface LimitsSetting {
  platforms: Record<string, PlatformLimitItem>
  max: { daily_reply: number; daily_comment: number; daily_dm: number; min_gap_s: number }
  warmup: [number, number][]
  warmup_floor: number
}

export interface RiskWordsSetting {
  sensitive: string[]
  diversion: Record<string, string[]>
  max_len: { reply: number; comment: number; dm: number }
}

export interface RunnerReleaseSetting {
  windows_url: string
  version: string
  min_version: string
  notes: string
}

export const PLATFORM_LIST: { code: string; name: string }[] = [
  { code: 'xhs', name: '小红书' },
  { code: 'douyin', name: '抖音' },
  { code: 'kuaishou', name: '快手' },
  { code: 'weibo', name: '微博' },
  { code: 'tieba', name: '贴吧' },
  { code: 'zhihu', name: '知乎' },
  { code: 'bilibili', name: 'B站' },
  { code: 'fake', name: '假平台（测试）' },
]

export const PLATFORM_NAME: Record<string, string> = Object.fromEntries(
  PLATFORM_LIST.map((p) => [p.code, p.name]),
)

export const PLATFORM_ACCOUNT_STATE: Record<string, { text: string; color: string }> = {
  new: { text: '待登录', color: 'default' },
  login_pending: { text: '等待扫码', color: 'processing' },
  active: { text: '正常', color: 'green' },
  need_login: { text: '登录失效', color: 'orange' },
  paused: { text: '已暂停', color: 'default' },
  risk_paused: { text: '风控暂停', color: 'red' },
  removed: { text: '已移除', color: 'default' },
}

export const ERROR_CODE_TEXT: Record<string, string> = {
  need_login: '登录已失效',
  captcha: '触发验证码或滑块',
  rate_limited: '操作频繁被限流',
  account_restricted: '账号受限或封禁',
  target_gone: '内容或评论已删除',
  not_allowed: '对方关闭评论或私信',
  selector_broken: '页面结构变化（选择器失效）',
  timeout: '执行超时',
  network: '网络异常',
  browser_crashed: '浏览器异常退出',
  unsupported: '平台暂不支持该操作',
  cancelled: '任务已取消',
  internal: '执行端内部错误',
}

export const JOB_STATUS: Record<string, { text: string; color: string }> = {
  queued: { text: '排队中', color: 'default' },
  leased: { text: '执行中', color: 'processing' },
  done: { text: '已完成', color: 'green' },
  failed: { text: '失败', color: 'red' },
  uncertain: { text: '结果待确认', color: 'orange' },
  cancelled: { text: '已取消', color: 'default' },
  expired: { text: '已过期', color: 'volcano' },
}

export const JOB_KIND_TEXT: Record<string, string> = {
  login: '扫码登录',
  check_session: '检查登录态',
  search: '关键词搜索',
  fetch_comments: '采集评论',
  reply_comment: '回复评论',
  comment: '发布评论',
  send_dm: '发送私信',
  sync_inbox: '同步收件箱',
}

export const ACTION_STATE: Record<string, { text: string; color: string }> = {
  draft: { text: '草稿', color: 'default' },
  approved: { text: '待发送', color: 'blue' },
  queued: { text: '排队中', color: 'cyan' },
  sending: { text: '发送中', color: 'processing' },
  sent: { text: '已发出', color: 'green' },
  failed: { text: '发送失败', color: 'red' },
  uncertain: { text: '待人工核对', color: 'orange' },
  rejected: { text: '已驳回', color: 'default' },
  cancelled: { text: '已取消', color: 'default' },
}

export const ACTION_KIND_TEXT: Record<string, string> = {
  reply: '回复评论',
  comment: '一级评论',
  dm: '私信',
}

export const JOB_REF_TYPE_TEXT: Record<string, string> = {
  campaign: '获客任务',
  item: '采集内容',
  action: '触达动作',
  account: '平台账号',
}

export const LEDGER_KIND_TEXT: Record<string, string> = {
  recharge: '余额充值',
  order: '订单支付',
  refund: '订单退款',
  admin: '人工调账',
  cardkey: '卡密兑换',
  commission: '佣金转入',
  withdraw: '提现退回',
}

export function accountStateMeta(state: string | null | undefined): { text: string; color: string } {
  if (!state) return { text: '未知状态', color: 'default' }
  return PLATFORM_ACCOUNT_STATE[state] ?? { text: '未知状态', color: 'default' }
}

export function jobStatusMeta(status: string | null | undefined): { text: string; color: string } {
  if (!status) return { text: '未知状态', color: 'default' }
  return JOB_STATUS[status] ?? { text: '未知状态', color: 'default' }
}

export function actionStateMeta(state: string | null | undefined): { text: string; color: string } {
  if (!state) return { text: '未知状态', color: 'default' }
  return ACTION_STATE[state] ?? { text: '未知状态', color: 'default' }
}

export function errorCodeText(code: string | null | undefined): string {
  if (!code) return ''
  return ERROR_CODE_TEXT[code] ?? '运行异常'
}

export function jobKindText(kind: string | null | undefined): string {
  if (!kind) return '未知任务'
  return JOB_KIND_TEXT[kind] ?? '其他任务'
}

export function tierText(tier: number | null | undefined): string {
  if (tier == null) return '-'
  return tier === 0 ? '试用档' : `第 ${tier} 档`
}

export const ORDER_KIND: Record<string, { text: string; color: string }> = {
  plan: { text: '套餐订阅', color: 'blue' },
  recharge: { text: '余额充值', color: 'gold' },
  addon: { text: '云端位加购', color: 'purple' },
}

export const RUNTIME_TEXT: Record<string, string> = {
  local: '本地执行端',
  cloud: '云端节点',
}

export const CHANNEL: Record<string, string> = {
  alipay: '支付宝', alipayVibe: '支付宝次数包', wechat: '微信', wechatAppPay: '微信 App', shengpay: '盛付通', lakalapay: '拉卡拉', bank: '银行转账', qrpay: '收款码',
  balance: '余额', cardkey: '卡密', admin: '后台', mock: '模拟', invite: '邀请赠送',
}

export const ROLE: Record<Role, string> = { user: '普通用户', support: '客服', admin: '管理员' }

export const userName = (u: Pick<AdminUser, 'nickname' | 'phone' | 'username' | 'id'>) => u.nickname || u.phone || u.username || `用户${u.id}`
