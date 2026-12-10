/**
 * 工作流定义与修改指令（docs/契约.md 第 14.2 节）：白名单校验、应用、一句中文摘要。
 * 另有岗位的工作节点（第 26.1、26.2 节）和自己加的员工（第 26.3 节）：
 * flow.* 和 staff.* 指令的校验，flowsOut / staffOut 组装输出，seedFlows 放演示用的示例。
 *
 * 给别的文件用的口子（签名不要改，可以加可选参数）：
 *   flowsOut(d: DemoDB): Record<string, RoleFlow>        views.ts 的 teamOut() 调用；键是五个岗位加每个员工的 id
 *   staffOut(d: DemoDB): Staff[]                          自己加的员工，按链条顺序；等总控接进 teamOut()
 *   seedFlows(d: DemoDB, stage: StageKey): void          seed.ts 建完各阶段数据后调用
 *   parseFlowPath(path: string): FlowPath | null         解析 flow.* 指令的 path
 *   applyFlowNotes(d: DemoDB, now?: number): void        推进函数：把生效的要求记进正在做的内容（sim.ts 的 tick() 在推进制作进度之前调用）
 *
 * 上一轮的 definition.employees 和 employee.* 指令已作废：读到 employees 就丢，employee.* 指令拒绝。
 *
 * 引用上的限制：views.ts、sim.ts 都引用本文件。本文件可以 import clock.ts、store.ts、model.ts、writer.ts 和 lib/ 下的文件；
 * 要用 views.ts 里的函数也可以 import，但只能在函数里面用，不要在顶层语句里用（两个文件互相引用，顶层执行时对方可能还没加载完）；
 * 不要 import handlers/ 下的文件和 sim.ts、router.ts。
 */

import { engageOrderNote, isEngageOrder } from '../lib/engageOrder'
import { isTimeRangePreset } from '../lib/timeRange'
import {
  chainOrder,
  CUSTOM_INSTRUCTION_MAX,
  CUSTOM_NAME_MAX,
  customNodesOf,
  hostRoleOf,
  isRoleKey,
  MAX_CUSTOM_NODES,
  orderNodeIds,
  paramValue,
  systemNodesOf,
  type CustomNodeDef,
  type FlowNode,
  type FlowNodeState,
  type RoleFlow,
} from '../lib/flowNodes'
import {
  benchmarkPlatform,
  MAX_STAFF,
  ROLE_NAMES,
  STAFF_DUTY_MAX,
  STAFF_NAME_MAX,
  type ContentFormat,
  type ContentProgress,
  type Op,
  type Profile,
  type RoleKey,
  type Staff,
  type StaffDef,
  type Stage,
  type WorkflowDefinition,
} from '../lib/studio'
import { bjDay, bjTime, dayOf, planWindow, timing, whenText } from './clock'
import type { ContentRec, DemoDB, StageKey } from './model'
import { usableAccounts } from './views'
import { checkText } from './writer'

/** 算「潜在客户」的线索状态（契约第 30.2 节，和后端 LEAD_PROSPECT_STATES 一致） */
export const PROSPECT_STATES: readonly string[] = ['qualified', 'drafted', 'queued', 'contacted', 'replied']

export const DEFAULT_SLOTS = ['12:00', '20:00', '18:30', '21:30', '08:00']
const FORMATS: ContentFormat[] = ['image_text', 'mix_cut', 'ai_video']
const FORMAT_NAMES: Record<ContentFormat, string> = { image_text: '图文', mix_cut: '混剪视频', ai_video: 'AI 视频' }
const USE_ASSETS: Record<string, string> = { prefer_upload: '优先用我上传的', ai_only: '全部用 AI 生成', upload_only: '只用我上传的' }
const PROFILE_KEYS: Record<string, [string, number]> = {
  brand_name: ['品牌名', 60],
  industry: ['行业', 40],
  offering: ['卖什么', 500],
  audience: ['卖给谁', 500],
  selling_points: ['卖点', 500],
  tone: ['语气', 40],
  goal: ['目标', 200],
  region: ['城市', 40],
}

export function defaultDefinition(pillars: string[], keywords: string[]): WorkflowDefinition {
  const definition: WorkflowDefinition = {
    version: 1,
    stages: [
      { type: 'plan', topics_per_week: 5, pillars: pillars.slice(0, 6) },
      { type: 'create', formats: ['image_text'], use_assets: 'prefer_upload', images_per_post: 3, video_seconds: 30, voice: '', ai_video_per_week: 0 },
      { type: 'review', mode: 'manual' },
      { type: 'publish', account_ids: [], slots: ['12:00', '20:00'], per_day: 1 },
      {
        type: 'engage', enabled: false, keywords: keywords.slice(0, 20), benchmarks: [], actions: ['reply'], min_score: 60, campaign_id: null,
        // 契约第 30.2 节：按词筛评论、AI 再筛一遍、获客号回不回、养号去不去互动
        max_items: 30, comment_max_age_days: 30,
        comment_keywords: [], max_comments: 100, ai_filter: true, scout_reply: false, nurture_enabled: false, nurture_actions: ['like', 'comment'],
      },
    ],
  }
  return definition
}

export function getStage<T extends Stage['type']>(def: WorkflowDefinition, type: T): Extract<Stage, { type: T }> {
  return def.stages.find((s) => s.type === type) as Extract<Stage, { type: T }>
}

const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T

function isInt(v: unknown, min: number, max: number): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= min && v <= max
}

function normSlots(list: string[]): string[] | null {
  const ok = list.every((s) => /^([01]\d|2[0-3]):[0-5]\d$/.test(s))
  if (!ok) return null
  const out = Array.from(new Set(list)).sort()
  return out.length >= 1 && out.length <= 6 ? out : null
}

/** per_day 大于时段个数时，从默认时段表里补齐 */
function fillSlots(slots: string[], perDay: number): string[] {
  const out = [...slots]
  for (const s of DEFAULT_SLOTS) {
    if (out.length >= perDay) break
    if (!out.includes(s)) out.push(s)
  }
  return out.sort()
}

/** 数组类字段的 set / add / remove */
function arrayOp(cur: unknown[], op: Op): unknown[] | string {
  if (op.op === 'set') return Array.isArray(op.value) ? op.value : '取值要是一个列表'
  if (op.op === 'add') return cur.includes(op.value) ? cur : [...cur, op.value]
  return cur.filter((x) => x !== op.value)
}

