/** 付费这一块（套餐、收银台、订单、钱包）共用的小零件。 */

import { Copy } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '@/lib/cn'
import { yuan } from '@/lib/format'
import { copyText } from '@/pages/me/Help'

const YUAN_SIZE = {
  md: { sign: 'text-[14px]', num: 'text-[24px]' },
  lg: { sign: 'text-[16px]', num: 'text-[34px]' },
  xl: { sign: 'text-[18px]', num: 'text-[36px]' },
}

/** 醒目的金额：品牌蓝（和 logo 同色），¥ 小一号，数字用 Archivo。金额一律来自接口。 */
export function Yuan({ cents, size = 'lg', className }: { cents: number | null | undefined; size?: keyof typeof YUAN_SIZE; className?: string }) {
  const s = YUAN_SIZE[size]
  return (
    <span className={cn('inline-flex items-baseline gap-0.5 text-brand', className)}>
      <span className={cn('font-semibold', s.sign)}>¥</span>
      <span className={cn('sky-num leading-none', s.num)}>{yuan(cents)}</span>
    </span>
  )
}

/** 可选卡片（支付方式、充值金额）的外观：没选是白底细边，选中是浅蓝底加蓝色粗边。 */
export function optionClass(on: boolean, extra?: string) {
  return cn(
    'pressable rounded-xl text-left ring-inset cursor-pointer disabled:cursor-not-allowed disabled:opacity-50',
    on ? 'bg-brand-wash ring-2 ring-brand' : 'bg-white ring-1 ring-mist-2 hover:ring-mist-3',
    extra,
  )
}

/** 可选卡片右边的单选圆点。 */
export function RadioDot({ on }: { on: boolean }) {
  return (
    <span
      aria-hidden
      className={cn('flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2 bg-white', on ? 'border-brand' : 'border-mist-3')}
    >
      {on && <span className="h-2.5 w-2.5 rounded-full bg-brand" />}
    </span>
  )
}

/** 一排胶囊筛选：同一份内容按条件过滤。 */
export function FilterPills<T extends string>({
  value,
  onChange,
  options,
  label,
  className,
}: {
  value: T
  onChange: (v: T) => void
  options: { value: T; label: ReactNode }[]
  label: string
  className?: string
}) {
  return (
    <div role="radiogroup" aria-label={label} className={cn('flex flex-wrap gap-1.5 sm:gap-2', className)}>
      {options.map((o) => {
        const on = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => onChange(o.value)}
            className={cn(
              'pressable hit h-8 whitespace-nowrap rounded-full px-3 text-[13px] sm:px-3.5 cursor-pointer',
              on ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy',
            )}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

/** 进度条：只画真实比例，0 的时候不画假短柱。`tone="turn"` 用在快用完、要你拿主意的时候。 */
export function Meter({ value, max, label, tone = 'brand' }: { value: number; max: number; label: string; tone?: 'brand' | 'turn' }) {
  const ratio = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(ratio * 100)}
      className="h-2 w-full overflow-hidden rounded-full bg-ground-2"
    >
      {ratio > 0 && <div className={cn('h-full rounded-full', tone === 'turn' ? 'bg-sun' : 'bg-brand')} style={{ width: `${ratio * 100}%` }} />}
    </div>
  )
}

/** 点一下就复制的值（订单号、备注码、转账金额）。 */
export function CopyValue({ text, shown, done, className }: { text: string; shown?: ReactNode; done: string; className?: string }) {
  return (
    <button
      type="button"
      onClick={() => void copyText(text, done)}
      aria-label={`${typeof shown === 'string' ? shown : text}，点一下复制`}
      className={cn('hit inline-flex max-w-full items-center gap-1.5 rounded-lg text-left text-navy hover:text-brand cursor-pointer', className)}
    >
      <span className="min-w-0 break-all">{shown ?? text}</span>
      <Copy className="h-3.5 w-3.5 shrink-0 text-navy-3" aria-hidden />
    </button>
  )
}

const RESULT_TONE = {
  ok: 'bg-ok-tint text-ok',
  brand: 'bg-brand-tint text-brand',
  turn: 'bg-sun-tint text-sun',
  danger: 'bg-danger-tint text-danger',
  muted: 'bg-ground-2 text-navy-3',
}

/**
 * 一件事有了结果时的整张卡片（支付成功、订单已关闭、兑换成功、演示付款）：
 * 圆底图标、一句标题、一两句说明、下一步的按钮。`rise` 只给结果刚出现的那一下用。
 */
export function ResultCard({
  tone = 'ok',
  icon,
  title,
  children,
  actions,
  rise,
  className,
}: {
  tone?: keyof typeof RESULT_TONE
  icon: ReactNode
  title: ReactNode
  children?: ReactNode
  actions?: ReactNode
  rise?: boolean
  className?: string
}) {
  return (
    <section className={cn('card px-5 py-10 text-center lg:px-6 lg:py-12', rise && 'animate-sky-rise', className)}>
      <span className={cn('mx-auto flex h-14 w-14 items-center justify-center rounded-full', RESULT_TONE[tone])}>{icon}</span>
      <h2 className="sky-display mt-4 text-[22px] leading-8 text-navy">{title}</h2>
      {children && <div className="mx-auto mt-2 max-w-[30em] space-y-1.5 text-[14px] leading-[22px] text-navy-2">{children}</div>}
      {actions && <div className="mt-6 flex flex-col items-stretch justify-center gap-2.5 sm:flex-row sm:items-center">{actions}</div>}
    </section>
  )
}
