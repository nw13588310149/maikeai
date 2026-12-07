import { ChevronRight } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { cn } from '@/lib/cn'
import type { PillTone } from '@/lib/labels'

/** 卡片：白底、16 圆角、柔和投影，直接放在页面底色上。内边距自己给（常用 `p-5 lg:p-6`），里面不再套卡片。 */
export function Card({
  className,
  children,
  as: As = 'div',
  ...rest
}: { className?: string; children: ReactNode; as?: 'div' | 'section' | 'article' } & Record<string, unknown>) {
  return (
    <As className={cn('card', className)} {...rest}>
      {children}
    </As>
  )
}

/** 卡片头：左边标题，右边最多一个小操作（小号 outline / ghost 按钮，或蓝色文字链接）。 */
export function SectionTitle({
  children,
  action,
  className,
}: {
  children: ReactNode
  action?: ReactNode
  className?: string
}) {
  return (
    <div className={cn('mb-4 flex items-center justify-between gap-3', className)}>
      <h2 className="min-w-0 text-[16px] font-bold leading-6 text-navy">{children}</h2>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  )
}

const PILL_CLASS: Record<PillTone, string> = {
  neutral: 'pill',
  positive: 'pill pill-positive',
  negative: 'pill pill-negative',
  warning: 'pill pill-warning',
  accent: 'pill pill-accent',
}

/**
 * 状态标签。颜色按意思挑，不要为了好看换着用：
 * accent 蓝 = 团队在干活；warning 橙 = 轮到你；positive 绿 = 做完了；negative 红 = 出问题；neutral 灰 = 其他。
 */
export function Pill({
  children,
  tone = 'neutral',
  className,
}: {
  children: ReactNode
  tone?: PillTone
  className?: string
}) {
  return <span className={cn(PILL_CLASS[tone], className)}>{children}</span>
}

/** 兼容沿用页面对 Badge 的调用 */
export function Badge({
  children,
  tone = 'muted',
  className,
}: {
  children: ReactNode
  tone?: 'muted' | 'primary' | 'secondary' | 'accent' | 'warning' | 'destructive'
  className?: string
}) {
  const map: Record<string, PillTone> = {
    muted: 'neutral',
    primary: 'accent',
    secondary: 'positive',
    accent: 'accent',
    warning: 'warning',
    destructive: 'negative',
  }
  return <Pill tone={map[tone] ?? 'neutral'} className={className}>{children}</Pill>
}

/** 人名头像：有图用图；没图（或图加载不出来）用浅蓝底加名字的第一个字。岗位头像另有 `RoleAvatar`。 */
export function Avatar({
  name,
  src,
  size = 32,
  className,
}: {
  name?: string | null
  src?: string | null
  size?: number
  className?: string
}) {
  const [broken, setBroken] = useState<string | null>(null)
  const label = (name || '?').trim()
  const initial = Array.from(label)[0]?.toUpperCase() || '?'

  if (src && broken !== src) {
    return (
      <img
        src={src}
        alt={label}
        width={size}
        height={size}
        onError={() => setBroken(src)}
        style={{ width: size, height: size }}
        className={cn('shrink-0 rounded-full bg-ground-2 object-cover', className)}
      />
    )
  }
  return (
    <span
      aria-hidden
      style={{ width: size, height: size, fontSize: Math.max(12, Math.round(size * 0.42)) }}
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center rounded-full bg-brand-tint font-semibold leading-none text-brand-deep',
        className,
      )}
    >
      {initial}
    </span>
  )
}

/** 列表行：图标、标题和一句说明、右边的值、箭头。带 `to` 或 `onClick` 时整行可点。放在 `ListGroup` 里用。 */
export function ListItem({
  to,
  onClick,
  icon,
  title,
  desc,
  value,
  chevron = true,
  className,
  danger,
}: {
  to?: string
  onClick?: () => void
  icon?: ReactNode
  title: ReactNode
  desc?: ReactNode
  value?: ReactNode
  chevron?: boolean
  className?: string
  danger?: boolean
}) {
  const inner = (
    <>
      {icon && <span className={cn('shrink-0', danger ? 'text-danger' : 'text-navy-3')}>{icon}</span>}
      <span className="min-w-0 flex-1">
        <span className={cn('block truncate text-[14px] font-medium leading-[22px]', danger ? 'text-danger-deep' : 'text-navy')}>{title}</span>
        {desc && <span className="block truncate text-[13px] leading-5 text-navy-3">{desc}</span>}
      </span>
      {value !== undefined && <span className="num shrink-0 text-[13px] text-navy-2">{value}</span>}
      {chevron && (to || onClick) && <ChevronRight className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />}
    </>
  )
  const cls = cn(
    'flex min-h-[52px] w-full items-center gap-3 px-5 py-3.5 text-left',
    (to || onClick) && 'pressable cursor-pointer hover:bg-ground',
    className,
  )
  if (to) return <Link to={to} className={cls}>{inner}</Link>
  if (onClick) return <button type="button" onClick={onClick} className={cls}>{inner}</button>
  return <div className={cls}>{inner}</div>
}

/** 一组列表行：一张卡片，行与行之间用细线分开。 */
export function ListGroup({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('card divide-y divide-mist overflow-hidden', className)}>{children}</div>
}

/** 键值对：左边是名字，右边是值。多行排在一起时外面包一层 `divide-y divide-mist`。 */
export function KV({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2.5 text-[14px] leading-[22px]">
      <span className="shrink-0 text-navy-2">{label}</span>
      <span className="num min-w-0 text-right text-navy [overflow-wrap:anywhere]">{children}</span>
    </div>
  )
}

/**
 * 诚实比例进度条：0 时不画假短柱，两端清晰标出已用与上限。
 * 用到 `dangerAt` 以上时变色：默认是橙色（快用完了，要你来处理：升级或清一清）；
 * 真的是出错才传 `tone="danger"` 用红色。
 */
export function ProgressBar({
  used,
  total,
  leftLabel,
  rightLabel,
  dangerAt = 0.9,
  tone = 'alert',
}: {
  used: number
  total: number
  leftLabel?: ReactNode
  rightLabel?: ReactNode
  dangerAt?: number
  tone?: 'alert' | 'danger'
}) {
  const ratio = total > 0 ? Math.min(1, Math.max(0, used / total)) : 0
  const fill = ratio >= dangerAt ? (tone === 'danger' ? 'bg-danger' : 'bg-sun-strong') : 'bg-brand'
  return (
    <div>
      {(leftLabel || rightLabel) && (
        <div className="mb-2 flex items-baseline justify-between gap-2 text-[13px] leading-5">
          <span className="text-navy-2">{leftLabel}</span>
          <span className="num font-medium text-navy">{rightLabel}</span>
        </div>
      )}
      <div
        role="progressbar"
        aria-label={typeof leftLabel === 'string' ? leftLabel : '已用比例'}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(ratio * 100)}
        className="h-2 w-full overflow-hidden rounded-full bg-ground-2"
      >
        {ratio > 0 && (
          <div className={cn('h-full min-w-2 rounded-full transition-[width] duration-200', fill)} style={{ width: `${ratio * 100}%` }} />
        )}
      </div>
    </div>
  )
}
