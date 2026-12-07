/** 团队页几个文件共用的东西：岗位状态怎么叫、干法怎么写成一句话、改干法的请求、链条上有谁、撤销提示。 */

import { useQueryClient } from '@tanstack/react-query'
import { useState, useSyncExternalStore } from 'react'

import { toast } from '@/components/ui/feedback'
import { api, ApiError } from '@/lib/api'
import { chainOrder, customNodesOf, hostRoleOf, HOST_EFFECT, isRoleKey as isRole } from '@/lib/flowNodes'
import { showApiError } from '@/lib/queries'
import {
  FORMAT_NAMES,
  ROLE_NAMES,
  stageOf,
  type Op,
  type Revision,
  type Role,
  type RoleKey,
  type Staff,
  type StaffDef,
  type Team,
  type UseAssets,
  type Workflow,
} from '@/lib/studio'
import { studioKeys } from '@/lib/studioQueries'
import type { Account, PlatformInfo } from '@/lib/types'

export const ROLE_KEYS: RoleKey[] = ['planner', 'creator', 'reviewer', 'publisher', 'engager']

export function isRoleKey(v: string | null | undefined): v is RoleKey {
  return isRole(v)
}

export const USE_ASSETS_NAMES: Record<UseAssets, string> = {
  prefer_upload: '优先用我上传的',
  upload_only: '只用我上传的',
  ai_only: '全部由 AI 生成',
}

/**
 * 把 n 张卡片分成尽量平均的几排，每排不超过 max 张，多出来的放在前面几排。
 * 每排最多 5 张时：5 → [5]，6 → [3, 3]，7 → [4, 3]，9 → [5, 4]，11 → [4, 4, 3]。
 * 这样不会出现「一排排满、下一排只剩一两张」。
 */
export function rowPlan(n: number, max: number): number[] {
  if (n <= 0) return []
  const rows = Math.ceil(n / max)
  const base = Math.floor(n / rows)
  const extra = n % rows
  return Array.from({ length: rows }, (_, i) => base + (i < extra ? 1 : 0))
}

/** 三个宽度档各自一排最多放几张：笔记本 3 张，大一点的 4 张，宽屏 5 张。平板固定两列，手机一列。 */
const GRID_MAX = { lg: 3, xl: 4, wide: 5 } as const
type GridTier = keyof typeof GRID_MAX

// 类名都写全，Tailwind 才扫得到
const GRID_COLS: Record<GridTier, Record<number, string>> = {
  lg: { 1: 'lg:grid-cols-1', 2: 'lg:grid-cols-2', 3: 'lg:grid-cols-3' },
  xl: { 1: 'xl:grid-cols-1', 2: 'xl:grid-cols-2', 3: 'xl:grid-cols-3', 4: 'xl:grid-cols-4' },
  wide: { 1: 'min-[1400px]:grid-cols-1', 2: 'min-[1400px]:grid-cols-2', 3: 'min-[1400px]:grid-cols-3', 4: 'min-[1400px]:grid-cols-4', 5: 'min-[1400px]:grid-cols-5' },
}
const ROW_START: Record<GridTier, [string, string]> = {
  lg: ['lg:col-start-1', 'lg:col-start-auto'],
  xl: ['xl:col-start-1', 'xl:col-start-auto'],
  wide: ['min-[1400px]:col-start-1', 'min-[1400px]:col-start-auto'],
}
const ARROW: Record<GridTier, [string, string]> = {
  lg: ['lg:flex', 'lg:hidden'],
  xl: ['xl:flex', 'xl:hidden'],
  wide: ['min-[1400px]:flex', 'min-[1400px]:hidden'],
}
const TIERS: GridTier[] = ['lg', 'xl', 'wide']

/** 第 index 张（从 0 起）在这一档里是不是一排的第一张、最后一张 */
function rowEdge(index: number, total: number, tier: GridTier): { first: boolean; last: boolean } {
  let start = 0
  for (const size of rowPlan(total, GRID_MAX[tier])) {
    if (index < start + size) return { first: index === start, last: index === start + size - 1 }
    start += size
  }
  return { first: false, last: true }
}

