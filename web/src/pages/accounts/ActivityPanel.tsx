/**
 * 「AI 做了什么」页签（/accounts?tab=activity，可带 &account={id}）：AI 用账号做过的每件事。
 * 顶上是今天的小计和筛选；列表按天分组，往下滚动接着加载。
 * 一次浏览收成一条（GET /activities/sessions），默认折叠；写动作（点赞、评论、发布……）一条一条列。
 * 等你确认的互动不在这里处理，顶上给一个入口去「客户 → 等你确认」。
 */
import { ClipboardList } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

import { Button, LinkButton } from '@/components/ui/button'
import { Empty, ErrorState, Notice, Skeleton, Spinner } from '@/components/ui/feedback'
import { Input, NativeSelect } from '@/components/ui/form'
import { isNotOpen, NOT_OPEN_TEXT } from '@/lib/api'
import {
  ACTION_NAMES,
  ACTION_ORDER,
  dayKeyOf,
  todayKey,
  useActivities,
  useActivityFeed,
  useAutomation,
  useBrowseSessions,
  type ActionKey,
  type Activity,
  type BrowseSession,
} from '@/lib/automation'
import { platformName } from '@/lib/labels'
import { useAccounts } from '@/lib/queries'

import { ActivityRow, SessionRow, ShotSheet } from './ActivityItem'
import { todayParts } from './AutomationBar'
import { Callout } from './bits'
import { IS_DEMO } from './shared'

type Entry = { kind: 'activity'; at: number; activity: Activity } | { kind: 'session'; at: number; session: BrowseSession }

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

/** 分组标题：今天 / 昨天 / 12月1日 周二 */
function dayLabel(day: string): string {
  const today = todayKey()
  const [, m, d] = day.split('-').map(Number)
  const date = `${m}月${d}日`
  if (day === today) return `今天 · ${date}`
  if (day === dayKeyOf(Date.now() - 86400_000)) return `昨天 · ${date}`
  return `${date} ${WEEKDAYS[new Date(`${day}T00:00:00Z`).getUTCDay()]}`
}

