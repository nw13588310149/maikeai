/**
 * 账号的 AI 授权、日常互动、活动记录，契约第 28 节。
 * 类型和默认值表前端和演示层（src/demo/handlers/automation.ts）共用。
 */

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, getToken } from './api'
import type { Account, Paged } from './types'

/** 和 lib/queries.ts 的 keys.accounts 是同一个键。不从那边引入：这份文件演示层也在用，不想把界面组件带进去 */
const ACCOUNTS_KEY = ['accounts'] as const

/** AI 能用账号做的八种动作（契约第 28.1 节） */
export type ActionKey = 'browse' | 'like' | 'favorite' | 'follow' | 'comment' | 'reply' | 'dm' | 'publish'

export type GrantMode = 'review' | 'auto'

/**
 * 一个动作的授权。`daily` 是每天最多做多少次（browse 的单位是分钟）。
 * `mode` 只对带文字的动作有意义（comment、reply、dm）：review 先给商家看，auto 检查通过就直接发；其余动作为 null。
 */
export interface Grant {
  enabled: boolean
  daily: number
  mode: GrantMode | null
  granted_at: string | null
  /** 只有「回复评论」、并且平台能读通知时才有：也回复别人在我作品下的评论 */
  inbox?: boolean
}

/** 平台不支持的动作不出现在里面 */
export type Grants = Partial<Record<ActionKey, Grant>>
export type GrantCaps = Partial<Record<ActionKey, { max: number; default: number }>>

export interface RoutineWindow {
  /** HH:MM */
  start: string
  end: string
}

/** 日常互动：在设定的时间段里按话题刷一会儿相关内容 */
export interface Routine {
  enabled: boolean
  topics: string[]
  windows: RoutineWindow[]
  session_minutes: number
  sessions_per_day: number
}

/** `GET /automation`：总开关和今天各动作做了多少 */
export interface AutomationState {
  paused: boolean
  paused_at: string | null
  today: Partial<Record<ActionKey, number>>
}

export type ActivityState = 'done' | 'failed' | 'uncertain' | 'skipped' | 'pending_review'

export interface ActivityTarget {
  kind: 'post' | 'comment' | 'user'
  title: string
  author: string
  url: string
}

/** AI 用账号做的一个动作 */
export interface Activity {
  id: number
  account_id: number
  platform: string
  action: ActionKey
  state: ActivityState
  target: ActivityTarget | null
  /** 评论、回复、私信的内容 */
  text: string | null
  /** AI 为什么做这个动作，一句话 */
  reason: string | null
  artifact_id: number | null
  session_id: number | null
  /** skipped 时写没做的原因，failed 时写出了什么错 */
  error: string | null
  created_at: string
}

/** 一次浏览：浏览不逐条留记录，收成一条 */
export interface BrowseSession {
  id: number
  account_id: number
  platform: string
  started_at: string
  ended_at: string | null
  minutes: number
  viewed: number
  liked: number
  favorited: number
  followed: number
  commented: number
  summary: string
}

export interface ActivitiesQuery {
  account_id?: number
  action?: ActionKey | ''
  state?: ActivityState | ''
  /** YYYY-MM-DD */
  day?: string
  page?: number
  size?: number
}

export interface SessionsQuery {
  account_id?: number
  day?: string
}

/** `PUT /accounts/{id}/grants` 里一个动作要改的部分，只提交要改的键 */
export type GrantPatch = Partial<Pick<Grant, 'enabled' | 'daily' | 'mode' | 'inbox'>>

/** 界面上的排列顺序：发内容、回应别人、主动互动 */
export const ACTION_ORDER: ActionKey[] = ['publish', 'reply', 'dm', 'browse', 'like', 'favorite', 'follow', 'comment']

export const ACTION_NAMES: Record<ActionKey, string> = {
  browse: '浏览',
  like: '点赞',
  favorite: '收藏',
  follow: '关注',
  comment: '评论别人的内容',
  reply: '回复评论',
  dm: '私信',
  publish: '发布',
}

/** 卡片上那排小标签用的短名字 */
export const ACTION_SHORT: Record<ActionKey, string> = {
  browse: '浏览',
  like: '点赞',
  favorite: '收藏',
  follow: '关注',
  comment: '评论',
  reply: '回评论',
  dm: '私信',
  publish: '发布',
}

/** 每天上限的单位：浏览按分钟，其余按次 */
export const ACTION_UNITS: Record<ActionKey, string> = {
  browse: '分钟',
  like: '次',
  favorite: '次',
  follow: '次',
  comment: '条',
  reply: '条',
  dm: '条',
  publish: '条',
}

