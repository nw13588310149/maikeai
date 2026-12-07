/**
 * 拦截浏览器里发往 /api/v1/ 的请求：替换 window.fetch 和 XMLHttpRequest，其他地址原样放行。
 * <img>/<video> 的文件地址（截图、素材）改写成现场生成的图片。
 */

import { artifactImage, assetImage } from './handlers/content'
import './handlers'
import { rand, sleep } from './clock'
import { Streamer, type Result } from './http'
import { dispatch } from './router'
import { db, getFile, save } from './store'

function isApi(url: URL): boolean {
  return url.origin === location.origin && url.pathname.startsWith('/api/v1/')
}

function parseJson(text: string): Record<string, unknown> {
  if (!text) return {}
  try {
    const v = JSON.parse(text)
    return v && typeof v === 'object' ? (v as Record<string, unknown>) : {}
  } catch {
    return {}
  }
}

function bearer(h: Headers): string | null {
  const v = h.get('Authorization') || ''
  return v.startsWith('Bearer ') ? v.slice(7) : null
}

/** 把演示接口的返回值变成真实的 Response；流式接口按事件分批推送 */
export function toResponse(res: Result, signal?: AbortSignal): Response {
  if (res.kind === 'json') {
    return new Response(res.status === 204 ? null : JSON.stringify(res.data), { status: res.status, headers: { 'Content-Type': 'application/json; charset=utf-8' } })
  }
  if (res.kind === 'raw') return new Response(res.body, { status: res.status, headers: { 'Content-Type': res.type } })
  const encoder = new TextEncoder()
  let closed = false
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      const out = new Streamer((chunk) => {
        if (!closed) controller.enqueue(encoder.encode(chunk))
      }, signal)
      signal?.addEventListener('abort', () => {
        if (closed) return
        closed = true
        controller.error(new DOMException('已取消', 'AbortError'))
      })
      res
        .run(out)
        .catch((e) => {
          console.error('[演示] 流式接口出错', e)
          out.send('error', { code: 'internal', message: '演示数据出了点问题，可以在右下角重置演示数据' })
        })
        .finally(() => {
          save()
          out.send('done', {})
          out.closed = true
          if (!closed) {
            closed = true
            controller.close()
          }
        })
    },
    cancel() {
      closed = true
    },
  })
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no' } })
}

/** 普通接口给一点真实的延迟 */
const latency = (signal?: AbortSignal) => sleep(rand(80, 260), signal)

function installFetch(): void {
  const realFetch = window.fetch.bind(window)
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const req = input instanceof Request ? input : null
    const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, location.href)
    if (!isApi(url)) return realFetch(input, init)
    const method = (init?.method || req?.method || 'GET').toUpperCase()
    const headers = new Headers(init?.headers || req?.headers)
    const signal = init?.signal ?? req?.signal ?? undefined
    let body: Record<string, unknown> = {}
    let form: FormData | null = null
    const raw = init?.body
    if (raw instanceof FormData) form = raw
    else if (typeof raw === 'string') body = parseJson(raw)
    else if (req && method !== 'GET') body = parseJson(await req.text())
    await latency(signal)
    if (signal?.aborted) throw new DOMException('已取消', 'AbortError')
    const res = await dispatch({ method, url, body, form, token: bearer(headers), signal })
    return toResponse(res, signal)
  }
}

