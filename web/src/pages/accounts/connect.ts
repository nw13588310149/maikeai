/**
 * 接入向导和账号页共用的纯逻辑。
 * 向导从哪一步开始只看真实状态（执行端在不在线、有没有能发布的账号），不靠本地记忆。
 */
import type { Account, AccountState, PlatformInfo, Runner } from '@/lib/types'

export type ConnectStep = 'runner' | 'account' | 'done'

export const CONNECT_STEPS: { key: ConnectStep; label: string }[] = [
  { key: 'runner', label: '在这台电脑上装脉客助手' },
  { key: 'account', label: '登录要发布的平台账号' },
  { key: 'done', label: '完成' },
]

type RunnerLike = Pick<Runner, 'online'>
type AccountLike = Pick<Account, 'id' | 'state' | 'platform'>
type PlatformLike = Pick<PlatformInfo, 'code' | 'enabled' | 'capabilities'>

/** 平台开放且支持发布。 */
export function canPublishOn(platform: PlatformLike | undefined): boolean {
  return !!platform && platform.enabled && platform.capabilities.includes('publish')
}

/** 能用来发布的账号：状态可用，且所在平台支持发布（契约 22.1）。 */
export function isPublishReady(account: AccountLike, platforms: PlatformLike[]): boolean {
  if (account.state !== 'active') return false
  return canPublishOn(platforms.find((p) => p.code === account.platform))
}

/**
 * 接入向导该从哪一步开始：
 * 没有在线的脉客助手 → 第一步；有在线的但还没有能发布的账号 → 第二步；都有了 → 完成。
 * 账号可用但脉客助手全部离线时也回到第一步，因为到点时发不出去。
 */
export function connectStep(runners: RunnerLike[], accounts: AccountLike[], platforms: PlatformLike[]): ConnectStep {
  if (!runners.some((r) => r.online)) return 'runner'
  if (!accounts.some((a) => isPublishReady(a, platforms))) return 'account'
  return 'done'
}

const RESUME_ORDER: AccountState[] = ['login_pending', 'new', 'need_login']

/**
 * 第二步选好平台后，优先接着用这个平台上没登录完的账号（等扫码的、刚建的、登录失效的），
 * 避免中途关掉再打开时重复建出一堆没登录的账号。没有就返回 null，由调用方新建。
 */
export function resumableAccount<T extends AccountLike>(accounts: T[], platform: string): T | null {
  for (const state of RESUME_ORDER) {
    const found = accounts.find((a) => a.platform === platform && a.state === state)
    if (found) return found
  }
  return null
}

/** 配对码是否已经过期（有效期由服务端给出的 expires_at 决定）。 */
export function pairCodeExpired(expiresAt: string | null | undefined, nowMs: number = Date.now()): boolean {
  if (!expiresAt) return true
  const t = new Date(expiresAt).getTime()
  if (Number.isNaN(t)) return true
  return t <= nowMs
}

/** 安装包大小的人话写法：86.4 MB / 920 KB；拿不到时返回空串。 */
export function fileSizeLabel(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return ''
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024 / 1024).toFixed(1)} GB`
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** 「你通过的内容会在 12:00、20:00 发到这个账号」里的时间串；没有时段时返回空串。 */
export function slotsLabel(slots: string[] | null | undefined): string {
  const clean = (slots ?? []).map((s) => s.trim()).filter(Boolean)
  return Array.from(new Set(clean)).sort().join('、')
}
