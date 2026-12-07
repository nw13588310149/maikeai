/** 演示接口的路由表：先推进后台、再校验登录和订阅，最后交给各模块处理。 */

import { DemoError, json, type Ctx, type Result } from './http'
import { tick } from './sim'
import { db, save } from './store'
import { subscriptionActive } from './views'

type Handler = (ctx: Ctx) => Result | Promise<Result>

interface Route {
  method: string
  re: RegExp
  keys: string[]
  handler: Handler
  public: boolean
  /** 订阅到期后仍然允许的写操作 */
  always: boolean
}

const routes: Route[] = []

export interface RouteOpts {
  public?: boolean
  always?: boolean
}

export function on(method: string, pattern: string, handler: Handler, opts: RouteOpts = {}): void {
  const keys: string[] = []
  const re = new RegExp(
    `^${pattern.replace(/:(\w+)/g, (_m, k: string) => {
      keys.push(k)
      return '([^/]+)'
    })}/?$`,
  )
  routes.push({ method, re, keys, handler, public: !!opts.public, always: !!opts.always })
}

export interface DemoRequest {
  method: string
  url: URL
  body: Record<string, unknown>
  form: FormData | null
  token: string | null
  signal?: AbortSignal
}

function errorResult(e: DemoError): Result {
  return json({ error: { code: e.code, message: e.message, ...(e.fields ? { fields: e.fields } : {}) } }, e.status)
}

export async function dispatch(req: DemoRequest): Promise<Result> {
  const path = req.url.pathname.replace(/^\/api\/v1/, '') || '/'
  const method = req.method.toUpperCase()
  const candidates = routes.filter((r) => r.re.test(path))
  // 固定路径优先于带参数的（/contents/counts 先于 /contents/:id）
  const route = candidates.filter((r) => r.method === method).sort((a, b) => a.keys.length - b.keys.length)[0]
  if (!route) {
    console.warn(`[演示] 没有模拟这个接口：${method} /api/v1${path}`)
    return errorResult(new DemoError(candidates.length ? 405 : 404, 'not_found', '演示模式还没有模拟这个接口'))
  }
  const d = db()
  tick(d)
  if (!route.public) {
    const token = req.token || req.url.searchParams.get('access_token')
    if (!token || !d.user) return errorResult(new DemoError(401, 'unauthorized', '请先登录'))
  }
  if (method !== 'GET' && !route.public && !route.always && !subscriptionActive(d)) {
    return errorResult(new DemoError(402, 'subscription_required', '当前套餐已到期，续费后团队会接着干活'))
  }
  const m = route.re.exec(path)!
  const params: Record<string, string> = {}
  route.keys.forEach((k, i) => (params[k] = decodeURIComponent(m[i + 1])))
  try {
    const res = await route.handler({ method, path, params, query: req.url.searchParams, body: req.body, form: req.form, signal: req.signal })
    save()
    return res
  } catch (e) {
    save()
    if (e instanceof DemoError) return errorResult(e)
    console.error('[演示] 接口出错', method, path, e)
    return errorResult(new DemoError(500, 'internal', '演示数据出了点问题，可以在右下角重置演示数据'))
  }
}
