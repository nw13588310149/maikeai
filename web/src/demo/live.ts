/**
 * 实时查看的演示数据（契约第 30.3 节）。演示里没有真的浏览器，这里按时间放一段写好的示例动作：
 * 每 3 秒往前走一句，走完一轮歇一会儿再来。句子的说法和脉客助手真实上报的一样，内容是为演示写的。
 * 不存任何东西：第几句只由当前时间决定，所以刷新页面、反复打开面板看到的是同一条时间线。
 * 演示里没有页面画面（frame 一直是 null）。
 */

import type { AccountJob, AccountLive, LiveEvent } from '../lib/types'
import { iso } from './clock'
import type { AccountRec, DemoDB } from './model'
import { subscriptionActive } from './views'

const STEP_MS = 3_000
/** 第一次打开面板时往回给多少句 */
const HISTORY = 24

interface Line {
  kind: string
  text: string
  level?: LiveEvent['level']
  /** 说完这一句任务是不是还在跑 */
  busy: boolean
}

/** null 是歇着的一拍：不出记录，也没有任务在跑 */
type Beat = Line | null

const SCOUT: Beat[] = [
  { kind: 'search', text: '开始：搜索关键词（「少糖面包」）', busy: true },
  { kind: 'search', text: '搜索关键词「少糖面包」', busy: true },
  { kind: 'search', text: '完成：搜索关键词，找到 10 条作品', busy: false },
  null,
  { kind: 'fetch_comments', text: '开始：读评论（作品《少糖面包到底好不好吃？实测了5家》）', busy: true },
  { kind: 'fetch_comments', text: '打开作品页《少糖面包到底好不好吃？实测了5家》', busy: true },
  { kind: 'fetch_comments', text: '读评论区', busy: true },
  { kind: 'fetch_comments', text: '读到 86 条评论', busy: true },
  { kind: 'fetch_comments', text: '完成：读评论，读到 86 条', busy: false },
  null,
  null,
]

const VISIT: Beat[] = [
  { kind: 'user_posts', text: '开始：进潜在客户的主页（小核桃）', busy: true },
  { kind: 'user_posts', text: '进入对方主页，看最近的作品', busy: true },
  { kind: 'user_posts', text: '主页上看到 6 条作品', busy: true },
  { kind: 'user_posts', text: '完成：进主页看作品，找到 6 条作品', busy: false },
  null,
]

const NURTURE: Beat[] = [
  ...VISIT,
  { kind: 'like', text: '开始：点赞（作品《周末给孩子做的无糖小饼干》）', busy: true },
  { kind: 'like', text: '打开作品页《周末给孩子做的无糖小饼干》', busy: true },
  { kind: 'like', text: '点赞', busy: true },
  { kind: 'like', text: '完成：点赞', busy: false },
  null,
  null,
  null,
]

const IDLE: Beat[] = [
  { kind: 'check_session', text: '开始：检查登录状态', busy: true },
  { kind: 'check_session', text: '完成：登录状态正常', busy: false },
  null,
  null,
  null,
  null,
  null,
  null,
]

/**
 * 这个账号放哪一段：跟着用途和授权走，没授权的动作不出现在示例里。
 * 点赞开着才有点赞那几句；点赞、评论都没开，养号那一段整个不放（真实规则也是这样：一样能做的都没有就不进主页）。
 */
function scriptOf(a: AccountRec): Beat[] {
  if (a.purpose === 'publish') return IDLE
  if (a.purpose === 'acquire') return SCOUT
  const like = !!a.grants?.like?.enabled
  const comment = !!a.grants?.comment?.enabled
  const nurture = like ? NURTURE : comment ? [...VISIT, null, null] : []
  if (a.purpose === 'nurture') return nurture.length ? nurture : IDLE
  return [...SCOUT, ...nurture]
}

/** 这个账号现在会不会有动作：账号正常、所在的电脑在线、没点全部暂停、套餐没到期 */
function working(a: AccountRec, d: DemoDB): boolean {
  const runner = d.runners.find((r) => r.id === a.runner_id && !r.revoked)
  return a.state === 'active' && !!runner?.online && !d.automation?.paused && subscriptionActive(d)
}

/** 时间线上第 i 拍是哪一句。任务编号用轮次和任务在一轮里的顺序拼出来，同一个任务的几句是同一个编号。 */
function beatAt(script: Beat[], i: number): Beat {
  return script[((i % script.length) + script.length) % script.length]
}

function jobIdAt(script: Beat[], i: number): number {
  const round = Math.floor(i / script.length)
  let order = 0
  const pos = i % script.length
  for (let k = 0; k <= pos; k++) if (script[k]?.text.startsWith('开始')) order++
  return 900_000 + round * 10 + order
}

/** 账号卡片上的「正在……」：按时间线此刻那一句算 */
export function demoCurrentJob(a: AccountRec, d: DemoDB, now = Date.now()): AccountJob | null {
  if (!working(a, d)) return null
  const script = scriptOf(a)
  const i = Math.floor(now / STEP_MS)
  const beat = beatAt(script, i)
  if (!beat || !beat.busy) return null
  let start = i
  while (start > i - script.length && !beatAt(script, start)?.text.startsWith('开始')) start--
  return { id: jobIdAt(script, i), kind: beat.kind, since: iso(start * STEP_MS) }
}

export function demoLive(a: AccountRec, d: DemoDB, after: number, now = Date.now()): AccountLive {
  const runner = d.runners.find((r) => r.id === a.runner_id && !r.revoked)
  const on = working(a, d)
  const script = scriptOf(a)
  const cur = Math.floor(now / STEP_MS)
  const events: LiveEvent[] = []
  if (on) {
    const from = Math.max(after + 1, cur - HISTORY)
    for (let i = from; i <= cur; i++) {
      const beat = beatAt(script, i)
      if (!beat) continue
      events.push({ id: i, job_id: jobIdAt(script, i), kind: beat.kind, level: beat.level ?? 'info', text: beat.text, at: iso(i * STEP_MS) })
    }
  }
  return {
    account_id: a.id,
    runner_online: !!runner?.online,
    job: demoCurrentJob(a, d, now),
    events,
    last_id: events.length ? events[events.length - 1].id : Math.max(after, on ? cur : after),
    frame: null,
    show_window: !!a.show_window,
    mute_audio: !!a.mute_audio,
  }
}