/**
 * 成员栅格：手机一列，平板两列，再宽按人数算（见 rowPlan）。骨架屏和正式内容用同一套。
 * 每张卡片占六行（subgrid），同一排的卡片里各块上下对齐；所有卡片一样宽，人少的那一排右边留空。
 */
export function roleGridClass(total: number): string {
  return ['grid grid-cols-1 gap-5 sm:grid-cols-2', ...TIERS.map((t) => GRID_COLS[t][rowPlan(total, GRID_MAX[t])[0] ?? 1])].join(' ')
}
/** 五个固定岗位（没加员工）时的栅格，骨架屏用 */
export const ROLE_GRID = roleGridClass(5)
export const CARD_ROWS = 'row-span-6 grid grid-rows-subgrid gap-y-4'

/** 卡片在栅格里的位置：每一排的第一张从第一列起（人少的那一排不会接到上一排后面）。 */
export function cardPlaceClass(index: number, total: number): string {
  return TIERS.map((t) => ROW_START[t][rowEdge(index, total, t).first ? 0 : 1]).join(' ')
}

/**
 * 卡片右边的接力箭头：只在右边紧挨着下一张卡片时出现（这一排的最后一张不要）。
 * 平板两列按单双数算，再宽的三档按 rowPlan 排出来的每一排算。
 */
export function arrowRightClass(index: number, total: number): string {
  return ['hidden', (index + 1) % 2 ? 'sm:flex' : 'sm:hidden', ...TIERS.map((t) => ARROW[t][rowEdge(index, total, t).last ? 1 : 0])].join(' ')
}

export interface RoleBadge {
  label: string
  className: string
  /** 正在干活：标签里带一个闪动的小点 */
  live?: boolean
}

/** 状态标签：在干活蓝、干完了绿、等你橙、卡住了红、暂停或没开启灰。「你来拍板」是用户自己，叫法单独写。 */
export function roleBadge(role: Role, paused: boolean): RoleBadge {
  if (role.key === 'reviewer') {
    if (role.state === 'waiting') return { label: '等你拍板', className: 'pill pill-warning' }
    if (role.state === 'off') return { label: '不用你确认', className: 'pill' }
    return { label: '没有待办', className: 'pill' }
  }
  if (role.state === 'working') return { label: '在干活', className: 'pill pill-accent', live: true }
  if (role.state === 'idle') return { label: '今天干完了', className: 'pill pill-positive' }
  if (role.state === 'waiting') return { label: '等你', className: 'pill pill-warning' }
  if (role.state === 'blocked') return { label: '卡住了', className: 'pill pill-negative' }
  const neverOn = role.key === 'engager' && role.config?.enabled === false
  return { label: paused && !neverOn ? '已暂停' : '没开启', className: 'pill' }
}

/**
 * 自己加的员工的状态标签：跟着前面的岗位在干活是蓝，停用是灰，其余是「待命」。
 * `active` 是它开着的要求有几条：一条都没有时它什么都不做，不能标「在干活」。
 */
export function staffBadge(staff: Staff, paused: boolean, active?: number): RoleBadge {
  if (!staff.enabled) return { label: '已停用', className: 'pill' }
  if (paused) return { label: '已暂停', className: 'pill' }
  if (active === 0) return { label: '还没有要求', className: 'pill' }
  if (staff.state === 'working') return { label: '在干活', className: 'pill pill-accent', live: true }
  return { label: '待命', className: 'pill pill-positive' }
}

/** 这个岗位现在要你去做的事：缺条件时用接口给的去处，等你确认时去对应的列表。 */
export function roleAction(role: Role): { label: string; to: string } | null {
  if (role.blocker) return { label: role.blocker.cta_label, to: role.blocker.cta_path }
  if (role.state !== 'waiting') return null
  if (role.key === 'reviewer') return { label: '去拍板', to: '/content?stage=review' }
  if (role.key === 'engager') return { label: '去确认回复', to: '/leads?tab=drafts' }
  return null
}

/** 能用来发内容的账号（平台支持发布的）。平台信息还没取到时先都算上。 */
export function publishAccounts(accounts: Account[] | undefined, platforms: PlatformInfo[] | undefined): Account[] {
  return (accounts ?? []).filter((a) => platforms?.find((p) => p.code === a.platform)?.capabilities.includes('publish') ?? true)
}

