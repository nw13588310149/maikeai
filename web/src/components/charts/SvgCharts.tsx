/**
 * 纯 SVG 数据图表组件（不引入第三方图表库）：
 * - 直线段（不平滑造数）、无 y 轴竖线、3-5 条浅色水平网格线、整数等距刻度且顶刻度高于最大值、
 *   数字等宽对齐、0 值诚实绘制（不画假短柱）。
 * - 配色见下面的 `CHART_COLORS`：主序列品牌蓝；次序列浅蓝或灰蓝；「等你处理」的序列才用暖橙。
 * - 线条圆头，柱子圆角顶。
 * - 图按容器的实际宽度来画，坐标文字在手机上也是 12px，不会跟着整张图缩小。
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

/** 图表配色（和 tailwind.config.js 里的颜色一一对应）。给 `series[].color`、`DailyBarChart` 的 `color` 用。 */
export const CHART_COLORS = {
  /** 主序列：品牌蓝 */
  brand: '#1f5eff',
  /** 次序列：浅蓝 */
  soft: '#9db8ff',
  /** 次序列的另一个选择：灰蓝（navy-3） */
  muted: '#5f6d88',
  /** 只给「等你处理」的序列用 */
  sun: '#ff7a1a',
  /** 网格线（mist） */
  grid: '#e3eaf6',
  /** 零线（mist-2），比网格线深一档 */
  baseline: '#c9d5ea',
  /** 坐标文字（navy-3） */
  text: '#5f6d88',
} as const

const AXIS_FONT = 12
const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect

/** 量出容器的宽度，图就按这个宽度画。还没量到之前先按 640 画。 */
function useChartWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(640)
  useIsoLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const apply = () => {
      const w = Math.round(el.clientWidth)
      if (w > 0) setWidth(Math.max(220, w))
    }
    apply()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(apply)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, width] as const
}

interface NiceScale {
  max: number
  ticks: number[]
}

function niceIntegerScale(rawMax: number, targetSteps = 4): NiceScale {
  const safeMax = Math.max(rawMax, 1)
  const roughStep = safeMax / targetSteps
  const pow = Math.pow(10, Math.floor(Math.log10(roughStep)))
  const norm = roughStep / pow
  let stepBase = 1
  if (norm <= 1) stepBase = 1
  else if (norm <= 2) stepBase = 2
  else if (norm <= 5) stepBase = 5
  else stepBase = 10
  const step = Math.max(1, Math.ceil(stepBase * pow))
  // 顶刻度严格高于最大值（避免折线贴死顶边）
  let top = Math.ceil(safeMax / step) * step
  if (top <= rawMax) top += step
  const ticks: number[] = []
  for (let v = 0; v <= top; v += step) ticks.push(v)
  return { max: top, ticks }
}

function shortDay(day: string): string {
  const parts = day.split('-')
  if (parts.length === 3) return `${Number(parts[1])}/${Number(parts[2])}`
  return day
}

/** 左边留给刻度数字的宽度：跟着最大刻度的位数走，小数字不白占地方。 */
function leftPad(scale: NiceScale): number {
  return Math.max(26, String(scale.max).length * 7 + 14)
}

/** 每隔几个点标一个日期：按宽度算，保证不挤；从最后一天往前数，最近的一天总有标签。 */
function labelStep(count: number, plotW: number): number {
  const fit = Math.max(2, Math.floor(plotW / 46))
  return Math.max(1, Math.ceil(count / fit))
}

/** 水平网格线和左边的整数刻度（两种图共用）。 */
function Grid({ scale, yOf, x1, x2 }: { scale: NiceScale; yOf: (v: number) => number; x1: number; x2: number }) {
  return (
    <>
      {scale.ticks.map((tick) => {
        const y = yOf(tick)
        const isZero = tick === 0
        return (
          <g key={tick}>
            <line
              x1={x1}
              x2={x2}
              y1={y}
              y2={y}
              stroke={isZero ? CHART_COLORS.baseline : CHART_COLORS.grid}
              strokeWidth={1}
              strokeLinecap="round"
            />
            <text
              x={x1 - 8}
              y={y + 4}
              textAnchor="end"
              fontSize={AXIS_FONT}
              fill={CHART_COLORS.text}
              style={{ fontVariantNumeric: 'tabular-nums' }}
            >
              {tick}
            </text>
          </g>
        )
      })}
    </>
  )
}

export interface TrendPoint {
  day: string
  leads: number
  sent: number
  replies: number
}

