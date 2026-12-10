/** 演示模式的时间工具：北京时间的「今天」、ISO 字符串、可缩放的等待（测试里把 scale 调成 0）。 */

export const timing = { scale: 1 }

export const MINUTE = 60_000
export const HOUR = 3600_000
export const DAY = 86400_000
const BJ_OFFSET = 8 * HOUR

export function iso(ms: number = Date.now()): string {
  return new Date(ms).toISOString()
}

/** 某个时刻在北京时间是哪一天（YYYY-MM-DD） */
export function bjDay(ms: number = Date.now()): string {
  return new Date(ms + BJ_OFFSET).toISOString().slice(0, 10)
}

export function dayOf(value: string | null | undefined): string | null {
  if (!value) return null
  const t = Date.parse(value)
  return Number.isNaN(t) ? null : bjDay(t)
}

export function addDays(day: string, n: number): string {
  return new Date(Date.parse(`${day}T00:00:00Z`) + n * DAY).toISOString().slice(0, 10)
}

/** 北京时间某天的 HH:MM 对应的时间戳 */
export function bjAt(day: string, hhmm: string): number {
  return Date.parse(`${day}T${hhmm}:00+08:00`)
}

/** 北京时间的 HH:MM */
export function bjTime(ms: number): string {
  return new Date(ms + BJ_OFFSET).toISOString().slice(11, 16)
}

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

export function weekdayName(day: string): string {
  return WEEKDAYS[new Date(`${day}T00:00:00Z`).getUTCDay()]
}

/** 这一周（周一到周日）的起止日期 */
/** 策划数选题的窗口：今天起 7 天（和后端 consts.PLAN_WINDOW_DAYS、flow/team.py 一样），不是自然周 */
export function planWindow(day: string = bjDay()): [string, string] {
  return [day, addDays(day, 6)]
}

export function weekRange(day: string = bjDay()): [string, string] {
  const wd = new Date(`${day}T00:00:00Z`).getUTCDay()
  const monday = addDays(day, -((wd + 6) % 7))
  return [monday, addDays(monday, 6)]
}

export function rand(min: number, max: number): number {
  return Math.floor(min + Math.random() * (max - min + 1))
}

export function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  const real = Math.round(ms * timing.scale)
  if (real <= 0) return Promise.resolve()
  return new Promise((resolve) => {
    const t = setTimeout(resolve, real)
    signal?.addEventListener('abort', () => {
      clearTimeout(t)
      resolve()
    })
  })
}

/** 「今晚 20:00」「明天 12:00」「12月5日 周六 08:00」这样的说法 */
export function whenText(ms: number): string {
  const today = bjDay()
  const day = bjDay(ms)
  const time = bjTime(ms)
  if (day === today) return `${Number(time.slice(0, 2)) >= 18 ? '今晚' : '今天'} ${time}`
  if (day === addDays(today, 1)) return `明天 ${time}`
  return `${Number(day.slice(5, 7))}月${Number(day.slice(8, 10))}日 ${weekdayName(day)} ${time}`
}
