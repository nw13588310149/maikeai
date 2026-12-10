/** 战报：每天一条。左边是选中那天的数字和折合工时，右边是最近 7 天，点一天看那天的。数字都来自接口。 */

import { Check, ChevronDown, Handshake, MessageCircle, PenLine, Send, UserRoundSearch } from 'lucide-react'
import { useRef, useState, type ComponentType } from 'react'

import { ErrorState, Skeleton } from '@/components/ui/feedback'
import { dayFromIso, minutesLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import { PLATFORM_NAMES } from '@/lib/labels'
import type { Report, ReportDay, ReportTopContent } from '@/lib/studio'
import { useReport, useReportRecent } from '@/lib/studioQueries'

function Stat({
  icon: Icon,
  value,
  label,
  note,
}: {
  icon: ComponentType<{ className?: string }>
  value: number
  label: string
  note?: string
}) {
  return (
    <div className="rounded-xl bg-ground p-4">
      <dt className="flex items-center gap-1.5 text-[13px] leading-5 text-navy-2">
        <Icon className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
        {label}
      </dt>
      <dd className="sky-num mt-2.5 text-[28px] leading-none text-navy">{value}</dd>
      {note && <dd className="mt-1.5 text-[12px] leading-[18px] text-navy-3">{note}</dd>}
    </div>
  )
}

/** 折合工时：一句结论，点开是每一项怎么折的。 */
function SavedTime({ report }: { report: Report }) {
  const [open, setOpen] = useState(false)
  const basis = report.basis.filter((b) => b.count > 0)
  return (
    <div className="rounded-xl bg-brand-wash p-4">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <p className="text-[14px] leading-7 text-navy">
          这些事自己做，大约要
          <span className="sky-num ml-1.5 text-[20px] text-brand-deep">{minutesLabel(report.saved_minutes)}</span>
        </p>
        {basis.length > 0 && (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="hit inline-flex items-center gap-0.5 text-[13px] font-medium text-brand-deep hover:text-brand-ink cursor-pointer"
          >
            怎么算的
            <ChevronDown className={cn('h-4 w-4 transition-transform duration-150', open && 'rotate-180')} aria-hidden />
          </button>
        )}
      </div>
      {open && (
        <div className="mt-3 border-t border-brand-tint pt-3">
          <dl className="space-y-1.5 text-[13px] leading-5">
            {basis.map((b) => (
              <div key={b.key} className="flex justify-between gap-4">
                <dt className="text-navy-2">{b.label}</dt>
                <dd className="num text-navy">
                  {b.count} × {b.minutes_each} 分钟
                </dd>
              </div>
            ))}
          </dl>
          <p className="mt-2.5 text-[12px] leading-[18px] text-navy-3">每项的分钟数是按人工操作估的，只用来换算，不代表实际效果。</p>
        </div>
      )}
    </div>
  )
}

/** 最近 7 天带来客人最多的内容。自己发的那几条，策划排选题时会多往这个方向做。 */
function TopContent({ items }: { items: ReportTopContent[] }) {
  if (!items.length) return null
  const anyOurs = items.some((t) => t.ours)
  return (
    <section aria-label="带来客人最多的内容" className="rounded-xl bg-ground p-4">
      <h3 className="text-[14px] font-bold leading-6 text-navy">最近 7 天带来客人最多的内容</h3>
      <ol className="mt-2 space-y-2.5">
        {items.map((t, i) => (
          <li key={`${t.platform}-${i}`} className="flex gap-3 text-[14px] leading-[22px]">
            <span className="sky-num w-4 shrink-0 text-navy-3">{i + 1}</span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                {t.url ? (
                  <a href={t.url} target="_blank" rel="noreferrer" className="min-w-0 font-semibold text-navy hover:text-brand">
                    {t.title}
                  </a>
                ) : (
                  <span className="min-w-0 font-semibold text-navy">{t.title}</span>
                )}
                {!t.ours && <span className="pill">别人的帖子</span>}
              </div>
              <p className="text-[13px] leading-5 text-navy-2">
                {PLATFORM_NAMES[t.platform] || t.platform} · 带来 {t.leads} 位客人{t.won > 0 ? `，成交 ${t.won} 位` : ''}
              </p>
            </div>
          </li>
        ))}
      </ol>
      <p className="mt-2.5 text-[12px] leading-[18px] text-navy-3">
        {anyOurs ? '你自己发的这几条，策划排下一批选题时会多往这个方向做。' : '标着「别人的帖子」的，是获客去看的同行内容，可以参考它们的话题。'}
      </p>
    </section>
  )
}

function DayReport({ report, isToday }: { report: Report; isToday: boolean }) {
  const day = dayFromIso(report.day)
  const empty = !report.produced && !report.published && !report.replies && !report.leads && !report.won
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <h2 className="text-[16px] font-bold leading-6 text-navy">
          {day.month}月{day.day}日的战报
        </h2>
        <span className="text-[13px] text-navy-3">{day.weekdayName}</span>
        {isToday && <span className="pill pill-accent">今天</span>}
      </div>

      {empty ? (
        <p className="mt-4 rounded-xl bg-ground p-4 text-[14px] leading-[22px] text-navy-2">
          {isToday ? '今天团队还没有产出。做好内容、发出去、回复了评论，数字会记在这里。' : '这一天团队没有产出。'}
        </p>
      ) : (
        <div className="mt-4 space-y-4">
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 2xl:grid-cols-5">
            <Stat icon={PenLine} value={report.produced} label="做好内容" />
            <Stat icon={Send} value={report.published} label="发出去" />
            <Stat icon={MessageCircle} value={report.replies} label="回复评论" />
            <Stat
              icon={UserRoundSearch}
              value={report.leads}
              label="新线索"
              note={report.qualified > 0 ? `${report.qualified} 位有意向` : undefined}
            />
            <Stat icon={Handshake} value={report.won ?? 0} label="成交" note="在客户页标成成交的" />
          </dl>

          {!!report.highlights?.length && (
            <ul className="space-y-2">
              {report.highlights.map((h, i) => (
                <li key={i} className="flex gap-2.5 text-[14px] leading-[22px] text-navy">
                  <Check className="mt-[3px] h-4 w-4 shrink-0 text-ok" strokeWidth={2.6} aria-hidden />
                  <span className="min-w-0">{h}</span>
                </li>
              ))}
            </ul>
          )}

          <TopContent items={report.top_content ?? []} />

          <SavedTime report={report} />
        </div>
      )}
    </>
  )
}

