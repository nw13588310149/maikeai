import * as RSlider from '@radix-ui/react-slider'
import * as RSwitch from '@radix-ui/react-switch'
import * as RTabs from '@radix-ui/react-tabs'
import { Minus, Plus } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import { cn } from '@/lib/cn'

/** 开关：开着是品牌蓝，关着是灰蓝。改了立即生效的设置用它。 */
export function Switch({
  checked,
  onChange,
  disabled,
  label,
  id,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  disabled?: boolean
  label?: string
  id?: string
}) {
  return (
    <RSwitch.Root
      id={id}
      checked={checked}
      onCheckedChange={onChange}
      disabled={disabled}
      aria-label={label}
      className={cn(
        'hit relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full transition-colors duration-200',
        'data-[state=checked]:bg-brand data-[state=unchecked]:bg-mist-3 disabled:cursor-not-allowed disabled:opacity-50',
      )}
    >
      <RSwitch.Thumb className="block h-5 w-5 translate-x-0.5 rounded-full bg-white shadow-sm transition-transform duration-200 ease-out data-[state=checked]:translate-x-[22px]" />
    </RSwitch.Root>
  )
}

export function Slider({
  value,
  onChange,
  min,
  max,
  step = 1,
  label,
  disabled,
}: {
  value: number
  onChange: (v: number) => void
  min: number
  max: number
  step?: number
  label?: string
  disabled?: boolean
}) {
  return (
    <RSlider.Root
      value={[value]}
      onValueChange={(v) => onChange(v[0])}
      min={min}
      max={max}
      step={step}
      disabled={disabled}
      className="relative flex h-11 w-full touch-none select-none items-center data-[disabled]:opacity-50"
      aria-label={label}
    >
      <RSlider.Track className="relative h-1.5 grow rounded-full bg-mist-2">
        <RSlider.Range className="absolute h-full rounded-full bg-brand" />
      </RSlider.Track>
      <RSlider.Thumb
        className="block h-5 w-5 cursor-grab rounded-full border-2 border-brand bg-white transition-shadow duration-150 hover:ring-4 hover:ring-brand/12 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-brand/12 active:cursor-grabbing data-[disabled]:cursor-not-allowed"
        aria-label={label}
      />
    </RSlider.Root>
  )
}

/** 数字加减框：和输入框一样高 40、12 圆角，左右是减和加。 */
export function Stepper({
  value,
  onChange,
  min = 0,
  max = Number.MAX_SAFE_INTEGER,
  step = 1,
  disabled,
  label,
  suffix,
  invalid,
  id,
}: {
  value: number | null
  onChange: (v: number) => void
  min?: number
  max?: number
  step?: number
  disabled?: boolean
  label?: string
  suffix?: string
  invalid?: boolean
  id?: string
}) {
  const clamp = (n: number) => Math.min(max, Math.max(min, n))
  const [draft, setDraft] = useState<string | null>(null)
  const commit = () => {
    if (draft == null) return
    const n = Number(draft)
    if (draft !== '' && Number.isFinite(n)) onChange(clamp(n))
    setDraft(null)
  }
  const shown = draft ?? (value == null ? '' : String(value))
  const stepButton =
    'hit flex h-full w-10 shrink-0 items-center justify-center text-navy-2 transition-colors hover:bg-ground hover:text-brand disabled:pointer-events-none disabled:text-mist-3 cursor-pointer'
  return (
    <div
      className={cn(
        'inline-flex h-10 items-stretch rounded-xl border bg-white transition-[border-color,box-shadow] duration-150 focus-within:ring-4',
        invalid
          ? 'border-danger focus-within:ring-danger/12'
          : 'border-mist-3 focus-within:border-brand focus-within:ring-brand/12',
        disabled && 'border-mist-2 bg-ground',
      )}
      role="group"
      aria-label={label}
    >
      <button
        type="button"
        aria-label="减少"
        disabled={disabled || value == null || value <= min}
        onClick={() => value != null && onChange(clamp(value - step))}
        className={cn(stepButton, 'rounded-l-[11px]')}
      >
        <Minus className="h-4 w-4" aria-hidden />
      </button>
      {/* 数字和单位当成一组居中；点到单位或空白处也能聚焦输入 */}
      <label className={cn('flex items-center border-x border-mist px-3', disabled ? 'cursor-not-allowed' : 'cursor-text')}>
        <input
          id={id}
          inputMode="numeric"
          value={shown}
          style={suffix ? { width: `${Math.max(2, shown.length)}ch` } : undefined}
          disabled={disabled}
          aria-label={label}
          aria-invalid={invalid || undefined}
          onFocus={(e) => e.target.select()}
          onChange={(e) => {
            const text = e.target.value.replace(/[^\d-]/g, '')
            setDraft(text)
            const n = Number(text)
            if (text !== '' && Number.isFinite(n) && n >= min && n <= max) onChange(n)
          }}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.currentTarget.blur()
          }}
          className={cn(
            'num h-full bg-transparent text-[16px] font-medium text-navy focus:outline-none disabled:cursor-not-allowed disabled:text-navy-3 sm:text-[14px]',
            suffix ? 'text-right' : 'w-10 text-center',
          )}
        />
        {suffix && <span className="pl-1 text-[13px] text-navy-3">{suffix}</span>}
      </label>
      <button
        type="button"
        aria-label="增加"
        disabled={disabled || (value != null && value >= max)}
        onClick={() => onChange(value == null ? clamp(min) : clamp(value + step))}
        className={cn(stepButton, 'rounded-r-[11px]')}
      >
        <Plus className="h-4 w-4" aria-hidden />
      </button>
    </div>
  )
}

