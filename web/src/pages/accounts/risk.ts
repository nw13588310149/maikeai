/**
 * 授权时的风险提醒怎么给：哪个动作算哪一档、第一次打开时弹不弹窗、弹哪一种。
 * 原则：风险照实说，但同一段话不重复弹。每个账号把整段说明看过一次以后，
 *   风险较低的（浏览、点赞、收藏）再打开不弹窗，只在那一行下面提示；
 *   风险更高的（私信、关注、评论）每项第一次打开时还单独提醒一次，只说这一项特别要注意的。
 * 接口的规矩没有变（契约第 28.2 节）：第一次打开一个动作仍然带 risk_ack，变的只是界面上怎么让商家看到并点头。
 * 这里都是纯计算，有测试；界面在 GrantsDrawer.tsx。
 */
import { ACTION_NAMES, ACTION_UNITS, type ActionKey, type Grants } from '@/lib/automation'

export type RiskLevel = 'low' | 'mid' | 'high'

/** 默认关着、要商家自己打开的动作，按风险从低到高排 */
export const OPT_IN_ACTIONS: ActionKey[] = ['browse', 'like', 'favorite', 'dm', 'follow', 'comment']

const LEVELS: Partial<Record<ActionKey, RiskLevel>> = { browse: 'low', like: 'low', favorite: 'low', dm: 'mid', follow: 'high', comment: 'high' }

/** 这个动作算哪一档风险。发布、回复评论是接入账号时就说明过、默认打开的，不分档 */
export const riskLevel = (action: ActionKey): RiskLevel | null => LEVELS[action] ?? null

export const RISK_LEVEL_NAMES: Record<RiskLevel, string> = { low: '风险较低', mid: '风险中等', high: '风险较高' }

/** 每一档一句话：为什么是这一档。只说做得到的，不承诺不被限制 */
export const RISK_LEVEL_NOTES: Record<RiskLevel, string> = {
  low: '只看或者轻互动，被平台注意到的可能最小，但不是没有',
  mid: '只回别人先发来的，但回得太快、太多也可能被限制',
  high: '平台管得最严，被限制的可能明显更高，建议先用几天风险较低的再考虑打开',
}

/**
 * 第一次打开一个动作时怎么提醒：
 *   none 以前开过（或者平台不支持），不提醒；
 *   full 这个账号还没看过整段说明：弹整段，每个账号只弹一次；
 *   focus 看过整段了，但这一项风险更高：弹一个短的，只说这一项；
 *   inline 看过整段了，这一项风险较低：不弹窗，直接打开，在那一行下面提示。
 */
export type RiskPrompt = 'none' | 'full' | 'focus' | 'inline'

/** 这个账号是不是已经看过整段风险说明：打开过任何一个默认关着的动作就算（打开它时弹过） */
export const sawRiskNotice = (grants: Grants): boolean => OPT_IN_ACTIONS.some((a) => !!grants[a]?.granted_at)

export function riskPromptFor(action: ActionKey, grants: Grants): RiskPrompt {
  const g = grants[action]
  if (!g || g.granted_at) return 'none'
  if (!sawRiskNotice(grants)) return 'full'
  return riskLevel(action) === 'low' ? 'inline' : 'focus'
}

/** 整段说明里的「各个动作风险不一样」：按档列出这个平台支持的动作，低的在前；某一档一个都没有就不列 */
export function riskLadder(grants: Grants): { level: RiskLevel; names: string[] }[] {
  return (['low', 'mid', 'high'] as const)
    .map((level) => ({ level, names: OPT_IN_ACTIONS.filter((a) => grants[a] && riskLevel(a) === level).map((a) => ACTION_NAMES[a]) }))
    .filter((row) => row.names.length > 0)
}

/** 风险更高的几项各自要特别说的话（短提醒用） */
export const FOCUS_RISK: Partial<Record<ActionKey, string>> = {
  dm: '私信只回别人先发来的，不主动发。但自动回得太快、太多，同样可能被平台限制私信功能。',
  follow: '关注是平台管得最严的动作之一，被限制的可能比点赞、收藏高。短时间关注太多账号，可能被限流，严重时会限制账号。新号建议先别开。',
  comment: '评论是平台管得最严的动作之一，被限制的可能比点赞、收藏高。内容雷同或者发得太勤，可能被限流，严重时会限制账号。',
}

/** 不弹窗直接打开的那一档，在这一行下面说的那句话 */
export function inlineRiskHint(action: ActionKey, daily: number): string {
  return `打开了。自动${ACTION_NAMES[action]}做得太勤也可能被平台限流，现在每天最多 ${daily} ${ACTION_UNITS[action]}，可以再调低。`
}