/** 授权面板里的三组（工单的表） */
export const ACTION_GROUPS: { key: string; title: string; note: string; actions: ActionKey[] }[] = [
  { key: 'post', title: '发内容', note: '把你确认过的内容发到这个账号上。', actions: ['publish'] },
  { key: 'respond', title: '回应别人', note: '别人先找上门，AI 替你回。', actions: ['reply', 'dm'] },
  { key: 'engage', title: '主动互动', note: '像真人一样逛一逛、留下痕迹。默认全部关着。', actions: ['browse', 'like', 'favorite', 'follow', 'comment'] },
]

/** 每个动作打开后 AI 具体会做什么，一句话 */
export const ACTION_DESC: Record<ActionKey, string> = {
  publish: '到了排好的时间，把你确认过的内容发出去，发完留一张截图。',
  reply: '有人在评论区问到你的店，起草一条回复。',
  dm: '有人私信来问，起草一条回复。只回别人先发来的，不主动发。',
  browse: '在你设的时段里刷一会儿和你的店相关的内容。只看，不留痕迹。',
  like: '浏览时给和你的店相关的内容点赞。',
  favorite: '浏览时把值得参考的内容收藏起来。',
  follow: '浏览时关注同城、同行里内容对路的账号。',
  comment: '浏览时在别人的内容下面留一句评论。',
}

/** 风险最高的两项，说明文字里要直说 */
export const HIGH_RISK_ACTIONS: ActionKey[] = ['follow', 'comment']

/** 带文字、所以有「先给我看 / 直接发」之分的动作 */
export const TEXT_ACTIONS: ActionKey[] = ['comment', 'reply', 'dm']

export const GRANT_MODE_NAMES: Record<GrantMode, string> = {
  review: '每条先给我看',
  auto: '检查通过就直接发',
}

export const ACTIVITY_STATE_NAMES: Record<ActivityState, string> = {
  done: '做了',
  failed: '失败',
  uncertain: '没法确认',
  skipped: '跳过',
  pending_review: '等你确认',
}

/**
 * 契约第 28.1 节的默认值表：默认每日、每日上限、默认开不开、带文字动作的默认方式。
 * `publish`、`reply` 沿用现状，账号接入后默认开启；其余默认关闭。
 * 真实的上限以接口返回的 `grant_caps` 为准（来自平台设置），界面不要直接读这张表。
 */
export const GRANT_DEFAULTS: Record<ActionKey, { daily: number; max: number; enabled: boolean; mode: GrantMode | null }> = {
  browse: { daily: 20, max: 90, enabled: false, mode: null },
  like: { daily: 15, max: 60, enabled: false, mode: null },
  favorite: { daily: 5, max: 30, enabled: false, mode: null },
  follow: { daily: 3, max: 15, enabled: false, mode: null },
  comment: { daily: 5, max: 30, enabled: false, mode: 'review' },
  reply: { daily: 30, max: 80, enabled: true, mode: 'review' },
  dm: { daily: 0, max: 30, enabled: false, mode: 'review' },
  publish: { daily: 3, max: 10, enabled: true, mode: null },
}

/** `PUT /accounts/{id}/routine` 的取值范围 */
export const ROUTINE_LIMITS = {
  topics: 10,
  topicLength: 20,
  windowsMin: 1,
  windowsMax: 3,
  sessionMinutesMin: 5,
  sessionMinutesMax: 30,
  sessionsPerDayMin: 1,
  sessionsPerDayMax: 4,
} as const

const BJ_OFFSET_MS = 8 * 3600_000

/** 一个时刻在北京时间是哪一天（YYYY-MM-DD）。活动记录的 `day` 参数按北京时间算，分组也用同一个口径 */
export function dayKeyOf(value: string | number | null | undefined): string {
  const t = typeof value === 'number' ? value : value ? Date.parse(value) : NaN
  return Number.isNaN(t) ? '' : new Date(t + BJ_OFFSET_MS).toISOString().slice(0, 10)
}

export function todayKey(nowMs: number = Date.now()): string {
  return dayKeyOf(nowMs)
}

export const automationKeys = {
  state: ['automation'] as const,
  activities: (params: ActivitiesQuery) => ['activities', 'list', params] as const,
  activitiesAll: ['activities'] as const,
  feed: (params: ActivitiesQuery) => ['activities', 'feed', params] as const,
  sessions: (params: SessionsQuery) => ['activities', 'sessions', params] as const,
}

type RawQuery = Record<string, string | number | undefined>

/** 接口还没开放（404）时不再反复去问；有浏览正在进行时问得勤一些，记录能跟着出来 */
const pollEvery = (ms: number) => (q: { state: { error: unknown } }) => (q.state.error ? false : ms)

export function useAutomation(enabled = true) {
  return useQuery({
    queryKey: automationKeys.state,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<AutomationState>('/automation'),
    retry: false,
    refetchInterval: pollEvery(15_000),
  })
}

export function useActivities(params: ActivitiesQuery = {}, enabled = true, intervalMs = 15_000) {
  return useQuery({
    queryKey: automationKeys.activities(params),
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Paged<Activity>>('/activities', params as RawQuery),
    retry: false,
    refetchInterval: pollEvery(intervalMs),
  })
}

