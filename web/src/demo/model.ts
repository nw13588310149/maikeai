/**
 * 演示模式内存库的结构。字段尽量贴近 docs/契约.md 第 2、14 节的表，接口输出时再拼成前端要的形状。
 *
 * 第 25–28 节新增的表（threads、generations、activities、browseSessions、automation）的记录都带一个
 * `extra?: Record<string, unknown>`：各模块需要多存点东西时放这里，不用改这份文件。
 * 素材、内容、账号、登录任务这几种旧记录也加了 `extra`，用法相同。
 */

import type { Activity, BrowseSession, Grants, Routine } from '../lib/automation'
import type { GenKind, GenMode, GenStatus } from '../lib/gen'
import type {
  AssistantPhase,
  BrandCard,
  ChatMessage,
  ContentFormat,
  ContentProgress,
  ContentStatus,
  GiftState,
  Profile,
  PublicationState,
  Revision,
  Script,
  Topic,
  Workflow,
  WorkflowDefinition,
} from '../lib/studio'
import type {
  AccountPurpose,
  AccountState,
  ActionKind,
  ActionOrigin,
  AccountLoginJob,
  ActionState,
  BlacklistEntry,
  Campaign,
  DeviceSession,
  Lead,
  LoginQr,
  LoginStage,
  Message,
  Order,
  OutreachMode,
  PlatformLimits,
  Product,
  TextCheck,
  User,
  WorkspaceSettings,
} from '../lib/types'

/** 浮标里能直接跳到的阶段 */
export type StageKey = 'fresh' | 'built' | 'review' | 'published' | 'expired'

export const STAGE_LABELS: Record<StageKey, string> = {
  fresh: '刚注册，还没搭建',
  built: '已搭建，没接账号',
  review: '已接账号，有待确认内容',
  published: '已发出第一条',
  expired: '订阅已到期',
}

export type IndustryKind = 'bakery' | 'coffee' | 'food' | 'beauty' | 'edu' | 'apparel' | 'local' | 'generic'

/** 访谈里逐步记下的定位字段 */
export interface Slots {
  kind: IndustryKind
  industry: string
  offering: string
  audience: string
  platforms: string[]
  brand_name: string
  region: string
  selling_points: string
  tone: string
  goal: string
}

export type SlotKey = 'industry' | 'offering' | 'audience' | 'platforms' | 'extras'

export interface SessionRec {
  id: number
  kind: 'guest' | 'main'
  token: string | null
  phase: AssistantPhase
  slots: Slots
  /** 上一句问的是哪一项，用户下一句话按这一项记 */
  asked: SlotKey | null
  turns: number
  messages: ChatMessage[]
  card: BrandCard | null
  created_at: string
  /** 主对话在对话列表里的名字；没改过名时为空，显示成「主对话」 */
  title?: string
  extra?: Record<string, unknown>
}

/**
 * 主对话之外另开的对话（契约第 25.2 节）。主对话不在这张表里，仍然是 `DemoDB.main` 那份会话数据，
 * 它的对话 id 就是 `main.id`。id 和会话共用一个序号（nextId('session')），不会和主对话撞。
 * 另开的对话阶段固定是 ready。
 */
export interface ThreadRec {
  id: number
  title: string
  /** 手动改过标题；没改过时标题取第一条用户消息的前 16 个字 */
  titled: boolean
  messages: ChatMessage[]
  created_at: string
  updated_at: string
  extra?: Record<string, unknown>
}

/**
 * 一条生成任务（契约第 27 节）。参考图和结果都是素材 id，输出时再拼成 AssetRef；
 * 结果素材 `draft=true`、`source='ai'`，存进素材库后 `draft=false`。
 * 进度按 `started_at` 和 `duration_ms` 推算，刷新页面也能接着走。
 */