export interface ApplyResult {
  definition: WorkflowDefinition
  profile: Profile | null
  applied: Op[]
  rejected: { op: Op; reason: string }[]
  summary: string
}

export function applyOps(definition: WorkflowDefinition, profile: Profile | null, ops: Op[], accountIds: number[]): ApplyResult {
  const def = clone(definition)
  const prof = profile ? clone(profile) : null
  const applied: Op[] = []
  const rejected: { op: Op; reason: string }[] = []
  const notes: string[] = []
  // 上一轮演示里存过的 employees 已作废，读到就丢（契约第 26.2 节）
  delete (def as { employees?: unknown }).employees

  for (const op of ops) {
    const reason = applyOne(def, prof, op, accountIds, notes)
    if (reason) rejected.push({ op, reason })
    else applied.push(op)
  }
  return { definition: def, profile: prof, applied, rejected, summary: notes.join('；') }
}

function applyOne(def: WorkflowDefinition, prof: Profile | null, op: Op, accountIds: number[], notes: string[]): string | null {
  if (!op || typeof op.path !== 'string' || !['set', 'add', 'remove'].includes(op.op)) return '指令格式不对'
  const parts = op.path.split('.')
  const [scope, key] = parts
  const v = op.value

  if (scope === 'profile') {
    if (!prof) return '还没有品牌定位'
    if (key === 'platforms') {
      const next = arrayOp(prof.platforms, op)
      if (typeof next === 'string') return next
      if (!next.every((x) => typeof x === 'string')) return '平台代码不对'
      prof.platforms = next as string[]
      notes.push(`平台改成 ${prof.platforms.join('、')}`)
      return null
    }
    const meta = PROFILE_KEYS[key]
    if (!meta) return '不支持修改这一项'
    if (op.op !== 'set') return '这一项只支持直接设置'
    if (typeof v !== 'string') return '取值要是文字'
    ;(prof as unknown as Record<string, string>)[key] = v.slice(0, meta[1])
    notes.push(`${meta[0]}改成「${v.slice(0, 20)}」`)
    return null
  }

  // 上一轮的 employee.* 指令已作废（契约第 26.2 节）
  if (scope === 'employee') return '这个配置项已经停用'

  // 岗位里自己加的步骤（契约第 26.2 节）和自己加的员工（第 26.3 节）
  if (scope === 'flow') return applyFlowOp(def, op, notes)
  if (scope === 'staff') return applyStaffOp(def, op, notes)

  const stage = def.stages.find((s) => s.type === scope)
  if (!stage) return '没有这个岗位'
  const arrayKeys = ['pillars', 'formats', 'account_ids', 'slots', 'keywords', 'actions', 'comment_keywords', 'nurture_actions']
  if (op.op !== 'set' && !arrayKeys.includes(key)) return '只有列表能增减'

  switch (`${scope}.${key}`) {
    case 'plan.topics_per_week': {
      if (!isInt(v, 1, 14)) return '每周选题数要在 1–14 之间'
      getStage(def, 'plan').topics_per_week = v
      notes.push(`每周选题改成 ${v} 个`)
      return null
    }
    case 'plan.pillars': {
      const s = getStage(def, 'plan')
      const next = arrayOp(s.pillars, op)
      if (typeof next === 'string') return next
      if (next.length < 1 || next.length > 6 || !next.every((x) => typeof x === 'string' && x.length > 0 && x.length <= 20)) return '内容方向要 1–6 个，每个不超过 20 字'
      s.pillars = next as string[]
      notes.push(op.op === 'add' ? `加了内容方向「${String(v)}」` : op.op === 'remove' ? `去掉了内容方向「${String(v)}」` : `内容方向改成「${s.pillars.join('、')}」`)
      return null
    }
    case 'create.formats': {
      const s = getStage(def, 'create')
      const next = arrayOp(s.formats, op)
      if (typeof next === 'string') return next
      if (!next.length || !next.every((x) => FORMATS.includes(x as ContentFormat))) return '内容形式至少留一种'
      s.formats = Array.from(new Set(next as ContentFormat[]))
      notes.push(`内容形式改成${s.formats.map((f) => FORMAT_NAMES[f]).join('、')}`)
      return null
    }
    case 'create.use_assets': {
      if (typeof v !== 'string' || !USE_ASSETS[v]) return '素材用法不对'
      getStage(def, 'create').use_assets = v as 'prefer_upload'
      notes.push(`素材改成${USE_ASSETS[v]}`)
      return null
    }
    case 'create.images_per_post': {
      if (!isInt(v, 1, 9)) return '每条配图要在 1–9 张之间'
      getStage(def, 'create').images_per_post = v
      notes.push(`每条图文配 ${v} 张图`)
      return null
    }
    case 'create.video_seconds': {
      if (!isInt(v, 10, 60)) return '视频时长要在 10–60 秒之间'
      getStage(def, 'create').video_seconds = v
      notes.push(`视频时长改成 ${v} 秒`)
      return null
    }
    case 'create.voice': {
      if (typeof v !== 'string' || v.length > 40) return '配音最长 40 字'
      getStage(def, 'create').voice = v
      notes.push(v ? `配音改成「${v}」` : '配音改回默认')
      return null
    }
    case 'create.ai_video_per_week': {
      if (!isInt(v, 0, 7)) return '每周 AI 视频要在 0–7 条之间'
      getStage(def, 'create').ai_video_per_week = v
      notes.push(`每周做 ${v} 条 AI 视频`)
      return null
    }
    case 'review.mode': {
      if (v !== 'manual' && v !== 'auto') return '确认方式只能是先确认或自动发布'
      getStage(def, 'review').mode = v
      notes.push(v === 'auto' ? '改成做好就自动发布' : '改成先确认再发布')
      return null
    }
    case 'publish.account_ids': {
      const s = getStage(def, 'publish')
      const next = arrayOp(s.account_ids, op)
      if (typeof next === 'string') return next
      if (!next.every((x) => typeof x === 'number' && accountIds.includes(x))) return '有账号不存在或已移除'
      s.account_ids = Array.from(new Set(next as number[]))
      notes.push(s.account_ids.length ? `发布账号改成 ${s.account_ids.length} 个` : '发布账号改成所有可用账号')
      return null
    }
    case 'publish.slots': {
      const s = getStage(def, 'publish')
      const next = arrayOp(s.slots, op)
      if (typeof next === 'string') return next
      const slots = next.every((x) => typeof x === 'string') ? normSlots(next as string[]) : null
      if (!slots) return '发布时段要 1–6 个，格式像 12:00'
      s.slots = fillSlots(slots, s.per_day)
      notes.push(`发布时段改成 ${s.slots.join('、')}`)
      return null
    }
    case 'publish.per_day': {
      if (!isInt(v, 1, 5)) return '每天发布条数要在 1–5 之间'
      const s = getStage(def, 'publish')
      s.per_day = v
      s.slots = fillSlots(s.slots, v)
      notes.push(`每天发 ${v} 条`)
      return null
    }
    case 'engage.enabled': {
      if (typeof v !== 'boolean') return '只能打开或关闭'
      getStage(def, 'engage').enabled = v
      notes.push(v ? '打开了获客' : '关掉了获客')
      return null
    }
    case 'engage.keywords': {
      const s = getStage(def, 'engage')
      const next = arrayOp(s.keywords, op)
      if (typeof next === 'string') return next
      if (next.length > 20 || !next.every((x) => typeof x === 'string' && x.length > 0 && x.length <= 30)) return '关键词最多 20 个，每个不超过 30 字'
      s.keywords = next as string[]
      notes.push(op.op === 'add' ? `加了关键词「${String(v)}」` : op.op === 'remove' ? `去掉了关键词「${String(v)}」` : `获客关键词改成 ${s.keywords.length} 个`)
      return null
    }
    case 'engage.benchmarks': {
      if (op.op !== 'set' || !Array.isArray(v) || v.length > 20) return '对标账号最多 20 个，整组一起改'
      const rows = v as { url?: unknown; name?: unknown }[]
      const cleaned = rows.map((b) => ({ url: String(b?.url ?? '').trim(), name: String(b?.name ?? '').trim().slice(0, 30) }))
      if (cleaned.some((b) => !benchmarkPlatform(b.url))) return '对标账号要填小红书或抖音的主页链接'
      getStage(def, 'engage').benchmarks = cleaned.map((b) => ({ ...b, platform: benchmarkPlatform(b.url)! }))
      notes.push(cleaned.length ? `对标账号改成 ${cleaned.length} 个` : '清空了对标账号')
      return null
    }
    case 'engage.actions': {
      const s = getStage(def, 'engage')
      const next = arrayOp(s.actions, op)
      if (typeof next === 'string') return next
      if (!next.length || !next.every((x) => x === 'reply' || x === 'dm')) return '获客动作至少留一种'
      s.actions = Array.from(new Set(next as ('reply' | 'dm')[]))
      notes.push(`获客动作改成${s.actions.map((a) => (a === 'reply' ? '回复评论' : '私信')).join('、')}`)
      return null
    }
    case 'engage.min_score': {
      if (!isInt(v, 0, 100)) return '分数线要在 0–100 之间'
      getStage(def, 'engage').min_score = v
      notes.push(`意向分数线改成 ${v}`)
      return null
    }
    case 'engage.comment_keywords': {
      const s = getStage(def, 'engage')
      const next = arrayOp(s.comment_keywords ?? [], op)
      if (typeof next === 'string') return next
      if (next.length > 30 || !next.every((x) => typeof x === 'string' && x.trim().length > 0 && x.length <= 20)) return '筛评论的词最多 30 个，每个不超过 20 字'
      s.comment_keywords = Array.from(new Set((next as string[]).map((x) => x.trim())))
      notes.push(
        op.op === 'add' ? `加了筛评论的词「${String(v)}」` : op.op === 'remove' ? `去掉了筛评论的词「${String(v)}」` : s.comment_keywords.length ? `筛评论的词改成 ${s.comment_keywords.length} 个` : '不再按词筛评论',
      )
      return null
    }
    case 'engage.max_comments': {
      if (v !== 0 && !isInt(v, 20, 1000)) return '每条作品读的评论数要在 20–1000 之间，或者读完全部'
      getStage(def, 'engage').max_comments = v
      notes.push(v === 0 ? '每条作品的评论读完全部' : `每条作品最多读 ${v} 条评论`)
      return null
    }
    case 'engage.max_items': {
      if (!isInt(v, 1, 1000)) return '每轮取的内容数要在 1–1000 之间'
      getStage(def, 'engage').max_items = v
      notes.push(`每个词每轮看 ${v} 条内容`)
      return null
    }
    case 'engage.comment_max_age_days': {
      if (!isInt(v, 0, 365)) return '天数要在 1–365 之间，或者不限'
      getStage(def, 'engage').comment_max_age_days = v
      notes.push(v === 0 ? '评论不限发布时间' : `只读最近 ${v} 天的评论`)
      return null
    }
    case 'engage.ai_filter': {
      if (typeof v !== 'boolean') return '只能打开或关闭'
      getStage(def, 'engage').ai_filter = v
      notes.push(v ? '打开了 AI 再筛一遍' : '关掉了 AI 再筛一遍，带关键词的评论直接算潜在客户')
      return null
    }
    case 'engage.scout_reply': {
      if (typeof v !== 'boolean') return '只能打开或关闭'
      getStage(def, 'engage').scout_reply = v
      notes.push(v ? '获客号会给潜在客户回复评论' : '获客号只找人，不回复')
      return null
    }
    case 'engage.reply_cta': {
      if (typeof v !== 'string' || v.trim().length > 30) return '引导话最多 30 个字'
      getStage(def, 'engage').reply_cta = v.trim()
      notes.push(v.trim() ? `回复结尾引导话改为：${v.trim()}` : '清空了回复结尾引导话，改用默认的')
      return null
    }
    case 'engage.reply_image_id': {
      if (v !== null && !(typeof v === 'number' && Number.isInteger(v) && v > 0)) return '默认附图要从素材库里选一张图片'
      getStage(def, 'engage').reply_image_id = v
      notes.push(v ? '设置了回复默认附图' : '去掉了回复默认附图')
      return null
    }
    case 'engage.nurture_enabled': {
      if (typeof v !== 'boolean') return '只能打开或关闭'
      getStage(def, 'engage').nurture_enabled = v
      notes.push(v ? '潜在客户交给养号去互动' : '潜在客户不再交给养号互动')
      return null
    }
    case 'engage.nurture_actions': {
      const s = getStage(def, 'engage')
      const next = arrayOp(s.nurture_actions ?? ['like', 'comment'], op)
      if (typeof next === 'string') return next
      if (!next.length || !next.every((x) => x === 'like' || x === 'comment' || x === 'follow')) return '养号互动至少留一种'
      const names = { like: '点赞', comment: '评论', follow: '关注' } as const
      s.nurture_actions = (['like', 'comment', 'follow'] as const).filter((a) => next.includes(a))
      notes.push(`养号互动改成${s.nurture_actions.map((a) => names[a]).join('、')}`)
      return null
    }
    case 'engage.engage_time_range': {
      if (typeof v !== 'string' || !isTimeRangePreset(v)) return '互动时间范围只能选列出的几种'
      const s = getStage(def, 'engage')
      s.engage_time_range = v
      if (v !== 'custom') {
        s.engage_date_from = ''
        s.engage_date_to = ''
      }
      const names = { '': '不限时间', today: '今天', week: '本周', month: '本月', year: '本年', custom: '自定义时间段' } as const
      notes.push(`互动时间范围改为：${names[v]}`)
      return null
    }
    case 'engage.engage_date_from':
    case 'engage.engage_date_to': {
      if (typeof v !== 'string' || (v !== '' && !/^\d{4}-\d{2}-\d{2}$/.test(v))) return '日期要写成 2026-12-01 这样'
      const from = op.path === 'engage.engage_date_from'
      if (from) getStage(def, 'engage').engage_date_from = v
      else getStage(def, 'engage').engage_date_to = v
      const what = from ? '互动开始日期' : '互动结束日期'
      notes.push(v ? `${what}改为：${v}` : `清空了${what}`)
      return null
    }
    case 'engage.engage_order': {
      if (!isEngageOrder(v)) return '回复顺序只能选列出的几种'
      getStage(def, 'engage').engage_order = v
      notes.push(engageOrderNote(v))
      return null
    }
    default:
      return '不支持修改这一项'
  }
}