export function useBrowseSessions(params: SessionsQuery = {}, enabled = true, intervalMs = 15_000) {
  return useQuery({
    queryKey: automationKeys.sessions(params),
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<BrowseSession[]>('/activities/sessions', params as RawQuery),
    retry: false,
    refetchInterval: pollEvery(intervalMs),
  })
}

export const ACTIVITY_PAGE_SIZE = 20

/** 活动页的列表：一页一页往下加载。轮询时已经加载的每一页都会重新取，新记录会出现在最上面 */
export function useActivityFeed(params: Omit<ActivitiesQuery, 'page' | 'size'>, enabled = true) {
  return useInfiniteQuery({
    queryKey: automationKeys.feed(params),
    enabled: enabled && !!getToken(),
    initialPageParam: 1,
    queryFn: ({ pageParam }) => api.get<Paged<Activity>>('/activities', { ...params, page: pageParam, size: ACTIVITY_PAGE_SIZE } as RawQuery),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, p) => n + p.items.length, 0)
      return last.items.length > 0 && loaded < last.total ? pages.length + 1 : undefined
    },
    retry: false,
    refetchInterval: pollEvery(15_000),
  })
}

/** 今天这个账号各动作已经用了多少：写动作数活动记录，浏览数浏览会话的分钟 */
export interface AccountToday {
  used: Partial<Record<ActionKey, number>>
  /** 今天做成的事一共几件（不算跳过的和等确认的） */
  done: number
  /** 有一次浏览正在进行 */
  browsing: boolean
}

export function summarizeToday(items: Activity[], sessions: BrowseSession[]): AccountToday {
  const used: AccountToday['used'] = {}
  let done = 0
  for (const a of items) {
    if (a.state === 'done' || a.state === 'uncertain') {
      used[a.action] = (used[a.action] ?? 0) + 1
      done += 1
    }
  }
  const minutes = sessions.reduce((sum, s) => sum + s.minutes, 0)
  if (sessions.length) used.browse = minutes
  return { used, done: done + sessions.length, browsing: sessions.some((s) => !s.ended_at) }
}

/**
 * 一个账号今天的用量。活动一次最多取 100 条，超过时写动作的数会偏小（界面上只用来提示，不用来拦）。
 * `fast` 为真时 5 秒问一次（授权面板开着、刚打开日常互动的时候）。
 */
export function useAccountToday(accountId: number | null, fast = false): AccountToday & { ready: boolean; notOpen: boolean } {
  const day = todayKey()
  const ms = fast ? 5_000 : 15_000
  const acts = useActivities({ account_id: accountId ?? undefined, day, size: 100 }, accountId !== null, ms)
  const sess = useBrowseSessions({ account_id: accountId ?? undefined, day }, accountId !== null, ms)
  const sum = summarizeToday(acts.data?.items ?? [], sess.data ?? [])
  return { ...sum, ready: !!acts.data && !!sess.data, notOpen: !!acts.error || !!sess.error }
}

function useAccountWrite<V extends { accountId: number }>(run: (v: V) => Promise<Account>) {
  const qc = useQueryClient()
  return useMutation<Account, Error, V>({
    mutationFn: run,
    onSuccess: (acc) => {
      // 列表里的这个账号直接换成新的，开关不用等下一次轮询
      qc.setQueryData<Account[]>([...ACCOUNTS_KEY], (old) => old?.map((a) => (a.id === acc.id ? { ...a, ...acc } : a)))
      void qc.invalidateQueries({ queryKey: [...ACCOUNTS_KEY] })
      void qc.invalidateQueries({ queryKey: [...automationKeys.activitiesAll] })
    },
  })
}

/** 改授权。只提交要改的动作；把没开过的动作打开时带 `riskAck` */
export function useSaveGrants() {
  return useAccountWrite<{ accountId: number; grants: Partial<Record<ActionKey, GrantPatch>>; riskAck?: boolean }>(({ accountId, grants, riskAck }) =>
    api.put<Account>(`/accounts/${accountId}/grants`, { grants, ...(riskAck ? { risk_ack: true } : {}) }),
  )
}

export function useSaveRoutine() {
  return useAccountWrite<{ accountId: number; routine: Partial<Routine> }>(({ accountId, routine }) => api.put<Account>(`/accounts/${accountId}/routine`, routine))
}

/** 总开关：暂停或恢复所有账号的互动类操作（发布不受它管） */
export function useToggleAutomation() {
  const qc = useQueryClient()
  return useMutation<AutomationState, Error, 'pause' | 'resume'>({
    mutationFn: (what) => api.post<AutomationState>(`/automation/${what}`, {}),
    onSuccess: (state) => {
      qc.setQueryData([...automationKeys.state], state)
      void qc.invalidateQueries({ queryKey: [...automationKeys.activitiesAll] })
    },
  })
}
