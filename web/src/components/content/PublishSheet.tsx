/**
 * 发布面板：选发到哪些账号（按平台分组），选现在发、按排期时段、还是定一个时间。
 * 内容卡片、内容详情、「再发到别的平台」都用它，提交 `POST /contents/{id}/publish`。
 * 线上还是旧后端时没有这个接口：待确认的内容退回用 `/approve`（同样带账号和时间），已确认的提示要更新。
 */

import { useQueryClient } from '@tanstack/react-query'
import { CalendarClock, Clock, Send } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { toast } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/overlay'
import { ApiError, api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { defaultLater, defaultPicked, laterError, publishGroups, scheduledAt, type PublishWhen } from '@/lib/publishTargets'
import { showApiError, useAccounts, usePlatforms } from '@/lib/queries'
import type { Content } from '@/lib/studio'

import { approvedMessage, approvedNowMessage } from '@/components/studio/ContentBits'

const WHEN_OPTIONS: { value: PublishWhen; label: string; desc: string; icon: typeof Send }[] = [
  { value: 'now', label: '现在发', desc: '一两分钟内开始', icon: Send },
  { value: 'at', label: '定个时间', desc: '到点自动发', icon: CalendarClock },
  { value: 'slot', label: '按排期时段', desc: '排到最近的发布时段', icon: Clock },
]

export default function PublishSheet({
  content,
  open,
  onOpenChange,
  onDone,
  initialWhen = 'now',
}: {
  content: Content
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone?: (content: Content) => void
  initialWhen?: PublishWhen
}) {
  const qc = useQueryClient()
  const { data: accounts, isLoading: accountsLoading } = useAccounts()
  const { data: platforms, isLoading: platformsLoading } = usePlatforms()
  const groups = useMemo(() => publishGroups(content, accounts ?? [], platforms ?? []), [content, accounts, platforms])
  const [picked, setPicked] = useState<number[]>([])
  const [when, setWhen] = useState<PublishWhen>(initialWhen)
  const [later, setLater] = useState(() => defaultLater())
  const [busy, setBusy] = useState(false)
  const loading = accountsLoading || platformsLoading
  const isDraft = content.status === 'draft'
  const hasSent = content.publications.some((p) => p.state !== 'cancelled')

  // 用户自己点过账号之后，就不再替他改勾选
  const touched = useRef(false)
  const usableKey = groups.flatMap((g) => g.targets.filter((t) => t.ok).map((t) => t.account.id)).join(',')

  // 每次打开重置时间选项
  useEffect(() => {
    if (!open) return
    touched.current = false
    setWhen(initialWhen)
    setLater(defaultLater())
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  // 按内容选过的平台预先勾好。账号和平台信息可能先后到，能发的账号变了就重新勾一次
  useEffect(() => {
    if (!open || loading || touched.current) return
    setPicked(defaultPicked(groups, content.platforms))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, loading, usableKey])

  const usableCount = groups.reduce((n, g) => n + g.targets.filter((t) => t.ok).length, 0)
  const timeError = when === 'at' ? laterError(later) : null

  const toggle = (id: number) => {
    touched.current = true
    setPicked((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]))
  }

  const submit = async () => {
    if (!picked.length || timeError) return
    setBusy(true)
    const body = { account_ids: picked, scheduled_at: scheduledAt(when, later) }
    try {
      let res: Content
      try {
        res = await api.post<Content>(`/contents/${content.id}/publish`, body)
      } catch (e) {
        // 旧后端没有这个接口：待确认的用 approve 一样能带账号和时间
        if (e instanceof ApiError && e.status === 404 && isDraft) res = await api.post<Content>(`/contents/${content.id}/approve`, body)
        else if (e instanceof ApiError && e.status === 404) throw new Error('服务器还没更新，暂时不能给已经通过的内容补发。')
        else throw e
      }
      toast.success(when === 'now' ? approvedNowMessage(res) : approvedMessage(res).replace('通过了', isDraft ? '通过了' : '排好了'))
      for (const key of ['contents', 'content-counts', 'content-platforms', 'publications', 'team', 'checklist']) void qc.invalidateQueries({ queryKey: [key] })
      onDone?.(res)
      onOpenChange(false)
    } catch (e) {
      if (e instanceof ApiError) showApiError(e)
      else toast.error(e instanceof Error ? e.message : '没发成，再试一次')
    } finally {
      setBusy(false)
    }
  }

  const title = isDraft ? '通过并发布' : hasSent ? '再发到别的账号' : '发布'
  const action = when === 'now' ? '现在发' : when === 'at' ? '定时发' : '排期发'

  return (
    <Sheet
      open={open}
      onOpenChange={(v) => !busy && onOpenChange(v)}
      title={title}
      description={content.title ? `「${content.title}」` : undefined}
      className="sm:w-[560px]"
      footer={
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[13px] leading-5 text-navy-2">
            {picked.length ? `发到 ${picked.length} 个账号` : usableCount ? '先选一个账号' : '还没有能发内容的账号'}
          </p>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
              取消
            </Button>
            <Button loading={busy} disabled={!picked.length || !!timeError} onClick={() => void submit()}>
              {isDraft ? `通过，${action}` : action}
            </Button>
          </div>
        </div>
      }
    >
      <div className="space-y-6">
        <section aria-labelledby="publish-to">
          <h2 id="publish-to" className="text-[16px] font-bold leading-6 text-navy">
            发到哪
          </h2>
          {loading ? (
            <p className="mt-2 text-[14px] text-navy-2">正在看你接了哪些账号…</p>
          ) : !groups.length ? (
            <div className="mt-2 rounded-xl bg-ground p-4 text-[14px] leading-[22px] text-navy">
              还没有接账号。先在自己电脑上装好脉客助手，扫码登录抖音或小红书，回来就能发。
              <Link to="/accounts" className="ml-1 font-medium text-brand hover:text-brand-deep">
                去接账号
              </Link>
            </div>
          ) : (
            <div className="mt-3 space-y-4">
              {groups.map((g) => (
                <div key={g.platform}>
                  <div className="flex items-baseline justify-between gap-2">
                    <h3 className="text-[14px] font-semibold leading-6 text-navy">{g.name}</h3>
                    {g.closed && <span className="text-[13px] text-navy-3">自动发布还没开放</span>}
                  </div>
                  <ul className="mt-1.5 space-y-1.5">
                    {g.targets.map((t) => {
                      const on = picked.includes(t.account.id)
                      return (
                        <li key={t.account.id}>
                          <label
                            className={cn(
                              'flex min-h-[48px] items-center gap-3 rounded-xl px-3 py-2',
                              t.ok ? 'cursor-pointer bg-ground hover:bg-ground-2' : 'cursor-not-allowed bg-ground opacity-70',
                              on && 'bg-brand-tint ring-2 ring-brand',
                            )}
                          >
                            <input type="checkbox" className="h-4 w-4 accent-[var(--brand,#2563eb)]" checked={on} disabled={!t.ok} onChange={() => toggle(t.account.id)} />
                            <span className="min-w-0 flex-1">
                              <span className="block truncate text-[14px] font-medium leading-5 text-navy">
                                {t.account.nickname || t.account.label || `${g.name}账号`}
                              </span>
                              {t.reason && <span className="block text-[13px] leading-5 text-navy-2">{t.reason}</span>}
                            </span>
                          </label>
                        </li>
                      )
                    })}
                  </ul>
                </div>
              ))}
              {usableCount === 0 && (
                <p className="text-[13px] leading-5 text-navy-2">
                  现在没有能发的账号。
                  <Link to="/accounts" className="font-medium text-brand hover:text-brand-deep">
                    去账号页看看
                  </Link>
                  {isDraft && '，也可以先关掉这个窗口，点「通过」放着，接好账号后会自动排期。'}
                </p>
              )}
            </div>
          )}
        </section>

        <section aria-labelledby="publish-when">
          <h2 id="publish-when" className="text-[16px] font-bold leading-6 text-navy">
            什么时候发
          </h2>
          <div className="mt-3 grid gap-2 sm:grid-cols-3" role="radiogroup" aria-labelledby="publish-when">
            {WHEN_OPTIONS.map((o) => {
              const Icon = o.icon
              const on = when === o.value
              return (
                <button
                  key={o.value}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  onClick={() => setWhen(o.value)}
                  className={cn('pressable rounded-xl p-3 text-left cursor-pointer', on ? 'bg-brand-tint ring-2 ring-brand' : 'bg-ground hover:bg-ground-2')}
                >
                  <Icon className={cn('h-4 w-4', on ? 'text-brand-deep' : 'text-navy-2')} aria-hidden />
                  <span className="mt-1.5 block text-[14px] font-semibold leading-5 text-navy">{o.label}</span>
                  <span className="block text-[13px] leading-5 text-navy-2">{o.desc}</span>
                </button>
              )
            })}
          </div>
          {when === 'at' && (
            <div className="mt-3">
              <label className="text-[14px] font-medium text-navy" htmlFor="publish-at">
                发布时间
              </label>
              <input
                id="publish-at"
                type="datetime-local"
                value={later}
                onChange={(e) => setLater(e.target.value)}
                aria-invalid={!!timeError}
                aria-describedby="publish-at-hint"
                className="mt-1.5 block h-11 w-full rounded-xl border border-mist-2 bg-white px-3 text-[15px] text-navy focus:border-brand focus:outline-none"
              />
              <p id="publish-at-hint" className={cn('mt-1 text-[13px] leading-5', timeError ? 'text-danger-deep' : 'text-navy-2')}>
                {timeError || '按你电脑上的时间，最多排到 30 天以内。'}
              </p>
            </div>
          )}
          <p className="mt-3 text-[13px] leading-5 text-navy-3">
            发布由你电脑上的脉客助手用你登录的账号完成，电脑要开着。平台可能限流，同一个号一天别发太多。
          </p>
        </section>
      </div>
    </Sheet>
  )
}
