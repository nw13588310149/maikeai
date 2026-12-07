/** 客户页几个面板共用的小零件：状态的说法、意向分、筛选胶囊、底部批量条、空状态。 */

import { X } from 'lucide-react'
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react'

import { cn } from '@/lib/cn'
import { dateTime } from '@/lib/format'
import { intentMeta, type PillTone } from '@/lib/labels'
import type { ActionKind, ActionState, Lead, LeadIntent, LeadNurture, LeadStatus, NurtureState } from '@/lib/types'

export const ENGAGER_PATH = '/team?role=engager'
export const DRAFTS_PATH = '/leads?tab=drafts'
export const SENT_PATH = '/leads?tab=sent'

// ───────── 状态的说法（对商家说人话；颜色按 DESIGN.md：蓝在干活、橙轮到你、绿做完了、红出问题、灰其他） ─────────

const LEAD_STATUS: Record<LeadStatus, { label: string; tone: PillTone }> = {
  new: { label: '正在评估', tone: 'accent' },
  qualified: { label: '新发现', tone: 'accent' },
  unqualified: { label: '意向不高', tone: 'neutral' },
  drafted: { label: '等你确认', tone: 'warning' },
  queued: { label: '等着发', tone: 'accent' },
  contacted: { label: '已回复', tone: 'positive' },
  replied: { label: '对方回话了', tone: 'positive' },
  won: { label: '已成交', tone: 'positive' },
  lost: { label: '没戏了', tone: 'neutral' },
  ignored: { label: '已忽略', tone: 'neutral' },
  duplicate: { label: '之前回过', tone: 'neutral' },
}

export function leadStatus(status: LeadStatus): { label: string; tone: PillTone } {
  return LEAD_STATUS[status] ?? { label: status, tone: 'neutral' }
}

const SEND_STATE: Record<ActionState, { label: string; tone: PillTone }> = {
  draft: { label: '等你确认', tone: 'warning' },
  approved: { label: '等着发', tone: 'accent' },
  queued: { label: '等着发', tone: 'accent' },
  sending: { label: '正在发', tone: 'accent' },
  sent: { label: '已发出', tone: 'positive' },
  failed: { label: '没发出去', tone: 'negative' },
  uncertain: { label: '不确定', tone: 'neutral' },
  rejected: { label: '没发', tone: 'neutral' },
  cancelled: { label: '已取消', tone: 'neutral' },
}

export function sendState(state: ActionState): { label: string; tone: PillTone } {
  return SEND_STATE[state] ?? { label: state, tone: 'neutral' }
}

// ───────── 养号互动（契约第 30.2 节）：获客号找出来的人，交给养号去主页点赞、评论 ─────────

const NURTURE_STATE: Record<NurtureState, { label: string; tone: PillTone }> = {
  visiting: { label: '养号正在进主页', tone: 'accent' },
  engaging: { label: '养号正在互动', tone: 'accent' },
  done: { label: '养号互动过了', tone: 'positive' },
  skipped: { label: '养号没去成', tone: 'neutral' },
}

/** 这位客人在养号那边走到哪一步；还没安排返回 null */
export function nurtureMeta(nurture: LeadNurture | null | undefined): { label: string; tone: PillTone } | null {
  if (!nurture) return null
  return NURTURE_STATE[nurture.state] ?? null
}

/** 列表里按养号进度筛选的几个选项；value 直接当接口的 nurture_state 用 */
export const NURTURE_FILTERS: { value: string; label: string }[] = [
  { value: '', label: '不限互动进度' },
  { value: 'waiting', label: '还没互动' },
  { value: 'visiting,engaging', label: '正在互动' },
  { value: 'done', label: '互动过了' },
  { value: 'skipped', label: '没去成' },
]

const KIND_NOUN: Record<ActionKind, string> = { reply: '回复', comment: '评论', dm: '私信' }

/** 「回复」「评论」「私信」：一句话里指代这条要发的东西 */
export function kindNoun(kind: ActionKind): string {
  return KIND_NOUN[kind] ?? '回复'
}

export const MISSING_RECORD = '暂无记录'

/** 日期字段为空或无法解析时，统一给出小白能看懂的缺失提示。 */
export function displayDate(iso: string | null | undefined, withYear = false): string {
  if (!iso) return MISSING_RECORD
  const value = dateTime(iso, withYear)
  return value === '—' ? MISSING_RECORD : value
}

/** 线索是从帖子还是评论里找到的，标题缺失时仍保留来源类型。 */
export function leadSourceText(source: Lead['source'] | null | undefined, title?: string | null): string {
  if (source === 'post') return title ? `帖子《${title}》` : '帖子 · 暂无记录'
  if (source === 'comment') return title ? `评论所在内容《${title}》` : '评论 · 暂无记录'
  return MISSING_RECORD
}

