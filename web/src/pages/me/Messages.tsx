import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, CheckCheck } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { CardSkeleton, Empty, ErrorState, toast } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { relative } from '@/lib/format'
import { friendlyText } from '@/lib/labels'
import { keys } from '@/lib/queries'
import type { Message, Paged } from '@/lib/types'

export default function Messages() {
  const qc = useQueryClient()
  const nav = useNavigate()
  const q = useInfiniteQuery({
    queryKey: keys.messages,
    queryFn: ({ pageParam }) => api.get<Paged<Message> & { unread: number }>('/messages', { page: pageParam, size: 20 }),
    initialPageParam: 1,
    getNextPageParam: (last, all) => (all.reduce((n, p) => n + p.items.length, 0) < last.total ? all.length + 1 : undefined),
  })
  const items = q.data?.pages.flatMap((p) => p.items) || []
  const unread = q.data?.pages[0]?.unread || 0

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: keys.messages })
    void qc.invalidateQueries({ queryKey: keys.unread })
    void qc.invalidateQueries({ queryKey: ['me'] })
  }

  const open = async (m: Message) => {
    if (!m.read) {
      try {
        await api.post(`/messages/${m.id}/read`)
        refresh()
      } catch {
        /* 忽略 */
      }
    }
    if (m.link) {
      if (m.link.startsWith('/')) nav(m.link)
      else window.open(m.link, '_blank', 'noopener')
    }
  }

  return (
    <div className="max-w-[900px]">
      <PageHeader
        title="消息通知"
        subtitle={unread > 0 ? `有 ${unread} 条未读提醒，点击条目可直达对应页面处理` : '套餐到期、账号状态变化、脉客助手离线与发送核对提醒都会通知在这里'}
        actions={
          unread > 0 && (
            <Button
              variant="outline"
              size="sm"
              icon={<CheckCheck className="h-4 w-4" />}
              onClick={async () => {
                await api.post('/messages/read-all')
                refresh()
                toast.success('已全部标为已读')
              }}
            >
              全部标为已读
            </Button>
          )
        }
      />

      {q.isLoading ? (
        <CardSkeleton rows={4} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : items.length === 0 ? (
        <Empty icon={<Bell className="h-6 w-6" />} title="暂无消息通知" desc="到期提醒、支付结果、账号与发送异常都会推送到这里。" />
      ) : (
        <ul className="card divide-y divide-mist overflow-hidden">
          {items.map((m) => (
            <li key={m.id}>
              <button
                type="button"
                onClick={() => void open(m)}
                className="pressable flex w-full gap-3 px-4 py-3.5 text-left hover:bg-brand-wash cursor-pointer"
              >
                <span
                  className={cn('mt-2 h-2 w-2 shrink-0 rounded-full', m.read ? 'bg-transparent' : 'bg-sun')}
                  aria-label={m.read ? undefined : '未读'}
                />
                <span className="min-w-0 flex-1">
                  <span className="flex items-baseline justify-between gap-3">
                    <span className={cn('truncate text-[14px] text-navy', !m.read && 'font-semibold')}>{m.title}</span>
                    <span className="shrink-0 text-[12px] text-navy-2 num">{relative(m.created_at)}</span>
                  </span>
                  <span className="mt-1 block whitespace-pre-wrap text-[13px] leading-5 text-navy-2">{friendlyText(m.body)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {q.hasNextPage && (
        <div className="mt-4 flex justify-center">
          <Button variant="outline" loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
            加载更多
          </Button>
        </div>
      )}
    </div>
  )
}
