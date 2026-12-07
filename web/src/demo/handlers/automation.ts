/**
 * 账号的 AI 授权、日常互动、活动记录（契约第 28 节）。演示里没有任何真实的平台操作：
 * 活动记录、浏览会话都是按时间模拟出来的，帖子标题和作者是为演示写的样例。
 *
 * 给别的文件用的口子（签名不要改，可以加可选参数）：
 *   accountAutomationOut(acc: AccountRec): { grants: Grants; routine: Routine; grant_caps: GrantCaps }
 *       拼进账号输出的三个字段。本文件加载时用 registerAccountExtras 把它交给 views.ts 的 accountOut()，
 *       所以 GET /accounts、GET /accounts/{id} 的返回里自动带上；改这个函数的内部不用动 views.ts
 *   ensureAutomation(acc: AccountRec): { grants: Grants; routine: Routine }
 *       账号记录上的 grants / routine 可能缺（旧数据、刚建的账号），用之前先过这个函数，它会就地补默认值
 *   seedAutomation(d: DemoDB, stage: StageKey): void
 *       seed.ts 建完各阶段数据后调用
 *
 * 接口：GET /automation、POST /automation/pause|resume、PUT /accounts/{id}/grants、PUT /accounts/{id}/routine、
 *       GET /activities、GET /activities/sessions，以及演示用的留证示意图 GET /artifacts/{9 开头的七位以上编号}。
 *
 * 按时间推进（registerTick）做两件事：
 *   1. 把别的模块里已经发生的事（发出去的内容、回复的草稿和发送结果）同步成活动记录，数字和别的页面对得上；
 *   2. 账号开了「浏览」和日常互动、总开关没暂停、现在落在设置的时段里时，慢慢产生一次浏览会话。
 *      刚打开日常互动的两分钟内会立即跑一小段（约 75 秒），演示时不用等到饭点。
 */

import {
  ACTION_NAMES,
  ACTION_ORDER,
  ACTION_UNITS,
  GRANT_DEFAULTS,
  ROUTINE_LIMITS,
  TEXT_ACTIONS,
  type ActionKey,
  type ActivityState,
  type AutomationState,
  type Grant,
  type GrantCaps,
  type Grants,
  type Routine,
  type RoutineWindow,
} from '../../lib/automation'
import type { PlatformCapability } from '../../lib/types'
import { addDays, bjAt, bjDay, bjTime, dayOf, iso, MINUTE, rand } from '../clock'
import { fail, json, notFound, num, paged, type Result } from '../http'
import type { AccountRec, ActionRec, ActivityRec, BrowseSessionRec, DemoDB, StageKey } from '../model'
import { on } from '../router'
import { grantAllows, registerTick } from '../sim'
import { db, nextId } from '../store'
import { accountOut, PLATFORMS, platformName, registerAccountExtras, subscriptionActive } from '../views'
import { checkText } from '../writer'

/** 每个动作要平台具备哪项能力；平台不支持的动作不出现在 grants 里（比如小红书没有私信） */
const ACTION_CAPABILITY: Record<ActionKey, PlatformCapability> = {
  browse: 'browse',
  like: 'like',
  favorite: 'favorite',
  follow: 'follow',
  comment: 'comment',
  reply: 'reply',
  dm: 'dm',
  publish: 'publish',
}

export function supportedActions(platform: string): ActionKey[] {
  const caps = PLATFORMS.find((p) => p.code === platform)?.capabilities ?? []
  return ACTION_ORDER.filter((a) => caps.includes(ACTION_CAPABILITY[a]))
}

/** 每个动作每天的上限和默认值（契约第 28.1 节的表） */
export function grantCapsFor(platform: string): GrantCaps {
  const out: GrantCaps = {}
  for (const a of supportedActions(platform)) out[a] = { max: GRANT_DEFAULTS[a].max, default: GRANT_DEFAULTS[a].daily }
  return out
}

function defaultRoutine(): Routine {
  return {
    enabled: false,
    topics: [],
    windows: [
      { start: '12:00', end: '13:00' },
      { start: '20:00', end: '22:00' },
    ],
    session_minutes: 10,
    sessions_per_day: 2,
  }
}

/**
 * 补齐账号上的授权和日常互动设置，并返回它们（返回的就是记录上的对象，可以直接改）。
 * 默认值按契约第 28.1 节：发布、回复评论沿用现状，默认开启；其余默认关闭。
 * 回复评论的每日条数和方式沿用账号原有的设置；`grants.reply.mode` 始终等于 `Account.mode`。
 */
export function ensureAutomation(acc: AccountRec): { grants: Grants; routine: Routine } {
  const supported = supportedActions(acc.platform)
  const grants: Grants = acc.grants ?? {}
  for (const a of supported) {
    if (grants[a]) continue
    const dflt = GRANT_DEFAULTS[a]
    const daily = a === 'reply' ? acc.limits_custom?.daily_reply ?? dflt.daily : a === 'publish' ? acc.limits_custom?.daily_publish ?? dflt.daily : dflt.daily
    grants[a] = { enabled: dflt.enabled, daily, mode: dflt.mode, granted_at: dflt.enabled ? acc.created_at : null }
  }
  for (const a of Object.keys(grants) as ActionKey[]) if (!supported.includes(a)) delete grants[a]
  if (grants.reply) grants.reply.mode = acc.mode
  acc.grants = grants
  acc.routine = acc.routine ?? defaultRoutine()
  return { grants, routine: acc.routine }
}