export function accountName(a: Account): string {
  return a.nickname || a.label || `账号 ${a.id}`
}

/** 发到哪：没指定账号等于用所有已连接的账号（契约 22.1）。账号还没取到时返回空串，先不写这半句。 */
function publishTargetText(ids: number[], accounts: Account[] | undefined, platforms: PlatformInfo[] | undefined): string {
  if (!accounts) return ''
  const live = publishAccounts(accounts, platforms).filter((a) => a.state === 'active')
  const picked = ids.length ? live.filter((a) => ids.includes(a.id)) : live
  if (!picked.length) return ids.length ? '选的账号现在都用不了' : '还没连接账号'
  return picked.length === 1 ? `发到「${accountName(picked[0])}」` : `发到 ${picked.length} 个账号`
}

/** 岗位现在的干法，写成一句人话。 */
export function configLine(
  key: RoleKey,
  wf: Workflow | null | undefined,
  accounts?: Account[],
  platforms?: PlatformInfo[],
): string {
  if (!wf) return ''
  if (key === 'planner') {
    const s = stageOf(wf, 'plan')
    return s ? `每周 ${s.topics_per_week} 个选题，方向：${s.pillars.join('、')}` : ''
  }
  if (key === 'creator') {
    const s = stageOf(wf, 'create')
    if (!s) return ''
    const parts = [`做${s.formats.map((f) => FORMAT_NAMES[f]).join('、')}`, USE_ASSETS_NAMES[s.use_assets]]
    if (s.formats.includes('image_text')) parts.push(`每条 ${s.images_per_post} 张图`)
    return parts.join('，')
  }
  if (key === 'reviewer') {
    const s = stageOf(wf, 'review')
    return s?.mode === 'auto' ? '检查通过的内容直接发，不等你确认' : '每条内容先给你看，你点头才发'
  }
  if (key === 'publisher') {
    const s = stageOf(wf, 'publish')
    if (!s) return ''
    const target = publishTargetText(s.account_ids, accounts, platforms)
    return [`每天 ${s.per_day} 条`, s.slots.join('、'), target].filter(Boolean).join('，')
  }
  const s = stageOf(wf, 'engage')
  if (!s) return ''
  if (!s.enabled) return '还没开启'
  const acts = s.actions.map((a) => (a === 'reply' ? '回复评论' : '发私信')).join('、')
  const words = s.keywords.length
    ? `搜「${s.keywords.slice(0, 3).join('」「')}」${s.keywords.length > 3 ? '等' : ''}`
    : '还没设关键词'
  return `${words}，${s.min_score} 分以上${acts}`
}

// ───────── 链条上有谁（契约第 26.3 节） ─────────

/** 高级模式地址里 `role` 的取值：岗位 key、员工 id，或者这个词（整个团队的总图）。 */
export const WHOLE_TEAM = 'team'

/** 高级模式的地址：/team?role=<岗位、员工或 team>&advanced=1 */
export function advancedPath(target: string): string {
  return `/team?role=${encodeURIComponent(target)}&advanced=1`
}

/**
 * 自己加的员工，按链条顺序。`GET /team` 的 `staff` 是这一轮新加的，接口里还没有时
 * 从团队干法（`GET /workflow` 的 definition.staff）里读，状态只分停用和待命。
 */
export function staffOf(team: Team | null | undefined, wf: Workflow | null | undefined): Staff[] {
  if (team?.staff) return team.staff
  const defs = wf?.definition?.staff ?? []
  const out: Staff[] = []
  for (const m of chainOrder(defs)) {
    const s = m.kind === 'staff' ? defs.find((x) => x.id === m.id) : undefined
    if (s) out.push({ ...s, state: s.enabled ? 'idle' : 'off', status_line: '' })
  }
  return out
}

export type Member = { kind: 'role'; id: RoleKey; role: Role } | { kind: 'staff'; id: string; staff: Staff }

/**
 * 整条链：五个固定岗位加自己加的员工，按接力的先后。
 * `staff` 已经是链条顺序（接口给的，或 staffOf 排好的），这里只把每个员工放到它跟着的那个固定岗位后面，
 * 彼此的先后照原样；不能再按 `after` 重排一遍（接在同一位后面的几个会被排反）。
 */
