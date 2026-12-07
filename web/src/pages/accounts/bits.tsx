/**
 * 账号页、接入向导和设置页共用的小零件：提示色块、单选卡片、平台小标、步骤圆点。
 * 颜色的意思照 DESIGN.md：橙 = 轮到你，红 = 出问题，绿 = 做完了，灰蓝底 = 普通说明。
 */
import * as Popover from '@radix-ui/react-popover'
import { Check, X, type LucideIcon } from 'lucide-react'
import { useState, type ReactElement, type ReactNode } from 'react'

import { cn } from '@/lib/cn'
import { platformName } from '@/lib/labels'

type CalloutTone = 'info' | 'turn' | 'danger' | 'ok'

const CALLOUT: Record<CalloutTone, { box: string; icon: string; title: string; body: string }> = {
  info: { box: 'bg-ground', icon: 'text-navy-3', title: 'text-navy', body: 'text-navy-2' },
  turn: { box: 'bg-sun-wash', icon: 'text-sun', title: 'text-sun-deep', body: 'text-navy' },
  danger: { box: 'bg-danger-wash', icon: 'text-danger', title: 'text-danger-deep', body: 'text-danger-deep' },
  ok: { box: 'bg-ok-wash', icon: 'text-ok', title: 'text-ok-deep', body: 'text-navy' },
}

/**
 * 卡片或弹窗里的提示色块。
 * turn 只用在「要你动一下」的地方（扫码、勾选确认、打开电脑）；风险说明这类普通提醒用 info。
 */
export function Callout({
  tone = 'info',
  icon,
  title,
  children,
  action,
  className,
}: {
  tone?: CalloutTone
  icon?: ReactNode
  title?: ReactNode
  children?: ReactNode
  action?: ReactNode
  className?: string
}) {
  const c = CALLOUT[tone]
  return (
    <div
      role={tone === 'danger' ? 'alert' : undefined}
      className={cn('flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl p-4 text-[14px] leading-[22px]', c.box, className)}
    >
      <div className="flex min-w-0 flex-1 basis-[15em] items-start gap-2.5">
        {icon && (
          <span className={cn('mt-[3px] shrink-0', c.icon)} aria-hidden>
            {icon}
          </span>
        )}
        <div className="min-w-0 flex-1">
          {title && <div className={cn('font-semibold', c.title)}>{title}</div>}
          {children && <div className={cn(c.body, title ? 'mt-0.5' : undefined)}>{children}</div>}
        </div>
      </div>
      {action && <div className="flex shrink-0 flex-wrap items-center gap-2">{action}</div>}
    </div>
  )
}

/** 单选卡片：选平台、选「先给我看」还是「自动发」。外面包一层 role="radiogroup"。 */
export function ChoiceCard({
  selected,
  disabled,
  onSelect,
  title,
  tag,
  children,
  className,
}: {
  selected: boolean
  disabled?: boolean
  onSelect: () => void
  title: ReactNode
  tag?: ReactNode
  children?: ReactNode
  className?: string
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      disabled={disabled}
      onClick={onSelect}
      className={cn(
        'pressable flex w-full flex-col rounded-xl p-4 text-left ring-inset',
        disabled
          ? 'cursor-not-allowed bg-ground ring-1 ring-mist'
          : selected
            ? 'cursor-pointer bg-brand-wash ring-2 ring-brand'
            : 'cursor-pointer bg-white ring-1 ring-mist-2 hover:ring-mist-3',
        className,
      )}
    >
      <span className="flex w-full items-center gap-2.5">
        <span
          aria-hidden
          className={cn(
            'flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full',
            selected ? 'bg-brand text-white' : 'ring-[1.5px] ring-inset ring-mist-3',
            disabled && 'ring-mist-2',
          )}
        >
          {selected && <Check className="h-3 w-3" strokeWidth={3} />}
        </span>
        <span className={cn('min-w-0 flex-1 text-[15px] font-semibold leading-6', disabled ? 'text-navy-3' : 'text-navy')}>{title}</span>
        {tag}
      </span>
      {children && <span className="mt-1 block pl-7 text-[13px] leading-5 text-navy-2">{children}</span>}
    </button>
  )
}

const PLATFORM_DOT: Record<string, string> = {
  xhs: 'bg-[#ff2442]',
  douyin: 'bg-navy',
}

