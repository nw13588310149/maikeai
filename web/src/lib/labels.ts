/**
 * 全站状态、错误码、平台能力、风险命中词的中文翻译。
 * 原则：不向用户暴露任何内部术语（如 risk_paused、uncertain、runner、lease），
 * 对需要用户介入的状态，一律说清「发生了什么」和「该怎么办」。
 */
import type {
  AccountState,
  ActionKind,
  ActionState,
  CampaignStatus,
  LeadIntent,
  LeadStatus,
  PlatformCapability,
  TextCheckHit,
} from './types'

export type PillTone = 'neutral' | 'positive' | 'negative' | 'warning' | 'accent'

export interface StateMeta {
  label: string
  tone: PillTone
  /** 向用户解释发生了什么、应该怎么办（不需要处理的常规状态可省略） */
  guide?: string
  needsAction?: boolean
}

// ───────── 平台与能力名称 ─────────

export const PLATFORM_NAMES: Record<string, string> = {
  xhs: '小红书',
  douyin: '抖音',
  kuaishou: '快手',
  weibo: '微博',
  tieba: '贴吧',
  zhihu: '知乎',
  bilibili: 'B站',
  fake: '演示平台',
}

export function platformName(code: string | null | undefined): string {
  if (!code) return '全部平台'
  return PLATFORM_NAMES[code] ?? code
}

export const CAPABILITY_NAMES: Record<PlatformCapability, string> = {
  publish: '发布',
  search: '搜索内容',
  comments: '采集评论',
  reply: '回复评论',
  comment: '发表评论',
  dm: '发送私信',
  inbox: '收件箱跟进',
  browse: '浏览',
  like: '点赞',
  favorite: '收藏',
  follow: '关注',
}

export function capabilityName(cap: string): string {
  return CAPABILITY_NAMES[cap as PlatformCapability] ?? cap
}

// ───────── 账号状态 ─────────

const RISK_GUIDES: Record<string, { label: string; guide: string }> = {
  captcha: {
    label: '需要验证',
    guide: '平台要求验证，已暂停这个账号。点「去处理」，在执行端弹出的浏览器里完成验证后会自动恢复。',
  },
  rate_limited: {
    label: '触发限频',
    guide: '这个账号触发了平台的频率限制，系统已自动暂停发送。建议休息几小时后再点「去处理」确认状态，并适当调低每日上限。',
  },
  account_restricted: {
    label: '账号受限',
    guide: '平台提示这个账号当前评论或发消息受限，系统已暂停调度。请点「去处理」在浏览器里查看平台通知后再决定是否恢复。',
  },
}

export function accountStateMeta(state: AccountState, riskCode?: string | null, statusNote?: string | null): StateMeta {
  if (state === 'risk_paused') {
    const r = riskCode ? RISK_GUIDES[riskCode] : undefined
    return {
      label: r?.label ?? '已暂停（待处理）',
      tone: 'negative',
      guide: r?.guide ?? statusNote ?? '平台提示存在风控拦截，已暂停这个账号。点「去处理」，在执行端弹出的浏览器里确认正常后会自动恢复。',
      needsAction: true,
    }
  }
  switch (state) {
    case 'new':
      return {
        label: '未登录',
        tone: 'neutral',
        guide: '刚添加的账号还没有扫码登录。点「去登录」，在执行端电脑弹出的浏览器窗口里扫码即可启用。',
        needsAction: true,
      }
    case 'login_pending':
      return {
        label: '等待扫码',
        tone: 'accent',
        guide: '请在执行端电脑上弹出的浏览器窗口里完成扫码或验证，完成后这里会自动刷新为正常。',
      }
    case 'active':
      return { label: '正常', tone: 'positive' }
    case 'need_login':
      return {
        label: '需要重新登录',
        tone: 'warning',
        guide: statusNote || '登录状态已失效，系统已暂停该账号的采集和发送。点「重新登录」，在执行端弹出的浏览器里重新扫码即可。',
        needsAction: true,
      }
    case 'paused':
      return {
        label: '已手动暂停',
        tone: 'neutral',
        guide: '你手动暂停了这个账号，暂停期间不会采集也不会发送。点「恢复」即可继续运行。',
      }
    case 'removed':
      return { label: '已移除', tone: 'neutral' }
  }
}