export interface GenerationRec {
  id: number
  kind: GenKind
  mode: GenMode
  prompt: string
  model: string
  ratio: string
  resolution: string | null
  seconds: number | null
  count: number
  ref_ids: number[]
  last_frame_id: number | null
  status: GenStatus
  progress: number
  result_ids: number[]
  units: number
  error: string | null
  created_at: string
  /** 开始做的时间（毫秒）和计划用时；排队中时 started_at 为空 */
  started_at: number | null
  duration_ms: number
  finished_at: string | null
  extra?: Record<string, unknown>
}

export type ActivityRec = Activity & { extra?: Record<string, unknown> }
export type BrowseSessionRec = BrowseSession & { extra?: Record<string, unknown> }

/** AI 操作的总开关（契约第 28.1 节的 GET /automation）；today 是算出来的，不存 */
export interface AutomationRec {
  paused: boolean
  paused_at: string | null
  extra?: Record<string, unknown>
}

export interface RevisionRec extends Revision {
  snapshot: { definition: WorkflowDefinition; profile: Profile | null }
  /** 撤销生成的版本：恢复的是哪个版本的快照 */
  base?: number
}

export interface WorkflowRec extends Workflow {
  gift_state: GiftState['state']
}

/** 一条内容的制作计划：按开始时间和每步时长推算进度，刷新页面也能接着走 */
export interface GenPlan {
  start: number
  steps: { key: string; label: string; ms: number }[]
}

export interface ContentRec {
  id: number
  format: ContentFormat
  origin: 'gift' | 'plan' | 'chat' | 'manual'
  status: ContentStatus
  title: string
  body: string
  hashtags: string[]
  cover_id: number | null
  image_ids: number[]
  video_id: number | null
  script: Script | null
  progress: ContentProgress[]
  check: TextCheck | null
  declare_ai: boolean
  error: string | null
  topic_id: number | null
  topic: string
  angle: string
  pillar: string
  instruction: string
  /** 用户挑的素材 */
  asset_ids: number[]
  /** 做的时候选的目标平台；老数据没有这个字段 */
  platforms?: string[]
  gen: GenPlan | null
  approved_at: string | null
  produced_at: string | null
  created_at: string
  updated_at: string
  extra?: Record<string, unknown>
}

export interface PubRec {
  id: number
  content_id: number
  account_id: number
  platform: string
  state: PublicationState
  scheduled_at: string | null
  queued_at: string | null
  published_at: string | null
  url: string | null
  error_code: string | null
  error: string | null
  artifact_id: number | null
  counted: boolean
  created_at: string
  updated_at: string
}

export interface AssetRec {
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
  created_at: string
  /** processing 的素材在这个时间点之后变 ready */
  ready_at: number | null
  pending: { tags: string[]; description: string } | null
  deleted: boolean
  /** 占位图用的配色序号和画面文字 */
  tone: number
  label: string
  /** 生成工作台出的、还没正式存进素材库的结果（契约第 27 节）。素材列表默认不返回，带 draft=1 时只返回这些 */
  draft?: boolean
  extra?: Record<string, unknown>
}

export interface ArtifactRec {
  id: number
  title: string
  platform: string
  nickname: string
  created_at: string
}

export interface RunnerRec {
  id: number
  name: string
  os: string
  version: string
  hostname: string
  online: boolean
  last_seen_at: string
  created_at: string
  revoked: boolean
}

export interface PairCodeRec {
  code: string
  created_at: number
  expires_at: string
  used: boolean
}

export interface AccountRec {
  id: number
  platform: string
  runner_id: number | null
  label: string | null
  /** 旧演示数据没有，按「都做」算 */
  purpose?: AccountPurpose
  platform_uid: string | null
  nickname: string | null
  state: AccountState
  status_note: string | null
  risk_code: string | null
  mode: OutreachMode
  limits_custom: Partial<PlatformLimits> | null
  created_at: string
  last_action_at: string | null
  login: LoginRec | null
  /**
   * 按动作的 AI 授权和日常互动（契约第 28.1 节）。旧数据和刚建的账号可能没有，
   * 读的时候一律先过 handlers/automation.ts 的 ensureAutomation(acc)，它会补上默认值。
   */
  grants?: Grants
  routine?: Routine
  /** 商家点了「显示浏览器窗口」（契约第 30.3 节） */
  show_window?: boolean
  /** 商家点了「关闭声音」 */
  mute_audio?: boolean
  extra?: Record<string, unknown>
}

