import { AlertCircle, Check, CheckCircle2, Inbox, Info, Loader2, RefreshCw, X, XCircle } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'

import { cn } from '@/lib/cn'

import { Button } from './button'

type ToastKind = 'success' | 'error' | 'info'
interface ToastItem { id: number; kind: ToastKind; text: string }
let seq = 0
let items: ToastItem[] = []
const subs = new Set<(v: ToastItem[]) => void>()
const emit = () => subs.forEach((fn) => fn(items))

export function toast(text: string, kind: ToastKind = 'info') {
  const id = ++seq
  items = [...items.filter((t) => t.text !== text), { id, kind, text }].slice(-3)
  emit()
  window.setTimeout(() => {
    items = items.filter((t) => t.id !== id)
    emit()
  }, kind === 'error' ? 4500 : 3000)
}
toast.success = (t: string) => toast(t, 'success')
toast.error = (t: string) => toast(t, 'error')

const TOAST_MARK: Record<ToastKind, { box: string; icon: ReactNode }> = {
  success: { box: 'bg-ok-tint text-ok-deep', icon: <Check className="h-3 w-3" strokeWidth={3.5} aria-hidden /> },
  error: { box: 'bg-danger-tint text-danger-deep', icon: <X className="h-3 w-3" strokeWidth={3.5} aria-hidden /> },
  info: { box: 'bg-brand-tint text-brand-deep', icon: <Info className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden /> },
}

/**
 * 轻提示：深色胶囊，从屏幕顶部正中落下来。
 * 放在顶部是为了不挡手机底部的导航条，也不挡底部弹层里的按钮。
 */
export function Toaster() {
  const [list, setList] = useState<ToastItem[]>(items)
  useEffect(() => {
    subs.add(setList)
    return () => { subs.delete(setList) }
  }, [])
  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed inset-x-0 top-0 z-toast flex flex-col items-center gap-2 px-4"
      style={{ paddingTop: 'calc(var(--safe-top) + 14px)' }}
    >
      {list.map((t) => (
        <div
          key={t.id}
          role="status"
          className="pointer-events-auto flex max-w-[min(440px,100%)] animate-slide-up items-start gap-2.5 rounded-[22px] bg-navy py-3 pl-3.5 pr-5 text-[14px] leading-5 text-white shadow-pop"
        >
          <span className={cn('flex h-5 w-5 shrink-0 items-center justify-center rounded-full', TOAST_MARK[t.kind].box)}>
            {TOAST_MARK[t.kind].icon}
          </span>
          <span className="min-w-0 [overflow-wrap:anywhere]">{t.text}</span>
        </div>
      ))}
    </div>
  )
}

/** 转圈只用在按钮里、一小块局部在等结果的地方。整页、整块的加载用骨架（`PageLoading`、`CardSkeleton`、`Skeleton`）。 */
export function Spinner({ className, label = '加载中' }: { className?: string; label?: string }) {
  return <Loader2 role="status" aria-label={label} className={cn('h-4 w-4 animate-spin text-navy-3', className)} />
}

/**
 * 整页（或整块）加载：一组骨架块，不转圈。
 * 页面里、抽屉里、弹窗里都能直接放；直接挂在最外层（还没有外壳）时自己补上页边距。
 */
export function PageLoading() {
  return (
    <div
      role="status"
      aria-label="加载中"
      className="w-full space-y-6 py-1 [#root>&]:mx-auto [#root>&]:max-w-[1240px] [#root>&]:px-4 [#root>&]:pt-8 lg:[#root>&]:px-8"
    >
      <div className="space-y-3">
        <Skeleton className="h-7 w-36 rounded-xl" />
        <Skeleton className="h-4 w-full max-w-[420px]" />
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <Skeleton className="h-24 rounded-2xl" />
        <Skeleton className="h-24 rounded-2xl" />
        <Skeleton className="hidden h-24 rounded-2xl sm:block" />
      </div>
      <div className="space-y-3">
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-3/5" />
      </div>
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('skeleton', className)} aria-hidden />
}

const SKELETON_TITLE = ['w-2/5', 'w-1/3', 'w-1/2']
const SKELETON_SUB = ['w-3/5', 'w-2/3', 'w-1/2']

/** 列表卡片的骨架：一个标题条，下面 `rows` 行「图标块 + 两行字」，和加载完的列表行差不多高。 */
export function CardSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="card p-5 lg:p-6" role="status" aria-label="加载中">
      <Skeleton className="h-5 w-32" />
      <div className="mt-3 divide-y divide-mist">
        {Array.from({ length: rows }).map((_, i) => (
          <div key={i} className="flex items-center gap-3 py-3.5">
            <Skeleton className="h-10 w-10 shrink-0 rounded-xl" />
            <div className="min-w-0 flex-1 space-y-2">
              <Skeleton className={cn('h-3.5', SKELETON_TITLE[i % 3])} />
              <Skeleton className={cn('h-3', SKELETON_SUB[i % 3])} />
            </div>
            <Skeleton className="hidden h-6 w-16 shrink-0 rounded-full sm:block" />
          </div>
        ))}
      </div>
    </div>
  )
}

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect

const EMPTY_TONE = {
  brand: 'bg-brand-tint text-brand',
  danger: 'bg-danger-tint text-danger',
  neutral: 'bg-ground-2 text-navy-3',
} as const

