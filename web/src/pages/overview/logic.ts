/**
 * 总览页的判断：今天最该做的一件事、团队接力的先后、账号和脉客助手的健康状况。
 * 都是纯函数，只看接口已经给的字段（契约第 25.3 节），不估算、不补数。
 */

import { platformName } from '@/lib/labels'
import { ROLE_ORDER, type Checklist, type ContentCounts, type Role, type RoleKey, type Staff, type Team } from '@/lib/studio'
import type { Account, Runner } from '@/lib/types'

/** 按北京时间的钟点打招呼。 */
export function greetingWord(at: Date = new Date()): string {
  const hour = new Date(at.getTime() + 8 * 3600_000).getUTCHours()
  if (hour < 5) return '夜深了'
  if (hour < 11) return '早上好'
  if (hour < 13) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
}

// ───────── 今天这一件事 ─────────

export type TodoKind = 'expired' | 'account' | 'approve' | 'problem' | 'replies' | 'blocked' | 'paused' | 'calm'

export interface Todo {
  kind: TodoKind
  /** 轮到商家动手（橙色语义）；false 时不硬塞主按钮 */
  turn: boolean
  title: string
  note: string
  cta?: { label: string; to: string }
}

export interface TodoInput {
  checklist?: Checklist
  counts?: ContentCounts
  /** 待确认的回复条数 */
  replies?: number
  team?: Team
  /** 套餐到期了：团队已经停下，别的事都排在续费后面 */
  expired?: boolean
  /** `/accounts` 的列表。没拿到就不传，按「还没接账号」说 */
  accounts?: Account[]
}

/**
 * 账号用不了的几种情况，按该先处理哪个排。标题要短（手机上一行放得下）：只带账号名，平台名放在说明里。
 * `note` 的参数是平台名。
 */
const STUCK: { state: Account['state']; what: string; note: (platform: string) => string }[] = [
  { state: 'need_login', what: '要重新登录', note: (p) => `重新扫码登录${p}之后，你通过的内容才会接着发出去。` },
  { state: 'risk_paused', what: '被平台暂停了', note: (p) => `${p}把这个账号暂停了，去账号页看一下原因。` },
  { state: 'login_pending', what: '在等你扫码', note: (p) => `扫码登录${p}之后，你通过的内容会按时发出去。` },
  { state: 'new', what: '还没扫码登录', note: (p) => `扫码登录${p}之后，你通过的内容会按时发出去。` },
  { state: 'paused', what: '被你暂停了', note: (p) => `这是你的${p}账号。恢复之后，你通过的内容才会发出去。` },
]

/** 账号接过了但一个能用的都没有时，挑最该处理的那一个说。一个账号都没有时返回 null。 */
function stuckAccountTodo(accounts: Account[] | undefined): Todo | null {
  const alive = accounts?.filter((a) => a.state !== 'removed') ?? []
  for (const item of STUCK) {
    const a = alive.find((x) => x.state === item.state)
    if (!a) continue
    const platform = platformName(a.platform)
    const name = a.nickname || a.label
    return {
      kind: 'account',
      turn: true,
      title: `${name ? `「${name}」` : `${platform}账号`}${item.what}`,
      note: item.note(platform),
      cta: { label: '去账号页', to: '/accounts' },
    }
  }
  return null
}

/**
 * 今天最该做的一件事。先后：套餐到期 → 接账号 → 拍板内容 → 没发出去的 → 待确认的回复 → 岗位缺条件 → 团队暂停 → 没事。
 * 接账号排在拍板前面，是因为没有账号时通过了也发不出去。
 */