/** 登录任务。`stage`、`qr` 是契约第 28.3 节新增的（在网页里扫码）；`done_at` 是演示里登录完成的时间点 */
export interface LoginRec {
  job_id: number
  status: AccountLoginJob['status']
  error_code: string | null
  error: string | null
  done_at: number
  stage?: LoginStage
  qr?: LoginQr | null
  extra?: Record<string, unknown>
}

export type LeadRec = Omit<Lead, 'campaign_name' | 'action'>

export interface ActionRec {
  id: number
  kind: ActionKind
  origin: ActionOrigin
  platform: string
  state: ActionState
  text: string
  image_ids?: number[]
  check: TextCheck | null
  edited: boolean
  account_id: number
  lead_id: number | null
  target_name: string | null
  /** 浏览时起草的评论：评论的是哪条内容（没有客人，lead_id 为空） */
  target?: { title: string; author: string; url: string; reason: string | null } | null
  error_code: string | null
  error: string | null
  artifact_id: number | null
  approved_at: string | null
  sent_at: string | null
  created_at: string
  /** queued 的动作在这个时间点之后算发出 */
  send_at: number | null
}

export type CampaignRec = Omit<Campaign, 'product_name' | 'stats'>

export interface SubscriptionRec {
  plan_code: string
  plan_name: string
  tier: number
  expire_at: string
  local_seats: number
  cloud_seats: number
  ai_units: number
  ai_used: number
}

export interface DemoDB {
  version: 1
  stage: StageKey | 'custom'
  seq: Record<string, number>
  flags: { guestLimit: boolean }
  user: User | null
  workspace: { id: number; name: string; industry: string | null; settings: WorkspaceSettings; risk_acked: boolean }
  subscription: SubscriptionRec | null
  guests: Record<string, SessionRec>
  main: SessionRec | null
  profile: Profile | null
  workflow: WorkflowRec | null
  gift: GiftState | null
  revisions: RevisionRec[]
  topics: Topic[]
  contents: ContentRec[]
  publications: PubRec[]
  assets: AssetRec[]
  artifacts: ArtifactRec[]
  runners: RunnerRec[]
  pairCodes: PairCodeRec[]
  accounts: AccountRec[]
  products: Product[]
  campaigns: CampaignRec[]
  leads: LeadRec[]
  actions: ActionRec[]
  blacklist: BlacklistEntry[]
  messages: Message[]
  orders: Order[]
  devices: DeviceSession[]
  firstPublishNotified: boolean
  // 第 25–28 节新增
  threads: ThreadRec[]
  generations: GenerationRec[]
  activities: ActivityRec[]
  browseSessions: BrowseSessionRec[]
  automation: AutomationRec
}

export function emptySlots(): Slots {
  return {
    kind: 'generic',
    industry: '',
    offering: '',
    audience: '',
    platforms: [],
    brand_name: '',
    region: '',
    selling_points: '',
    tone: '',
    goal: '',
  }
}

export function emptyDB(): DemoDB {
  return {
    version: 1,
    stage: 'custom',
    seq: {},
    flags: { guestLimit: false },
    user: null,
    workspace: {
      id: 1,
      name: '我的工作区',
      industry: null,
      settings: { active_start: '09:00', active_end: '22:30', default_mode: 'review' },
      risk_acked: false,
    },
    subscription: null,
    guests: {},
    main: null,
    profile: null,
    workflow: null,
    gift: null,
    revisions: [],
    topics: [],
    contents: [],
    publications: [],
    assets: [],
    artifacts: [],
    runners: [],
    pairCodes: [],
    accounts: [],
    products: [],
    campaigns: [],
    leads: [],
    actions: [],
    blacklist: [],
    messages: [],
    orders: [],
    devices: [],
    firstPublishNotified: false,
    threads: [],
    generations: [],
    activities: [],
    browseSessions: [],
    automation: { paused: false, paused_at: null },
  }
}