/** 平台小标：一个色点加名字，不用平台的官方标志。 */
export function PlatformTag({ code, name, className }: { code: string; name?: string | null; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5', className)}>
      <span className={cn('h-2 w-2 shrink-0 rounded-full', PLATFORM_DOT[code] ?? 'bg-mist-3')} aria-hidden />
      {name || platformName(code)}
    </span>
  )
}

const PLATFORM_MARK: Record<string, { box: string; text: string }> = {
  xhs: { box: 'bg-[#ff2442] text-white', text: '红' },
  douyin: { box: 'bg-navy text-white', text: '抖' },
}

/** 平台大标：一个带平台主色的方块，里面一个字。选平台的大卡片用它；同样不用官方标志。 */
export function PlatformMark({ code, size = 48, className }: { code: string; size?: number; className?: string }) {
  const m = PLATFORM_MARK[code] ?? { box: 'bg-ground-2 text-navy-2', text: Array.from(platformName(code))[0] ?? '?' }
  return (
    <span
      aria-hidden
      style={{ width: size, height: size, fontSize: Math.round(size * 0.44) }}
      className={cn('inline-flex shrink-0 select-none items-center justify-center rounded-xl font-bold leading-none', m.box, className)}
    >
      {m.text}
    </span>
  )
}

export interface MenuItem {
  key: string
  label: string
  icon: LucideIcon
  onSelect?: () => void
  /** 给了地址就是一个新窗口打开的链接 */
  href?: string
  danger?: boolean
}

/** 「更多」小菜单：不常用的操作收在里面。键盘上 Tab 进去，回车选，Esc 关。 */
export function MoreMenu({ trigger, items, label }: { trigger: ReactElement; items: MenuItem[]; label: string }) {
  const [open, setOpen] = useState(false)
  const itemClass = (danger?: boolean) =>
    cn('flex h-10 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[14px] hover:bg-ground cursor-pointer', danger ? 'text-danger-deep' : 'text-navy')
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>{trigger}</Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={6} collisionPadding={8} role="menu" aria-label={label} className="z-modal w-[188px] animate-fade-in rounded-2xl bg-white p-1.5 shadow-pop">
          {items.map((it) => {
            const inner = (
              <>
                <it.icon className={cn('h-4 w-4 shrink-0', it.danger ? 'text-danger' : 'text-navy-3')} aria-hidden />
                <span>{it.label}</span>
              </>
            )
            return it.href ? (
              <a key={it.key} role="menuitem" href={it.href} target="_blank" rel="noreferrer" onClick={() => setOpen(false)} className={itemClass(it.danger)}>
                {inner}
              </a>
            ) : (
              <button
                key={it.key}
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false)
                  it.onSelect?.()
                }}
                className={itemClass(it.danger)}
              >
                {inner}
              </button>
            )
          })}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

/** 步骤前面的小圆点：做完是绿勾，正在做是蓝圈里一个闪动的点，没成是红叉，还没到是灰圈。 */
export function StepDot({ state }: { state: 'done' | 'running' | 'failed' | 'todo' }) {
  if (state === 'done') {
    return (
      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-ok-tint text-ok">
        <Check className="h-3 w-3" strokeWidth={3} aria-hidden />
      </span>
    )
  }
  if (state === 'failed') {
    return (
      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-danger-tint text-danger">
        <X className="h-3 w-3" strokeWidth={3} aria-hidden />
      </span>
    )
  }
  if (state === 'running') {
    return (
      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full ring-[1.5px] ring-inset ring-brand">
        <span className="h-1.5 w-1.5 animate-caret-blink rounded-full bg-brand" aria-hidden />
      </span>
    )
  }
  return <span className="h-5 w-5 shrink-0 rounded-full ring-[1.5px] ring-inset ring-mist-2" aria-hidden />
}

/** 卡片标题：左边标题，右边最多一个小操作。 */
export function CardHead({ title, extra, action, className }: { title: ReactNode; extra?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex flex-wrap items-center justify-between gap-x-3 gap-y-1', className)}>
      <h2 className="flex min-w-0 items-center gap-2 text-[16px] font-bold leading-6 text-navy">
        <span className="min-w-0">{title}</span>
        {extra}
      </h2>
      {action}
    </div>
  )
}