/** 7 日获客趋势折线图：支持单系列或多系列，无渐变面积；多系列时上方带图例，圆点与线条同色。 */
export function TrendLineChart({
  data,
  series,
  height = 200,
  ariaLabel = '最近 7 天趋势图',
}: {
  data: TrendPoint[]
  series: { key: keyof Omit<TrendPoint, 'day'>; label: string; color: string }[]
  height?: number
  ariaLabel?: string
}) {
  const [ref, width] = useChartWidth()

  const maxVal = data.reduce((m, row) => {
    for (const s of series) {
      if (row[s.key] > m) m = row[s.key]
    }
    return m
  }, 0)
  const scale = niceIntegerScale(maxVal, 4)

  const padLeft = leftPad(scale)
  const padRight = 12
  const padTop = 12
  const padBottom = 28
  const plotW = width - padLeft - padRight
  const plotH = height - padTop - padBottom

  const count = data.length
  const xOf = (i: number) => (count <= 1 ? padLeft + plotW / 2 : padLeft + (i / (count - 1)) * plotW)
  const yOf = (v: number) => padTop + plotH - (v / scale.max) * plotH
  const step = labelStep(count, plotW)
  // 点不多时每个点都画出来；点多了只标最后一个，免得连成一串珠子
  const showDots = count <= 14

  return (
    <div ref={ref} className="w-full">
      {series.length > 1 && (
        <ul className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-[12px] leading-[18px] text-navy-2">
          {series.map((s) => (
            <li key={s.key} className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: s.color }} aria-hidden />
              {s.label}
            </li>
          ))}
        </ul>
      )}
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        className="block w-full overflow-visible"
        role="img"
        aria-label={ariaLabel}
      >
        <Grid scale={scale} yOf={yOf} x1={padLeft} x2={width - padRight} />

        {/* 折线：直线段，圆头圆角，不平滑 */}
        {count > 0 &&
          series.map((s) => {
            const pts = data.map((row, i) => `${xOf(i).toFixed(1)},${yOf(row[s.key]).toFixed(1)}`).join(' ')
            return (
              <g key={s.key}>
                {count > 1 && (
                  <polyline
                    fill="none"
                    stroke={s.color}
                    strokeWidth={2.5}
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    points={pts}
                  />
                )}
                {data.map((row, i) =>
                  showDots || i === count - 1 ? (
                    <circle key={row.day} cx={xOf(i)} cy={yOf(row[s.key])} r={3.5} fill="#ffffff" stroke={s.color} strokeWidth={2}>
                      <title>{`${row.day} ${s.label}：${row[s.key]}`}</title>
                    </circle>
                  ) : null,
                )}
              </g>
            )
          })}

        {/* X 轴日期标签 */}
        {data.map((row, i) => {
          if ((count - 1 - i) % step !== 0) return null
          const anchor = count > 1 && i === 0 ? 'start' : count > 1 && i === count - 1 ? 'end' : 'middle'
          return (
            <text
              key={row.day}
              x={xOf(i)}
              y={height - 6}
              textAnchor={anchor}
              fontSize={AXIS_FONT}
              fill={CHART_COLORS.text}
              style={{ fontVariantNumeric: 'tabular-nums' }}
            >
              {shortDay(row.day)}
            </text>
          )
        })}
      </svg>
    </div>
  )
}

export interface DailyBarRow {
  day: string
  value: number
}

/** 上边两个角是圆的柱子；柱子比圆角还矮时，圆角跟着收小。 */
function barPath(x: number, y: number, w: number, h: number, radius: number): string {
  const r = Math.max(0, Math.min(radius, w / 2, h))
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`
}

/** 14 日柱状图（套餐与用量页用）：圆角顶的柱子，0 值不画假短柱，默认用品牌蓝。 */
export function DailyBarChart({
  data,
  color = CHART_COLORS.brand,
  height = 184,
  ariaLabel = '每日用量柱状图',
}: {
  data: DailyBarRow[]
  color?: string
  height?: number
  ariaLabel?: string
}) {
  const [ref, width] = useChartWidth()

  const maxVal = data.reduce((m, r) => (r.value > m ? r.value : m), 0)
  const scale = niceIntegerScale(maxVal, 4)

  const padLeft = leftPad(scale)
  const padRight = 8
  const padTop = 12
  const padBottom = 28
  const plotW = width - padLeft - padRight
  const plotH = height - padTop - padBottom

  const count = Math.max(data.length, 1)
  const slotW = plotW / count
  const barW = Math.min(28, Math.max(4, slotW * 0.56))
  const yOf = (v: number) => padTop + plotH - (v / scale.max) * plotH
  const step = labelStep(data.length, plotW)

  return (
    <div ref={ref} className="w-full">
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        className="block w-full overflow-visible"
        role="img"
        aria-label={ariaLabel}
      >
        <Grid scale={scale} yOf={yOf} x1={padLeft} x2={width - padRight} />

        {data.map((row, i) => {
          const cx = padLeft + i * slotW + slotW / 2
          const barH = row.value > 0 ? Math.max(2, (row.value / scale.max) * plotH) : 0
          const showLabel = (data.length - 1 - i) % step === 0
          return (
            <g key={row.day}>
              {barH > 0 && (
                <path d={barPath(cx - barW / 2, padTop + plotH - barH, barW, barH, Math.min(6, barW / 2))} fill={color}>
                  <title>{`${row.day}：${row.value}`}</title>
                </path>
              )}
              {showLabel && (
                <text
                  x={cx}
                  y={height - 6}
                  textAnchor="middle"
                  fontSize={AXIS_FONT}
                  fill={CHART_COLORS.text}
                  style={{ fontVariantNumeric: 'tabular-nums' }}
                >
                  {shortDay(row.day)}
                </text>
              )}
            </g>
          )
        })}
      </svg>
    </div>
  )
}