// ───────── 岗位的工作节点（契约第 26 节） ─────────

export type FlowPath =
  | { role: string; kind: 'custom' }
  | { role: string; kind: 'node'; id: string; field: 'name' | 'instruction' | 'enabled' | 'after' }

const FLOW_FIELDS = ['name', 'instruction', 'enabled', 'after'] as const
const STAFF_FIELDS = ['name', 'duty', 'enabled', 'after'] as const
/** 员工 id：`s_` 加 4 位（契约第 26.3 节） */
const STAFF_ID = /^s_[a-z0-9]{4}$/

/**
 * 解析 flow.* 指令的 path（契约第 26.2、26.3 节）：
 *   flow.<role>.custom                 → add（value = {name, instruction, after}）/ remove（value = 节点 id）
 *   flow.<role>.node.<id>.<field>      → set，field 是 name / instruction / enabled / after
 * `<role>` 是五个岗位的 key，或自己加的员工的 id（这里只看格式像不像，员工在不在由指令校验去查）。
 * 格式不对返回 null。
 */
export function parseFlowPath(path: string): FlowPath | null {
  const parts = path.split('.')
  if (parts[0] !== 'flow') return null
  const role = parts[1] ?? ''
  if (!isRoleKey(role) && !STAFF_ID.test(role)) return null
  if (parts.length === 3 && parts[2] === 'custom') return { role, kind: 'custom' }
  if (parts.length === 5 && parts[2] === 'node' && parts[3]) {
    const field = FLOW_FIELDS.find((f) => f === parts[4])
    return field ? { role, kind: 'node', id: parts[3], field } : null
  }
  return null
}