export function accountAutomationOut(acc: AccountRec): { grants: Grants; routine: Routine; grant_caps: GrantCaps } {
  const { grants, routine } = ensureAutomation(acc)
  return { grants, routine, grant_caps: grantCapsFor(acc.platform) }
}

registerAccountExtras(accountAutomationOut)

/** 今天每种动作做成了多少次；浏览按分钟算（取浏览会话的时长） */
export function todayCounts(d: DemoDB): AutomationState['today'] {
  const today = bjDay()
  const out: AutomationState['today'] = {}
  for (const a of d.activities) {
    if (a.state !== 'done' || a.action === 'browse' || dayOf(a.created_at) !== today) continue
    out[a.action] = (out[a.action] ?? 0) + 1
  }
  const minutes = d.browseSessions.filter((s) => dayOf(s.started_at) === today).reduce((sum, s) => sum + s.minutes, 0)
  if (minutes) out.browse = minutes
  return out
}

export function automationOut(d: DemoDB): AutomationState {
  return { paused: d.automation.paused, paused_at: d.automation.paused_at, today: todayCounts(d) }
}

// ───────── 活动记录 ─────────

/**
 * 演示用的留证示意图编号从这里起，和 artifacts 表（发布截图）的编号错开。
 * 这些编号的图由本文件应答（见最下面的 /artifacts 路由），画的是一张标了「演示」的示意图。
 */
const DEMO_SHOT_BASE = 9_000_000

const WRITE_ACTIONS: ActionKey[] = ['like', 'favorite', 'follow', 'comment', 'reply', 'dm', 'publish']

export function addActivity(d: DemoDB, init: Omit<ActivityRec, 'id' | 'artifact_id'> & { artifact_id?: number | null }): ActivityRec {
  const id = nextId('activity')
  // 做成了的写动作都带一张留证图（契约第 28.2 节）；没给真截图的就用演示示意图
  const shot = init.state === 'done' && WRITE_ACTIONS.includes(init.action) ? DEMO_SHOT_BASE + id : null
  const rec: ActivityRec = { ...init, id, artifact_id: init.artifact_id ?? shot }
  d.activities.push(rec)
  return rec
}

/**
 * 把发布记录和回复记录同步成活动：发出去的 = 做完了，草稿 = 等你确认，失败和拿不准的照实记。
 * 每条活动在 extra.src 里记着来源（pub:编号 / act:编号），来源的状态变了就跟着改，来源不再算数（被放弃、取消）就删掉。
 * 发布和回复的处理在别的文件里，这里只读它们的结果。
 */
function syncRecords(d: DemoDB): void {
  const bySrc = new Map<string, ActivityRec>()
  for (const a of d.activities) if (typeof a.extra?.src === 'string') bySrc.set(a.extra.src, a)
  const alive = new Set<string>()
  const upsert = (src: string, rec: Omit<ActivityRec, 'id' | 'session_id' | 'extra'>) => {
    alive.add(src)
    const old = bySrc.get(src)
    if (!old) {
      addActivity(d, { ...rec, session_id: null, extra: { src } })
      return
    }
    if (old.state === rec.state && old.text === rec.text) return
    const shot = rec.state === 'done' ? rec.artifact_id ?? DEMO_SHOT_BASE + old.id : null
    Object.assign(old, rec, { artifact_id: shot })
  }
  // 到点了但授权关着（或全部暂停）的发布和回复：先不做，记一条「没做」，说清原因；之后做成了这一条会跟着变（契约第 28.4 节）
  const heldWhy = (name: string) => (d.automation.paused && name !== '发布' ? '你点了「全部暂停」，这条先没发。恢复后会接着发' : `「${name}」授权关着，这条先没发。打开授权后会接着发`)
  const now = Date.now()
  for (const p of d.publications) {
    const held = p.state === 'scheduled' && !!p.scheduled_at && Date.parse(p.scheduled_at) <= now && !grantAllows(d, p.account_id, 'publish')
    const state: ActivityState | null = p.state === 'published' ? 'done' : p.state === 'failed' ? 'failed' : p.state === 'uncertain' ? 'uncertain' : held ? 'skipped' : null
    if (!state) continue
    const c = d.contents.find((x) => x.id === p.content_id)
    const acc = d.accounts.find((a) => a.id === p.account_id)
    upsert(`pub:${p.id}`, {
      account_id: p.account_id,
      platform: p.platform,
      action: 'publish',
      state,
      target: { kind: 'post', title: c?.title ?? '', author: acc?.nickname ?? '', url: p.url ?? '' },
      text: null,
      reason: '你确认过的内容，到了排好的时间',
      artifact_id: p.artifact_id,
      error: state === 'done' ? null : state === 'skipped' ? heldWhy('发布') : p.error ?? (state === 'failed' ? '没发出去' : '没法确认发没发出去，请到平台上看一眼'),
      created_at: p.published_at ?? (state === 'skipped' ? p.scheduled_at ?? p.updated_at : p.updated_at),
    })
  }
  for (const a of d.actions) {
    const held = a.state === 'queued' && !grantAllows(d, a.account_id, a.kind)
    const state: ActivityState | null = a.state === 'sent' ? 'done' : a.state === 'draft' ? 'pending_review' : a.state === 'failed' ? 'failed' : a.state === 'uncertain' ? 'uncertain' : held ? 'skipped' : null
    if (!state) continue
    const lead = d.leads.find((l) => l.id === a.lead_id)
    upsert(`act:${a.id}`, {
      account_id: a.account_id,
      platform: a.platform,
      action: a.kind,
      state,
      target: lead
        ? { kind: 'comment', title: lead.item?.title ?? '', author: lead.nickname, url: lead.item?.url ?? '' }
        : a.target
          ? { kind: 'post', title: a.target.title, author: a.target.author, url: a.target.url }
          : null,
      text: a.text,
      reason: lead?.reason ?? a.target?.reason ?? null,
      artifact_id: a.artifact_id,
      error: state === 'failed' ? a.error ?? '没发出去' : state === 'uncertain' ? a.error ?? '没法确认发没发出去，为了不重复打扰对方，不会重发' : state === 'skipped' ? heldWhy(a.kind === 'dm' ? '私信' : a.kind === 'comment' ? '评论别人的内容' : '回复评论') : null,
      created_at: a.sent_at ?? a.created_at,
    })
  }
  if (bySrc.size > alive.size) d.activities = d.activities.filter((a) => typeof a.extra?.src !== 'string' || !/^(pub|act):/.test(a.extra.src) || alive.has(a.extra.src))
}