/** 动作列表只返回相关内容标题，平台来源类型由线索详情接口提供。 */
export function actionSourceText(itemTitle?: string | null): string {
  return itemTitle ? `相关内容《${itemTitle}》` : MISSING_RECORD
}

export interface HumanInterventionMeta {
  label: string
  tone: PillTone
  needsAction: boolean
  detail: string
}

/** 根据真实线索状态和最近动作，说明现在要不要商家动手、动什么手。 */
export function humanInterventionMeta(status: LeadStatus, actionState?: ActionState | null): HumanInterventionMeta {
  if (actionState === 'draft') {
    return { label: '等你确认', tone: 'warning', needsAction: true, detail: 'AI 已写好回复，你点头后才会发出。' }
  }
  if (actionState === 'uncertain') {
    return { label: '不确定发出没有，去核对', tone: 'warning', needsAction: true, detail: '平台页面没给出明确结果，打开原帖看一眼有没有这条。' }
  }
  if (actionState === 'failed') {
    return { label: '没发出去，去看看原因', tone: 'negative', needsAction: true, detail: '这条没有发出去，看过原因再决定要不要重写。' }
  }
  if (status === 'replied') {
    return { label: '客人回你了，去看看', tone: 'warning', needsAction: true, detail: '对方回话了，看看说了什么再决定下一步。' }
  }
  if (actionState === 'approved' || actionState === 'queued' || actionState === 'sending' || status === 'queued') {
    return { label: '正在按节奏发', tone: 'accent', needsAction: false, detail: '你已经确认，会在账号允许的时间段里发出。' }
  }
  if (actionState === 'sent' || status === 'contacted') {
    return { label: '已经发出', tone: 'positive', needsAction: false, detail: '这条已经发出，等客人回话就行。' }
  }
  if (actionState === 'rejected' || actionState === 'cancelled' || status === 'unqualified' || status === 'lost' || status === 'ignored' || status === 'duplicate' || status === 'won') {
    return { label: '不用管', tone: 'neutral', needsAction: false, detail: '眼下没有要你做的事。' }
  }
  if (status === 'qualified' || status === 'drafted') {
    return { label: '要不要回，你定', tone: 'warning', needsAction: true, detail: '这位客人有意向，可以让 AI 起草一条回复。' }
  }
  if (status === 'new') {
    return { label: '正在评估', tone: 'accent', needsAction: false, detail: 'AI 正在看这位客人的意向。' }
  }
  return { label: MISSING_RECORD, tone: 'neutral', needsAction: false, detail: MISSING_RECORD }
}

/** 卡片上要不要挂提醒：只在要商家动手、且和旁边的状态标签不是一句话时挂。 */
export function humanHint(meta: HumanInterventionMeta | null | undefined, siblingLabel?: string): string | null {
  if (!meta || !meta.needsAction) return null
  if (siblingLabel && siblingLabel === meta.label) return null
  return meta.label
}

// ───────── 意向分：高意向用蓝色强调，其余是灰阶，不做红橙绿 ─────────

type IntentLevel = 'high' | 'medium' | 'low' | 'none' | null

function intentLevel(intent: LeadIntent | null | undefined, score: number | null | undefined): IntentLevel {
  if (intent) return intent
  if (score == null) return null
  return score >= 80 ? 'high' : score >= 60 ? 'medium' : score >= 30 ? 'low' : 'none'
}

/** 列表里的意向分：数字、一句判断、一根细条 */
export function IntentMeter({ score, intent, className }: { score: number | null; intent?: LeadIntent | null; className?: string }) {
  const level = intentLevel(intent, score)
  const high = level === 'high'
  const ratio = Math.min(100, Math.max(0, score ?? 0))
  return (
    <div className={cn('w-[84px]', className)}>
      <div className="flex items-baseline gap-1.5">
        <span className={cn('sky-num text-[17px] leading-5', high ? 'text-brand-deep' : 'text-navy')}>{score ?? '–'}</span>
        <span className={cn('text-[12px] leading-5', high ? 'font-semibold text-brand-deep' : 'text-navy-3')}>{intentMeta(intent, score).label}</span>
      </div>
      <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-ground-2" aria-hidden>
        {ratio > 0 && (
          <div className={cn('h-full rounded-full', high ? 'bg-brand' : level === 'medium' ? 'bg-brand/50' : 'bg-mist-3')} style={{ width: `${ratio}%` }} />
        )}
      </div>
    </div>
  )
}