export function membersOf(roles: Role[], staff: Staff[]): Member[] {
  const hostOf = (s: Staff): string => {
    let cur: string = s.after
    for (let i = 0; i <= staff.length && !isRole(cur); i++) cur = staff.find((x) => x.id === cur)?.after ?? ''
    return cur
  }
  const out: Member[] = []
  const placed = new Set<string>()
  for (const role of roles) {
    out.push({ kind: 'role', id: role.key, role })
    for (const s of staff) {
      if (hostOf(s) !== role.key) continue
      out.push({ kind: 'staff', id: s.id, staff: s })
      placed.add(s.id)
    }
  }
  // 接的那一位找不到了（数据不对）：排到最后，不让它消失
  for (const s of staff) if (!placed.has(s.id)) out.push({ kind: 'staff', id: s.id, staff: s })
  return out
}

/** 岗位叫它的名字，员工叫「名字」。 */
export function memberName(id: string, staff: readonly StaffDef[]): string {
  return isRole(id) ? ROLE_NAMES[id] : `「${staff.find((s) => s.id === id)?.name ?? '已撤掉的员工'}」`
}

/** 员工的要求：一共几条、几条开着、头几条叫什么。接口里的节点优先，没有就读团队干法。 */
export function staffSteps(id: string, team: Team | null | undefined, wf: Workflow | null | undefined): { total: number; active: number; names: string[] } {
  const nodes = team?.flows?.[id]?.nodes
  if (nodes) return { total: nodes.length, active: nodes.filter((n) => n.enabled).length, names: nodes.map((n) => n.name) }
  const custom = customNodesOf(wf?.definition, id)
  return { total: custom.length, active: custom.filter((c) => c.enabled).length, names: custom.map((c) => c.name) }
}

/**
 * 固定岗位里商家自己加的要求：一共几条、几条开着。接口里的节点优先，没有就读团队干法。
 * 只算挂在这个岗位自己名下的；接在它后面的员工的要求写在员工自己的卡片上。
 */
export function roleCustomSteps(key: RoleKey, team: Team | null | undefined, wf: Workflow | null | undefined): { total: number; active: number } {
  const nodes = team?.flows?.[key]?.nodes
  if (nodes) {
    const custom = nodes.filter((n) => !n.system)
    return { total: custom.length, active: custom.filter((n) => n.enabled).length }
  }
  const custom = customNodesOf(wf?.definition, key)
  return { total: custom.length, active: custom.filter((c) => c.enabled).length }
}

/**
 * 一条要求交给谁、起什么作用（契约第 26.2、26.3 节「作用」），写成一句话。
 * `after` 是岗位 key（岗位自己的要求，或接在它后面的员工）或员工 id；`subject` 是句子的主语。
 */
export function staffEffect(after: string, staff: readonly StaffDef[], subject = '它的要求'): { host: RoleKey; text: string; noteOnly: boolean } {
  const host = isRole(after) ? after : hostRoleOf(after, staff)
  const effect = HOST_EFFECT[host]
  const text = effect.note_only
    ? `轮到发布时内容已经定稿了，${subject}${effect.does}。`
    : `${subject}会交给${host === 'reviewer' ? '「你来拍板」这一岗' : ROLE_NAMES[host]}的 AI，${effect.does}。`
  return { host, text, noteOnly: effect.note_only }
}

/** 加员工时可以直接选的例子：只是预填，都能改。 */
export const STAFF_PRESETS: { name: string; duty: string; instruction: string }[] = [
  { name: '错别字检查', duty: '写好的文案再过一遍，把错别字改掉', instruction: '通读一遍正文，把错别字、重复的字和多余的标点改掉。' },
  { name: '加上门店地址', duty: '每条内容结尾带上门店地址和营业时间', instruction: '正文最后一行写上门店地址和营业时间。' },
  { name: '语气再口语一点', duty: '把文案改得像平时说话', instruction: '把书面的说法改成平时说话的口气，少用成语和排比。' },
]

// ───────── 改干法、撤销 ─────────

// 品牌定位也要重取：语气这类 profile.* 的字段也是通过改干法的接口改的
const REFRESH_KEYS = ['team', 'workflow', 'checklist', 'topics', 'profile']