const text = (v: unknown) => (typeof v === 'string' ? v.trim() : '')

/** 生成一个没用过的 id：前缀加 4 位小写字母和数字 */
function newId(prefix: string, taken: (id: string) => boolean): string {
  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789'
  for (;;) {
    let id = prefix
    for (let i = 0; i < 4; i++) id += chars[Math.floor(Math.random() * chars.length)]
    if (!taken(id)) return id
  }
}

/** 一句要求能不能用：1–300 字，并且过文本检查（契约第 26.2 节：instruction 同样过文本检查） */
function instructionError(v: string): string | null {
  if (v.length < 1 || v.length > CUSTOM_INSTRUCTION_MAX) return `要求要写 1–${CUSTOM_INSTRUCTION_MAX} 个字`
  const blocked = checkText(v).hits.filter((h) => h.level === 'block')
  return blocked.length ? `这句要求没通过文本检查：不能带${blocked.map((h) => h.word).join('、')}` : null
}

function ownerName(def: WorkflowDefinition, owner: string): string {
  return isRoleKey(owner) ? ROLE_NAMES[owner] : `员工「${def.staff?.find((s) => s.id === owner)?.name ?? ''}」`
}

/** 顺着 after 往前走，会不会走回 self（会 = 形成环）。`start` 是打算排在它后面的那一位。 */
function loopsBack(items: readonly { id: string; after: string }[], self: string, start: string): boolean {
  let cur: string | undefined = start
  for (let i = 0; cur && i <= items.length; i++) {
    if (cur === self) return true
    cur = items.find((x) => x.id === cur)?.after
  }
  return false
}