/** 卡片和抽屉里的意向分标签 */
export function IntentPill({ score, intent }: { score: number | null; intent?: LeadIntent | null }) {
  const high = intentLevel(intent, score) === 'high'
  return (
    <span className={cn('pill', high && 'pill-accent')}>
      {score != null && <span className="sky-num">{score} 分</span>}
      <span>{intentMeta(intent, score).label}</span>
    </span>
  )
}

// ───────── 筛选胶囊 ─────────

export function FilterChips<T extends string>({
  value,
  onChange,
  options,
  label,
  className,
}: {
  value: T
  onChange: (v: T) => void
  options: readonly { value: T; label: string; count?: number; turn?: boolean }[]
  label: string
  className?: string
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn('scrollbar-none -mx-4 -my-1.5 flex gap-2 overflow-x-auto px-4 py-1.5 lg:mx-0 lg:flex-wrap lg:px-0', className)}
    >
      {options.map((o) => {
        const active = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(o.value)}
            className={cn(
              'pressable hit inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3.5 text-[13px] cursor-pointer',
              active ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy',
            )}
          >
            {o.turn && <span className="h-1.5 w-1.5 rounded-full bg-sun" aria-hidden />}
            <span>{o.label}</span>
            {o.count != null && <span className="sky-num">{o.count}</span>}
          </button>
        )
      })}
    </div>
  )
}

// ───────── 选中多条时贴在底部的批量条 ─────────

/** 深色浮条：手机上让开底部导航，宽屏让开左边的侧栏。里面的主操作用 `<Button variant="accent">`，其余用 BarButton。 */
export function BatchBar({ count, unit = '条', onClear, children }: { count: number; unit?: string; onClear: () => void; children: ReactNode }) {
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(var(--tabbar-h)+var(--safe-bottom)+12px)] z-float flex justify-center px-3 lg:bottom-6 lg:pl-[232px]">
      <div
        role="region"
        aria-label="批量操作"
        className="pointer-events-auto flex max-w-full animate-slide-up items-center gap-1 rounded-full bg-navy py-1.5 pl-5 pr-1.5 text-white shadow-pop"
      >
        <span className="shrink-0 whitespace-nowrap text-[13px] leading-5" aria-live="polite">
          已选 <span className="sky-num text-[15px]">{count}</span> {unit}
        </span>
        <span className="mx-2 h-4 w-px shrink-0 bg-white/25" aria-hidden />
        {children}
        <button
          type="button"
          aria-label="取消选择"
          title="取消选择"
          onClick={onClear}
          className="pressable hit flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-white hover:bg-white/12 cursor-pointer"
        >
          <X className="h-4 w-4" aria-hidden />
        </button>
      </div>
    </div>
  )
}

/** 批量条里的次要操作：深色底上的白字按钮 */
export const BarButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement>>(function BarButton(
  { className, type = 'button', children, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn(
        'pressable hit inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-3 text-[13px] font-semibold text-white hover:bg-white/12 cursor-pointer',
        'disabled:pointer-events-none disabled:opacity-50',
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  )
})

// ───────── 空状态 ─────────

/**
 * 一个浅蓝底块图标、一句标题、一句说明、一个按钮。自己不带底：单独出现时传 `className="card"`，已经在卡片里就不用传。
 * `compact` 用在筛选没结果这类小场面。
 */
export function EmptyBlock({
  icon,
  title,
  desc,
  action,
  compact,
  className,
}: {
  icon?: ReactNode
  title: string
  desc?: ReactNode
  action?: ReactNode
  compact?: boolean
  className?: string
}) {
  return (
    <div className={cn('flex flex-col items-center px-6 text-center', compact ? 'py-10' : 'py-14', className)}>
      {icon && <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-brand-tint text-brand">{icon}</div>}
      <h2 className={compact ? 'text-[16px] font-bold leading-6 text-navy' : 'sky-display text-[22px] leading-8 text-navy'}>{title}</h2>
      {desc && <p className="mt-1.5 max-w-[30em] text-[14px] leading-[22px] text-navy-2">{desc}</p>}
      {action && <div className="mt-5 flex flex-wrap items-center justify-center gap-2">{action}</div>}
    </div>
  )
}

// ───────── 时间 ─────────

/** 今天 / 昨天 / 12月1日（跨年带年份），给时间线分组用 */
export function dayLabel(iso: string | null | undefined, now = new Date()): string {
  if (!iso) return '时间不详'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '时间不详'
  const start = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const diff = Math.round((start(now) - start(d)) / 86400_000)
  if (diff === 0) return '今天'
  if (diff === 1) return '昨天'
  return d.getFullYear() === now.getFullYear() ? `${d.getMonth() + 1}月${d.getDate()}日` : `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`
}