/** 撤销、暂停、恢复之后要重新取的数据。 */
export function refreshTeam(qc: ReturnType<typeof useQueryClient>) {
  for (const key of REFRESH_KEYS) void qc.invalidateQueries({ queryKey: [key] })
}

/**
 * 刚改完的那一下，页面底部出一条带「撤销」的提示（UndoBar.tsx）。
 * 全站的 toast 不能带按钮，所以团队页自己放一条；同一时间只有一条，新的顶掉旧的。
 */
export interface UndoNotice {
  id: number
  text: string
}

let undoNotice: UndoNotice | null = null
let undoSeq = 0
const undoSubs = new Set<() => void>()

export function showUndoNotice(text: string): void {
  undoNotice = { id: ++undoSeq, text }
  undoSubs.forEach((fn) => fn())
}

export function clearUndoNotice(id?: number): void {
  if (id !== undefined && undoNotice?.id !== id) return
  undoNotice = null
  undoSubs.forEach((fn) => fn())
}

export function useUndoNotice(): UndoNotice | null {
  return useSyncExternalStore(
    (fn) => {
      undoSubs.add(fn)
      return () => undoSubs.delete(fn)
    },
    () => undoNotice,
    () => null,
  )
}

interface OpsResponse {
  workflow: Workflow
  team?: Team
  revision: Revision | null
  rejected: { op: Op; reason: string }[]
}

export interface SubmitResult {
  /** 请求本身成功了（不代表每一条都改成了，看 rejected） */
  ok: boolean
  revision: Revision | null
  rejected: { op: Op; reason: string }[]
  team?: Team
  workflow?: Workflow
}

/**
 * 改干法：一次提交一组修改，成功后团队、干法、选题都重新取一遍。
 * - `apply`：有没改成的就用 toast 说明，返回是否可以收起表单（普通模式的弹窗用）
 * - `submit`：返回每一条的结果，没改成的由调用的地方自己显示在对应的控件下面（画布的属性面板用）
 * 改成了的那部分，页面底部出一条带「撤销」的提示。
 */
export function useApplyOps() {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)

  const submit = async (ops: Op[], opts: { quiet?: boolean } = {}): Promise<SubmitResult> => {
    if (!ops.length) return { ok: true, revision: null, rejected: [] }
    setBusy(true)
    try {
      const res = await api.post<OpsResponse>('/workflow/ops', { ops })
      qc.setQueryData(studioKeys.workflow, res.workflow)
      if (res.team) qc.setQueryData(studioKeys.team, res.team)
      for (const key of REFRESH_KEYS) void qc.invalidateQueries({ queryKey: [key] })
      if (res.rejected.length && !opts.quiet) {
        toast.error(`有 ${res.rejected.length} 项没改成：${res.rejected.map((r) => r.reason).join('；')}`)
      }
      if (res.revision) showUndoNotice(`已调整：${res.revision.summary}`)
      return { ok: true, revision: res.revision, rejected: res.rejected, team: res.team, workflow: res.workflow }
    } catch (e) {
      showApiError(e)
      return { ok: false, revision: null, rejected: [] }
    } finally {
      setBusy(false)
    }
  }

  const apply = async (ops: Op[]): Promise<boolean> => {
    const r = await submit(ops)
    return r.ok && (!!r.revision || !r.rejected.length)
  }

  return { apply, submit, busy }
}

/** 撤销上一次改动。返回撤销成功与否；没有可撤销的改动时说明一句。 */
export async function undoLastChange(qc: ReturnType<typeof useQueryClient>): Promise<boolean> {
  try {
    const res = await api.post<{ revision?: Revision | null; team?: Team; workflow?: Workflow } | null>('/workflow/undo')
    if (res?.workflow) qc.setQueryData(studioKeys.workflow, res.workflow)
    if (res?.team) qc.setQueryData(studioKeys.team, res.team)
    refreshTeam(qc)
    toast.success(res?.revision?.summary ? `${res.revision.summary}，团队按之前的方式干活` : '已撤销上一次改动')
    return true
  } catch (e) {
    if (e instanceof ApiError && e.code === 'nothing_to_undo') toast('已经是最初的样子，没有可以撤销的改动')
    else showApiError(e)
    return false
  }
}