// ───────── 浏览会话（模拟） ─────────

/** 演示用的样例内容：和烘焙、社区美食相关，作者名是编的，不对应任何真实账号 */
const POSTS: { title: string; author: string; theme: string }[] = [
  { title: '周末在家做肉桂卷，第三次终于成功', author: '阿渔的烤箱', theme: '在家做肉桂卷' },
  { title: '天然酵种养了 30 天，记录一下变化', author: '面粉与时间', theme: '养天然酵种' },
  { title: '上班族 10 分钟早餐：吐司的 5 种吃法', author: '早八人的餐桌', theme: '吐司早餐怎么搭' },
  { title: '城西这几家社区面包店，我都替你试过了', author: '城西吃喝小分队', theme: '同城的社区面包店' },
  { title: '少糖欧包怎么选？先看配料表这三行', author: '控糖小厨房', theme: '少糖欧包' },
  { title: '带娃逛街坊小店的一天', author: '两小只的周末', theme: '带孩子逛社区小店' },
  { title: '6 寸生日蛋糕自己裱花，翻车实录', author: '手残也想做蛋糕', theme: '生日蛋糕' },
  { title: '小区门口新开的早餐铺，排队值不值', author: '街角观察员', theme: '社区早餐店' },
  { title: '可颂开酥的三个关键温度', author: '周末烘焙课代表', theme: '可颂开酥' },
  { title: '下午茶订了一桌小面包，同事都来问哪家的', author: '行政小林的日常', theme: '公司下午茶订面包' },
  { title: '全麦吐司怎么做才不柴', author: '一只吐司', theme: '全麦吐司' },
  { title: '杭州秋天的街边小店合集', author: '慢慢逛杭州', theme: '杭州的街边小店' },
  { title: '面包店店主的一天：凌晨四点开始揉面', author: '揉面的人', theme: '面包店的日常' },
  { title: '贝果的 6 种夹馅，哪种最不踩雷', author: '碳水快乐屋', theme: '贝果怎么搭' },
  { title: '给爸妈买的无糖点心，测了 4 款', author: '陪爸妈吃饭', theme: '无糖点心' },
  { title: '团购的面包和现烤的，差在哪', author: '认真吃饭研究所', theme: '现烤面包' },
]

export const COMMENTS = [
  '发酵那一步看着就很到位，周末也想试试。',
  '组织拉丝好漂亮，配料也干净。',
  '早餐这样搭确实省事，学到了。',
  '同在城西，这里面有两家我们也常去。',
  '少糖的做法讲得很清楚，收藏慢慢看。',
]

const REASONS: Record<'like' | 'favorite' | 'follow' | 'comment', (theme: string) => string> = {
  like: (t) => `讲的是${t}，和你的店对得上`,
  favorite: (t) => `${t}讲得细，可以留给策划当选题参考`,
  follow: (t) => `同城账号，常发${t}，看的人和你的客群重合`,
  comment: (t) => `在聊${t}，留一句话比点赞更容易被看到`,
}

/** 账号上记的模拟状态：正在进行的浏览会话、刚打开日常互动的时间 */
interface AutoState {
  sessionId?: number
  kickAt?: number
}

/** 浏览会话上记的模拟进度：下一步什么时候做、什么时候结束、看过哪几条 */
interface SessionSim {
  nextStepAt: number
  endAt: number
  stepMs: number
  kick: boolean
  seen: number[]
  /** 这次会话算在哪个时段头上（日期|时段开始），用来数「这个时段今天跑过几次」 */
  windowKey?: string
}

const KICK_WINDOW_MS = 2 * MINUTE
const KICK_SESSION_MS = 75_000
const KICK_STEP_MS = 6_000
const STEP_MS = 20_000
const SESSION_GAP_MS = 15 * MINUTE

function autoState(acc: AccountRec): AutoState {
  acc.extra = acc.extra ?? {}
  const cur = acc.extra.auto
  if (cur && typeof cur === 'object') return cur as AutoState
  const fresh: AutoState = {}
  acc.extra.auto = fresh
  return fresh
}

const simOf = (s: BrowseSessionRec): SessionSim | null => (s.extra?.sim && typeof s.extra.sim === 'object' ? (s.extra.sim as SessionSim) : null)