/** 改一个岗位（或员工）里自己加的步骤 */
function applyFlowOp(def: WorkflowDefinition, op: Op, notes: string[]): string | null {
  const p = parseFlowPath(op.path)
  if (!p) return '修改路径不对'
  const owner = p.role
  if (!isRoleKey(owner) && !def.staff?.some((s) => s.id === owner)) return '没有这个员工'
  const system = systemNodesOf(owner)
  const cur = customNodesOf(def, owner)
  const who = ownerName(def, owner)
  const nameOf = (id: string) => system.find((n) => n.id === id)?.name ?? cur.find((c) => c.id === id)?.name ?? ''
  // 员工没有系统节点，所以它的第一步可以排在「空」后面
  const anchorOk = (id: string) => (id === '' ? !isRoleKey(owner) : system.some((n) => n.id === id) || cur.some((c) => c.id === id))
  const list = () => ((def.flows ??= {})[owner] ??= { custom: [] }).custom

  if (p.kind === 'custom') {
    if (op.op === 'add') {
      const v = op.value as { name?: unknown; instruction?: unknown; after?: unknown } | null
      if (!v || typeof v !== 'object') return '要写清楚这一步的名称、要求和排在哪一步后面'
      const name = text(v.name)
      const instruction = text(v.instruction)
      if (name.length < 1 || name.length > CUSTOM_NAME_MAX) return `名称要写 1–${CUSTOM_NAME_MAX} 个字`
      const bad = instructionError(instruction)
      if (bad) return bad
      if (cur.length >= MAX_CUSTOM_NODES) return `${who}最多加 ${MAX_CUSTOM_NODES} 步，已经加满了`
      const after = typeof v.after === 'string' ? v.after : ''
      if (!anchorOk(after)) return '要排在它后面的那一步不存在'
      const id = newId('c_', (x) => cur.some((c) => c.id === x) || system.some((n) => n.id === x))
      list().push({ id, name, instruction, enabled: true, after })
      notes.push(`给${who}加了一步「${name}」`)
      return null
    }
    if (op.op === 'remove') {
      const id = typeof op.value === 'string' ? op.value : ''
      if (system.some((n) => n.id === id)) return '系统步骤不能删除'
      const node = cur.find((c) => c.id === id)
      if (!node) return '没有这一步'
      // 排在它后面的步骤改接到它原来排在后面的那一步
      for (const c of cur) if (c.after === id) c.after = node.after
      const rest = cur.filter((c) => c.id !== id)
      if (rest.length) def.flows![owner] = { custom: rest }
      else delete def.flows![owner]
      notes.push(`删掉了${who}的「${node.name}」`)
      return null
    }
    return '自己加的步骤只能添加或删除'
  }

  if (op.op !== 'set') return '这一项只支持直接设置'
  if (system.some((n) => n.id === p.id)) return p.field === 'enabled' ? '系统步骤的开关不在这里改' : '系统步骤不能改名、改要求或挪位置'
  const node = cur.find((c) => c.id === p.id)
  if (!node) return '没有这一步'
  const v = op.value
  if (p.field === 'name') {
    const name = text(v)
    if (name.length < 1 || name.length > CUSTOM_NAME_MAX) return `名称要写 1–${CUSTOM_NAME_MAX} 个字`
    notes.push(`「${node.name}」改名叫「${name}」`)
    node.name = name
    return null
  }
  if (p.field === 'instruction') {
    const instruction = text(v)
    const bad = instructionError(instruction)
    if (bad) return bad
    node.instruction = instruction
    notes.push(`改了「${node.name}」的要求`)
    return null
  }
  if (p.field === 'enabled') {
    if (typeof v !== 'boolean') return '只能打开或关闭'
    node.enabled = v
    notes.push(v ? `打开了${who}的「${node.name}」` : `关掉了${who}的「${node.name}」`)
    return null
  }
  if (typeof v !== 'string' || !anchorOk(v)) return '要排在它后面的那一步不存在'
  if (v === node.id) return '不能排在自己后面'
  if (loopsBack(cur, node.id, v)) return '不能排到原本排在它后面的步骤后面'
  node.after = v
  // 后放的紧跟锚点：挪过的排到数组最后（见 lib/flowNodes.ts 开头的说明）
  const arr = list()
  arr.splice(arr.indexOf(node), 1)
  arr.push(node)
  notes.push(v ? `把「${node.name}」挪到「${nameOf(v)}」后面` : `把「${node.name}」挪到最前面`)
  return null
}

/** 增减、调整自己加的员工（契约第 26.3 节） */
function applyStaffOp(def: WorkflowDefinition, op: Op, notes: string[]): string | null {
  const parts = op.path.split('.')
  const staff = def.staff ?? []
  const nameOf = (id: string) => (isRoleKey(id) ? ROLE_NAMES[id] : `「${staff.find((s) => s.id === id)?.name ?? ''}」`)
  const anchorOk = (id: string) => isRoleKey(id) || staff.some((s) => s.id === id)

  if (parts.length === 1) {
    if (op.op === 'add') {
      const v = op.value as { name?: unknown; duty?: unknown; after?: unknown; first?: unknown } | null
      if (!v || typeof v !== 'object') return '要写清楚员工的名字、职责和接在谁后面'
      const name = text(v.name)
      const duty = text(v.duty)
      if (name.length < 1 || name.length > STAFF_NAME_MAX) return `名字要写 1–${STAFF_NAME_MAX} 个字`
      if (duty.length > STAFF_DUTY_MAX) return `职责最多写 ${STAFF_DUTY_MAX} 个字`
      if (staff.length >= MAX_STAFF) return `最多加 ${MAX_STAFF} 个员工，已经加满了`
      const after = typeof v.after === 'string' ? v.after : ''
      if (!anchorOk(after)) return '要接在它后面的那一位不存在'
      // 可选的 first：加员工的同时带上它的第一条要求，同一条指令、同一个版本（契约第 26.3 节）。
      // 先把要求校验完再动数据：要求不合格时整条指令都不生效，不会留下一个没有要求的员工。
      let first: { name: string; instruction: string } | null = null
      if (v.first !== undefined && v.first !== null) {
        const f = v.first as { name?: unknown; instruction?: unknown }
        if (typeof f !== 'object') return '第一条要求要写清楚名称和内容'
        first = { name: text(f.name), instruction: text(f.instruction) }
        if (first.name.length < 1 || first.name.length > CUSTOM_NAME_MAX) return `第一条要求的名称要写 1–${CUSTOM_NAME_MAX} 个字`
        const bad = instructionError(first.instruction)
        if (bad) return bad
      }
      const id = newId('s_', (x) => staff.some((s) => s.id === x))
      def.staff = [...staff, { id, name, duty, enabled: true, after }]
      if (first) (def.flows ??= {})[id] = { custom: [{ id: newId('c_', () => false), name: first.name, instruction: first.instruction, enabled: true, after: '' }] }
      notes.push(first ? `加了员工「${name}」，接在${nameOf(after)}后面，带一条要求「${first.name}」` : `加了员工「${name}」，接在${nameOf(after)}后面`)
      return null
    }
    if (op.op === 'remove') {
      const id = typeof op.value === 'string' ? op.value : ''
      const gone = staff.find((s) => s.id === id)
      if (!gone) return isRoleKey(id) ? '固定岗位不能撤掉' : '没有这个员工'
      const steps = customNodesOf(def, id).length
      // 排在它后面的员工改接到它原来接的那一位；它的步骤一并删除
      const rest = staff.filter((s) => s.id !== id).map((s) => (s.after === id ? { ...s, after: gone.after } : s))
      if (rest.length) def.staff = rest
      else delete def.staff
      if (def.flows) delete def.flows[id]
      notes.push(steps ? `撤掉了员工「${gone.name}」和它的 ${steps} 步要求` : `撤掉了员工「${gone.name}」`)
      return null
    }
    return '员工只能添加或撤掉'
  }

  const field = parts.length === 3 ? STAFF_FIELDS.find((f) => f === parts[2]) : undefined
  if (!field) return '修改路径不对'
  if (op.op !== 'set') return '这一项只支持直接设置'
  const one = staff.find((s) => s.id === parts[1])
  if (!one) return isRoleKey(parts[1]) ? '固定岗位不能这样改' : '没有这个员工'
  const v = op.value
  if (field === 'name') {
    const name = text(v)
    if (name.length < 1 || name.length > STAFF_NAME_MAX) return `名字要写 1–${STAFF_NAME_MAX} 个字`
    notes.push(`员工「${one.name}」改名叫「${name}」`)
    one.name = name
    return null
  }
  if (field === 'duty') {
    if (typeof v !== 'string' || v.trim().length > STAFF_DUTY_MAX) return `职责最多写 ${STAFF_DUTY_MAX} 个字`
    one.duty = v.trim()
    notes.push(`改了员工「${one.name}」的职责`)
    return null
  }
  if (field === 'enabled') {
    if (typeof v !== 'boolean') return '只能启用或停用'
    one.enabled = v
    notes.push(v ? `重新启用了员工「${one.name}」` : `停用了员工「${one.name}」`)
    return null
  }
  if (typeof v !== 'string' || !anchorOk(v)) return '要接在它后面的那一位不存在'
  if (v === one.id) return '不能接在自己后面'
  if (loopsBack(staff, one.id, v)) return '不能接到原本排在它后面的员工后面'
  one.after = v
  // 后放的紧跟锚点：挪过的排到数组最后
  def.staff = [...staff.filter((s) => s !== one), one]
  notes.push(`把员工「${one.name}」挪到${nameOf(v)}后面`)
  return null
}

