/** 改动记录：团队的干法每改一次记一条，最新的在最上面。可以撤销最近一次改动。 */

import { useQueryClient } from '@tanstack/react-query'
import { MessageSquareText, SlidersHorizontal, Undo2, UsersRound } from 'lucide-react'
import { useState, type ComponentType } from 'react'

import { Button } from '@/components/ui/button'
import { ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { Drawer } from '@/components/ui/overlay'
import { api, ApiError } from '@/lib/api'
import { cn } from '@/lib/cn'
import { relative } from '@/lib/format'
import { showApiError } from '@/lib/queries'
import type { Revision } from '@/lib/studio'
import { useRevisions } from '@/lib/studioQueries'

import { refreshTeam } from './shared'

const SOURCES: Record<Revision['source'], { who: string; icon: ComponentType<{ className?: string }> }> = {
  system: { who: '搭建团队时定的', icon: UsersRound },
  ai: { who: '你在对话里让助手改的', icon: MessageSquareText },
  user: { who: '你在团队页改的', icon: SlidersHorizontal },
  undo: { who: '撤销', icon: Undo2 },
}

export function RevisionDrawer({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const qc = useQueryClient()
  const { data, isLoading, error, refetch } = useRevisions(open)
  const [busy, setBusy] = useState(false)

  const undo = async () => {
    setBusy(true)
    try {
      const res = await api.post<{ revision?: Revision | null } | null>('/workflow/undo')
      toast.success(res?.revision?.summary ? `${res.revision.summary}，团队按之前的方式干活` : '已撤销上一次改动')
      refreshTeam(qc)
    } catch (e) {
      if (e instanceof ApiError && e.code === 'nothing_to_undo') toast('已经是最初的样子，没有可以撤销的改动')
      else showApiError(e)
    } finally {
      setBusy(false)
    }
  }

  const items = data?.items ?? []
  const canUndo = items.length > 1

  return (
    <Drawer
      open={open}
      onOpenChange={(v) => {
        if (v || !busy) onOpenChange(v)
      }}
      title="改动记录"
      description="团队的干法每改一次记一条，最新的在最上面。"
      footer={
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <p className="min-w-0 flex-1 basis-[180px] text-[13px] leading-5 text-navy-3">
            {canUndo ? '撤销会把干法改回上一次的样子，记录不会删。' : '现在是刚搭好的样子，没有可以撤销的改动。'}
          </p>
          <Button variant="outline" icon={<Undo2 className="h-4 w-4" />} loading={busy} disabled={!canUndo} onClick={() => void undo()}>
            撤销上一次改动
          </Button>
        </div>
      }
    >
      {isLoading ? (
        <div className="space-y-5 pt-1" aria-label="正在加载改动记录">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="flex gap-3">
              <Skeleton className="h-8 w-8 shrink-0 rounded-full" />
              <div className="flex-1 space-y-2 pt-1">
                <Skeleton className="h-4 w-4/5" />
                <Skeleton className="h-3.5 w-2/5" />
              </div>
            </div>
          ))}
        </div>
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : items.length ? (
        <ol className="pt-1">
          {items.map((r, i) => {
            const src = SOURCES[r.source] ?? SOURCES.user
            const Icon = src.icon
            const latest = i === 0
            const last = i === items.length - 1
            return (
              <li key={r.revision} className="relative flex gap-3 pb-6 last:pb-0">
                {/* 连到下一条的细线 */}
                {!last && <span aria-hidden className="absolute bottom-0 left-4 top-8 w-px -translate-x-1/2 bg-mist" />}
                <span
                  aria-hidden
                  className={cn(
                    'relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full',
                    latest ? 'bg-brand-tint text-brand' : 'bg-ground-2 text-navy-3',
                  )}
                >
                  <Icon className="h-4 w-4" />
                </span>
                <div className="min-w-0 flex-1 pt-[3px]">
                  <p className={cn('break-words text-[14px] leading-[22px] text-navy', latest && 'font-semibold')}>{r.summary}</p>
                  <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] leading-5 text-navy-3">
                    <span>{src.who}</span>
                    <span aria-hidden>·</span>
                    <span>{relative(r.created_at)}</span>
                    {latest && <span className="pill pill-accent">现在的干法</span>}
                  </p>
                </div>
              </li>
            )
          })}
        </ol>
      ) : (
        <p className="rounded-xl bg-ground p-4 text-[14px] leading-[22px] text-navy-2">还没有改动。调整过岗位的干法之后，记录会出现在这里。</p>
      )}
    </Drawer>
  )
}