/** 这个账号今天某个动作已经用掉多少：做成的、拿不准的、等确认的都算；浏览按分钟 */
export function usedToday(d: DemoDB, accountId: number, action: ActionKey, today: string): number {
  if (action === 'browse') return d.browseSessions.filter((s) => s.account_id === accountId && dayOf(s.started_at) === today).reduce((sum, s) => sum + s.minutes, 0)
  return d.activities.filter((a) => a.account_id === accountId && a.action === action && a.state !== 'failed' && a.state !== 'skipped' && dayOf(a.created_at) === today).length
}

function topicsText(routine: Routine): string {
  return routine.topics.length ? `和${routine.topics.slice(0, 3).map((t) => `「${t}」`).join('')}相关` : '推荐给你'
}

function sessionSummary(s: BrowseSessionRec, routine: Routine): string {
  const did = [s.liked && `点赞 ${s.liked} 个`, s.favorited && `收藏 ${s.favorited} 条`, s.followed && `关注 ${s.followed} 个`, s.commented && `评论 ${s.commented} 条`].filter(Boolean)
  return `看了 ${s.viewed} 条${topicsText(routine)}的内容，${did.length ? did.join('，') : '只看没动'}`
}

function startSession(d: DemoDB, acc: AccountRec, now: number, minutesLeft: number, routine: Routine, kick: boolean, windowKey?: string): BrowseSessionRec {
  const planned = kick ? KICK_SESSION_MS : Math.min(routine.session_minutes, minutesLeft) * MINUTE
  const stepMs = kick ? KICK_STEP_MS : STEP_MS
  const sim: SessionSim = { nextStepAt: now + Math.round(stepMs / 2), endAt: now + planned, stepMs, kick, seen: [], windowKey }
  const s: BrowseSessionRec = {
    id: nextId('browseSession'),
    account_id: acc.id,
    platform: acc.platform,
    started_at: iso(now),
    ended_at: null,
    minutes: 0,
    viewed: 0,
    liked: 0,
    favorited: 0,
    followed: 0,
    commented: 0,
    summary: `正在看${topicsText(routine)}的内容`,
    extra: { sim },
  }
  d.browseSessions.push(s)
  autoState(acc).sessionId = s.id
  return s
}

function endSession(acc: AccountRec, s: BrowseSessionRec, at: number, routine: Routine): void {
  const start = Date.parse(s.started_at)
  s.ended_at = iso(Math.max(at, start))
  s.minutes = Math.max(1, Math.round((at - start) / MINUTE))
  s.summary = sessionSummary(s, routine)
  autoState(acc).sessionId = undefined
}

/** 会话里的一步：看一条内容，按授权和当天剩余次数决定要不要点赞、收藏、关注、留评论 */
function sessionStep(d: DemoDB, acc: AccountRec, s: BrowseSessionRec, sim: SessionSim, at: number): void {
  const { grants } = ensureAutomation(acc)
  const today = bjDay(at)
  const fresh = POSTS.map((_, i) => i).filter((i) => !sim.seen.includes(i))
  const idx = fresh.length ? fresh[rand(0, fresh.length - 1)] : rand(0, POSTS.length - 1)
  sim.seen.push(idx)
  const post = POSTS[idx]
  s.viewed += 1
  const allowed = (a: ActionKey) => !!grants[a]?.enabled && usedToday(d, acc.id, a, today) < grants[a]!.daily
  const roll = (percent: number) => rand(1, 100) <= percent
  const base = { account_id: acc.id, platform: acc.platform, target: { kind: 'post' as const, title: post.title, author: post.author, url: '' }, session_id: s.id, created_at: iso(at) }
  let did = 0
  if (allowed('like') && roll(sim.kick ? 55 : 30)) {
    // 偶尔点了但页面没有变成已赞的样子：记成「没法确认」，不重试（契约第 9 节的处理）
    const unsure = roll(4)
    addActivity(d, { ...base, action: 'like', state: unsure ? 'uncertain' : 'done', text: null, reason: REASONS.like(post.theme), error: unsure ? '点了赞，但页面没有变成已赞的样子，没法确认成功' : null })
    if (!unsure) s.liked += 1
    did += 1
  }
  if (allowed('favorite') && roll(sim.kick ? 30 : 12)) {
    addActivity(d, { ...base, action: 'favorite', state: 'done', text: null, reason: REASONS.favorite(post.theme), error: null })
    s.favorited += 1
    did += 1
  }
  if (did < 2 && allowed('follow') && roll(sim.kick ? 15 : 5)) {
    addActivity(d, { ...base, target: { kind: 'user', title: post.author, author: post.author, url: '' }, action: 'follow', state: 'done', text: null, reason: REASONS.follow(post.theme), error: null })
    s.followed += 1
    did += 1
  }
  if (did < 2 && allowed('comment') && roll(sim.kick ? 25 : 8)) {
    const review = grants.comment!.mode !== 'auto'
    const text = COMMENTS[rand(0, COMMENTS.length - 1)]
    const reason = REASONS.comment(post.theme)
    if (review) {
      // 方式是「先给我看」时不直接发：写进客户页的草稿表（没有客人，只有目标内容和作者），活动里那一条只是留痕，
      // 用同一个来源编号关联，之后通过、发出、不发都跟着草稿走（契约第 28.4、28.5 节）
      const draft: ActionRec = {
        id: nextId('action'),
        kind: 'comment',
        origin: 'outreach',
        platform: acc.platform,
        state: 'draft',
        text,
        check: checkText(text),
        edited: false,
        account_id: acc.id,
        lead_id: null,
        target_name: post.author,
        target: { title: post.title, author: post.author, url: '', reason },
        error_code: null,
        error: null,
        artifact_id: null,
        approved_at: null,
        sent_at: null,
        created_at: iso(at),
        send_at: null,
      }
      d.actions.push(draft)
      addActivity(d, { ...base, action: 'comment', state: 'pending_review', text, reason, error: null, extra: { src: `act:${draft.id}` } })
    } else {
      addActivity(d, { ...base, action: 'comment', state: 'done', text, reason, error: null })
      s.commented += 1
    }
  }
  if (did) acc.last_action_at = iso(at)
}