// ───────── 线索状态与意向等级 ─────────

export const LEAD_STATUS_META: Record<LeadStatus, StateMeta> = {
  new: { label: '待评估', tone: 'neutral' },
  qualified: { label: '高意向待起草', tone: 'accent' },
  unqualified: { label: '未达标', tone: 'neutral' },
  drafted: { label: '待确认草稿', tone: 'warning' },
  queued: { label: '已确认待发送', tone: 'accent' },
  contacted: { label: '已触达', tone: 'positive' },
  replied: { label: '对方已回复', tone: 'positive' },
  won: { label: '已成交', tone: 'positive' },
  lost: { label: '已无效', tone: 'neutral' },
  ignored: { label: '已忽略', tone: 'neutral' },
  duplicate: { label: '已触达过', tone: 'neutral' },
}

export function leadStatusMeta(status: LeadStatus): StateMeta {
  return LEAD_STATUS_META[status] ?? { label: status, tone: 'neutral' }
}

export const INTENT_META: Record<LeadIntent, { label: string; tone: PillTone }> = {
  high: { label: '高意向', tone: 'positive' },
  medium: { label: '中意向', tone: 'accent' },
  low: { label: '低意向', tone: 'neutral' },
  none: { label: '无意向', tone: 'neutral' },
}

export function intentMeta(intent: LeadIntent | null | undefined, score?: number | null): { label: string; tone: PillTone } {
  if (intent && INTENT_META[intent]) return INTENT_META[intent]
  if (score == null) return { label: '未评估', tone: 'neutral' }
  if (score >= 80) return INTENT_META.high
  if (score >= 60) return INTENT_META.medium
  if (score >= 30) return INTENT_META.low
  return INTENT_META.none
}

// ───────── 触达动作状态与类型 ─────────

export const ACTION_KIND_LABELS: Record<ActionKind, string> = {
  reply: '回复评论',
  comment: '评论原帖',
  dm: '发送私信',
}

export function actionKindLabel(kind: ActionKind): string {
  return ACTION_KIND_LABELS[kind] ?? kind
}

export const ACTION_STATE_META: Record<ActionState, StateMeta> = {
  draft: { label: '待确认', tone: 'warning' },
  approved: { label: '已确认，等待排班', tone: 'accent' },
  queued: { label: '排队发送中', tone: 'accent' },
  sending: { label: '正在发送', tone: 'accent' },
  sent: { label: '已发送', tone: 'positive' },
  failed: {
    label: '发送失败',
    tone: 'negative',
    guide: '这条触达没有发出去，请看下方的失败原因说明。',
  },
  uncertain: {
    label: '需要核对',
    tone: 'warning',
    guide: '没能确认这条是否发出去了。为了避免重复打扰对方，系统不会重发。请打开原帖看一眼，然后在这里标记结果。',
    needsAction: true,
  },
  rejected: { label: '已放弃发送', tone: 'neutral' },
  cancelled: { label: '已取消', tone: 'neutral' },
}

export function actionStateMeta(state: ActionState): StateMeta {
  return ACTION_STATE_META[state] ?? { label: state, tone: 'neutral' }
}

// ───────── 任务状态 ─────────

export const CAMPAIGN_STATUS_META: Record<CampaignStatus, StateMeta> = {
  draft: { label: '草稿', tone: 'neutral' },
  active: { label: '运行中', tone: 'positive' },
  paused: { label: '已暂停', tone: 'warning' },
  archived: { label: '已归档', tone: 'neutral' },
}

export function campaignStatusMeta(status: CampaignStatus): StateMeta {
  return CAMPAIGN_STATUS_META[status] ?? { label: status, tone: 'neutral' }
}

// ───────── 错误码翻译（任务与业务接口） ─────────

