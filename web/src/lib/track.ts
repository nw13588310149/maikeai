/**
 * 首页漏斗打点和注册来源（后端见 api/growth）。
 *
 * - 访客编号：浏览器里随机生成，存在 localStorage，不是设备指纹；清除浏览器数据就换一个。
 * - 来源：第一次进站时记下链接里的 utm 参数、来源网站、落地页；之后再带着 utm 进来就换成新的。注册时随表单交上去。
 * - 同一个事件同一天只发一次。打点失败什么都不做，不能影响页面。
 * 隐私政策里写的收集范围和这里一致，改这里要同步改 api/core/site.py 的 PRIVACY_DEFAULT。
 */

const VID_KEY = 'mk_vid'
const SRC_KEY = 'mk_src'
const SENT_KEY = 'mk_track'
const UTM_KEYS = ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term'] as const

export type TrackEvent = 'visit' | 'chat_start' | 'card_ready' | 'card_save'

export interface SignupSource {
  utm_source?: string
  utm_medium?: string
  utm_campaign?: string
  utm_content?: string
  utm_term?: string
  referrer?: string
  landing?: string
}

const enabled = () => typeof window !== 'undefined' && import.meta.env.VITE_DEMO !== '1' && import.meta.env.MODE !== 'test'

function read(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function write(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* 隐私模式 */
  }
}

export function visitorId(): string {
  let id = read(VID_KEY)
  if (!id || !/^[A-Za-z0-9_-]{8,40}$/.test(id)) {
    const bytes = new Uint8Array(12)
    crypto.getRandomValues(bytes)
    id = `v${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`
    write(VID_KEY, id)
  }
  return id
}

/** 进站时调一次（main.tsx）。 */
export function captureSource() {
  if (!enabled()) return
  const params = new URLSearchParams(window.location.search)
  const hasUtm = UTM_KEYS.some((k) => params.get(k))
  if (read(SRC_KEY) && !hasUtm) return
  const src: SignupSource = {}
  for (const k of UTM_KEYS) {
    const v = params.get(k)
    if (v) src[k] = v.slice(0, 60)
  }
  // 只要外站的来源；站内跳转不算来源
  try {
    const ref = document.referrer ? new URL(document.referrer) : null
    if (ref && ref.host !== window.location.host) src.referrer = ref.origin
  } catch {
    /* 来源网址不合法 */
  }
  src.landing = window.location.pathname.slice(0, 120)
  write(SRC_KEY, JSON.stringify(src))
}

export function signupSource(): SignupSource | undefined {
  try {
    const raw = read(SRC_KEY)
    return raw ? (JSON.parse(raw) as SignupSource) : undefined
  } catch {
    return undefined
  }
}

function today(): string {
  const d = new Date(Date.now() + 8 * 3600_000)
  return d.toISOString().slice(0, 10)
}

export function track(event: TrackEvent, path = typeof window !== 'undefined' ? window.location.pathname : '/') {
  if (!enabled()) return
  let sent: Record<string, string> = {}
  try {
    sent = JSON.parse(read(SENT_KEY) || '{}') as Record<string, string>
  } catch {
    sent = {}
  }
  const day = today()
  if (sent[event] === day) return
  sent[event] = day
  write(SENT_KEY, JSON.stringify(sent))
  const body = JSON.stringify({ event, visitor_id: visitorId(), path: path.slice(0, 200), source: signupSource() })
  try {
    const blob = new Blob([body], { type: 'application/json' })
    if (navigator.sendBeacon?.('/api/v1/track', blob)) return
  } catch {
    /* 退回到 fetch */
  }
  void fetch('/api/v1/track', { method: 'POST', body, headers: { 'Content-Type': 'application/json' }, keepalive: true, credentials: 'same-origin' }).catch(
    () => undefined,
  )
}
