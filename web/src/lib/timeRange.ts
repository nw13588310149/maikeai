/** 客户筛选与互动时间范围的共享预设与日期边界工具（按本地自然日计算）。 */

export type TimeRangePreset = '' | 'today' | 'week' | 'month' | 'year' | 'custom'

export const TIME_RANGE_OPTIONS: { value: TimeRangePreset; label: string }[] = [
  { value: '', label: '全部时间' },
  { value: 'today', label: '今天' },
  { value: 'week', label: '本周' },
  { value: 'month', label: '本月' },
  { value: 'year', label: '本年' },
  { value: 'custom', label: '自定义时间段' },
]

export const ENGAGE_TIME_OPTIONS: { value: TimeRangePreset; label: string }[] = [
  { value: '', label: '不限时间' },
  { value: 'today', label: '只互动今天内的' },
  { value: 'week', label: '只互动本周内的' },
  { value: 'month', label: '只互动本月内的' },
  { value: 'year', label: '只互动本年内的' },
  { value: 'custom', label: '只互动指定时间段内的' },
]

export function isTimeRangePreset(v: string | null | undefined): v is TimeRangePreset {
  return v === '' || v === 'today' || v === 'week' || v === 'month' || v === 'year' || v === 'custom'
}

export function formatLocalDate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

export function cleanDateInput(v: string | null | undefined): string {
  const s = (v ?? '').trim()
  return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : ''
}

export function resolveDateRange(
  preset: TimeRangePreset,
  from?: string,
  to?: string,
  now: Date = new Date(),
): { date_from?: string; date_to?: string } {
  if (!preset) return {}
  if (preset === 'custom') {
    const df = cleanDateInput(from)
    const dt = cleanDateInput(to)
    return { date_from: df || undefined, date_to: dt || undefined }
  }
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const end = formatLocalDate(today)
  if (preset === 'today') return { date_from: end, date_to: end }
  if (preset === 'week') {
    const offset = (today.getDay() + 6) % 7 // 周一为一周开始
    const monday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - offset)
    return { date_from: formatLocalDate(monday), date_to: end }
  }
  if (preset === 'month') {
    const first = new Date(today.getFullYear(), today.getMonth(), 1)
    return { date_from: formatLocalDate(first), date_to: end }
  }
  const jan1 = new Date(today.getFullYear(), 0, 1)
  return { date_from: formatLocalDate(jan1), date_to: end }
}

/** 演示模式前端过滤用：判断 ISO 时间是否落在 [dateFrom 00:00, dateTo 23:59:59.999] 本地日期区间内。 */
export function inDateRange(iso: string | null | undefined, dateFrom?: string | null, dateTo?: string | null): boolean {
  const df = cleanDateInput(dateFrom)
  const dt = cleanDateInput(dateTo)
  if (!df && !dt) return true
  if (!iso) return false
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return false
  if (df) {
    const [y, m, d] = df.split('-').map(Number)
    const start = new Date(y, m - 1, d, 0, 0, 0, 0).getTime()
    if (ms < start) return false
  }
  if (dt) {
    const [y, m, d] = dt.split('-').map(Number)
    const endExclusive = new Date(y, m - 1, d + 1, 0, 0, 0, 0).getTime()
    if (ms >= endExclusive) return false
  }
  return true
}