// ───────── 节点此刻的状态（只用真实记录，拿不准就留空） ─────────

interface NodeRun {
  state?: FlowNodeState
  line?: string
}

/** 制作步骤属于创作岗位的哪个系统节点 */
const STEP_NODE: Record<string, string> = { write: 'copy', script: 'copy', images: 'media', clips: 'media', voice: 'media', compose: 'media', cover: 'media' }

/** 记在内容制作步骤里的「按你的要求」：key 是 `note:<岗位或员工>:<节点 id>` */
const noteKey = (owner: string, id: string) => `note:${owner}:${id}`

/** 正在做的内容里，哪条现在做到哪一步（只取最早开始的一条，画布上同时只有一个节点在转） */
function runningStep(d: DemoDB): { content: ContentRec; step: ContentProgress } | null {
  for (const c of d.contents) {
    if (c.status !== 'generating') continue
    const step = c.progress.find((p) => p.state === 'running')
    if (step) return { content: c, step }
  }
  return null
}

/** 五个固定岗位里每个节点的状态。键是 `<岗位>.<节点 id>`。团队暂停时什么都不标。 */
function systemRuns(d: DemoDB): Record<string, NodeRun> {
  const out: Record<string, NodeRun> = {}
  const wf = d.workflow
  if (!wf || wf.status === 'paused') return out
  const def = wf.definition
  const today = bjDay()
  const live = d.contents.filter((c) => c.status !== 'archived')

  // 策划：本周排了几个选题
  const [ws, we] = planWindow(today)
  const weekTopics = d.topics.filter((t) => t.planned_date >= ws && t.planned_date <= we && t.status !== 'skipped')
  if (weekTopics.length) out['planner.topics'] = { line: `本周排了 ${weekTopics.length} 个选题` }

  // 创作：正在做哪一步，今天做好几条
  const run = runningStep(d)
  const runNode = run ? STEP_NODE[run.step.key] : undefined
  if (run && runNode) out[`creator.${runNode}`] = { state: 'running', line: `正在给《${run.content.title}》${run.step.label}` }
  const producedToday = live.filter((c) => dayOf(c.produced_at) === today)
  if (producedToday.length) {
    const last = producedToday.reduce((a, b) => (Date.parse(a.produced_at ?? '') > Date.parse(b.produced_at ?? '') ? a : b))
    out['creator.quality'] = { line: `今天 ${bjTime(Date.parse(last.produced_at ?? ''))} 做完第 ${producedToday.length} 条` }
  }

  // 你来拍板：有几条等确认
  const drafts = live.filter((c) => c.status === 'draft')
  const approvedToday = live.filter((c) => dayOf(c.approved_at) === today)
  if (getStage(def, 'review').mode === 'manual') {
    if (drafts.length) out['reviewer.approval'] = { state: 'waiting', line: `有 ${drafts.length} 条内容等你确认` }
    else if (approvedToday.length) out['reviewer.approval'] = { line: `今天确认了 ${approvedToday.length} 条` }
  }

  // 发布：账号、下一条什么时候发、正在发哪条、今天留了几张截图
  const usable = usableAccounts(d)
  out['publisher.account'] = usable.length ? { line: `${usable.length} 个账号可以发` } : { state: 'blocked', line: '还没有能发内容的账号' }
  const waiting = d.publications.filter((p) => p.state === 'scheduled' && p.scheduled_at).sort((a, b) => Date.parse(a.scheduled_at!) - Date.parse(b.scheduled_at!))
  if (waiting[0]) out['publisher.schedule'] = { line: `下一条${whenText(Date.parse(waiting[0].scheduled_at!))}发` }
  const sending = d.publications.find((p) => p.state === 'publishing' || p.state === 'queued')
  if (sending) out['publisher.publish'] = { state: 'running', line: `正在发《${d.contents.find((c) => c.id === sending.content_id)?.title ?? ''}》` }
  const shots = d.publications.filter((p) => p.state === 'published' && p.artifact_id && dayOf(p.published_at) === today)
  if (shots.length) out['publisher.evidence'] = { line: `今天留了 ${shots.length} 张截图` }

  // 获客：没开就什么都不标
  if (getStage(def, 'engage').enabled) {
    if (!usable.length) out['engager.scan'] = { state: 'blocked', line: '获客需要一个已连接的账号' }
    else {
      const scan = d.campaigns.find((c) => c.status === 'active' && c.last_scan_at)
      if (scan?.last_scan_at) out['engager.scan'] = { line: `上次搜索：${whenText(Date.parse(scan.last_scan_at))}` }
    }
    const leadsToday = d.leads.filter((l) => dayOf(l.created_at) === today)
    if (leadsToday.length) out['engager.filter'] = { line: `今天留下 ${leadsToday.length} 条评论` }
    const prospects = d.leads.filter((l) => PROSPECT_STATES.includes(l.status))
    if (prospects.length) out['engager.score'] = { line: `筛出 ${prospects.length} 位潜在客户` }
    const visited = prospects.filter((l) => l.nurture?.state === 'done').length
    const visiting = prospects.filter((l) => l.nurture?.state === 'visiting' || l.nurture?.state === 'engaging').length
    if (visiting) out['engager.nurture'] = { state: 'running', line: `正在和 ${visiting} 位互动` }
    else if (visited) out['engager.nurture'] = { line: `已经和 ${visited} 位互动过` }
    const replyDrafts = d.actions.filter((a) => a.state === 'draft')
    if (replyDrafts.length) out['engager.approval'] = { state: 'waiting', line: `有 ${replyDrafts.length} 条回复等你确认` }
    const sent = d.actions.filter((a) => a.state === 'sent' && dayOf(a.sent_at) === today)
    if (sent.length) out['engager.send'] = { line: `今天发出 ${sent.length} 条回复` }
  }
  return out
}

