import { useQuery } from '@tanstack/react-query'
import { Laptop, Smartphone } from 'lucide-react'
import { useState } from 'react'

import { PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { Pill } from '@/components/ui/data'
import { CardSkeleton, Empty, ErrorState, toast } from '@/components/ui/feedback'
import { ConfirmDialog } from '@/components/ui/overlay'
import { api } from '@/lib/api'
import { relative } from '@/lib/format'
import type { DeviceSession } from '@/lib/types'

export default function Devices() {
  const q = useQuery({
    queryKey: ['sessions'],
    queryFn: () => api.get<{ items: DeviceSession[] }>('/me/sessions').then((r) => r.items),
  })
  const [kick, setKick] = useState<DeviceSession | null>(null)
  const [allOpen, setAllOpen] = useState(false)
  const sessions = q.data ?? []
  const others = sessions.filter((s) => !s.current)

  return (
    <div className="max-w-[840px]">
      <PageHeader
        title="登录设备"
        subtitle="查看当前账号登录过的浏览器与手机终端；如发现陌生设备，请立即下线并修改登录密码"
        actions={
          others.length > 0 && (
            <Button variant="outline" size="sm" onClick={() => setAllOpen(true)}>
              下线其他全部设备
            </Button>
          )
        }
      />

      {q.isLoading ? (
        <CardSkeleton rows={3} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : sessions.length === 0 ? (
        <Empty title="暂无登录设备记录" />
      ) : (
        <ul className="card divide-y divide-mist overflow-hidden">
          {sessions.map((s) => {
            const mobile = /ios|android|harmony|mobile|iphone/i.test(`${s.platform} ${s.device_name}`)
            return (
              <li key={s.id} className="flex items-center gap-3.5 px-4 py-3.5">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-ground text-navy-2">
                  {mobile ? <Smartphone className="h-4 w-4" aria-hidden /> : <Laptop className="h-4 w-4" aria-hidden />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="truncate text-[14px] font-medium text-navy">{s.device_name || s.platform || '未知设备'}</span>
                    {s.current && <Pill tone="positive">当前设备</Pill>}
                  </span>
                  <span className="mt-0.5 block truncate text-[12px] text-navy-2 num">
                    IP {s.ip || '—'} · 最近活跃 {relative(s.last_seen_at || s.created_at)}
                  </span>
                </span>
                {!s.current && (
                  <Button size="sm" variant="outline" onClick={() => setKick(s)}>
                    下线
                  </Button>
                )}
              </li>
            )
          })}
        </ul>
      )}

      <ConfirmDialog
        open={!!kick}
        onOpenChange={(v) => !v && setKick(null)}
        title="让这台设备下线？"
        confirmText="确认下线"
        danger
        onConfirm={async () => {
          await api.del(`/me/sessions/${kick!.id}`)
          toast.success('该设备已下线')
          void q.refetch()
        }}
      >
        「{kick?.device_name || '该设备'}」将退出登录，需要重新输入密码才能访问工作台。已配对的本地执行端不受影响。
      </ConfirmDialog>

      <ConfirmDialog
        open={allOpen}
        onOpenChange={setAllOpen}
        title="下线其他全部设备？"
        confirmText="全部下线"
        danger
        onConfirm={async () => {
          const r = await api.post<{ count: number }>('/me/sessions/revoke-others')
          toast.success(`已下线 ${r.count} 台设备`)
          void q.refetch()
        }}
      >
        除当前设备外，其他浏览器和手机端都需要重新登录。已配对的本地执行端和获客任务不受影响。
      </ConfirmDialog>
    </div>
  )
}