const ERROR_CODE_TEXT: Record<string, string> = {
  need_login: '账号登录已过期，请前往「账号」页重新扫码登录。',
  captcha: '平台要求做一次安全验证，系统已暂停这个账号，请在「账号」页点「去处理」完成验证。',
  rate_limited: '操作频率触发平台限制，系统已自动暂停该账号，建议休息几个小时后再恢复。',
  account_restricted: '平台限制了这个账号的部分权限，请到平台上查看通知。',
  target_gone: '这条内容或评论已被删除，无法继续操作。',
  not_allowed: '对方关闭了评论或私信权限，无法发送。',
  selector_broken: '平台页面刚有调整，暂时没法完成这一步，技术已收到提醒，请稍后再试。',
  timeout: '操作超时了，可能是网络偏慢或页面加载时间较长，请稍后再试。',
  network: '网络连接中断，请检查运行脉客助手的电脑网络状况。',
  browser_crashed: '脉客助手里的浏览器意外关闭了，请重新打开脉客助手再试。',
  unsupported: '当前平台暂不支持这项操作。',
  cancelled: '任务已取消。',
  not_published: '核对后确认没有发出去。',
  internal: '执行时出了点小状况，请稍后再试。',
  subscription_required: '当前套餐已到期或未开通，续费后即可继续操作。',
  ai_quota_exceeded: '本月 AI 额度已用完，请升级套餐或等待下月初自动重置。',
  seat_limit: '当前套餐的平台账号数量已达上限，升级套餐即可增加可用账号数。',
  plan_downgrade: '当前套餐尚未到期，到期后才能购买更低档位的套餐。',
  risk_ack_required: '首次添加平台账号前，请先阅读并勾选同意风险告知。',
  pair_code_invalid: '配对码无效或已过期，请重新生成配对码。',
}

