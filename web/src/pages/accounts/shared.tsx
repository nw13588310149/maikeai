/**
 * 账号页各个文件共用的东西：账号状态的人话、出错提示、登录操作、风险告知、每个动作的图标。
 * 这里只放和账号有关的逻辑和很小的零件；纯展示的小零件在 bits.tsx。
 */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Bookmark, Eye, Heart, Mail, MessageCircle, Reply, Send, ShieldAlert, UserPlus, type LucideIcon } from 'lucide-react'

import { toast } from '@/components/ui/feedback'
import { Checkbox } from '@/components/ui/form'
import { api, ApiError, isNotOpen, NOT_OPEN_TEXT } from '@/lib/api'
import type { ActionKey } from '@/lib/automation'
import { friendlyText, platformName, translateErrorCode, type StateMeta } from '@/lib/labels'
import { keys } from '@/lib/queries'
import type { Account, AccountDetail } from '@/lib/types'

/** 演示模式：活动记录、二维码都要标「演示」 */
export const IS_DEMO = import.meta.env.VITE_DEMO === '1'

export const DEFAULT_RISK_NOTICE = '自动发布、评论和私信属于第三方自动化工具，可能违反各平台用户协议，账号可能面临限流或封禁风险，请使用保守节奏。'

/** 给商家看的文字里，执行端一律叫「脉客助手」，同时拦截看不懂的底层技术报错。 */
export function merchantText(text: string | null | undefined): string {
  return friendlyText(text)
}

const RISK_TEXT: Record<string, { label: string; guide: string }> = {
  captcha: {
    label: '平台要验证',
    guide: '平台要求做一次验证，这个账号先停下了。点「去处理」重新扫码登录，验证过了会自动恢复。',
  },
  rate_limited: {
    label: '被平台限流',
    guide: '这个账号动作太频繁，被平台限制了。AI 已经自动停下，不会再用它做任何事。先歇几个小时，这期间不要反复重试；把每天的上限调低一些，歇够了再点「歇够了，确认状态」。',
  },
  account_restricted: {
    label: '被平台限制',
    guide: '平台提示这个账号现在不能评论或发消息。AI 已经自动停下，不会再用它做任何事。先到平台上看看通知、按平台的要求处理，再点「确认状态」。',
  },
}

/**
 * 被平台拦下以后给商家的处理办法。限流和受限不是扫个码就好的事：
 *   要验证（captcha 及其他）：主按钮是「去处理」，重新扫码、验证过了就恢复；
 *   被限流：算严重的（红色），主按钮是「调低每天上限」，确认状态放在次要位置，免得刚被限就反复去试；
 *   被限制：算严重的（红色），先去平台看通知，按钮是「确认状态」。
 */
export function riskPlan(code: string | null | undefined): { serious: boolean; title: string; primary: 'login' | 'grants'; loginLabel: string } {
  if (code === 'rate_limited') return { serious: true, title: '被平台限流，AI 已经停下', primary: 'grants', loginLabel: '歇够了，确认状态' }
  if (code === 'account_restricted') return { serious: true, title: '被平台限制，AI 已经停下', primary: 'login', loginLabel: '确认状态' }
  return { serious: false, title: '', primary: 'login', loginLabel: '去处理' }
}

/**
 * 减量期的说明（契约第 32 节）：账号刚被平台拦过，到 until 之前每种动作的每天上限自动减半。
 * until 是接口给的时间；已经过了就不说。
 */
export function cooldownText(until: string, now: Date = new Date()): string | null {
  const end = new Date(until)
  if (Number.isNaN(end.getTime()) || end.getTime() <= now.getTime()) return null
  const day = `${end.getMonth() + 1} 月 ${end.getDate()} 日`
  return `这个号最近被平台拦过，到 ${day}之前，每种动作的每天上限自动减半，让账号缓一缓。这期间别把上限调高。`
}

/**
 * 现在有没有账号能让 AI 用。账号页顶上说「AI 正在干活」之前先问它：
 *   working：至少一个账号状态正常，而且它所在的脉客助手在线（云端运行的账号不靠本机的脉客助手）；
 *   offline：有状态正常的账号，但它们的脉客助手都不在线；
 *   blocked：没有状态正常的账号（都要先登录、先处理，或者暂停着）。
 */
export function workState(accounts: Pick<Account, 'state' | 'runtime' | 'runner_online'>[]): 'working' | 'offline' | 'blocked' {
  const ok = accounts.filter((a) => a.state === 'active')
  if (!ok.length) return 'blocked'
  return ok.some((a) => a.runtime === 'cloud' || a.runner_online) ? 'working' : 'offline'
}

/**
 * 账号状态的人话：正常（绿）、要你动手（橙：还没登录、等你扫码、要重新登录、平台要验证）、被平台限流或限制（红）、已暂停（灰）。
 * 需要你动手的状态都带一句说明：发生了什么、点哪个按钮。
 */
