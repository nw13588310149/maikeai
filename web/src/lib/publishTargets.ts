/**
 * 发布面板用的纯逻辑：哪些账号能发这条内容、不能发的原因，按平台分组；以及发布时间的几种选法。
 * 判断规则和后端 `prefs.publish_accounts` 一致：状态 active、用途不是「只获客」「养号」、平台开放了发布。
 */

import type { Content, Publication } from './studio'
import type { Account, PlatformInfo } from './types'

export interface PublishTarget {
  account: Account
  /** 能不能选 */
  ok: boolean
  /** 不能选时说清楚为什么 */
  reason: string | null
  /** 这个账号上已经有的那条发布记录（排着、在发、发过、待核对） */
  existing: Publication | null
}

export interface PublishGroup {
  platform: string
  name: string
  /** 平台还没开放发布（站点开关关着或者没有适配器） */
  closed: boolean
  targets: PublishTarget[]
}

const ONCE_STATES: Publication['state'][] = ['scheduled', 'queued', 'publishing', 'published', 'uncertain']

const EXISTING_TEXT: Partial<Record<Publication['state'], string>> = {
  scheduled: '已经排上了',
  queued: '正在发',
  publishing: '正在发',
  published: '已经发过',
  uncertain: '等你核对有没有发出去',
}

function accountReason(account: Account): string | null {
  if (account.purpose === 'acquire') return '这个号设成了只找客户，不发内容'
  if (account.purpose === 'nurture') return '这个号在养号，先不发内容'
  if (account.state === 'active') return null
  if (account.state === 'risk_paused') return '平台拦过这个号，先去账号页处理'
  if (account.state === 'new' || account.state === 'login_pending') return '还没登录好，先去账号页扫码'
  return '登录过期了，先去账号页重新扫码'
}

export function publishGroups(content: Pick<Content, 'publications'>, accounts: Account[], platforms: PlatformInfo[]): PublishGroup[] {
  const latest = new Map<number, Publication>()
  for (const p of content.publications) {
    if (!ONCE_STATES.includes(p.state)) continue
    const prev = latest.get(p.account.id)
    if (!prev || p.id > prev.id) latest.set(p.account.id, p)
  }
  const byPlatform = new Map<string, PublishGroup>()
  for (const account of accounts) {
    if ((account.state as string) === 'removed') continue
    const info = platforms.find((p) => p.code === account.platform)
    // 和账号页的 canPublishOn 一个口径：站点开关打开、而且平台支持发布
    const closed = !info || !info.enabled || !info.capabilities.includes('publish')
    let group = byPlatform.get(account.platform)
    if (!group) {
      group = { platform: account.platform, name: info?.name ?? account.platform, closed, targets: [] }
      byPlatform.set(account.platform, group)
    }
    const existing = latest.get(account.id) ?? null
    const reason = existing
      ? EXISTING_TEXT[existing.state] ?? '已经排过'
      : closed
        ? '这个平台的自动发布还没开放'
        : accountReason(account)
    group.targets.push({ account, ok: !reason, reason, existing })
  }
  return Array.from(byPlatform.values()).sort((a, b) => Number(a.closed) - Number(b.closed))
}

/** 打开面板时默认勾上哪些：内容选过目标平台的，勾那些平台里能发的；没选过的，勾第一个能发的平台。 */
export function defaultPicked(groups: PublishGroup[], wanted: string[] | undefined): number[] {
  const usable = groups.flatMap((g) => g.targets.filter((t) => t.ok).map((t) => ({ id: t.account.id, platform: g.platform })))
  if (wanted?.length) {
    const hit = usable.filter((u) => wanted.includes(u.platform)).map((u) => u.id)
    if (hit.length) return hit
  }
  const first = usable[0]
  return first ? usable.filter((u) => u.platform === first.platform).map((u) => u.id) : []
}

export type PublishWhen = 'now' | 'slot' | 'at'

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

/** `<input type="datetime-local">` 用的本地时间字符串 */
export function toLocalInput(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 定时的默认值：一小时后，取整到整点 */
export function defaultLater(now = new Date()): string {
  const d = new Date(now.getTime() + 60 * 60_000)
  d.setMinutes(0, 0, 0)
  if (d.getTime() - now.getTime() < 30 * 60_000) d.setHours(d.getHours() + 1)
  return toLocalInput(d)
}

/** 定时的时间对不对：要晚于现在，最多 30 天以内。对就返回 null。 */
export function laterError(value: string, now = new Date()): string | null {
  if (!value) return '选一个发布时间'
  const at = new Date(value)
  if (Number.isNaN(at.getTime())) return '时间格式不对'
  if (at.getTime() <= now.getTime()) return '要选现在之后的时间'
  if (at.getTime() > now.getTime() + 30 * 24 * 3600_000) return '最多排到 30 天以内'
  return null
}

/** 提交给 `POST /contents/{id}/publish` 的 scheduled_at：按排期时段时不带 */
export function scheduledAt(when: PublishWhen, later: string, now = new Date()): string | undefined {
  if (when === 'now') return now.toISOString()
  if (when === 'at') return new Date(later).toISOString()
  return undefined
}