function runSession(d: DemoDB, acc: AccountRec, s: BrowseSessionRec, now: number, routine: Routine): void {
  const sim = simOf(s)
  if (!sim) {
    endSession(acc, s, now, routine)
    return
  }
  // 页面关了一阵再回来时一次补齐中间的步数；上限只是防止坏数据卡死
  for (let guard = 0; guard < 200 && sim.nextStepAt <= now && sim.nextStepAt <= sim.endAt; guard++) {
    sessionStep(d, acc, s, sim, sim.nextStepAt)
    sim.nextStepAt += Math.round(sim.stepMs * (rand(80, 130) / 100))
  }
  s.minutes = Math.floor((Math.min(now, sim.endAt) - Date.parse(s.started_at)) / MINUTE)
  if (now >= sim.endAt) endSession(acc, s, sim.endAt, routine)
}

const inWindow = (w: RoutineWindow, hhmm: string) => w.start <= hhmm && hhmm < w.end

function advanceAutomation(d: DemoDB, now: number): void {
  syncRecords(d)
  const live = subscriptionActive(d) && !d.automation.paused
  const today = bjDay(now)
  for (const acc of d.accounts) {
    if (acc.state === 'removed') continue
    const { grants, routine } = ensureAutomation(acc)
    // 风控：账号要重新登录或被平台限制时，日常互动自动停，恢复后要商家手动再开（契约第 28.1 节）
    if (routine.enabled && (acc.state === 'need_login' || acc.state === 'risk_paused')) routine.enabled = false
    const st = autoState(acc)
    const runner = d.runners.find((r) => r.id === acc.runner_id && !r.revoked)
    const able = acc.state === 'active' && !!runner?.online && !!grants.browse?.enabled && routine.enabled
    const running = st.sessionId ? d.browseSessions.find((x) => x.id === st.sessionId && !x.ended_at) : undefined
    if (running) {
      runSession(d, acc, running, now, routine)
      // 急停或授权被收回：不再往下看，手上这一次到此为止
      if (!running.ended_at && (!live || !able)) endSession(acc, running, now, routine)
      continue
    }
    st.sessionId = undefined
    if (!live || !able) continue
    const left = grants.browse!.daily - usedToday(d, acc.id, 'browse', today)
    const kick = !!st.kickAt && now - st.kickAt < KICK_WINDOW_MS
    if (!kick) st.kickAt = undefined
    if (left <= 0) {
      if (kick) {
        st.kickAt = undefined
        addActivity(d, { account_id: acc.id, platform: acc.platform, action: 'browse', state: 'skipped', target: null, text: null, reason: null, session_id: null, error: `今天的浏览时间已经用完（每天最多 ${grants.browse!.daily} 分钟），明天接着看`, created_at: iso(now) })
      }
      continue
    }
    if (kick) {
      st.kickAt = undefined
      startSession(d, acc, now, left, routine, true)
      continue
    }
    const hhmm = bjTime(now)
    const win = routine.windows.find((w) => inWindow(w, hhmm))
    if (!win) continue
    const mine = d.browseSessions.filter((x) => x.account_id === acc.id && dayOf(x.started_at) === today && !simOf(x)?.kick)
    if (mine.length >= routine.sessions_per_day) continue
    const key = `${today}|${win.start}`
    if (mine.filter((x) => simOf(x)?.windowKey === key).length >= Math.ceil(routine.sessions_per_day / routine.windows.length)) continue
    const lastEnd = Math.max(0, ...mine.map((x) => Date.parse(x.ended_at ?? x.started_at)))
    if (now - lastEnd < SESSION_GAP_MS) continue
    startSession(d, acc, now, left, routine, false, key)
  }
}

registerTick(advanceAutomation)

// ───────── 各阶段的初始数据 ─────────

/** 一次已经结束的浏览：按给定的条数生成点赞记录，时间均匀落在这次会话里 */
function seedSession(d: DemoDB, acc: AccountRec, routine: Routine, start: number, minutes: number, viewed: number, likes: number, opts: { kick?: boolean; windowKey?: string; unsure?: boolean } = {}): void {
  const end = start + minutes * MINUTE
  const sim: SessionSim = { nextStepAt: end, endAt: end, stepMs: STEP_MS, kick: !!opts.kick, seen: [], windowKey: opts.windowKey }
  const s: BrowseSessionRec = {
    id: nextId('browseSession'),
    account_id: acc.id,
    platform: acc.platform,
    started_at: iso(start),
    ended_at: iso(end),
    minutes,
    viewed,
    liked: likes,
    favorited: 0,
    followed: 0,
    commented: 0,
    summary: '',
    extra: { sim },
  }
  s.summary = sessionSummary(s, routine)
  d.browseSessions.push(s)
  const offset = s.id * 3
  for (let i = 0; i < likes; i++) {
    const post = POSTS[(offset + i * 5) % POSTS.length]
    addActivity(d, {
      account_id: acc.id,
      platform: acc.platform,
      action: 'like',
      state: 'done',
      target: { kind: 'post', title: post.title, author: post.author, url: '' },
      text: null,
      reason: REASONS.like(post.theme),
      session_id: s.id,
      error: null,
      created_at: iso(start + Math.round(((i + 1) * (end - start)) / (likes + 1))),
    })
  }
  if (opts.unsure) {
    const post = POSTS[(offset + 7) % POSTS.length]
    addActivity(d, {
      account_id: acc.id,
      platform: acc.platform,
      action: 'like',
      state: 'uncertain',
      target: { kind: 'post', title: post.title, author: post.author, url: '' },
      text: null,
      reason: REASONS.like(post.theme),
      session_id: s.id,
      error: '点了赞，但页面没有变成已赞的样子，没法确认成功',
      created_at: iso(end - 40_000),
    })
  }
  acc.last_action_at = iso(end)
}

