/** 运营工作台的接口类型（docs/契约.md 第 15 节，第 25–27 节的增补）。 */

import type { DefinitionFlows, RoleFlow } from './flowNodes'
import type { TextCheck } from './types'

// ───────── 助手与对话 ─────────

export type AssistantPhase = 'interview' | 'card' | 'building' | 'ready'

export interface BrandPillar {
  name: string
  why: string
  examples: string[]
}

export interface BrandCard {
  tagline: string
  positioning: string
  audience_portrait: string[]
  pillars: BrandPillar[]
  tone_words: string[]
  hooks: string[]
}

export interface Profile {
  brand_name: string
  industry: string
  offering: string
  audience: string
  selling_points: string
  tone: string
  goal: string
  platforms: string[]
  region: string
  card: BrandCard | null
  updated_at: string | null
}

export type ChatCard =
  | { type: 'brand_card' }
  | { type: 'team'; revision: number }
  | { type: 'gift'; content_ids: number[]; topic_count: number }
  | { type: 'change'; revision: number | null; summary: string; rejected: string[] }
  | { type: 'content'; content_id: number }
  | { type: 'checklist' }
  | { type: 'report'; day: string }
  // 第 25.2 节：对话里建的生成任务，界面按 generation_id 取进度和结果
  | { type: 'generation'; generation_id: number }

/**
 * 一条消息（契约第 25.2 节）。`text` 是 Markdown。
 * 后四个字段是这一轮新加的，旧数据和旧后端没有，所以都是可选的，用的时候按「没有 = 空」处理。
 */
export interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  text: string
  cards: ChatCard[]
  /** 这条消息带的素材（用户发消息时附的图，最多 4 个） */
  attachments?: AssetRef[]
  /** 这一轮真实执行过的步骤，落库保存 */
  steps?: StreamStep[]
  /** 这一轮之后建议的下一句话，最多 3 条 */
  suggestions?: string[]
  /** 用户中途停止了生成，text 是停下时已经写出的部分 */
  stopped?: boolean
  created_at: string
}

/** 一条对话（契约第 25.2 节）。主对话 is_main=true，就是原来那一条会话；id 即 AssistantState.session_id。 */
export interface Thread {
  id: number
  title: string
  is_main: boolean
  phase: AssistantPhase
  last_text: string
  updated_at: string
}

export interface ChecklistStep {
  key: 'profile' | 'team' | 'account' | 'approve' | 'publish'
  label: string
  done: boolean
  cta_label: string
  cta_path: string
}

export interface Checklist {
  steps: ChecklistStep[]
  done: number
  total: number
  first_published: FirstPublished | null
}

export interface FirstPublished {
  publication_id: number
  content_id: number
  title: string
  platform: string
  account_nickname: string | null
  published_at: string | null
  url: string | null
  artifact_id: number | null
}

export interface GiftState {
  state: 'none' | 'running' | 'done'
  content_ids: number[]
  topic_count: number
}

export interface AssistantState {
  session_id: number
  phase: AssistantPhase
  messages: ChatMessage[]
  profile: Profile | null
  workflow: Workflow | null
  checklist: Checklist | null
  gift: GiftState | null
}

export type StepState = 'running' | 'done' | 'failed'

export interface StreamStep {
  key: string
  label: string
  state: StepState
}

// ───────── 团队与工作流 ─────────

export type ContentFormat = 'image_text' | 'mix_cut' | 'ai_video'
export type UseAssets = 'prefer_upload' | 'ai_only' | 'upload_only'

export interface PlanStage {
  type: 'plan'
  topics_per_week: number
  pillars: string[]
}

export interface CreateStage {
  type: 'create'
  formats: ContentFormat[]
  use_assets: UseAssets
  images_per_post: number
  video_seconds: number
  voice: string
  ai_video_per_week: number
}

export interface ReviewStage {
  type: 'review'
  mode: 'manual' | 'auto'
}

export interface PublishStage {
  type: 'publish'
  account_ids: number[]
  slots: string[]
  per_day: number
}

