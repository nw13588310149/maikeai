/**
 * 战报：今天的四个数字加折算省下的时间，旁边是最近 7 天。
 * 数字全部来自 `/report` 和 `/report/recent`，是 0 就显示 0。两个接口各自加载、各自出错。
 * 全页只有这里用光晕（DESIGN.md 第 11 节）。
 */

import * as Popover from '@radix-ui/react-popover'
import { ArrowRight, ChevronDown } from 'lucide-react'
import { Link } from 'react-router-dom'

import { minutesLabel } from '@/lib/calendar'
import type { Report } from '@/lib/studio'
import { useReport, useReportRecent } from '@/lib/studioQueries'

import { BlockError, CARD_TITLE, TEXT_LINK } from './parts'
import { TrendBars } from './TrendBars'

const FIGURES: { key: 'produced' | 'published' | 'replies' | 'qualified'; label: string }[] = [
  { key: 'produced', label: '做好内容' },
  { key: 'published', label: '发出去' },
  { key: 'replies', label: '回复评论' },
  { key: 'qualified', label: '意向客户' },
]

/** 折算口径：每一项做了几次、一次按多少分钟算。点开才看。 */
function BasisPopover({ report }: { report: Report }) {
  return (
    <Popover.Root>
      <Popover.Trigger className="hit group inline-flex shrink-0 cursor-pointer items-center gap-0.5 rounded-full text-[13px] font-medium text-brand hover:text-brand-deep">
        怎么算的
        <ChevronDown className="h-4 w-4 transition-transform duration-200 group-data-[state=open]:rotate-180" aria-hidden />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          side="bottom"
          align="start"
          sideOffset={8}
          collisionPadding={12}
          className="z-modal w-[min(320px,calc(100vw-24px))] animate-fade-in rounded-2xl bg-white p-4 shadow-pop"
        >
          <p className="text-[14px] font-semibold leading-[22px] text-navy">省下的时间是这么折算的</p>
          <table className="mt-2 w-full text-[13px] leading-5 text-navy-2">
            <tbody>
              {report.basis.map((b) => (
                <tr key={b.key} className="border-b border-mist last:border-b-0">
                  <td className="py-1.5">{b.label}</td>
                  <td className="num py-1.5 text-right">
                    {b.count} 次 × {b.minutes_each} 分钟
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-[13px] leading-5 text-navy">
            加起来约 <span className="font-semibold">{minutesLabel(report.saved_minutes)}</span>。
          </p>
          <p className="mt-1.5 text-[12px] leading-[18px] text-navy-3">每项的分钟数是按人工操作估的，只用来换算，不代表实际效果。</p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

function Today() {
  const { data, error, refetch } = useReport()
  if (!data) {
    if (error) return <BlockError what="今天的战报" error={error} onRetry={() => void refetch()} />
    return (
      <div aria-hidden>
        <div className="grid grid-cols-4 gap-3">
          {FIGURES.map((f) => (
            <div key={f.key}>
              <div className="skeleton h-[30px] w-9" />
              <div className="skeleton mt-2 h-4 w-12" />
            </div>
          ))}
        </div>
        <div className="skeleton mt-6 h-4 w-3/5" />
      </div>
    )
  }
  const idle = !data.produced && !data.published && !data.replies && !data.leads
  return (
    // 宽屏上和右边的 7 天图一样高：数字贴上沿，折算那一行贴下沿
    <div className="flex h-full flex-col justify-between gap-4">
      <div>
        <dl className="grid grid-cols-4 gap-3">
          {FIGURES.map((f) => (
            <div key={f.key} className="flex min-w-0 flex-col-reverse">
              <dt className="mt-1.5 truncate text-[13px] leading-5 text-navy-2">{f.label}</dt>
              <dd className="sky-num text-[30px] leading-none text-navy">{data[f.key]}</dd>
            </div>
          ))}
        </dl>
        {/* 接口给的当天要点（哪条发出去了、做好了几条），原样列出来，最多三条 */}
        {!!data.highlights?.length && (
          <ul className="mt-4 space-y-1">
            {data.highlights.slice(0, 3).map((h, i) => (
              <li key={i} className="flex gap-2 text-[13px] leading-5 text-navy-2">
                <span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-brand" aria-hidden />
                <span className="min-w-0">{h}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-mist pt-4 text-[14px] leading-[22px] text-navy-2">
        <p className="min-w-0">
          {idle ? (
            '今天还没开工。团队做出东西来，会如实记在这里。'
          ) : (
            <>
              这些自己做，大约要 <span className="font-semibold text-navy">{minutesLabel(data.saved_minutes)}</span>。
            </>
          )}
        </p>
        <BasisPopover report={data} />
      </div>
    </div>
  )
}

function Recent() {
  const { data, error, refetch } = useReportRecent(7)
  return (
    <div>
      <h3 className="text-[14px] font-semibold leading-[22px] text-navy">最近 7 天省下的时间</h3>
      <div className="mt-3">
        {data ? (
          data.length ? (
            <TrendBars days={data} />
          ) : (
            <p className="text-[13px] leading-5 text-navy-2">这几天还没有记录。</p>
          )
        ) : error ? (
          <BlockError what="最近 7 天的数" error={error} onRetry={() => void refetch()} />
        ) : (
          <div aria-hidden>
            <div className="flex h-[84px] items-end gap-1 border-b border-mist-2">
              {[30, 55, 20, 70, 45, 35, 60].map((h, i) => (
                <div key={i} className="flex flex-1 justify-center">
                  <div className="skeleton w-full max-w-[24px] rounded-b-none" style={{ height: `${h}%`, minHeight: h * 0.8 }} />
                </div>
              ))}
            </div>
            <div className="skeleton mt-4 h-4 w-4/5" />
          </div>
        )}
      </div>
    </div>
  )
}

export function ReportPanel({ className }: { className?: string }) {
  return (
    <section aria-label="今日战报" className={`card relative p-5 lg:p-6 ${className ?? ''}`}>
      {/*
        光晕伸到卡片外面，要裁掉。裁剪放在单独这一层上，不放在卡片上：overflow-hidden 的元素仍然能被
        程序横向滚动（聚焦、scrollIntoView），卡片自己裁的话，里面的数字会被整个滚出去一截。
      */}
      <span aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden rounded-2xl">
        <span className="tech-glow -right-32 -top-40" />
      </span>
      <div className="relative">
        <div className="flex items-center justify-between gap-3">
          <h2 className={CARD_TITLE}>今日战报</h2>
          <Link to="/team?view=report" className={TEXT_LINK}>
            看战报
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        </div>
        <div className="mt-4 grid gap-5 md:grid-cols-[minmax(0,1fr)_minmax(0,340px)] md:gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,380px)] xl:gap-8">
          <Today />
          <div className="border-t border-mist pt-5 md:border-l md:border-t-0 md:pl-6 md:pt-0 xl:pl-8">
            <Recent />
          </div>
        </div>
      </div>
    </section>
  )
}
