/** 日历相关的小工具。产品里的「今天」一律按北京时间。 */

const WEEKDAYS = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六']
const WEEKDAYS_SHORT = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
const MONTHS = ['一月', '二月', '三月', '四月', '五月', '六月', '七月', '八月', '九月', '十月', '十一月', '十二月']

export interface DayParts {
  iso: string
  year: number
  month: number
  day: number
  /** 0 = 星期日 */
  weekday: number
  weekdayName: string
  weekdayShort: string
  monthName: string
  /** 周六周日 */
  rest: boolean
}

const pad = (n: number) => String(n).padStart(2, '0')

const BEIJING_OFFSET_MS = 8 * 3600_000

function partsFromUtcFields(shifted: Date): DayParts {
  const year = shifted.getUTCFullYear()
  const month = shifted.getUTCMonth() + 1
  const day = shifted.getUTCDate()
  const weekday = shifted.getUTCDay()
  return {
    iso: `${year}-${pad(month)}-${pad(day)}`,
    year,
    month,
    day,
    weekday,
    weekdayName: WEEKDAYS[weekday],
    weekdayShort: WEEKDAYS_SHORT[weekday],
    monthName: MONTHS[month - 1],
    rest: weekday === 0 || weekday === 6,
  }
}

/** 某个时刻在北京时间是哪一天。 */
export function dayParts(at: Date = new Date()): DayParts {
  return partsFromUtcFields(new Date(at.getTime() + BEIJING_OFFSET_MS))
}

/** 把 YYYY-MM-DD 解析成那一天。 */
export function dayFromIso(iso: string): DayParts {
  const [y, m, d] = iso.split('-').map(Number)
  return partsFromUtcFields(new Date(Date.UTC(y, (m || 1) - 1, d || 1)))
}

export function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split('-').map(Number)
  return partsFromUtcFields(new Date(Date.UTC(y, (m || 1) - 1, (d || 1) + n))).iso
}

/** 从某天起连续 n 天。 */
export function daysFrom(iso: string, n: number): DayParts[] {
  return Array.from({ length: n }, (_, i) => dayFromIso(addDays(iso, i)))
}

/** 时间戳（接口返回的 UTC 时间）在北京时间的时分。 */
export function beijingTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const shifted = new Date(d.getTime() + BEIJING_OFFSET_MS)
  return `${pad(shifted.getUTCHours())}:${pad(shifted.getUTCMinutes())}`
}

/** 相对今天的叫法：今天 / 明天 / 后天 / 昨天 / 周三 / 12月8日。 */
export function dayLabel(iso: string, todayIso: string = dayParts().iso): string {
  if (iso === todayIso) return '今天'
  if (iso === addDays(todayIso, 1)) return '明天'
  if (iso === addDays(todayIso, 2)) return '后天'
  if (iso === addDays(todayIso, -1)) return '昨天'
  const p = dayFromIso(iso)
  const diff = Math.round((Date.UTC(p.year, p.month - 1, p.day) - Date.parse(`${todayIso}T00:00:00Z`)) / 86400_000)
  if (diff > 0 && diff < 7) return p.weekdayShort
  return `${p.month}月${p.day}日`
}

/** 「今晚 20:00」「明天 12:00」「周三 18:30」这样的说法。 */
export function whenLabel(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const day = dayParts(d).iso
  return `${dayLabel(day)} ${beijingTime(iso)}`
}

const LUNAR_DAYS = [
  '初一', '初二', '初三', '初四', '初五', '初六', '初七', '初八', '初九', '初十',
  '十一', '十二', '十三', '十四', '十五', '十六', '十七', '十八', '十九', '二十',
  '廿一', '廿二', '廿三', '廿四', '廿五', '廿六', '廿七', '廿八', '廿九', '三十',
]

/** 农历的月和日，如「十月廿五」。浏览器不支持农历历法时返回空串。 */
export function lunarLabel(at: Date = new Date()): string {
  try {
    const parts = new Intl.DateTimeFormat('zh-CN-u-ca-chinese', {
      month: 'long',
      day: 'numeric',
      timeZone: 'Asia/Shanghai',
    }).formatToParts(at)
    const month = parts.find((p) => p.type === 'month')?.value || ''
    const dayRaw = parts.find((p) => p.type === 'day')?.value || ''
    if (!month || !/月$/.test(month) || /\d/.test(month)) return ''
    const n = Number(dayRaw)
    const day = Number.isInteger(n) && n >= 1 && n <= 30 ? LUNAR_DAYS[n - 1] : /\d/.test(dayRaw) ? '' : dayRaw
    return day ? `${month}${day}` : ''
  } catch {
    return ''
  }
}

/** 分钟数折成「3 小时 20 分」。 */
export function minutesLabel(minutes: number): string {
  const total = Math.round(minutes)
  if (total < 60) return `${total} 分钟`
  const h = Math.floor(total / 60)
  const m = total % 60
  return m ? `${h} 小时 ${m} 分` : `${h} 小时`
}