export interface EngageStage {
  type: 'engage'
  enabled: boolean
  keywords: string[]
  /** 对标账号的主页链接；旧后端没有这一项 */
  benchmarks?: Benchmark[]
  actions: ('reply' | 'dm')[]
  min_score: number
  campaign_id: number | null
  // 契约第 30.2 节新增，旧后端没有这几项
  /** 评论里出现这些词才算潜在客户；空着就不按词筛 */
  comment_keywords?: string[]
  /** 每条作品最多读多少条评论：20–1000；0 = 一页页翻到底，读完全部 */
  max_comments?: number
  /** 每个搜索词、每个对标账号每轮取几条内容，1–1000；旧后端没有这一项 */
  max_items?: number
  /** 只读最近几天的评论，1–365；0 = 不限；旧后端没有这一项 */
  comment_max_age_days?: number
  /** 关键词筛完以后要不要再让 AI 筛一遍 */
  ai_filter?: boolean
  /** 获客号要不要自己回复评论 */
  scout_reply?: boolean
  /** 获客回复结尾固定接上的引导话；空 = 用默认的 */
  reply_cta?: string
  /** 获客回复默认附图（素材 id）；null = 不附图 */
  reply_image_id?: number | null
  /** 潜在客户要不要交给养号去互动 */
  nurture_enabled?: boolean
  /** 养号做哪几样 */
  nurture_actions?: NurtureAction[]
  /** 评论回复与养号互动的时间范围：'' 不限 / today / week / month / year / custom */
  engage_time_range?: '' | 'today' | 'week' | 'month' | 'year' | 'custom'
  /** 自定义互动时间段开始日期 YYYY-MM-DD */
  engage_date_from?: string
  /** 自定义互动时间段结束日期 YYYY-MM-DD */
  engage_date_to?: string
  /** 获客回复先回哪些：newest 评论越新越先回（默认）/ score 意向分越高越先回 / oldest 先找到的先回 */
  engage_order?: 'newest' | 'score' | 'oldest'
}

export type NurtureAction = 'like' | 'comment' | 'follow'

/** 对标账号：同行或同类账号的主页，platform 由后端按链接认出来 */
export interface Benchmark {
  platform?: 'xhs' | 'douyin'
  url: string
  name: string
}

/** 主页链接属于哪个平台；认不出返回 null。和后端 flow/engage.py 的 platform_of 一致，短链也算。 */
export function benchmarkPlatform(url: string): 'xhs' | 'douyin' | null {
  let host = ''
  try {
    const u = new URL(url.trim())
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null
    host = u.hostname.toLowerCase()
  } catch {
    return null
  }
  const under = (d: string) => host === d || host.endsWith(`.${d}`)
  if (under('xiaohongshu.com') || under('xhslink.com')) return 'xhs'
  if (under('douyin.com') || under('iesdouyin.com')) return 'douyin'
  return null
}

export type Stage = PlanStage | CreateStage | ReviewStage | PublishStage | EngageStage

/**
 * 商家自己加的员工在工作流定义里的存法（契约第 26.3 节）。id 形如 `s_ab12`；
 * `after` 是它排在谁后面：固定岗位的 key，或另一个自己加的员工的 id。
 */
export interface StaffDef {
  id: string
  name: string
  duty: string
  enabled: boolean
  after: string
}

/** `GET /team` 里的自己加的员工：定义加上当前状态。 */
export interface Staff extends StaffDef {
  state: 'working' | 'idle' | 'off'
  status_line: string
}

/** 最多能加几个员工；名字和职责的字数上限（契约第 26.3 节） */
export const MAX_STAFF = 6
export const STAFF_NAME_MAX = 12
export const STAFF_DUTY_MAX = 100

export interface WorkflowDefinition {
  version: number
  stages: Stage[]
  /** 各岗位（以及自己加的员工）的自定义节点；缺省等于没有（契约第 26.2、26.3 节） */
  flows?: DefinitionFlows
  /** 自己加的员工；缺省等于没有（契约第 26.3 节） */
  staff?: StaffDef[]
}

export interface Workflow {
  id: number
  status: 'active' | 'paused'
  revision: number
  definition: WorkflowDefinition
  updated_at: string
}

export interface Op {
  op: 'set' | 'add' | 'remove'
  path: string
  value: unknown
}

export interface Revision {
  revision: number
  summary: string
  source: 'system' | 'ai' | 'user' | 'undo'
  ops: Op[]
  created_at: string
}

export type RoleKey = 'planner' | 'creator' | 'reviewer' | 'publisher' | 'engager'
export type RoleState = 'working' | 'idle' | 'waiting' | 'blocked' | 'off'