export function ActivityPanel({ accountId, onAccountChange }: { accountId: number | null; onAccountChange: (id: number | null) => void }) {
  const [action, setAction] = useState<ActionKey | ''>('')
  const [day, setDay] = useState('')
  const [shot, setShot] = useState<Activity | null>(null)

  const { data: accounts } = useAccounts()
  const { data: automation } = useAutomation()
  const pendingQ = useActivities({ state: 'pending_review', size: 1 })
  const base = { account_id: accountId ?? undefined, day: day || undefined }
  const feed = useActivityFeed({ ...base, action: action || undefined })
  // 浏览会话没有「动作」这个筛选项：看全部或者只看浏览时才带上
  const withSessions = action === '' || action === 'browse'
  const sessionsQ = useBrowseSessions(base, withSessions)

  const nameOf = useMemo(() => {
    const map = new Map((accounts ?? []).map((a) => [a.id, a.nickname || a.label || `${platformName(a.platform)}账号`]))
    return (id: number) => map.get(id) ?? '已解绑的账号'
  }, [accounts])

  const groups = useMemo(() => {
    const acts = feed.data?.pages.flatMap((p) => p.items) ?? []
    const entries: Entry[] = acts.map((a) => ({ kind: 'activity', at: Date.parse(a.created_at), activity: a }))
    if (withSessions) {
      // 还有没加载的更早记录时，比已加载的最早一条还早的浏览先不放进来，免得时间线断开
      const oldest = feed.hasNextPage && acts.length ? Date.parse(acts[acts.length - 1].created_at) : -Infinity
      for (const s of sessionsQ.data ?? []) {
        const at = Date.parse(s.started_at)
        if (at >= oldest) entries.push({ kind: 'session', at, session: s })
      }
    }
    entries.sort((x, y) => y.at - x.at)
    const out: { day: string; items: Entry[] }[] = []
    for (const e of entries) {
      const key = dayKeyOf(e.at)
      const last = out[out.length - 1]
      if (last?.day === key) last.items.push(e)
      else out.push({ day: key, items: [e] })
    }
    return out
  }, [feed.data, feed.hasNextPage, sessionsQ.data, withSessions])

  // 滚到底自动加载下一页；下面还留着一个按钮，键盘和不支持的浏览器用它
  const sentinel = useRef<HTMLDivElement>(null)
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = feed
  useEffect(() => {
    const el = sentinel.current
    if (!el || !hasNextPage || typeof IntersectionObserver === 'undefined') return
    const io = new IntersectionObserver((hits) => {
      if (hits.some((h) => h.isIntersecting) && !isFetchingNextPage) void fetchNextPage()
    }, { rootMargin: '240px' })
    io.observe(el)
    return () => io.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage, groups.length])

  const filtered = accountId !== null || action !== '' || day !== ''
  const clear = () => {
    onAccountChange(null)
    setAction('')
    setDay('')
  }
  const today = todayParts(automation?.today ?? {})
  const pending = pendingQ.data?.total ?? 0
  const total = groups.reduce((n, g) => n + g.items.length, 0)

  if (feed.isError && isNotOpen(feed.error)) {
    return (
      <div className="card">
        <Empty tone="neutral" icon={<ClipboardList />} title={NOT_OPEN_TEXT} desc="上线之后，AI 用账号做的每件事都会记在这里。" />
      </div>
    )
  }

  return (
    <div className="space-y-5">
      {IS_DEMO && <Notice>这里是演示数据：帖子标题和作者是为演示写的样例，这些操作没有真的发生在任何平台账号上。</Notice>}

      {pending > 0 && (
        <Callout
          tone="turn"
          action={
            <LinkButton to="/leads?tab=drafts" size="sm">
              去确认
            </LinkButton>
          }
        >
          有 <span className="sky-num">{pending}</span> 条 AI 写好的回复或评论在等你确认，确认了才会发。
        </Callout>
      )}

      <section className="card p-5 lg:p-6" aria-labelledby="activity-title">
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            <h2 id="activity-title" className="text-[16px] font-bold leading-6 text-navy">
              操作记录
            </h2>
            <p className="num mt-0.5 text-[13px] leading-5 text-navy-2">{today.length ? `今天（全部账号）：${today.join(' · ')}` : '今天 AI 还没有用账号做过事。'}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <NativeSelect
              aria-label="按账号筛选"
              className="w-[148px]"
              value={accountId ?? ''}
              onChange={(v) => onAccountChange(v ? Number(v) : null)}
              options={[{ value: '', label: '全部账号' }, ...(accounts ?? []).map((a) => ({ value: a.id, label: nameOf(a.id) }))]}
            />
            <NativeSelect
              aria-label="按动作筛选"
              className="w-[148px]"
              value={action}
              onChange={(v) => setAction(v as ActionKey | '')}
              options={[{ value: '', label: '全部动作' }, ...ACTION_ORDER.map((a) => ({ value: a, label: ACTION_NAMES[a] }))]}
            />
            <Input type="date" aria-label="按日期筛选" className="num w-[156px]" value={day} max={todayKey()} onChange={(e) => setDay(e.target.value)} />
            {filtered && (
              <Button variant="ghost" size="sm" onClick={clear}>
                清除筛选
              </Button>
            )}
          </div>
        </div>

        <div className="mt-4 border-t border-mist">
          {feed.isLoading ? (
            <div className="space-y-3 pt-4" aria-busy="true" aria-label="正在加载记录">
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="flex items-center gap-3" aria-hidden>
                  <Skeleton className="h-9 w-9 shrink-0 rounded-xl" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-3.5 w-2/5" />
                    <Skeleton className="h-3 w-3/5" />
                  </div>
                </div>
              ))}
            </div>
          ) : feed.isError ? (
            <ErrorState error={feed.error} onRetry={() => void feed.refetch()} />
          ) : total === 0 ? (
            filtered ? (
              <Empty
                tone="neutral"
                icon={<ClipboardList />}
                title="这个条件下没有记录"
                desc="换个账号、动作或日期看看。"
                action={
                  <Button variant="secondary" onClick={clear}>
                    清除筛选
                  </Button>
                }
              />
            ) : (
              <Empty
                icon={<ClipboardList />}
                title="还没有记录"
                desc="打开授权后，AI 用账号做的每件事都会记在这里：做了什么、对谁做的、为什么做、结果怎么样。"
                action={
                  <LinkButton to="/accounts" variant="secondary">
                    {accounts && accounts.length === 0 ? '先登录一个平台账号' : '去设置授权'}
                  </LinkButton>
                }
              />
            )
          ) : (
            <>
              {groups.map((g) => (
                <div key={g.day}>
                  <h3 className="num pb-1 pt-4 text-[13px] font-semibold leading-5 text-navy-2">{dayLabel(g.day)}</h3>
                  <ul className="divide-y divide-mist">
                    {g.items.map((e) =>
                      e.kind === 'activity' ? (
                        <ActivityRow key={`a${e.activity.id}`} activity={e.activity} accountName={nameOf(e.activity.account_id)} onShot={setShot} />
                      ) : (
                        <SessionRow key={`s${e.session.id}`} session={e.session} accountName={nameOf(e.session.account_id)} onShot={setShot} />
                      ),
                    )}
                  </ul>
                </div>
              ))}
              <div ref={sentinel} className="flex min-h-[44px] items-center justify-center pt-3">
                {isFetchingNextPage ? (
                  <span className="inline-flex items-center gap-2 text-[13px] text-navy-2">
                    <Spinner label="正在加载更早的记录" /> 正在加载更早的记录
                  </span>
                ) : hasNextPage ? (
                  <Button variant="ghost" size="sm" onClick={() => void fetchNextPage()}>
                    加载更早的记录
                  </Button>
                ) : (
                  <span className="text-[13px] leading-5 text-navy-3">就这些了。记录保留 90 天。</span>
                )}
              </div>
            </>
          )}
        </div>
      </section>

      <ShotSheet activity={shot} onClose={() => setShot(null)} />
    </div>
  )
}
