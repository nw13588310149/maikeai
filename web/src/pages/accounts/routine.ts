/**
 * 日常互动（契约第 28.1 节的 routine）的纯逻辑：时段校验、建议话题、那句「AI 每天会干什么」的预览。
 * 不碰界面，方便单独测。
 */
import { ROUTINE_LIMITS, type ActionKey, type Grants, type Routine, type RoutineWindow } from '@/lib/automation'

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/

/** 时段大概是一天里的什么时候，预览那句话里用：「在午饭和晚上」 */
export function windowName(w: RoutineWindow): string {
  const h = Number(w.start.slice(0, 2))
  if (!HHMM.test(w.start)) return w.start
  if (h < 6) return '凌晨'
  if (h < 9) return '早上'
  if (h < 11) return '上午'
  if (h < 14) return '午饭'
  if (h < 17) return '下午'
  if (h < 19) return '傍晚'
  return '晚上'
}

/** 「甲、乙和丙」 */
function joinNames(names: string[]): string {
  if (names.length <= 1) return names.join('')
  return `${names.slice(0, -1).join('、')}和${names[names.length - 1]}`
}

/**
 * 时段有什么不对：返回一句给商家看的话，没问题返回 null。
 * 规则同服务端：1–3 段，结束晚于开始，必须落在工作区的活跃时段之内。
 */
export function windowsProblem(windows: RoutineWindow[], activeStart: string | undefined, activeEnd: string | undefined): string | null {
  if (windows.length < ROUTINE_LIMITS.windowsMin) return '至少留一个时段。'
  if (windows.length > ROUTINE_LIMITS.windowsMax) return `时段最多 ${ROUTINE_LIMITS.windowsMax} 段。`
  for (const w of windows) {
    if (!HHMM.test(w.start) || !HHMM.test(w.end)) return '每个时段都要填上开始和结束时间。'
    if (w.start >= w.end) return `${w.start}–${w.end} 这一段，结束时间要晚于开始时间。`
    if (activeStart && activeEnd && (w.start < activeStart || w.end > activeEnd)) {
      return `${w.start}–${w.end} 超出了团队的活跃时段（${activeStart}–${activeEnd}），AI 只在活跃时段里干活。`
    }
  }
  return null
}

/** 从店的行业和内容方向带出几个建议话题，去掉已经加了的和太长的；由商家点了才加 */
export function topicSuggestions(source: { industry?: string | null; region?: string | null; pillars?: string[] }, existing: string[], max = 6): string[] {
  const out: string[] = []
  const add = (t: string | null | undefined) => {
    const v = (t ?? '').trim()
    if (!v || Array.from(v).length > ROUTINE_LIMITS.topicLength || existing.includes(v) || out.includes(v)) return
    out.push(v)
  }
  add(source.industry)
  for (const p of source.pillars ?? []) add(p)
  if (source.region && source.industry) add(`${source.region}${source.industry}`)
  return out.slice(0, max)
}

const EXTRA_ACTIONS: { key: ActionKey; verb: string; unit: string }[] = [
  { key: 'like', verb: '点赞', unit: '个' },
  { key: 'favorite', verb: '收藏', unit: '条' },
  { key: 'follow', verb: '关注作者', unit: '个' },
]

/**
 * 一句话预览：不用理解每个参数也知道 AI 会干什么。
 * 例：「每天 2 次，每次约 10 分钟，在午饭和晚上，看『烘焙』『社区美食』相关的内容；看到合适的会点赞（每天最多 15 个）。」
 * 只说已经打开授权的动作；每天上限来自授权设置。
 */
export function routinePreview(routine: Routine, grants: Grants | undefined): string {
  const when = joinNames(Array.from(new Set([...routine.windows].sort((a, b) => a.start.localeCompare(b.start)).map(windowName))))
  const topics = routine.topics.length
    ? `${routine.topics.slice(0, 3).map((t) => `『${t}』`).join('')}${routine.topics.length > 3 ? `等 ${routine.topics.length} 个话题` : ''}相关的内容`
    : '平台推荐给你的内容'
  const acts = EXTRA_ACTIONS.filter((a) => grants?.[a.key]?.enabled).map((a) => `${a.verb}（每天最多 ${grants![a.key]!.daily} ${a.unit}）`)
  const comment = grants?.comment?.enabled ? grants.comment : null
  const parts: string[] = []
  if (acts.length) parts.push(`看到合适的会${acts.join('、')}`)
  if (comment) parts.push(comment.mode === 'auto' ? `${acts.length ? '还会' : '看到合适的会'}留评论（每天最多 ${comment.daily} 条，检查通过就直接发）` : `想留的评论每条先给你看（每天最多 ${comment.daily} 条）`)
  const doing = parts.length ? parts.join('；') : '只看不动，不点赞也不留言'
  const total = routine.sessions_per_day * routine.session_minutes
  const browseCap = grants?.browse?.daily
  const capNote = browseCap !== undefined && total > browseCap ? `浏览每天最多 ${browseCap} 分钟，到了就不再看。` : ''
  return `每天 ${routine.sessions_per_day} 次，每次约 ${routine.session_minutes} 分钟，在${when || '你设的时段'}，看${topics}；${doing}。${capNote}`
}
