/**
 * 刚改完干法的那一下，屏幕底部出一条深色的提示，带一个「撤销」。
 * 全站的 toast（components/ui/feedback）不能带按钮，所以团队页自己放这一条；样子和 toast 一致。
 * 8 秒后自己收起；手机上让开底部导航。
 */

import { useQueryClient } from '@tanstack/react-query'
import { Check, Undo2 } from 'lucide-react'
import { useEffect, useState } from 'react'

import { clearUndoNotice, undoLastChange, useUndoNotice } from './shared'

export function UndoBar() {
  const notice = useUndoNotice()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!notice) return
    const id = notice.id
    const t = window.setTimeout(() => clearUndoNotice(id), 8000)
    return () => window.clearTimeout(t)
  }, [notice])

  // 离开团队页时收起，免得回来还挂着一条过时的提示
  useEffect(() => () => clearUndoNotice(), [])

  if (!notice) return null
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(var(--tabbar-h)+var(--safe-bottom)+12px)] z-toast flex justify-center px-4 lg:bottom-6 lg:pl-[232px]">
      <div
        key={notice.id}
        role="status"
        className="pointer-events-auto flex max-w-[min(560px,100%)] animate-slide-up items-center gap-2.5 rounded-[22px] bg-navy py-2 pl-3.5 pr-2 text-[14px] leading-5 text-white shadow-pop"
      >
        <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-ok-tint text-ok-deep" aria-hidden>
          <Check className="h-3 w-3" strokeWidth={3.5} />
        </span>
        <span className="min-w-0 [overflow-wrap:anywhere]">{notice.text}</span>
        <button
          type="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            const id = notice.id
            await undoLastChange(qc)
            setBusy(false)
            clearUndoNotice(id)
          }}
          className="hit ml-1 inline-flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-full bg-white/20 px-3 text-[13px] font-semibold text-white transition-colors hover:bg-white/30 disabled:opacity-60"
        >
          <Undo2 className="h-3.5 w-3.5" aria-hidden />
          撤销
        </button>
      </div>
    </div>
  )
}