/** 这条内容的制作记录里带了哪些「按你的要求」（applyFlowNotes 写进 extra 的） */
function notesOf(c: ContentRec): { id: string; owner: string }[] {
  const list = c.extra?.flow_notes
  return Array.isArray(list) ? (list as { id: string; owner: string }[]) : []
}

/**
 * 每个岗位和每个员工的节点，按执行顺序排好：21 个系统节点加当前定义里的自定义节点；员工只有自定义节点。
 * 有开关的系统节点按它绑定的字段算 enabled；团队还没搭建时所有节点都是 off。
 * state、state_line 来自演示数据里的真实记录（systemRuns），没有记录就是 idle、不写状态。
 */
export function flowsOut(d: DemoDB): Record<string, RoleFlow> {
  const def = d.workflow?.definition ?? null
  const paused = d.workflow?.status === 'paused'
  const runs = systemRuns(d)
  const running = paused ? null : runningStep(d)
  const engageOn = def ? getStage(def, 'engage').enabled : false
  const out: Record<string, RoleFlow> = {}

  for (const m of chainOrder(def?.staff)) {
    const owner = m.id
    const system = systemNodesOf(owner)
    const custom = customNodesOf(def, owner)
    const staffOn = m.kind === 'role' || !!def?.staff?.find((s) => s.id === owner)?.enabled
    // 整个不在干活：团队没搭、暂停了、获客没开、员工停用了
    const resting = !def || paused || !staffOn || (owner === 'engager' && !engageOn)
    const nodes: FlowNode[] = []
    for (const id of orderNodeIds(owner, custom)) {
      const sys = system.find((n) => n.id === id)
      if (sys) {
        const enabled = !def ? false : sys.toggle ? paramValue(sys.toggle.path, def, d.profile) === sys.toggle.on : true
        const run = resting || !enabled ? undefined : runs[`${owner}.${id}`]
        nodes.push({ ...sys, system: true, enabled, instruction: null, state: resting || !enabled ? 'off' : (run?.state ?? 'idle'), state_line: run?.line ?? null })
        continue
      }
      const c = custom.find((x) => x.id === id)
      if (!c) continue
      const on = c.enabled && !resting
      const used = d.contents.filter((x) => notesOf(x).some((n) => n.id === c.id && n.owner === owner)).length
      const live = on && running?.step.key === noteKey(owner, c.id)
      nodes.push({
        id: c.id,
        name: c.name,
        description: '',
        type: 'custom',
        system: false,
        enabled: c.enabled,
        locked: false,
        lock_reason: null,
        toggle: null,
        params: [],
        instruction: c.instruction,
        state: !on ? 'off' : live ? 'running' : 'idle',
        state_line: live ? `正在用在《${running!.content.title}》上` : used ? `已经用在 ${used} 条内容上` : null,
      })
    }
    out[owner] = { role: owner, nodes }
  }
  return out
}

/** 这个固定岗位此刻是不是在干活（和 views.ts 的 teamOut 里 state === 'working' 的口径一致） */
function roleWorking(d: DemoDB, role: RoleKey): boolean {
  const wf = d.workflow
  if (!wf || wf.status === 'paused') return false
  if (role === 'creator') return d.contents.some((c) => c.status === 'generating')
  if (role === 'publisher') return usableAccounts(d).length > 0 && d.publications.some((p) => p.state === 'publishing')
  if (role === 'engager') return getStage(wf.definition, 'engage').enabled && !d.actions.some((a) => a.state === 'draft')
  return false
}

/**
 * 自己加的员工，按链条顺序（契约第 26.3 节的 Staff）。
 * state：停用（或团队暂停）为 off；启用且它前面的固定岗位在干活为 working；其余 idle。
 * status_line 只说它接在谁后面（链条上它前面那一位）、有几条要求在生效，不编工作量。
 */
export function staffOut(d: DemoDB): Staff[] {
  const def = d.workflow?.definition
  const staff = def?.staff ?? []
  if (!def || !staff.length) return []
  const paused = d.workflow?.status === 'paused'
  const out: Staff[] = []
  // 「接在谁后面」说的是链条上它前面那一位：好几个员工的 after 指向同一位时，只有紧挨着的那个才是字面上的「接在它后面」
  let prev = ''
  for (const m of chainOrder(staff)) {
    const before = prev
    prev = m.id
    if (m.kind !== 'staff') continue
    const s = staff.find((x) => x.id === m.id)
    if (!s) continue
    const host = hostRoleOf(s.id, staff)
    const after = isRoleKey(before) ? ROLE_NAMES[before] : `「${staff.find((x) => x.id === before)?.name ?? ''}」`
    const steps = customNodesOf(def, s.id)
    const active = steps.filter((c) => c.enabled).length
    const where = `接在${after}后面`
    const status_line = !s.enabled
      ? `已停用，${where}`
      : !steps.length
        ? `${where}，还没有要求`
        : !active
          ? `${where}，${steps.length} 条要求都关着`
          : host === 'publisher'
            ? `${where}，${active} 条要求只做备注`
            : `${where}，${active} 条要求在生效`
    // 没有开着的要求时它其实没活干：算待命，不说「在干活」（契约第 26.3 节）
    out.push({ ...s, state: !s.enabled || paused ? 'off' : active && roleWorking(d, host) ? 'working' : 'idle', status_line })
  }
  return out
}