export interface Role {
  key: RoleKey
  name: string
  state: RoleState
  status_line: string
  today: { label: string; value: number | string }[]
  next: { label: string; at: string | null } | null
  blocker: { text: string; cta_label: string; cta_path: string } | null
  config: Record<string, unknown>
}

export interface Team {
  workflow_status: 'active' | 'paused' | 'none'
  revision: number
  roles: Role[]
  /** 每个岗位的工作节点（契约第 26.1 节），键还包括自己加的员工的 id（第 26.3 节）。旧后端还没有这个键，所以可选 */
  flows?: Record<string, RoleFlow>
  /** 自己加的员工，按链条顺序（契约第 26.3 节） */
  staff?: Staff[]
}

export interface Topic {
  id: number
  pillar: string
  title: string
  angle: string
  format: ContentFormat
  planned_date: string
  status: 'planned' | 'used' | 'skipped'
  content_id: number | null
  origin: 'ai' | 'user' | 'gift'
}

// ───────── 内容、发布、素材 ─────────

export interface AssetRef {
  id: number
  kind: 'image' | 'video' | 'audio'
  source: string
  url: string
  thumb_url: string | null
  width: number | null
  height: number | null
  duration_ms: number | null
}

export interface Shot {
  source: 'asset' | 'ai'
  asset_id: number | null
  prompt: string
  start_ms: number
  duration_ms: number
  caption: string
  narration: string
}

export interface Script {
  voice: string
  shots: Shot[]
}

export type PublicationState = 'scheduled' | 'queued' | 'publishing' | 'published' | 'failed' | 'uncertain' | 'cancelled'

export interface Publication {
  id: number
  content_id: number
  account: { id: number; nickname: string | null; platform: string }
  platform: string
  state: PublicationState
  scheduled_at: string | null
  published_at: string | null
  url: string | null
  error_code: string | null
  error: string | null
  wait_reason?: string | null
  artifact_id: number | null
  content: { id: number; title: string; format: ContentFormat; cover_thumb_url: string | null }
}

export type ContentStatus = 'generating' | 'draft' | 'approved' | 'rejected' | 'failed' | 'archived'
export type ContentStage = 'producing' | 'review' | 'scheduled' | 'published' | 'problem'
export type ProgressState = 'pending' | 'running' | 'done' | 'failed' | 'skipped'

export interface ContentProgress {
  key: string
  label: string
  state: ProgressState
}

/**
 * 这条内容开始制作时生效的一条「自己加的要求」（契约第 26.2 节末尾）。
 * `role` 是这条要求挂在谁名下：固定岗位的 key，或自己加的员工的 id。
 */
export interface ContentFlowNote {
  role: string
  name: string
  instruction: string
}

export interface Content {
  id: number
  format: ContentFormat
  origin: 'gift' | 'plan' | 'chat' | 'manual'
  status: ContentStatus
  stage: ContentStage
  title: string
  body: string
  hashtags: string[]
  cover: AssetRef | null
  images: AssetRef[]
  video: AssetRef | null
  script: Script | null
  progress: ContentProgress[]
  check: TextCheck | null
  declare_ai: boolean
  error: string | null
  topic_id: number | null
  /** 属于哪些平台：做的时候选的目标平台 + 实际排过、发过的平台。旧后端没有这个字段 */
  platforms?: string[]
  publications: Publication[]
  /** 开始制作时生效的要求；没有要求或旧后端没有这个字段时不带 */
  flow_notes?: ContentFlowNote[]
  created_at: string
  updated_at: string
}

export interface ContentCounts {
  producing: number
  review: number
  scheduled: number
  published: number
  problem: number
}

export interface Asset {
  id: number
  kind: 'image' | 'video' | 'audio'
  source: 'upload' | 'ai' | 'cover' | 'render' | 'voice'
  name: string
  mime: string
  size: number
  width: number | null
  height: number | null
  duration_ms: number | null
  tags: string[]
  description: string
  status: 'processing' | 'ready' | 'failed'
  url: string
  thumb_url: string | null
  used: number
  /** 生成工作台出的、还没正式存进素材库的结果（契约第 27 节）。旧后端没有这个字段 */
  draft?: boolean
  created_at: string
}

export interface AssetUsage {
  used_bytes: number
  quota_bytes: number
}

// ───────── 战报 ─────────

