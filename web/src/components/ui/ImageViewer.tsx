/**
 * 全屏看图：黑底铺满整个屏幕，图片按原比例放到最大。多张时用两侧按钮或键盘左右键切换，
 * 按 Esc、点图片外的空白处或右上角的叉关闭。用来代替「点图片在新窗口打开原图」。
 * 可以叠在抽屉、弹窗上面打开：关掉它只关它自己，下面的抽屉还在。
 */

import * as D from '@radix-ui/react-dialog'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { useEffect, useState } from 'react'

import { cn } from '@/lib/cn'

export interface ViewerImage {
  src: string
  alt?: string
}

const BTN =
  'pressable flex h-11 w-11 items-center justify-center rounded-full bg-white/10 text-white hover:bg-white/20 cursor-pointer disabled:pointer-events-none disabled:opacity-30'

export function ImageViewer({
  images,
  index,
  onIndex,
  onClose,
}: {
  images: ViewerImage[]
  /** 看第几张；null 表示关着 */
  index: number | null
  onIndex: (i: number) => void
  onClose: () => void
}) {
  const total = images.length
  const open = index !== null && total > 0
  const at = open ? Math.min(Math.max(0, index), total - 1) : 0
  const img = images[at]

  useEffect(() => {
    if (!open || total < 2) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowLeft' && at > 0) onIndex(at - 1)
      else if (e.key === 'ArrowRight' && at < total - 1) onIndex(at + 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, at, total, onIndex])

  return (
    <D.Root open={open} onOpenChange={(v) => !v && onClose()}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-modal bg-black/90 animate-fade-in" />
        <D.Content
          className="fixed inset-0 z-modal flex items-center justify-center outline-none animate-fade-in"
          // 点在图片和按钮以外的地方就关掉
          onClick={(e) => {
            if (e.target === e.currentTarget) onClose()
          }}
        >
          <D.Title className="sr-only">看大图</D.Title>
          <D.Description className="sr-only">{total > 1 ? `第 ${at + 1} 张，共 ${total} 张。左右方向键切换，Esc 关闭。` : '按 Esc 关闭。'}</D.Description>

          {img && (
            <img
              key={img.src}
              src={img.src}
              alt={img.alt ?? ''}
              draggable={false}
              className="max-h-[calc(100dvh-112px)] max-w-[calc(100vw-24px)] select-none object-contain sm:max-w-[calc(100vw-176px)]"
            />
          )}

          {total > 1 && (
            <span className="num pointer-events-none absolute left-4 top-4 rounded-full bg-white/10 px-3 py-1 text-[14px] leading-6 text-white">
              {at + 1} / {total}
            </span>
          )}
          <D.Close aria-label="关闭" title="关闭（Esc）" className={cn(BTN, 'absolute right-4 top-4')}>
            <X className="h-5 w-5" aria-hidden />
          </D.Close>

          {total > 1 && (
            <>
              <button type="button" aria-label="上一张" title="上一张" disabled={at <= 0} onClick={() => onIndex(at - 1)} className={cn(BTN, 'absolute bottom-4 left-4 sm:bottom-auto sm:left-6 sm:top-1/2 sm:-translate-y-1/2')}>
                <ChevronLeft className="h-6 w-6" aria-hidden />
              </button>
              <button type="button" aria-label="下一张" title="下一张" disabled={at >= total - 1} onClick={() => onIndex(at + 1)} className={cn(BTN, 'absolute bottom-4 right-4 sm:bottom-auto sm:right-6 sm:top-1/2 sm:-translate-y-1/2')}>
                <ChevronRight className="h-6 w-6" aria-hidden />
              </button>
            </>
          )}
        </D.Content>
      </D.Portal>
    </D.Root>
  )
}

/** 组件里直接用：`viewer.open(图片列表, 从第几张开始)`，并把 `viewer.node` 放进 JSX。 */
export function useImageViewer() {
  const [state, setState] = useState<{ images: ViewerImage[]; index: number } | null>(null)
  const node = (
    <ImageViewer
      images={state?.images ?? []}
      index={state ? state.index : null}
      onIndex={(index) => setState((s) => (s ? { ...s, index } : s))}
      onClose={() => setState(null)}
    />
  )
  return { open: (images: ViewerImage[], index = 0) => setState({ images, index }), node }
}