export function pickTodo({ checklist, counts, replies = 0, team, expired, accounts }: TodoInput): Todo {
  if (expired) {
    return {
      kind: 'expired',
      turn: true,
      title: '套餐到期了，团队停下来了',
      note: '续上之后团队接着干活，排好的内容照常发出去。',
      cta: { label: '看看套餐', to: '/plan' },
    }
  }
  const next = checklist?.steps.find((s) => !s.done)
  if (next?.key === 'account') {
    // 接过账号、只是现在用不了（登录失效、被平台暂停、自己暂停了）：说清是哪个账号怎么了，不说「去接账号」
    const stuck = stuckAccountTodo(accounts)
    if (stuck) return stuck
    return {
      kind: 'account',
      turn: true,
      title: '接上你的发布账号',
      note: '接上之后，你通过的内容会按时发出去。',
      cta: { label: next.cta_label || '去连接', to: next.cta_path || '/accounts?connect=1' },
    }
  }
  const review = counts?.review ?? 0
  if (review > 0) {
    return {
      kind: 'approve',
      turn: true,
      title: `有 ${review} 条内容等你拍板`,
      note: '看一眼，没问题就通过；哪里不对，说一句让它改。',
      cta: { label: '去拍板', to: '/content?stage=review' },
    }
  }
  const problem = counts?.problem ?? 0
  if (problem > 0) {
    return {
      kind: 'problem',
      turn: true,
      title: `有 ${problem} 条内容没发出去`,
      note: '没做成或没发成，要你看一下原因。',
      cta: { label: '去处理', to: '/content?stage=problem' },
    }
  }
  if (replies > 0) {
    return {
      kind: 'replies',
      turn: true,
      title: `有 ${replies} 条回复等你确认`,
      note: '获客替你起草好了，发不发由你定。',
      cta: { label: '去确认', to: '/leads?tab=drafts' },
    }
  }
  const blocked = team?.roles.find((r) => r.state === 'blocked' && r.blocker)
  if (blocked?.blocker) {
    return {
      kind: 'blocked',
      turn: true,
      title: blocked.blocker.text,
      note: `${blocked.name}在等这个条件。`,
      cta: { label: blocked.blocker.cta_label, to: blocked.blocker.cta_path },
    }
  }
  if (team?.workflow_status === 'paused') {
    return { kind: 'paused', turn: false, title: '团队在休息', note: '你暂停了团队。想让他们接着干，对助手说一声「恢复」。' }
  }
  const working = team?.roles.find((r) => r.state === 'working')
  return {
    kind: 'calm',
    turn: false,
    title: '今天不用你操心',
    note: working ? `${working.name}：${sentence(working.status_line)}` : '团队在照常干活。有要你拍板的，会出现在下面的「等你拍板」里。',
  }
}

/** 接口给的状态句不带句号，拼进段落时补上。 */
export function sentence(s: string): string {
  return `${s.replace(/[。.]+$/, '')}。`
}

// ───────── 团队接力 ─────────

export type ChainMember = { kind: 'role'; id: RoleKey; role: Role } | { kind: 'staff'; id: string; staff: Staff }

/**
 * 接力的先后（契约第 26.3 节）：五个固定岗位按固定顺序，自己加的员工跟在 `after` 指向的那一位后面。
 * `after` 可以指向另一个员工，所以顺着往前找到它挂在哪个固定岗位下；同一个岗位下的员工保持接口给的先后
 * （接口已经按链条顺序排好）。`team.staff` 缺失（旧后端）当作没有；`after` 指不到人的排在最后，不丢。
 */
export function buildChain(team: Team | undefined): ChainMember[] {
  if (!team) return []
  const roles = [...team.roles].sort((a, b) => ROLE_ORDER.indexOf(a.key) - ROLE_ORDER.indexOf(b.key))
  const staff = team.staff ?? []
  const byId = new Map(staff.map((s) => [s.id, s]))
  const roleKeys = new Set<string>(roles.map((r) => r.key))

  const anchorOf = (s: Staff): string | null => {
    let after = s.after
    // 最多走员工个数那么多步，防止 after 互相指成一圈
    for (let hop = 0; hop <= staff.length; hop++) {
      if (roleKeys.has(after)) return after
      const up = byId.get(after)
      if (!up) return null
      after = up.after
    }
    return null
  }

  const groups = new Map<string, Staff[]>()
  const loose: Staff[] = []
  for (const s of staff) {
    const anchor = anchorOf(s)
    if (!anchor) loose.push(s)
    else groups.set(anchor, [...(groups.get(anchor) ?? []), s])
  }

  const chain: ChainMember[] = []
  for (const role of roles) {
    chain.push({ kind: 'role', id: role.key, role })
    for (const s of groups.get(role.key) ?? []) chain.push({ kind: 'staff', id: s.id, staff: s })
  }
  for (const s of loose) chain.push({ kind: 'staff', id: s.id, staff: s })
  return chain
}

/**
 * 接力线横排时一行放几个：放得下就一行；放不下（加了员工之后最多 11 个）就分成几行，每行个数尽量一样多，
 * 不让最后一行只剩孤零零一个。`perRow` 是这个宽度下一行最多能排开几个。
 */
export function columnsFor(count: number, perRow: number): number {
  if (count <= perRow) return Math.max(1, count)
  return Math.ceil(count / Math.ceil(count / perRow))
}

// ───────── 账号和脉客助手 ─────────

/** ok 正常（绿）；turn 要商家处理（橙）；muted 只是告知（灰） */
export type HealthTone = 'ok' | 'turn' | 'muted'

export interface HealthLine {
  key: string
  tone: HealthTone
  text: string
  to?: string
}