/**
 * 「已发出第一条」阶段：账号在接入后不久打开了浏览和点赞，日常互动开着，留下从那时到现在的几次浏览。
 * 时间都排在账号接入之后、现在之前，所以能放下几次取决于现在几点（账号是 20 小时前接入的）。
 */
function seedBrowsing(d: DemoDB, acc: AccountRec): void {
  const { grants, routine } = ensureAutomation(acc)
  if (!grants.browse || !grants.like) return
  const now = Date.now()
  const grantedAt = Date.parse(acc.created_at) + 35 * MINUTE
  grants.browse = { ...grants.browse, enabled: true, granted_at: iso(grantedAt) }
  grants.like = { ...grants.like, enabled: true, granted_at: iso(grantedAt + MINUTE) }
  routine.enabled = true
  routine.topics = ['烘焙', '社区美食', '杭州探店']
  // 刚打开时先看的那一小会儿
  seedSession(d, acc, routine, grantedAt + 3 * MINUTE, 2, 6, 2, { kick: true })
  const today = bjDay(now)
  const slots = [addDays(today, -1), today].flatMap((day) => routine.windows.map((w, i) => ({ day, w, at: bjAt(day, w.start) + (6 + i * 11) * MINUTE })))
  const fit = slots.filter((x) => x.at > grantedAt + 10 * MINUTE && x.at + routine.session_minutes * MINUTE < now - 5 * MINUTE)
  fit.forEach((x, i) => seedSession(d, acc, routine, x.at, routine.session_minutes, 19 + ((i * 4) % 7), 3 + (i % 3), { windowKey: `${x.day}|${x.w.start}`, unsure: i === fit.length - 1 }))
}

/**
 * 各阶段的初始数据：
 * - 所有阶段：给已有的账号补上默认授权，把已经发生的发布和回复同步成活动记录；
 * - `published`：账号开了浏览和点赞，带几次浏览会话；
 * - `review`：账号保持默认授权（演示从头打开授权的流程用它），`expired` 也保持默认（到期后团队是停着的）；
 * - `fresh`、`built` 没有账号，活动为空。
 */
export function seedAutomation(d: DemoDB, stage: StageKey): void {
  for (const acc of d.accounts) ensureAutomation(acc)
  syncRecords(d)
  if (stage === 'published') {
    const acc = d.accounts.find((a) => a.state === 'active')
    if (acc) seedBrowsing(d, acc)
  }
  d.activities.sort((x, y) => Date.parse(x.created_at) - Date.parse(y.created_at))
}

// ───────── 接口 ─────────

function findAccount(id: string): AccountRec {
  const a = db().accounts.find((x) => x.id === num(id) && x.state !== 'removed')
  if (!a) notFound('账号')
  return a!
}

on('GET', '/automation', () => json(automationOut(db())))

// 暂停后所有账号不再开始新的互动，发布不受它管（契约第 28.1 节）；订阅到期后仍允许暂停
on('POST', '/automation/pause', () => {
  const d = db()
  if (!d.automation.paused) d.automation = { ...d.automation, paused: true, paused_at: iso() }
  return json(automationOut(d))
}, { always: true })

on('POST', '/automation/resume', () => {
  const d = db()
  d.automation = { ...d.automation, paused: false, paused_at: null }
  return json(automationOut(d))
})

