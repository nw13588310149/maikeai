import dayjs from 'dayjs'

export function yuan(cents: number | null | undefined, opts: { sign?: boolean } = {}): string {
  const v = (cents ?? 0) / 100
  const s = v.toLocaleString('zh-CN', { minimumFractionDigits: Number.isInteger(v) ? 0 : 2, maximumFractionDigits: 2 })
  return opts.sign && v > 0 ? `+${s}` : s
}

export function dateTime(iso: string | null | undefined, seconds = false): string {
  if (!iso) return '-'
  const d = dayjs(iso)
  return d.isValid() ? d.format(seconds ? 'YYYY-MM-DD HH:mm:ss' : 'YYYY-MM-DD HH:mm') : '-'
}

export function relative(iso: string | null | undefined): string {
  if (!iso) return '-'
  const d = dayjs(iso)
  if (!d.isValid()) return '-'
  const s = (Date.now() - d.valueOf()) / 1000
  if (s < 60) return '刚刚'
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} 天前`
  return dateTime(iso)
}

/** 时长：3 天 5 小时 / 5 小时 / 不足 1 小时。0 及以下返回空串 */
export function duration(seconds: number | null | undefined): string {
  const s = Math.floor(seconds ?? 0)
  if (s <= 0) return ''
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  if (d) return h ? `${d} 天 ${h} 小时` : `${d} 天`
  return h ? `${h} 小时` : '不足 1 小时'
}

export function percent(bp: number | null | undefined): string {
  if (bp === null || bp === undefined) return '-'
  return `${(bp / 100).toFixed(2).replace(/\.?0+$/, '')}%`
}

/** 元转分；格式不对返回 null */
export function cents(v: string | number | null | undefined, allowNegative = false): number | null {
  if (v === null || v === undefined || v === '') return null
  const s = String(v).trim()
  const re = allowNegative ? /^-?\d+(\.\d{1,2})?$/ : /^\d+(\.\d{1,2})?$/
  return re.test(s) ? Math.round(Number(s) * 100) : null
}

export function newRequestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(10))).map((b) => b.toString(16).padStart(2, '0')).join('')
}

export function download(name: string, blob: Blob) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  URL.revokeObjectURL(a.href)
}