// ───────── 把生效的要求记进内容的制作记录 ─────────

interface FlowNote {
  id: string
  owner: string
  host: RoleKey
  name: string
  instruction: string
}

/** 现在生效的补充要求，按链条顺序：启用的自定义节点；员工的交给它前面最近的固定岗位，停用的员工不算。 */
function activeNotes(def: WorkflowDefinition): FlowNote[] {
  const out: FlowNote[] = []
  for (const m of chainOrder(def.staff)) {
    if (m.kind === 'staff' && !def.staff?.find((s) => s.id === m.id)?.enabled) continue
    const host = m.kind === 'role' ? (m.id as RoleKey) : hostRoleOf(m.id, def.staff)
    const custom = customNodesOf(def, m.id)
    for (const id of orderNodeIds(m.id, custom)) {
      const c = custom.find((x) => x.id === id)
      if (c?.enabled) out.push({ id: c.id, owner: m.id, host, name: c.name, instruction: c.instruction })
    }
  }
  return out
}

/**
 * 推进函数（sim.ts 的 tick() 在推进制作进度之前调用）：一条内容开始制作后，把此刻生效的要求记进它的制作记录。
 * - 交给创作的（创作岗位自己的，和接在创作后面的员工的）：在写文案之后加一步「按你的要求：……」；
 * - 交给你来拍板的：在最后加一步「按你的要求检查：……」。
 * 这些步骤只是记录，演示里不会真的改写生成的文案（doStep 不认识这些 key，什么都不做）。
 * 完整的要求原文另存在 `content.extra.flow_notes`：[{id, owner, host, name, instruction, text}]，text 形如「按你的要求：……」；
 * views.ts 的 contentOut() 把它输出成 `Content.flow_notes`（[{role, name, instruction}]，role = owner）。
 * 只往还没开始的位置插：已经做完和正在做的步骤，时间和状态都不动。
 */
export function applyFlowNotes(d: DemoDB, _now?: number): void {
  const def = d.workflow?.definition
  if (!def) return
  let notes: FlowNote[] | null = null
  for (const c of d.contents) {
    if (c.status !== 'generating' || !c.gen) continue
    const extra = (c.extra ??= {})
    // 每一轮制作只记一次；重新制作（startGen 换了开始时间）会再记
    if (extra.flow_gen === c.gen.start) continue
    extra.flow_gen = c.gen.start
    notes ??= activeNotes(def)
    const write = notes.filter((n) => n.host === 'creator')
    const check = notes.filter((n) => n.host === 'reviewer')
    extra.flow_notes = [
      ...write.map((n) => ({ id: n.id, owner: n.owner, host: n.host, name: n.name, instruction: n.instruction, text: `按你的要求：${n.instruction}` })),
      ...check.map((n) => ({ id: n.id, owner: n.owner, host: n.host, name: n.name, instruction: n.instruction, text: `按你的要求检查：${n.instruction}` })),
    ]
    if (!write.length && !check.length) continue
    const steps = c.gen.steps
    // 「现在做到哪一步」按界面上已经显示过的进度算（c.progress 是上一次推进的结果），不按时间算：
    // 两次请求之间隔得久时，时间上可能已经过了好几步，但谁也没看到过，照样可以把要求插在写文案后面。
    let cur = c.progress.findIndex((p) => p.state !== 'done')
    if (cur < 0) cur = steps.length
    const ms = Math.round(900 * timing.scale)
    const copyAt = steps.findIndex((s) => s.key === 'write' || s.key === 'script')
    const at = Math.min(steps.length, Math.max(copyAt + 1, cur + 1))
    steps.splice(at, 0, ...write.map((n) => ({ key: noteKey(n.owner, n.id), label: `按你的要求：${n.name}`, ms })))
    steps.push(...check.map((n) => ({ key: noteKey(n.owner, n.id), label: `按你的要求检查：${n.name}`, ms })))
    const before = c.progress
    c.progress = steps.map((s) => before.find((p) => p.key === s.key) ?? { key: s.key, label: s.label, state: 'pending' })
  }
}

// ───────── 演示数据里的示例 ─────────

/**
 * 已接账号之后的阶段放两样示例，商家一打开就知道这东西能干什么：
 * 创作岗位里一条自己加的要求（「标题不用感叹号」），和一个自己加的员工（「错别字检查」，接在创作后面，带一条要求）。
 * 直接写进定义，并同步到最新一个版本的快照里（否则一撤销它们就不见了）。id 写死，方便演示和测试引用。
 */
export function seedFlows(d: DemoDB, stage: StageKey): void {
  if (!d.workflow || stage === 'fresh' || stage === 'built') return
  const node: CustomNodeDef = { id: 'c_demo1', name: '标题不用感叹号', instruction: '标题里不要用感叹号，语气平实一点。', enabled: true, after: 'copy' }
  const helper: StaffDef = { id: 's_demo', name: '错别字检查', duty: '写好的文案再过一遍，把错别字和多余的标点改掉', enabled: true, after: 'creator' }
  const helperStep: CustomNodeDef = { id: 'c_demo2', name: '检查错别字', instruction: '通读一遍正文，把错别字、重复的字和多余的标点改掉。', enabled: true, after: '' }
  const put = (def: WorkflowDefinition) => {
    const flows = (def.flows ??= {})
    const creator = (flows.creator ??= { custom: [] })
    if (!creator.custom.some((c) => c.id === node.id)) creator.custom.push({ ...node })
    const staff = (def.staff ??= [])
    if (!staff.some((s) => s.id === helper.id)) {
      staff.push({ ...helper })
      flows[helper.id] = { custom: [{ ...helperStep }] }
    }
  }
  put(d.workflow.definition)
  const latest = d.revisions[0]
  if (latest) put(latest.snapshot.definition)
}