export function accountStatus(acc: Pick<Account, 'state' | 'risk_code' | 'status_note'>): StateMeta {
  const note = merchantText(acc.status_note)
  switch (acc.state) {
    case 'active':
      return { label: '正常', tone: 'positive' }
    case 'new':
      return {
        label: '还没登录',
        tone: 'warning',
        guide: '这个账号还没扫码登录。点「去扫码」，在这个页面上用手机扫一下就能用。',
        needsAction: true,
      }
    case 'login_pending':
      return {
        label: '等你扫码',
        tone: 'warning',
        guide: '登录正在等你扫码。点「去扫码」回到二维码，扫完这里会自动变成「正常」。',
      }
    case 'need_login':
      return {
        label: '要重新登录',
        tone: 'warning',
        guide: note || '登录过期了，这个账号先停下了，不发内容也不互动。点「重新登录」扫码就能接着用。',
        needsAction: true,
      }
    case 'paused':
      return {
        label: '已暂停',
        tone: 'neutral',
        guide: '你暂停了这个账号。暂停期间 AI 不会用它发内容，也不会用它互动；点「恢复」就能接着用。',
      }
    case 'risk_paused': {
      const r = acc.risk_code ? RISK_TEXT[acc.risk_code] : undefined
      return {
        label: r?.label ?? '被平台限制',
        // 被限流、被限制是出了问题（红）；只是要做一次验证是轮到你动手（橙）
        tone: riskPlan(acc.risk_code).serious ? 'negative' : 'warning',
        guide: r?.guide ?? (note || '平台拦了一下，这个账号先停下了。点「去处理」重新扫码登录，确认没问题后会自动恢复。'),
        needsAction: true,
      }
    }
    default:
      return { label: '已解绑', tone: 'neutral' }
  }
}

/** 服务端给的说明有时不带句号，接在别的句子前面时补上。 */
export function sentence(text: string | undefined): string {
  const t = (text ?? '').trim()
  return !t || /[。！？.!?]$/.test(t) ? t : `${t}。`
}

/** 这一轮的新接口真实后端还没有：404 时说「这个功能还没开放」，其余按服务端的话说。 */
export function errorText(e: unknown): string {
  if (isNotOpen(e)) return `${NOT_OPEN_TEXT}。`
  if (e instanceof ApiError) return merchantText(e.message || translateErrorCode(e.code))
  return merchantText((e as Error)?.message) || '操作没成功，请稍后再试。'
}

const INVALIDATE = [keys.accounts, keys.overview, keys.workspace, keys.runners] as const

/** 账号上的操作：成功后刷新账号、电脑和工作区；出错时把服务端的话换成商家的说法再提示。 */
export function useAccountAction<T, V>(fn: (v: V) => Promise<T>, success?: string) {
  const qc = useQueryClient()
  return useMutation<T, Error, V>({
    mutationFn: fn,
    onSuccess: () => {
      INVALIDATE.forEach((key) => {
        void qc.invalidateQueries({ queryKey: [...key] })
      })
      if (success) toast.success(success)
    },
    onError: (e) => {
      // 套餐到期由全局统一提示并带去套餐页，这里不重复
      if (e instanceof ApiError && e.code === 'subscription_required') return
      toast.error(errorText(e))
    },
  })
}

export function useStartLogin() {
  return useAccountAction<{ job_id: number }, number>((id) => api.post<{ job_id: number }>(`/accounts/${id}/login`, {}))
}

export const accountName = (acc: Pick<Account, 'nickname' | 'label'> | null | undefined) => acc?.nickname || acc?.label || '还没登录的账号'

/** 这个账号挂在哪台电脑上，放进句子里用：「店里的电脑」/ 那台电脑 */
export const runnerLabel = (acc: Pick<Account, 'runner_name'> | null | undefined) => (acc?.runner_name ? `「${acc.runner_name}」` : '那台电脑')

/**
 * 平台上的主页地址（契约第 28.4 节的 `Account.profile_url`，可选）：
 * 后端给了就显示「在平台上打开」，没给就不显示，不自己拼地址。
 */
export function profileUrl(acc: Account): string | null {
  const url = acc.profile_url
  return typeof url === 'string' && /^https?:\/\//.test(url) ? url : null
}

/** 登录进行到哪了：等扫码 / 成功 / 没成功。数据来自 GET /accounts/{id} 的轮询。 */
export function loginPhase(acc: AccountDetail | undefined): 'waiting' | 'done' | 'failed' {
  if (!acc) return 'waiting'
  if (acc.state === 'active') return 'done'
  if (acc.login?.status === 'failed' || acc.login?.status === 'expired' || acc.login?.stage === 'failed' || acc.state === 'need_login' || acc.state === 'risk_paused') {
    return 'failed'
  }
  return 'waiting'
}

export function requestRunnerAction(action: 'start' | 'stop'): void {
  if (typeof document === 'undefined') return
  const link = document.createElement('a')
  link.href = `maike://${action}`
  link.tabIndex = -1
  link.setAttribute('aria-hidden', 'true')
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  link.remove()
}

export function requestRunnerStart(): void {
  requestRunnerAction('start')
}

export function requestRunnerStop(): void {
  requestRunnerAction('stop')
}

/** 哪个 App 扫码 */
export const appName = (platform: string | undefined) => `${platform ? platformName(platform) : '平台'} App`

export const ACTION_ICONS: Record<ActionKey, LucideIcon> = {
  publish: Send,
  reply: Reply,
  dm: Mail,
  browse: Eye,
  like: Heart,
  favorite: Bookmark,
  follow: UserPlus,
  comment: MessageCircle,
}

/** 风险告知：首次接入账号前必须勾选（契约 risk_ack）。这是要你点头的地方，所以用「轮到你」的暖橙底。 */
export function RiskAck({ notice, checked, onChange }: { notice: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="rounded-xl bg-sun-wash px-4 pb-1.5 pt-4">
      <div className="flex items-center gap-2 text-[14px] font-semibold leading-[22px] text-sun-deep">
        <ShieldAlert className="h-4 w-4 shrink-0 text-sun" aria-hidden />
        <span>接入前请先看一下风险告知</span>
      </div>
      <p className="mt-1.5 text-[13px] leading-5 text-navy">{notice}</p>
      <Checkbox checked={checked} onChange={onChange}>
        <span className="text-navy">我已经看过，知道平台规则的风险，愿意自己承担使用后果</span>
      </Checkbox>
    </div>
  )
}