/**
 * 空状态：一个浅蓝底块图标、一句标题、一句说明、一个主按钮。要说下一步做什么，不要只说「暂无数据」。
 *
 * - 不带底色和边框，放在卡片里或直接放在页面底色上都行。
 * - 大小会自己挑：直接放在页面上是大号（粗黑标题 22px）；放在卡片、弹窗、抽屉里是小号（16px 标题），
 *   免得盖过卡片标题。想固定就传 `size`。
 * - `tone` 管图标底块的颜色：`brand`（默认）、`danger`（出错）、`neutral`（灰，不想强调时）。
 * - 没传 `icon` 时用一个收件盒图标。
 */
export function Empty({
  icon,
  title,
  desc,
  action,
  className,
  tone = 'brand',
  size,
}: {
  icon?: ReactNode
  title: string
  desc?: ReactNode
  action?: ReactNode
  className?: string
  tone?: keyof typeof EMPTY_TONE
  size?: 'sm' | 'lg'
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [nested, setNested] = useState(false)
  useIsoLayoutEffect(() => {
    if (size) return
    setNested(!!ref.current?.parentElement?.closest('.card, .card-flat, [role="dialog"]'))
  }, [size])
  const small = size ? size === 'sm' : nested
  return (
    <div ref={ref} className={cn('flex flex-col items-center text-center', small ? 'px-4 py-8' : 'px-4 py-12 sm:px-6', className)}>
      <div
        aria-hidden
        className={cn(
          'flex shrink-0 items-center justify-center',
          small ? 'h-11 w-11 rounded-xl [&>svg]:h-5 [&>svg]:w-5' : 'h-14 w-14 rounded-2xl [&>svg]:h-6 [&>svg]:w-6',
          EMPTY_TONE[tone],
        )}
      >
        {icon ?? <Inbox />}
      </div>
      <p
        className={cn(
          'max-w-[20em] text-navy [text-wrap:balance]',
          small ? 'mt-3 text-[16px] font-bold leading-6' : 'sky-display mt-4 text-[22px] leading-8',
        )}
      >
        {title}
      </p>
      {desc && (
        <p className={cn('max-w-[30em] text-navy-2', small ? 'mt-1 text-[13px] leading-5' : 'mt-1.5 text-[14px] leading-[22px]')}>
          {desc}
        </p>
      )}
      {action && <div className={small ? 'mt-4' : 'mt-5'}>{action}</div>}
    </div>
  )
}

/** DESIGN.md 里空状态叫 `EmptyState`，和 `Empty` 是同一个组件。 */
export const EmptyState = Empty

/** 出错：说人话，给「重试」。`error.message` 会作为说明显示出来。 */
export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = (error as Error)?.message || (onRetry ? '可能是网络不太稳，点一下重试。' : '可能是网络不太稳，稍后刷新页面再看。')
  return (
    <Empty
      tone="danger"
      icon={<AlertCircle />}
      title="没加载出来"
      desc={msg}
      action={
        onRetry && (
          <Button variant="secondary" icon={<RefreshCw className="h-4 w-4" />} onClick={onRetry}>
            重试
          </Button>
        )
      }
    />
  )
}

const PROGRESS_FILL = {
  work: 'bg-brand',
  alert: 'bg-sun-strong',
  danger: 'bg-danger',
} as const

/**
 * 细进度条：只画真实比例，0 时不画假短柱。槽是 ground-2。
 * tone=work 是团队在干活的蓝色；tone=alert 是要你处理的橙色（比如容量快满了，该清一清或升级）；
 * tone=danger 是真的出错了的红色。
 */
export function ProgressBar({
  value,
  max = 1,
  label,
  tone = 'work',
  className,
}: {
  value: number
  max?: number
  label: string
  tone?: keyof typeof PROGRESS_FILL
  className?: string
}) {
  const ratio = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(ratio * 100)}
      className={cn('h-1.5 w-full overflow-hidden rounded-full bg-ground-2', className)}
    >
      {ratio > 0 && (
        <div
          className={cn('h-full min-w-1.5 rounded-full transition-[width] duration-200', PROGRESS_FILL[tone])}
          style={{ width: `${ratio * 100}%` }}
        />
      )}
    </div>
  )
}

const NOTICE = {
  info: { box: 'bg-brand-wash text-navy ring-1 ring-inset ring-brand-tint', icon: Info, iconColor: 'text-brand' },
  warning: { box: 'bg-sun-tint text-sun-deep', icon: AlertCircle, iconColor: 'text-sun' },
  error: { box: 'bg-danger-wash text-danger-deep ring-1 ring-inset ring-danger-tint', icon: XCircle, iconColor: 'text-danger' },
  success: { box: 'bg-ok-tint text-ok-deep', icon: CheckCircle2, iconColor: 'text-ok' },
} as const

/**
 * 一条提示，整块浅底、不带彩色竖条。颜色按意思挑：
 * - `info`    蓝：顺带一提的说明
 * - `warning` 橙：有件事要你处理（去续费、去接账号、去扫码）。不是泛泛的「注意」
 * - `error`   红：出错了
 * - `success` 绿：办成了
 * `action` 在宽屏靠右，手机上换到文字下面。
 */
export function Notice({
  kind = 'info',
  children,
  className,
  action,
}: {
  kind?: 'info' | 'warning' | 'error' | 'success'
  children: ReactNode
  className?: string
  action?: ReactNode
}) {
  const { box, icon: Icon, iconColor } = NOTICE[kind]
  return (
    <div
      className={cn('flex items-start gap-2.5 rounded-xl px-4 py-3 text-[13px] leading-5', box, className)}
      role={kind === 'error' ? 'alert' : undefined}
    >
      <Icon className={cn('mt-0.5 h-4 w-4 shrink-0', iconColor)} aria-hidden />
      <div className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-start sm:gap-3">
        <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">{children}</div>
        {action && <div className="shrink-0 sm:-my-1.5">{action}</div>}
      </div>
    </div>
  )
}
