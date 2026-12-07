export function yuan(cents: number | null | undefined, opts: { sign?: boolean } = {}): string {
  const v = (cents ?? 0) / 100
  const s = Number.isInteger(v) ? String(v) : v.toFixed(2)
  return opts.sign && v > 0 ? `+${s}` : s
}

export function parseDate(iso: string | null | undefined): Date | null {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d
}

const pad = (n: number) => String(n).padStart(2, '0')

export function dateTime(iso: string | null | undefined, withYear = false): string {
  const d = parseDate(iso)
  if (!d) return '—'
  const now = new Date()
  const head = withYear || d.getFullYear() !== now.getFullYear() ? `${d.getFullYear()}-` : ''
  return `${head}${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function dateOnly(iso: string | null | undefined): string {
  const d = parseDate(iso)
  if (!d) return '—'
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

export function timeShort(iso: string | null | undefined): string {
  const d = parseDate(iso)
  if (!d) return '—'
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 剩余时长：3 天 4 小时 / 5 小时 20 分 / 12 分钟 */
export function duration(seconds: number): string {
  if (seconds <= 0) return '0 分钟'
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  if (d > 0) return h ? `${d} 天 ${h} 小时` : `${d} 天`
  if (h > 0) return m ? `${h} 小时 ${m} 分` : `${h} 小时`
  return `${Math.max(m, 1)} 分钟`
}

export function relative(iso: string | null | undefined): string {
  const d = parseDate(iso)
  if (!d) return '—'
  const s = (Date.now() - d.getTime()) / 1000
  if (s < 0) {
    const ahead = Math.abs(s)
    if (ahead < 60) return '即将执行'
    if (ahead < 3600) return `${Math.ceil(ahead / 60)} 分钟后`
    if (ahead < 86400) return `${Math.floor(ahead / 3600)} 小时后`
    return dateTime(iso)
  }
  if (s < 60) return '刚刚'
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} 天前`
  return dateTime(iso)
}

export function formatCount(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—'
  return n.toLocaleString('zh-CN')
}

export function percent(bp: number | null | undefined): string {
  if (bp === null || bp === undefined) return '—'
  return `${(bp / 100).toFixed(2).replace(/\.?0+$/, '')}%`
}

/** 格式化 8 位配对码为 XXXX-XXXX */
export function formatPairCode(raw: string): string {
  const clean = raw.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 8)
  if (clean.length <= 4) return clean
  return `${clean.slice(0, 4)}-${clean.slice(4)}`
}

/** 格式化秒级间隔为人类可读文本，如 180 -> 3 分钟，90 -> 1 分 30 秒 */
export function formatGapSeconds(seconds: number): string {
  if (seconds < 60) return `${seconds} 秒`
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return s ? `${m} 分 ${s} 秒` : `${m} 分钟`
}

/** 计算距离到期还剩多少天（向上取整，过期返回 <= 0） */
export function daysUntil(iso: string | null | undefined, nowMs = Date.now()): number | null {
  const d = parseDate(iso)
  if (!d) return null
  return Math.ceil((d.getTime() - nowMs) / 86400_000)
}