const COLS = 'grid grid-cols-[minmax(0,1fr)_repeat(4,2.75rem)] items-center gap-x-1'

function RecentDays({ rows, selected, onPick }: { rows: ReportDay[]; selected: string; onPick: (day: string) => void }) {
  return (
    <section className="card p-5 lg:p-6" aria-label="最近 7 天">
      <h2 className="text-[16px] font-bold leading-6 text-navy">最近 7 天</h2>
      <p className="mt-0.5 text-[13px] leading-5 text-navy-3">点一天，看那天的战报。</p>
      <div className={cn(COLS, 'mt-3 px-2.5 text-[12px] leading-5 text-navy-3')} aria-hidden>
        <span>哪天</span>
        <span className="text-right">做好</span>
        <span className="text-right">发出</span>
        <span className="text-right">回复</span>
        <span className="text-right">线索</span>
      </div>
      <ul className="mt-1 space-y-0.5">
        {rows.map((r, i) => {
          const d = dayFromIso(r.day)
          const on = r.day === selected
          const tag = i === 0 ? '今天' : i === 1 ? '昨天' : d.weekdayShort
          const cell = (n: number) => <span className={cn('num text-right', !on && n === 0 && 'text-navy-3')}>{n}</span>
          return (
            <li key={r.day}>
              <button
                type="button"
                aria-pressed={on}
                aria-label={`${d.month}月${d.day}日 ${tag}：做好 ${r.produced} 条，发出 ${r.published} 条，回复 ${r.replies} 条，新线索 ${r.leads} 条`}
                onClick={() => onPick(r.day)}
                className={cn(
                  COLS,
                  'pressable h-11 w-full rounded-xl px-2.5 text-left text-[14px] cursor-pointer',
                  on ? 'bg-brand-tint font-semibold text-brand-deep' : 'text-navy hover:bg-ground',
                )}
              >
                <span className="min-w-0 truncate">
                  {d.month}月{d.day}日
                  <span className={cn('ml-1.5 text-[12px] font-normal', on ? 'text-brand-deep' : 'text-navy-3')}>{tag}</span>
                </span>
                {cell(r.produced)}
                {cell(r.published)}
                {cell(r.replies)}
                {cell(r.leads)}
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function ReportSkeleton() {
  return (
    <div aria-label="正在加载战报">
      <Skeleton className="h-6 w-40" />
      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-[98px] rounded-xl" />
        ))}
      </div>
      <Skeleton className="mt-4 h-4 w-3/5" />
      <Skeleton className="mt-2.5 h-4 w-2/5" />
      <Skeleton className="mt-4 h-[60px] rounded-xl" />
    </div>
  )
}

export function ReportTab() {
  // 没选过就是今天；今天这条每半分钟自己刷新
  const [picked, setPicked] = useState<string | null>(null)
  const { data: recent } = useReportRecent(7)
  const rows = [...(recent ?? [])].sort((a, b) => (a.day < b.day ? 1 : -1))
  const today = rows[0]?.day
  const day = picked && picked !== today ? picked : undefined
  const { data: report, isLoading, error, refetch } = useReport(day)
  const detailRef = useRef<HTMLElement>(null)

  const pick = (next: string) => {
    setPicked(next)
    // 手机上列表在战报下面，选完把战报滚回来
    const el = detailRef.current
    if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_380px]">
      <section ref={detailRef} className="card scroll-mt-20 p-5 lg:scroll-mt-6 lg:p-6">
        {isLoading ? (
          <ReportSkeleton />
        ) : error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : report ? (
          <DayReport report={report} isToday={!day} />
        ) : null}
      </section>

      {rows.length > 0 ? (
        <RecentDays rows={rows} selected={day ?? today ?? ''} onPick={pick} />
      ) : (
        <section className="card p-5 lg:p-6">
          <h2 className="text-[16px] font-bold leading-6 text-navy">最近 7 天</h2>
          <p className="mt-2 text-[14px] leading-[22px] text-navy-2">还没有记录。团队开工之后，每天的数字会记在这里。</p>
        </section>
      )}
    </div>
  )
}