export interface Health {
  /** 有账号、全部正常、脉客助手全部在线 */
  allGood: boolean
  /** 一个账号都没有：界面直接给「登录小红书 / 抖音账号」的入口 */
  noAccounts: boolean
  lines: HealthLine[]
}

/** 最多单独列几个有问题的账号，再多就合成一句 */
const MAX_ACCOUNT_LINES = 3

function accountName(a: Account): string {
  const name = a.nickname || a.label
  return name ? `「${name}」（${platformName(a.platform)}）` : `${platformName(a.platform)}账号`
}

function accountIssue(a: Account): { tone: HealthTone; text: string } | null {
  switch (a.state) {
    case 'need_login':
      return { tone: 'turn', text: `${accountName(a)}要重新登录` }
    case 'risk_paused':
      return { tone: 'turn', text: `${accountName(a)}被平台暂停了，要你去看一下` }
    case 'new':
      return { tone: 'turn', text: `${accountName(a)}还没扫码登录` }
    case 'login_pending':
      return { tone: 'turn', text: `${accountName(a)}在等你扫码` }
    case 'paused':
      return { tone: 'muted', text: `${accountName(a)}被你暂停了` }
    default:
      return null
  }
}

/** 把 `/accounts`、`/runners` 两个列表说成几句话。哪个列表没拿到就传 undefined，那一半不说。 */
export function summarizeHealth(accounts: Account[] | undefined, runners: Runner[] | undefined): Health {
  const lines: HealthLine[] = []
  const alive = accounts?.filter((a) => a.state !== 'removed')
  const noAccounts = !!alive && alive.length === 0
  let accountsGood = false

  if (alive) {
    if (noAccounts) {
      lines.push({ key: 'no-account', tone: 'turn', text: '还没有登录发布账号，通过的内容发不出去' })
    } else {
      const issues = alive.map((a) => ({ a, issue: accountIssue(a) })).filter((x): x is { a: Account; issue: { tone: HealthTone; text: string } } => !!x.issue)
      // 要商家处理的排前面
      issues.sort((x, y) => Number(y.issue.tone === 'turn') - Number(x.issue.tone === 'turn'))
      for (const { a, issue } of issues.slice(0, MAX_ACCOUNT_LINES)) lines.push({ key: `account-${a.id}`, tone: issue.tone, text: issue.text, to: '/accounts' })
      if (issues.length > MAX_ACCOUNT_LINES) {
        lines.push({ key: 'account-more', tone: 'turn', text: `还有 ${issues.length - MAX_ACCOUNT_LINES} 个账号要处理`, to: '/accounts' })
      }
      const active = alive.filter((a) => a.state === 'active').length
      accountsGood = issues.length === 0
      if (!accountsGood && active > 0) lines.push({ key: 'account-ok', tone: 'ok', text: `${active} 个账号正常` })
      if (accountsGood) lines.push({ key: 'account-ok', tone: 'ok', text: active === 1 ? '账号正常' : `${active} 个账号都正常` })
    }
  }

  let runnersGood = false
  if (runners) {
    const online = runners.filter((r) => r.online).length
    if (runners.length === 0) {
      lines.push(
        noAccounts
          ? { key: 'runner', tone: 'muted', text: '脉客助手还没装，登录账号时会带你装上' }
          : { key: 'runner', tone: 'turn', text: '还没装脉客助手，装在你的电脑上内容才能发出去', to: '/accounts?tab=runners' },
      )
    } else if (online === 0) {
      lines.push({ key: 'runner', tone: 'turn', text: '脉客助手不在线，在电脑上把它打开内容才能发出去', to: '/accounts?tab=runners' })
    } else if (online < runners.length) {
      lines.push({ key: 'runner', tone: 'turn', text: `${runners.length - online} 台电脑上的脉客助手不在线`, to: '/accounts?tab=runners' })
    } else {
      runnersGood = true
      lines.push({ key: 'runner', tone: 'ok', text: '脉客助手在线' })
    }
  }

  return { allGood: accountsGood && runnersGood, noAccounts, lines }
}

// ───────── AI 额度 ─────────

/** 额度用到这个比例就提醒一声（和套餐页一致） */
export const AI_LOW_RATIO = 0.85

export interface Quota {
  total: number
  used: number
  left: number
  low: boolean
}

export function quotaOf(sub: { ai_units: number; ai_used: number } | null | undefined): Quota | null {
  if (!sub) return null
  const total = Math.max(0, sub.ai_units)
  const used = Math.max(0, sub.ai_used)
  return { total, used, left: Math.max(0, total - used), low: total > 0 && used / total >= AI_LOW_RATIO }
}