/** 识别普通用户看不懂的技术术语（选择器键名、英文异常、代码定位表达式等） */
const TECH_JARGON =
  /\b(?:publish|login|nav|user|search|post|comments?|reply|captcha|toast|inbox|dm)\.[a-z0-9_]+\b|\b(?:selector_broken|need_login|rate_limited|account_restricted|browser_crashed|target_gone|not_allowed|TimeoutError|TargetClosedError|Exception|Traceback|Playwright|Patchright|ElementHandle|Locator|NoneType|ECONNREFUSED|ETIMEDOUT)\b|\[data-e2e=|>>\s*visible=|role=\w+\[/i

const SELECTOR_JARGON =
  /页面上没有\s*[a-z_]+\.[a-z0-9_]+|无法在\s*[a-z_]+\.[a-z0-9_]+\s*里|找不到元素\s*[a-z_]+\.[a-z0-9_]+/i

/** 统一称呼并清洗面向商家的普通文本（把内部术语「执行端」和底层技术报错换成人话） */
export function friendlyText(text: string | null | undefined, fallback = ''): string {
  const raw = (text ?? '').trim()
  if (!raw) return fallback
  const normalized = raw.replace(/本地执行端|执行端/g, '脉客助手')
  if (SELECTOR_JARGON.test(normalized)) {
    return '平台页面刚有调整，暂时没法完成这一步，技术已收到提醒，请稍后再试。'
  }
  if (TECH_JARGON.test(normalized)) {
    return fallback || '执行时出了点小状况，请稍后再试。'
  }
  return normalized
}

/** 清洗实时动作记录里的单行文字（保留「没有成功：发布作品」等前缀，把括号里的技术细节换成人话） */
export function friendlyLiveText(text: string | null | undefined): string {
  const raw = (text ?? '').trim()
  if (!raw) return ''
  const normalized = raw.replace(/本地执行端|执行端/g, '脉客助手')
  if (!SELECTOR_JARGON.test(normalized) && !TECH_JARGON.test(normalized)) return normalized
  const match = normalized.match(/^([^（(]+)[（(](.+)[）)]$/)
  if (match) {
    const inner = SELECTOR_JARGON.test(match[2])
      ? '平台页面刚有调整，技术已收到提醒，请稍后再试'
      : '执行时出了点小状况，请稍后再试'
    return `${match[1]}（${inner}）`
  }
  return friendlyText(normalized, '执行时出了点小状况，请稍后再试')
}

export function translateErrorCode(code: string | null | undefined, fallback?: string | null): string {
  if (code && ERROR_CODE_TEXT[code]) return ERROR_CODE_TEXT[code]
  if (fallback) return friendlyText(fallback, '操作未能完成，请稍后重试。')
  return '操作未能完成，请稍后重试。'
}

/** 面向普通商家的报错展示：优先把技术类错误码和混入代码/选择器键名的原文转成人话 */
export function friendlyError(code: string | null | undefined, raw: string | null | undefined, fallback = '操作未能完成，请稍后重试。'): string {
  const c = (code ?? '').trim()
  if (
    c &&
    ['selector_broken', 'internal', 'browser_crashed', 'timeout', 'network', 'need_login', 'captcha', 'rate_limited', 'account_restricted'].includes(c)
  ) {
    return ERROR_CODE_TEXT[c] ?? fallback
  }
  const cleaned = (raw ?? '').trim().replace(/本地执行端|执行端/g, '脉客助手')
  if (cleaned && !SELECTOR_JARGON.test(cleaned) && !TECH_JARGON.test(cleaned)) {
    return cleaned
  }
  if (c && ERROR_CODE_TEXT[c]) return ERROR_CODE_TEXT[c]
  if (cleaned && SELECTOR_JARGON.test(cleaned)) return ERROR_CODE_TEXT.selector_broken
  return fallback
}

// ───────── 文本检查命中词解释与高亮切分 ─────────

const HIT_KIND_LABELS: Record<string, string> = {
  banned: '产品禁用词',
  sensitive: '平台敏感词',
  diversion: '站外导流提醒',
  contact: '包含联系方式',
  own_link: '带了你自己的网址',
  length: '字数超长',
}

export function hitKindLabel(kind: string): string {
  return HIT_KIND_LABELS[kind] ?? '合规提醒'
}

export function hitExplanation(hit: TextCheckHit): string {
  if (hit.kind === 'length') {
    return '回复字数偏长，可能被平台折叠或判定为广告，建议精简后再发。'
  }
  if (hit.level === 'block') {
    if (hit.kind === 'contact') return `检测到疑似联系方式「${hit.word}」，直接发在评论里极易触发平台删评或封号，修改后才能通过。`
    if (hit.kind === 'banned') return `命中产品档案里设置的禁用词「${hit.word}」，修改后才能通过。`
    return `命中平台敏感词「${hit.word}」，直接发送容易被拦截，请修改后再通过。`
  }
  if (hit.kind === 'own_link') {
    return `带了你写在引导话里的网址「${hit.word}」。平台对评论里的网址管得很严，带网址的评论更容易被删、被限流，严重时会限制账号；确认要带，可以照样发。`
  }
  return `包含容易触发限流的导流词「${hit.word}」，建议改得更自然；若确认无风险，可勾选确认后仍然发送。`
}

export interface TextSegment {
  text: string
  hit?: TextCheckHit
}

/**
 * 将一段草稿按命中词切分为普通文本段与高亮段，供审核队列高亮展示。
 * 多个词重叠时优先保留 block 级命中，其次按出现位置从左到右匹配。
 */
export function splitTextByHits(text: string, hits: readonly TextCheckHit[] | null | undefined): TextSegment[] {
  if (!text) return []
  const valid = (hits ?? []).filter((h) => h.word && h.kind !== 'length' && text.includes(h.word))
  if (valid.length === 0) return [{ text }]

  // 为每个字符标记命中的最高优先级 Hit（block 优先于 warn）
  const marks: (TextCheckHit | undefined)[] = new Array(text.length)
  // 先标 warn，再标 block，让 block 覆盖 warn
  const ordered = [...valid].sort((a, b) => (a.level === 'block' ? 1 : 0) - (b.level === 'block' ? 1 : 0))
  for (const hit of ordered) {
    let from = 0
    while (from < text.length) {
      const idx = text.indexOf(hit.word, from)
      if (idx === -1) break
      for (let i = idx; i < idx + hit.word.length; i++) {
        marks[i] = hit
      }
      from = idx + hit.word.length
    }
  }

  const segments: TextSegment[] = []
  let start = 0
  while (start < text.length) {
    const current = marks[start]
    let end = start + 1
    while (end < text.length && marks[end] === current) end++
    segments.push(current ? { text: text.slice(start, end), hit: current } : { text: text.slice(start, end) })
    start = end
  }
  return segments
}