function installXhr(): void {
  const Real = window.XMLHttpRequest
  class DemoXHR extends Real {
    private demo: { method: string; url: URL; headers: Headers; aborted: boolean } | null = null

    open(method: string, url: string | URL, async_?: boolean, user?: string | null, password?: string | null): void {
      const u = new URL(String(url), location.href)
      if (isApi(u)) {
        this.demo = { method: method.toUpperCase(), url: u, headers: new Headers(), aborted: false }
        this.fake({ readyState: 1 })
        return
      }
      this.demo = null
      super.open(method, url, async_ ?? true, user, password)
    }

    setRequestHeader(name: string, value: string): void {
      if (this.demo) this.demo.headers.set(name, value)
      else super.setRequestHeader(name, value)
    }

    abort(): void {
      if (!this.demo) return super.abort()
      this.demo.aborted = true
      this.fake({ readyState: 4, status: 0 })
      this.dispatchEvent(new ProgressEvent('abort'))
      this.dispatchEvent(new ProgressEvent('loadend'))
    }

    send(body?: Document | XMLHttpRequestBodyInit | null): void {
      if (!this.demo) return super.send(body)
      void this.run(this.demo, body ?? null)
    }

    private fake(props: Record<string, unknown>): void {
      for (const [k, v] of Object.entries(props)) Object.defineProperty(this, k, { value: v, configurable: true, writable: true })
    }

    private async run(demo: NonNullable<DemoXHR['demo']>, body: unknown): Promise<void> {
      const form = body instanceof FormData ? body : null
      const json = typeof body === 'string' ? parseJson(body) : {}
      // 上传进度：按文件大小分几段推，大文件慢一些
      const file = form?.get('file')
      const total = file && typeof file !== 'string' ? Math.max(file.size, 1) : 0
      if (total) {
        const steps = 6 + Math.min(10, Math.floor(total / 2_000_000))
        for (let i = 1; i <= steps; i++) {
          await sleep(rand(90, 180))
          if (demo.aborted) return
          this.upload.dispatchEvent(new ProgressEvent('progress', { lengthComputable: true, loaded: Math.round((total * i) / steps), total }))
        }
        this.upload.dispatchEvent(new ProgressEvent('load', { lengthComputable: true, loaded: total, total }))
      } else {
        await sleep(rand(80, 200))
      }
      if (demo.aborted) return
      const res = await dispatch({ method: demo.method, url: demo.url, body: json, form, token: bearer(demo.headers) })
      const text = res.kind === 'json' ? JSON.stringify(res.data) : res.kind === 'raw' ? res.body : ''
      const status = res.kind === 'stream' ? 200 : res.status
      this.fake({ readyState: 4, status, statusText: status < 400 ? 'OK' : 'Error', responseText: text, response: text, responseURL: demo.url.href })
      this.dispatchEvent(new Event('readystatechange'))
      this.dispatchEvent(new ProgressEvent('load'))
      this.dispatchEvent(new ProgressEvent('loadend'))
    }
  }
  window.XMLHttpRequest = DemoXHR as unknown as typeof XMLHttpRequest
}

/** 文件地址改写：截图、素材、封面 */
function rewriteSrc(value: string, el: Element, attr: string): string {
  if (typeof value !== 'string' || !value.includes('/api/v1/')) return value
  let u: URL
  try {
    u = new URL(value, location.href)
  } catch {
    return value
  }
  if (!isApi(u)) return value
  const art = u.pathname.match(/^\/api\/v1\/artifacts\/(\d+)/)
  if (art) return artifactImage(Number(art[1])) ?? value
  const asset = u.pathname.match(/^\/api\/v1\/assets\/(\d+)\/file/)
  if (!asset) return value
  const id = Number(asset[1])
  const isMedia = el instanceof HTMLMediaElement || el instanceof HTMLSourceElement
  if (isMedia && attr === 'src') {
    const rec = db().assets.find((a) => a.id === id)
    if (rec?.kind === 'image') return assetImage(id) ?? value
    return getFile(id) ?? ''
  }
  return assetImage(id) ?? value
}

function patchProp(proto: object, prop: string): void {
  const desc = Object.getOwnPropertyDescriptor(proto, prop)
  if (!desc?.set || !desc.get) return
  Object.defineProperty(proto, prop, {
    configurable: true,
    enumerable: desc.enumerable,
    get() {
      return desc.get!.call(this)
    },
    set(v: string) {
      desc.set!.call(this, rewriteSrc(v, this as Element, prop))
    },
  })
}

function installMedia(): void {
  patchProp(HTMLImageElement.prototype, 'src')
  patchProp(HTMLMediaElement.prototype, 'src')
  patchProp(HTMLVideoElement.prototype, 'poster')
  patchProp(HTMLSourceElement.prototype, 'src')
  const realSet = Element.prototype.setAttribute
  Element.prototype.setAttribute = function (name: string, value: string) {
    const n = name.toLowerCase()
    return realSet.call(this, name, n === 'src' || n === 'poster' ? rewriteSrc(String(value), this, n) : value)
  }
}

export function installIntercept(): void {
  installFetch()
  installXhr()
  installMedia()
}
