/** 后台接口封装。登录令牌和设备标识与商家端分开保存，两边登录互不影响。 */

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

const TOKEN_KEY = 'mk_admin_token'
const DEVICE_KEY = 'mk_admin_device'

export function getToken(): string | null {
  try { return localStorage.getItem(TOKEN_KEY) } catch { return null }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch { /* 隐私模式 */ }
}

export function deviceId(): string {
  try {
    let id = localStorage.getItem(DEVICE_KEY)
    if (!id) {
      id = 'admin-' + Array.from(crypto.getRandomValues(new Uint8Array(10))).map((b) => b.toString(16).padStart(2, '0')).join('')
      localStorage.setItem(DEVICE_KEY, id)
    }
    return id
  } catch {
    return 'admin-nostorage'
  }
}

type Listener = (err: ApiError) => void
const authListeners = new Set<Listener>()
export function onAuthError(fn: Listener) {
  authListeners.add(fn)
  return () => { authListeners.delete(fn) }
}

export type Query = Record<string, string | number | boolean | undefined | null>

export interface RequestOptions {
  method?: string
  body?: unknown
  query?: Query
  raw?: boolean
}

export async function request<T = unknown>(path: string, opts: RequestOptions = {}): Promise<T> {
  let url = `/api/v1${path}`
  if (opts.query) {
    const q = new URLSearchParams()
    Object.entries(opts.query).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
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
      credentials: 'same-origin',
    })
  } catch {
    throw new ApiError(0, 'network', '网络连接失败，请检查网络后重试')
  }
  if (opts.raw) return res as unknown as T
  const text = await res.text()
  let data: unknown = null
  if (text) {
    try { data = JSON.parse(text) } catch { data = text }
  }
  if (!res.ok) {
    const e = (data as { error?: { code?: string; message?: string; fields?: Record<string, string> } })?.error
    const err = new ApiError(res.status, e?.code || `http_${res.status}`,
      e?.message || (res.status >= 500 ? '服务器繁忙，请稍后再试' : '请求失败'), e?.fields)
    if (res.status === 401 && token) authListeners.forEach((fn) => fn(err))
    throw err
  }
  return data as T
}

export const api = {
  get: <T = unknown>(path: string, query?: Query) => request<T>(path, { query }),
  post: <T = unknown>(path: string, body: unknown = {}) => request<T>(path, { method: 'POST', body }),
  put: <T = unknown>(path: string, body: unknown = {}) => request<T>(path, { method: 'PUT', body }),
  patch: <T = unknown>(path: string, body: unknown = {}) => request<T>(path, { method: 'PATCH', body }),
  del: <T = unknown>(path: string) => request<T>(path, { method: 'DELETE' }),
}
