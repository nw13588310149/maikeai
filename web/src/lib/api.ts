/** 后端接口封装：统一带登录令牌（mk_token）和设备标识，错误转成 ApiError。 */

export class ApiError extends Error {
  status: number
  code: string
  fields?: Record<string, string>
  constructor(status: number, code: string, message: string, fields?: Record<string, string>) {
    super(message)
    this.status = status
    this.code = code
    this.fields = fields
  }
}

/** 这一轮（契约第 25–28 节）的新接口，真实后端还没有；遇到 404 时界面统一用这句话，不白屏、不无限转圈。 */
export const NOT_OPEN_TEXT = '这个功能还没开放'

/**
 * 是不是「接口还没上线」。只用来判断列表、选项这类不带资源 id 的接口：
 * 带 id 的接口返回 404 也可能是那条记录被删了，要各自区分。
 */
export function isNotOpen(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 404 || err.status === 405)
}

const TOKEN_KEY = 'mk_token'
const DEVICE_KEY = 'mk_device'

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* 隐私模式 */
  }
}

export function deviceId(): string {
  try {
    let id = localStorage.getItem(DEVICE_KEY)
    if (!id) {
      id = Array.from(crypto.getRandomValues(new Uint8Array(12)))
        .map((b) => b.toString(16).padStart(2, '0'))
        .join('')
      localStorage.setItem(DEVICE_KEY, id)
    }
    return id
  } catch {
    return 'nostorage'
  }
}

type Listener = (err: ApiError) => void
const authListeners = new Set<Listener>()
const billingListeners = new Set<Listener>()

export function onAuthError(fn: Listener) {
  authListeners.add(fn)
  return () => {
    authListeners.delete(fn)
  }
}

/** 402 subscription_required 统一订阅拦截，用于引导前往套餐页 */
export function onSubscriptionError(fn: Listener) {
  billingListeners.add(fn)
  return () => {
    billingListeners.delete(fn)
  }
}

/** 登录失效和订阅到期要通知全局（普通请求、流式请求、上传共用）。 */
export function notifyApiError(err: ApiError, hadToken: boolean) {
  if (err.status === 401 && hadToken) authListeners.forEach((fn) => fn(err))
  // AI 额度用完也是 402，但不是订阅问题：由发起请求的页面自己提示，不跳套餐页。
  const subscription = err.code === 'subscription_required' || (err.status === 402 && err.code !== 'ai_quota_exceeded')
  if (subscription) billingListeners.forEach((fn) => fn(err))
}

export interface RequestOptions {
  method?: string
  body?: unknown
  query?: Record<string, string | number | boolean | undefined | null>
  signal?: AbortSignal
  raw?: boolean
}

function withToken(url: string): string {
  const token = getToken()
  if (!token) return url
  return `${url}${url.includes('?') ? '&' : '?'}access_token=${encodeURIComponent(token)}`
}

export function artifactUrl(artifactId: number): string {
  return withToken(`/api/v1/artifacts/${artifactId}`)
}

/** 实时查看里的页面画面（契约第 30.3 节）。`at` 是这张画面的时间，带上它浏览器才会换新图。 */
export function liveFrameUrl(accountId: number, at: string): string {
  return withToken(`/api/v1/accounts/${accountId}/live/frame?t=${encodeURIComponent(at)}`)
}

/** 素材文件地址：接口返回的是不带凭证的路径，给 <img> / <video> 用时要补上访问令牌。 */
export function mediaUrl(url: string | null | undefined): string {
  if (!url) return ''
  if (/^https?:|^data:|^blob:/.test(url)) return url
  return withToken(url)
}

function toError(status: number, data: unknown): ApiError {
  const e = (data as { error?: { code?: string; message?: string; fields?: Record<string, string> } })?.error
  return new ApiError(
    status,
    e?.code || `http_${status}`,
    e?.message || (status >= 500 ? '服务器开小差了，请稍后再试' : '请求失败'),
    e?.fields,
  )
}

export async function request<T = unknown>(path: string, opts: RequestOptions = {}): Promise<T> {
  let url = path.startsWith('http') ? path : `/api/v1${path}`
  if (opts.query) {
    const q = new URLSearchParams()
    Object.entries(opts.query).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
    })
    const s = q.toString()
    if (s) url += (url.includes('?') ? '&' : '?') + s
  }
  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(url, {
      method: opts.method || (opts.body !== undefined ? 'POST' : 'GET'),
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal,
      credentials: 'same-origin',
    })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'network', '网络连接失败，请检查网络后重试')
  }
  if (opts.raw) return res as unknown as T
  const text = await res.text()
  let data: unknown = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = text
    }
  }
  if (!res.ok) {
    const err = toError(res.status, data)
    notifyApiError(err, !!token)
    throw err
  }
  return data as T
}

/** 上传一个文件（multipart），带进度回调。用 XMLHttpRequest 是因为 fetch 拿不到上传进度。 */
export function upload<T = unknown>(
  path: string,
  file: File,
  onProgress?: (ratio: number) => void,
  signal?: AbortSignal,
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const token = getToken()
    xhr.open('POST', `/api/v1${path}`)
    xhr.setRequestHeader('Accept', 'application/json')
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total)
    }
    xhr.onerror = () => reject(new ApiError(0, 'network', '网络连接失败，请检查网络后重试'))
    xhr.onabort = () => reject(new DOMException('已取消', 'AbortError'))
    xhr.onload = () => {
      let data: unknown = null
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : null
      } catch {
        data = null
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data as T)
        return
      }
      const err = toError(xhr.status, data)
      notifyApiError(err, !!token)
      reject(err)
    }
    if (signal) signal.addEventListener('abort', () => xhr.abort())
    const form = new FormData()
    form.append('file', file)
    xhr.send(form)
  })
}

export const api = {
  get: <T = unknown>(path: string, query?: RequestOptions['query']) => request<T>(path, { query }),
  post: <T = unknown>(path: string, body: unknown = {}) => request<T>(path, { method: 'POST', body }),
  put: <T = unknown>(path: string, body: unknown = {}) => request<T>(path, { method: 'PUT', body }),
  patch: <T = unknown>(path: string, body: unknown = {}) => request<T>(path, { method: 'PATCH', body }),
  del: <T = unknown>(path: string) => request<T>(path, { method: 'DELETE' }),
  upload: <T = unknown>(path: string, file: File, onProgress?: (ratio: number) => void, signal?: AbortSignal) =>
    upload<T>(path, file, onProgress, signal),
}
