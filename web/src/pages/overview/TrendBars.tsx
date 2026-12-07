/**
 * 最近 7 天的小柱状图：柱高是那一天折算省下的时间（`saved_minutes`），鼠标悬停、键盘聚焦或手指点一下，
 * 下面那行字换成那一天的四个数。每根柱子是一个真按钮，所以键盘和读屏都能用。
 * 没有产出的那天不画柱子（不画假短柱），只留日期。
 */

import { useState } from 'react'

import { CHART_COLORS } from '@/components/charts/SvgCharts'
import { dayFromIso, dayParts, minutesLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import type { ReportDay } from '@/lib/studio'

const READOUT: { key: 'produced' | 'published' | 'replies' | 'leads'; label: string }[] = [
  { key: 'produced', label: '做好' },
  { key: 'published', label: '发出' },
  { key: 'replies', label: '回复' },
  { key: 'leads', label: '新线索' },
]

const dayText = (d: ReportDay) => READOUT.map((item) => `${item.label} ${d[item.key]} 条`).join('，')

export function TrendBars({ days }: { days: ReportDay[] }) {
  const [picked, setPicked] = useState<number | null>(null)
  const todayIso = dayParts().iso
  const last = days.length - 1
  // 没有选中时说最后一天（今天）
  const shown = picked !== null && picked <= last ? picked : last
  const max = days.reduce((m, d) => Math.max(m, d.saved_minutes), 0)
  const current = days[shown]
  if (!current) return null
  const currentDay = dayFromIso(current.day)

  return (
    <div>
      <div className="flex h-[84px] items-stretch gap-1 border-b border-mist-2" onMouseLeave={() => setPicked(null)}>
        {days.map((d, i) => {
          const p = dayFromIso(d.day)
          const on = i === shown
          return (
            <button
              key={d.day}
              type="button"
              aria-label={`${p.month}月${p.day}日：${dayText(d)}，自己做大约要 ${minutesLabel(d.saved_minutes)}`}
              aria-pressed={on}
              onMouseEnter={() => setPicked(i)}
              onFocus={() => setPicked(i)}
              onClick={() => setPicked(i)}
              className={cn('flex min-w-0 flex-1 cursor-pointer items-end justify-center rounded-t-lg px-0.5 pt-1', on && 'bg-ground')}
            >
              {d.saved_minutes > 0 && max > 0 && (
                <span
                  className="block w-full max-w-[24px] rounded-t-[5px]"
                  style={{ height: `${Math.max(6, (d.saved_minutes / max) * 100)}%`, backgroundColor: on ? CHART_COLORS.brand : CHART_COLORS.soft }}
                />
              )}
            </button>
          )
        })}
      </div>
      <div className="mt-1.5 flex gap-1" aria-hidden>
        {days.map((d, i) => {
          const p = dayFromIso(d.day)
          return (
            <span key={d.day} className={cn('num min-w-0 flex-1 text-center text-[12px] leading-[18px]', i === shown ? 'font-semibold text-navy' : 'text-navy-3')}>
              {d.day === todayIso ? '今天' : `${p.month}/${p.day}`}
            </span>
          )
        })}
      </div>
      <div className="mt-3 text-[13px] leading-5 text-navy-2" aria-live="polite">
        <p>
          <span className="font-semibold text-navy">
            {current.day === todayIso ? '今天' : `${currentDay.month}月${currentDay.day}日 ${currentDay.weekdayShort}`}
          </span>
          {current.saved_minutes > 0 ? `，这些自己做大约要 ${minutesLabel(current.saved_minutes)}` : '，没有产出'}
        </p>
        {/* 每一项不拆行，放不下就整项换到下一行 */}
        <p className="mt-0.5 flex flex-wrap gap-x-3">
          {READOUT.map((item) => (
            <span key={item.key} className="whitespace-nowrap">
              {item.label} <span className="num font-semibold text-navy">{current[item.key]}</span>
            </span>
          ))}
        </p>
      </div>
    </div>
  )
}