export interface ReportBasis {
  key: string
  label: string
  count: number
  minutes_each: number
}

export interface Report {
  day: string
  produced: number
  published: number
  replies: number
  leads: number
  qualified: number
  /** 这一天标成成交的客人数 */
  won: number
  saved_minutes: number
  basis: ReportBasis[]
  highlights: string[]
  /** 截至这一天的最近 7 天，带来客人最多的内容（最多 3 条） */
  top_content: ReportTopContent[]
}

export interface ReportTopContent {
  title: string
  platform: string
  url: string | null
  /** 是不是自己发的；不是的话是获客去看的别人的帖子 */
  ours: boolean
  leads: number
  won: number
}

export interface ReportDay {
  day: string
  produced: number
  published: number
  replies: number
  leads: number
  saved_minutes: number
}

// ───────── 显示用的名称 ─────────

export const FORMAT_NAMES: Record<ContentFormat, string> = {
  image_text: '图文',
  mix_cut: '混剪视频',
  ai_video: 'AI 视频',
}

export const ROLE_ORDER: RoleKey[] = ['planner', 'creator', 'reviewer', 'publisher', 'engager']

export const ROLE_NAMES: Record<RoleKey, string> = {
  planner: '策划',
  creator: '创作',
  reviewer: '你来拍板',
  publisher: '发布',
  engager: '获客',
}

/** 岗位状态：只有「等你」和「缺条件」是红色（轮到你），在干活是绿色，其余是墨色。 */
export const ROLE_STATE_NAMES: Record<RoleState, string> = {
  working: '在干活',
  idle: '今天的活干完了',
  waiting: '等你',
  blocked: '缺条件',
  off: '没开启',
}

export const STAGE_NAMES: Record<ContentStage, string> = {
  producing: '制作中',
  review: '等你拍板',
  scheduled: '已排期',
  published: '已发布',
  problem: '要处理',
}

export const PUBLICATION_STATE_NAMES: Record<PublicationState, string> = {
  scheduled: '已排期',
  queued: '排队中',
  publishing: '发布中',
  published: '已发布',
  failed: '没发出去',
  uncertain: '要你核对',
  cancelled: '已取消',
}

export function stageOf<T extends Stage['type']>(wf: Workflow | null | undefined, type: T): Extract<Stage, { type: T }> | null {
  const found = wf?.definition?.stages?.find((s) => s.type === type)
  return (found as Extract<Stage, { type: T }> | undefined) ?? null
}

// ───────── 套餐到期提示（契约 22.4） ─────────

/** 快到期提前提醒的天数。 */
export const EXPIRING_DAYS = 3

export interface SubscriptionNotice {
  kind: 'expired' | 'expiring'
  text: string
}

/**
 * 到期提示只说真实会停下来的东西：排好没发的内容数、等你确认的回复数，为 0 的那项不写，
 * 两项都为 0 时只说团队停下来了。快到期时只说还有几天，不做倒计时、不催。
 * 没有订阅记录（从没开通）时不在这里提示，由套餐页自己说明。
 */
export function subscriptionNotice(
  sub: { active: boolean; expire_at: string | null } | null | undefined,
  waiting: { scheduled?: number | null; replies?: number | null },
  nowMs: number = Date.now(),
): SubscriptionNotice | null {
  if (!sub) return null
  const expireMs = sub.expire_at ? new Date(sub.expire_at).getTime() : Number.NaN
  const daysLeft = Number.isNaN(expireMs) ? null : Math.ceil((expireMs - nowMs) / 86400_000)
  if (!sub.active || (daysLeft !== null && daysLeft <= 0)) {
    const scheduled = Math.max(0, Math.floor(waiting.scheduled ?? 0))
    const replies = Math.max(0, Math.floor(waiting.replies ?? 0))
    const parts: string[] = []
    if (scheduled > 0) parts.push(`${scheduled} 条排好的内容没有发`)
    if (replies > 0) parts.push(`${replies} 条回复等你确认`)
    return {
      kind: 'expired',
      text: parts.length ? `套餐到期了，团队停下来了：${parts.join('，')}。` : '套餐到期了，团队停下来了。',
    }
  }
  if (daysLeft !== null && daysLeft <= EXPIRING_DAYS) {
    return { kind: 'expiring', text: `套餐还有 ${daysLeft} 天到期，到期后团队会停下来。` }
  }
  return null
}