on('PUT', '/accounts/:id/grants', ({ params, body }) => {
  const d = db()
  const acc = findAccount(params.id)
  const { grants, routine } = ensureAutomation(acc)
  const caps = grantCapsFor(acc.platform)
  const patch = body.grants
  if (!patch || typeof patch !== 'object' || Array.isArray(patch) || !Object.keys(patch).length) fail(400, 'bad_params', '没有要改的授权')
  // 先全部校验，都没问题再一起改
  const next: [ActionKey, Grant][] = []
  const firstTime: ActionKey[] = []
  for (const [key, raw] of Object.entries(patch as Record<string, unknown>)) {
    if (!ACTION_ORDER.includes(key as ActionKey)) fail(400, 'bad_params', `不认识的动作：${key}`)
    const action = key as ActionKey
    const cur = grants[action]
    if (!cur) fail(400, 'bad_params', `${platformName(acc.platform)}不支持${ACTION_NAMES[action]}`)
    const p = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
    const g: Grant = { ...cur! }
    if (p.daily !== undefined) {
      const n = Number(p.daily)
      const max = caps[action]?.max ?? GRANT_DEFAULTS[action].max
      if (!Number.isInteger(n) || n < 0 || n > max) {
        const msg = `${ACTION_NAMES[action]}每天最多只能设到 ${max} ${ACTION_UNITS[action]}`
        fail(400, 'bad_params', msg, { [`grants.${action}.daily`]: msg })
      }
      g.daily = n
    }
    if (p.mode !== undefined) {
      if (!TEXT_ACTIONS.includes(action) || (p.mode !== 'review' && p.mode !== 'auto')) fail(400, 'bad_params', `${ACTION_NAMES[action]}不能这样设置方式`)
      g.mode = p.mode as Grant['mode']
    }
    if (p.enabled !== undefined) {
      if (typeof p.enabled !== 'boolean') fail(400, 'bad_params', '开关只能是开或关')
      g.enabled = p.enabled as boolean
      if (g.enabled && !cur!.granted_at) firstTime.push(action)
    }
    next.push([action, g])
  }
  if (firstTime.length && body.risk_ack !== true) {
    fail(409, 'risk_ack_required', `第一次打开${firstTime.map((a) => `「${ACTION_NAMES[a]}」`).join('')}，要先看过风险说明`)
  }
  for (const [action, g] of next) {
    if (firstTime.includes(action)) g.granted_at = iso()
    grants[action] = g
  }
  // 原有的字段跟着走：Account.mode 等于 grants.reply.mode，几项每日上限同 limits（契约第 28.1 节）
  if (grants.reply) acc.mode = grants.reply.mode ?? acc.mode
  acc.limits_custom = {
    ...(acc.limits_custom ?? {}),
    ...(grants.reply ? { daily_reply: grants.reply.daily } : {}),
    ...(grants.publish ? { daily_publish: grants.publish.daily } : {}),
    ...(grants.comment ? { daily_comment: grants.comment.daily } : {}),
    ...(grants.dm ? { daily_dm: grants.dm.daily } : {}),
  }
  // 日常互动靠「浏览」授权，浏览关了它也跟着停
  if (!grants.browse?.enabled) routine.enabled = false
  return json(accountOut(acc, d))
})

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/

on('PUT', '/accounts/:id/routine', ({ params, body }) => {
  const d = db()
  const acc = findAccount(params.id)
  const { grants, routine } = ensureAutomation(acc)
  const next: Routine = { ...routine, topics: [...routine.topics], windows: routine.windows.map((w) => ({ ...w })) }
  const bad = (field: string, msg: string): never => fail(400, 'bad_params', msg, { [field]: msg })
  if (body.topics !== undefined) {
    if (!Array.isArray(body.topics)) bad('topics', '话题的格式不对')
    const topics = Array.from(new Set((body.topics as unknown[]).map((t) => String(t ?? '').trim()).filter(Boolean)))
    if (topics.length > ROUTINE_LIMITS.topics) bad('topics', `话题最多 ${ROUTINE_LIMITS.topics} 个`)
    if (topics.some((t) => Array.from(t).length > ROUTINE_LIMITS.topicLength)) bad('topics', `每个话题 ${ROUTINE_LIMITS.topicLength} 个字以内`)
    next.topics = topics
  }
  if (body.windows !== undefined) {
    const list = Array.isArray(body.windows) ? (body.windows as Record<string, unknown>[]) : []
    if (list.length < ROUTINE_LIMITS.windowsMin || list.length > ROUTINE_LIMITS.windowsMax) bad('windows', `时段要有 ${ROUTINE_LIMITS.windowsMin} 到 ${ROUTINE_LIMITS.windowsMax} 段`)
    const { active_start: from, active_end: to } = d.workspace.settings
    const windows = list.map((w) => ({ start: String(w?.start ?? ''), end: String(w?.end ?? '') }))
    for (const w of windows) {
      if (!HHMM.test(w.start) || !HHMM.test(w.end) || w.start >= w.end) bad('windows', '每个时段的结束时间要晚于开始时间')
      if (w.start < from || w.end > to) bad('windows', `时段要落在活跃时段 ${from}–${to} 之内`)
    }
    next.windows = windows.sort((a, b) => a.start.localeCompare(b.start))
  }
  const range = (field: 'session_minutes' | 'sessions_per_day', min: number, max: number, what: string) => {
    if (body[field] === undefined) return
    const n = Number(body[field])
    if (!Number.isInteger(n) || n < min || n > max) bad(field, `${what}只能在 ${min} 到 ${max} 之间`)
    next[field] = n
  }
  range('session_minutes', ROUTINE_LIMITS.sessionMinutesMin, ROUTINE_LIMITS.sessionMinutesMax, '每次的分钟数')
  range('sessions_per_day', ROUTINE_LIMITS.sessionsPerDayMin, ROUTINE_LIMITS.sessionsPerDayMax, '每天的次数')
  if (body.enabled !== undefined) next.enabled = body.enabled === true
  if (next.enabled && !grants.browse?.enabled) fail(409, 'grant_required', '要先打开「浏览」授权，才能用日常互动')
  if (next.enabled && (acc.state === 'need_login' || acc.state === 'risk_paused')) {
    bad('enabled', acc.state === 'need_login' ? '这个账号要先重新登录，才能打开日常互动' : '这个账号现在被平台限制着，处理好之后才能打开日常互动')
  }
  const turnedOn = next.enabled && !routine.enabled
  acc.routine = next
  // 刚打开：两分钟内先跑一小段，让人马上看到记录（见文件头）
  if (turnedOn) autoState(acc).kickAt = Date.now()
  return json(accountOut(acc, d))
})

