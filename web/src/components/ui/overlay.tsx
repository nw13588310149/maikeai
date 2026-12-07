import * as D from '@radix-ui/react-dialog'
import { X } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'

import { cn } from '@/lib/cn'

import { Button } from './button'

const OVERLAY = 'fixed inset-0 z-modal bg-navy/40 animate-fade-in'

const CLOSE =
  'pressable hit -mr-2 -mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-navy-2 hover:bg-ground-2 hover:text-navy cursor-pointer'

function Head({ title, description, fallback }: { title: ReactNode; description?: ReactNode; fallback: string }) {
  return (
    <div className="flex items-start justify-between gap-3 px-6 pb-1 pt-5">
      <div className="min-w-0">
        <D.Title className="text-[18px] font-bold leading-7 text-navy">{title}</D.Title>
        {description ? (
          <D.Description className="mt-1 text-[14px] leading-[22px] text-navy-2">{description}</D.Description>
        ) : (
          <D.Description className="sr-only">{typeof title === 'string' ? title : fallback}</D.Description>
        )}
      </div>
      <D.Close aria-label="关闭" className={CLOSE}>
        <X className="h-[18px] w-[18px]" />
      </D.Close>
    </div>
  )
}

/**
 * 居中弹窗（桌面）/ 底部弹层（手机）。
 * 居中靠外面一层 flex 完成，弹窗本身不带位移，入场动画才不会和定位打架。
 * `className` 作用在弹窗本体上，常用来改宽度（例如 `sm:w-[560px]`）。
 */
export function Sheet({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  className,
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer?: ReactNode
  className?: string
}) {
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className={OVERLAY} />
        <div className="pointer-events-none fixed inset-0 z-modal flex items-end justify-center sm:items-center sm:p-6">
          <D.Content
            className={cn(
              'pointer-events-auto flex max-h-[90dvh] w-full flex-col rounded-t-3xl bg-white shadow-pop animate-sheet-up',
              'sm:max-h-[86dvh] sm:w-[480px] sm:rounded-3xl sm:animate-pop-in',
              className,
            )}
          >
            <div className="mx-auto mt-2.5 h-1 w-10 shrink-0 rounded-full bg-mist-2 sm:hidden" aria-hidden />
            <Head title={title} description={description} fallback="弹窗" />
            <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-5 pt-3">{children}</div>
            {footer && <div className="shrink-0 border-t border-mist px-6 py-4 safe-bottom sm:pb-4">{footer}</div>}
            {!footer && <div className="safe-bottom sm:hidden" />}
          </D.Content>
        </div>
      </D.Portal>
    </D.Root>
  )
}

/** 右侧抽屉（桌面）/ 全屏滑层（手机），用于线索详情、账号设置等需要保留列表上下文的操作。 */
export function Drawer({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  widthClass = 'sm:w-[520px]',
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer?: ReactNode
  widthClass?: string
}) {
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className={OVERLAY} />
        <D.Content
          className={cn(
            'fixed inset-y-0 right-0 z-modal flex w-full flex-col bg-white shadow-pop animate-drawer-in sm:rounded-l-3xl',
            widthClass,
          )}
        >
          <Head title={title} description={description} fallback="侧边抽屉" />
          <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-5 pt-3">{children}</div>
          {footer && <div className="shrink-0 border-t border-mist px-6 py-4 safe-bottom sm:pb-4">{footer}</div>}
        </D.Content>
      </D.Portal>
    </D.Root>
  )
}

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  children,
  confirmText = '确定',
  danger,
  onConfirm,
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  title: string
  children?: ReactNode
  confirmText?: string
  danger?: boolean
  onConfirm: () => Promise<unknown> | unknown
}) {
  const [busy, setBusy] = useState(false)
  return (
    <Sheet
      open={open}
      onOpenChange={(v) => !busy && onOpenChange(v)}
      title={title}
      className="sm:w-[420px]"
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>取消</Button>
          <Button
            variant={danger ? 'destructive' : 'primary'}
            loading={busy}
            onClick={async () => {
              setBusy(true)
              try {
                await onConfirm()
                onOpenChange(false)
              } finally {
                setBusy(false)
              }
            }}
          >
            {confirmText}
          </Button>
        </div>
      }
    >
      {children && <div className="text-[14px] leading-6 text-navy-2">{children}</div>}
    </Sheet>
  )
}

export function useConfirm() {
  const [state, setState] = useState<null | {
    title: string
    body?: ReactNode
    danger?: boolean
    confirmText?: string
    resolve: (v: boolean) => void
  }>(null)
  // 点「确定」后先记下来，再关弹层；避免 onOpenChange(false) 把结果又改成 false，
  // 也避免在 Drawer 里嵌套确认框时突然卸掉 Dialog 把外层抽屉一起关掉。
  const confirmedRef = useRef(false)
  const ask = (opts: { title: string; body?: ReactNode; danger?: boolean; confirmText?: string }) =>
    new Promise<boolean>((resolve) => {
      confirmedRef.current = false
      setState({ ...opts, resolve })
    })
  const node = state && (
    <ConfirmDialog
      open
      onOpenChange={(v) => {
        if (!v) {
          if (!confirmedRef.current) state.resolve(false)
          setState(null)
        }
      }}
      title={state.title}
      danger={state.danger}
      confirmText={state.confirmText}
      onConfirm={() => {
        confirmedRef.current = true
        state.resolve(true)
      }}
    >
      {state.body}
    </ConfirmDialog>
  )
  return { ask, node }
}