/**
 * 几选一。两种样子：
 * - `segment`（默认）：浅灰胶囊槽里的分段，选中的是白色块。用在表单里选一种做法、卡片里切换口径。
 * - `chips`：一排胶囊，选中的是浅蓝底。用在同一个列表按状态筛选（DESIGN.md「页签和筛选」），
 *   选项可以带 `count`，数量跟在文字后面。也可以直接用下面的 `FilterChips`。
 * 一行放不下时，`segment` 在槽里横向滑动（传 `className="flex-wrap"` 则换行），`chips` 自动换行。
 */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
  className,
  variant = 'segment',
}: {
  value: T
  onChange: (v: T) => void
  options: { value: T; label: ReactNode; count?: ReactNode }[]
  className?: string
  variant?: 'segment' | 'chips'
}) {
  // 左右方向键在选项之间移动，和原生单选一致
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const dir = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!dir || options.length < 2) return
    e.preventDefault()
    const at = options.findIndex((o) => o.value === value)
    const next = options[(Math.max(at, 0) + dir + options.length) % options.length]
    onChange(next.value)
    const buttons = e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="radio"]')
    buttons[options.indexOf(next)]?.focus()
  }
  const chips = variant === 'chips'
  return (
    <div
      role="radiogroup"
      onKeyDown={onKeyDown}
      className={cn(
        chips
          ? 'flex flex-wrap gap-2'
          : 'scrollbar-none inline-flex max-w-full items-center gap-0.5 overflow-x-auto overflow-y-hidden rounded-[20px] bg-ground-2 p-1 align-top',
        className,
      )}
    >
      {options.map((o) => {
        const on = value === o.value
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => onChange(o.value)}
            className={cn(
              'flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-full text-[13px] transition-colors cursor-pointer',
              chips
                ? cn(
                    'hit h-8 px-3.5',
                    on
                      ? 'bg-brand-tint font-semibold text-brand-deep'
                      : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy hover:ring-mist-3',
                  )
                : cn('h-8 px-3.5 sm:h-7 sm:px-3', on ? 'bg-white font-semibold text-navy shadow-sm' : 'text-navy-2 hover:text-navy'),
            )}
          >
            {o.label}
            {o.count !== undefined && o.count !== null && <span className="sky-num text-[12px]">{o.count}</span>}
          </button>
        )
      })}
    </div>
  )
}

/** 状态筛选：一排胶囊。等同于 `<Segmented variant="chips" />`。 */
export function FilterChips<T extends string>(props: {
  value: T
  onChange: (v: T) => void
  options: { value: T; label: ReactNode; count?: ReactNode }[]
  className?: string
}) {
  return <Segmented {...props} variant="chips" />
}

/**
 * 页面级页签：一条浅灰胶囊槽，选中的那项是白色块。
 * 手机上一行放不下时在槽里横向滑动，不会把页面撑宽；当前项会自动滑到看得见的位置。
 */
export function Tabs({
  value,
  onChange,
  items,
  className,
  children,
}: {
  value: string
  onChange: (v: string) => void
  items: { value: string; label: ReactNode; badge?: ReactNode }[]
  className?: string
  children?: ReactNode
}) {
  const listRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const list = listRef.current
    const active = list?.querySelector<HTMLElement>('[data-state="active"]')
    if (!list || !active || list.scrollWidth <= list.clientWidth) return
    const left = active.offsetLeft
    const right = left + active.offsetWidth
    if (left < list.scrollLeft) list.scrollLeft = left - 4
    else if (right > list.scrollLeft + list.clientWidth) list.scrollLeft = right - list.clientWidth + 4
  }, [value])
  return (
    <RTabs.Root value={value} onValueChange={onChange} className={cn('min-w-0', className)}>
      <RTabs.List
        ref={listRef}
        className="scrollbar-none relative flex w-fit max-w-full items-center gap-0.5 overflow-x-auto overflow-y-hidden rounded-[22px] bg-ground-2 p-1"
      >
        {items.map((it) => (
          <RTabs.Trigger
            key={it.value}
            value={it.value}
            className="flex h-9 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-4 text-[14px] text-navy-2 transition-colors cursor-pointer hover:text-navy data-[state=active]:bg-white data-[state=active]:font-semibold data-[state=active]:text-navy data-[state=active]:shadow-sm lg:h-8"
          >
            {it.label}
            {it.badge}
          </RTabs.Trigger>
        ))}
      </RTabs.List>
      {children}
    </RTabs.Root>
  )
}
export const TabPanel = RTabs.Content