on('GET', '/activities', ({ query }) => {
  const d = db()
  const accountId = query.get('account_id')
  const action = query.get('action')
  const state = query.get('state')
  const day = query.get('day')
  const items = d.activities
    .filter((a) => !accountId || a.account_id === num(accountId))
    .filter((a) => !action || a.action === action)
    .filter((a) => !state || a.state === state)
    .filter((a) => !day || dayOf(a.created_at) === day)
    .sort((x, y) => Date.parse(y.created_at) - Date.parse(x.created_at) || y.id - x.id)
  const page = paged(items, query)
  return json({ ...page, items: page.items.map(({ extra: _extra, ...a }) => a) })
})

on('GET', '/activities/sessions', ({ query }) => {
  const d = db()
  const accountId = query.get('account_id')
  const day = query.get('day')
  const items = d.browseSessions
    .filter((s) => !accountId || s.account_id === num(accountId))
    .filter((s) => !day || dayOf(s.started_at) === day)
    .sort((x, y) => Date.parse(y.started_at) - Date.parse(x.started_at))
  return json(items.map(({ extra: _extra, ...s }) => s))
})

// ───────── 留证示意图 ─────────

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

function wrapText(text: string, per: number, maxLines: number): string[] {
  const chars = Array.from(text)
  const lines: string[] = []
  for (let i = 0; i < chars.length && lines.length < maxLines; i += per) lines.push(chars.slice(i, i + per).join(''))
  if (chars.length > per * maxLines) lines[lines.length - 1] = `${Array.from(lines[lines.length - 1]).slice(0, per - 1).join('')}…`
  return lines
}

const SHOT_RESULT: Partial<Record<ActionKey, string>> = {
  like: '已点赞',
  favorite: '已收藏',
  follow: '已关注',
  comment: '评论已发出',
  reply: '回复已发出',
  dm: '私信已发出',
  publish: '已发布',
}

/** 一张示意图：顶上一条「演示」说明，中间是那条内容和这次做了什么。不是截图，也不模仿平台界面的细节 */
function demoShotSvg(a: ActivityRec, nickname: string): string {
  const W = 390
  const H = 560
  const font = "'PingFang SC','Microsoft YaHei','Noto Sans SC',sans-serif"
  const title = wrapText(a.target?.title || ACTION_NAMES[a.action], 15, 2)
  const text = a.text ? wrapText(a.text, 17, 4) : []
  const when = `${bjDay(Date.parse(a.created_at)).slice(5).replace('-', '月')}日 ${bjTime(Date.parse(a.created_at))}`
  const boxY = 372
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <rect width="${W}" height="${H}" fill="#F4F7FD"/>
  <rect width="${W}" height="44" fill="#0E1A33"/>
  <text x="${W / 2}" y="28" text-anchor="middle" font-family="${font}" font-size="14" font-weight="700" fill="#fff">演示示意图 · 不是真实截图</text>
  <rect x="20" y="64" width="${W - 40}" height="${text.length ? 290 : 330}" rx="16" fill="#fff"/>
  <rect x="36" y="80" width="${W - 72}" height="150" rx="10" fill="#E4ECFF"/>
  <circle cx="${W / 2}" cy="155" r="26" fill="#C9D5EA"/>
  ${title.map((l, i) => `<text x="36" y="${262 + i * 26}" font-family="${font}" font-size="17" font-weight="700" fill="#0E1A33">${esc(l)}</text>`).join('')}
  <text x="36" y="${262 + title.length * 26 + 2}" font-family="${font}" font-size="13" fill="#5F6D88">${esc(a.target?.author ? `${a.target.kind === 'comment' ? '留言的人' : '作者'}：${a.target.author}` : platformName(a.platform))}</text>
  ${text.length ? `<rect x="20" y="${boxY}" width="${W - 40}" height="${28 + text.length * 22}" rx="16" fill="#F2F6FF"/>${text.map((l, i) => `<text x="36" y="${boxY + 30 + i * 22}" font-family="${font}" font-size="14" fill="#0E1A33">${esc(l)}</text>`).join('')}` : ''}
  <rect x="20" y="${H - 84}" width="${W - 40}" height="64" rx="16" fill="#DCF5E6"/>
  <text x="36" y="${H - 58}" font-family="${font}" font-size="15" font-weight="700" fill="#0B6E3A">${esc(SHOT_RESULT[a.action] ?? '已完成')}</text>
  <text x="36" y="${H - 36}" font-family="${font}" font-size="12" fill="#0B6E3A">${esc(`${when} · ${nickname || platformName(a.platform)}`)}</text>
</svg>`
}

/**
 * 演示留证图。路径写成不带参数的正则，路由表里固定路径排在 `/artifacts/:id`（handlers/content.ts，发布截图）前面，
 * 所以 9 开头七位以上的编号归这里，其余还是那边应答。
 * 注意：<img> 的地址改写（intercept.ts）只认 artifacts 表，认不到这里的图；界面要用 fetch 取（pages/accounts/ActivityShot.tsx）。
 */
on('GET', '/artifacts/9\\d{6,}', ({ path }): Result => {
  const d = db()
  const id = num(path.split('/').pop()) - DEMO_SHOT_BASE
  const a = d.activities.find((x) => x.id === id && x.artifact_id === DEMO_SHOT_BASE + id)
  if (!a) notFound('截图')
  const acc = d.accounts.find((x) => x.id === a!.account_id)
  return { kind: 'raw', status: 200, body: demoShotSvg(a!, acc?.nickname ?? ''), type: 'image/svg+xml' }
})
