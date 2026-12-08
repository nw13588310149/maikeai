/**
 * 平台要验证（验证码、短信验证）时提醒商家用到的计算：哪些账号正在等人处理、离时限还剩多久、哪几次商家已经点过「知道了」。
 * 数据来自账号列表的 current_job.verify（契约第 30 节）。纯计算，有测试；弹窗在 components/shell/VerifyAlert.tsx，账号卡片上也用。
 */
import type { Account } from './types'

/**
 * 脉客助手停在验证页面等人的时限（分钟）：过了还没处理，这个号会先暂停。
 * 新版执行端会把自己的时限报上来（current_job.verify.wait_s），有就按它算；老版不报，才用这个默认值
 * （和 runner/mkrunner/adapters/base.py 的 VERIFY_WAIT_S 默认 600 秒对齐）。
 */
export const VERIFY_WAIT_MIN = 10

export interface VerifyWait {
  account: Account
  /** 等验证的那个任务。同一个任务的提醒商家点过「知道了」就不再弹 */
  jobId: number
  /** 平台要的是什么验证 */
  reason: string
  /** 当时在做什么（搜索、读评论、回复评论……）；不知道是空串 */
  doing: string
  since: string | null
  /** 脉客助手会等多少秒；没报就是 null，按默认的 VERIFY_WAIT_MIN 算 */
  waitS: number | null
}

const startOf = (since: string | null): number => {
  const ms = since ? Date.parse(since) : NaN
  return Number.isFinite(ms) ? ms : Number.POSITIVE_INFINITY
}

/** 正在等人处理平台验证的账号，等得最久的（最快到时限的）排在前面 */
export function verifyWaits(accounts: Account[] | null | undefined): VerifyWait[] {
  const out: VerifyWait[] = []
  for (const account of accounts ?? []) {
    const job = account.current_job
    if (!job?.verify) continue
    out.push({ account, jobId: job.id, reason: job.verify.reason, doing: job.verify.doing ?? '', since: job.verify.since ?? null, waitS: job.verify.wait_s && job.verify.wait_s > 0 ? job.verify.wait_s : null })
  }
  return out.sort((a, b) => startOf(a.since) - startOf(b.since))
}

/** 离时限还剩多少秒（最少是 0）；不知道从什么时候开始等的返回 null */
export function verifySecondsLeft(since: string | null, nowMs: number, waitS: number | null = null): number | null {
  const start = startOf(since)
  if (!Number.isFinite(start)) return null
  const waitMs = (waitS ?? VERIFY_WAIT_MIN * 60) * 1000
  return Math.max(0, Math.ceil((start + waitMs - nowMs) / 1000))
}

/** 秒数写成「分:秒」，比如 545 → 9:05 */
export function clockText(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

const KEY = 'mk_verify_dismissed'
/** 只记最近这么多次，免得越存越多 */
const KEEP = 50

/** 记下新点过「知道了」的几次验证：去重，只留最近的 */
export function addDismissed(old: number[], jobIds: number[]): number[] {
  return [...new Set([...old, ...jobIds])].slice(-KEEP)
}

/**
 * 商家点过「知道了」的那几次验证，记在这次会话里：刷新页面不再弹同一次；关掉浏览器再打开、或者换了一次验证，会再提醒。
 * 读写不了（无痕模式等）就当没记过，不影响使用。
 */
export function readDismissed(): number[] {
  try {
    const raw: unknown = JSON.parse(window.sessionStorage.getItem(KEY) ?? '[]')
    return Array.isArray(raw) ? raw.filter((x): x is number => typeof x === 'number') : []
  } catch {
    return []
  }
}

export function saveDismissed(ids: number[]): void {
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(ids))
  } catch {
    /* 记不下就算了：最多是刷新后再提醒一次 */
  }
}
