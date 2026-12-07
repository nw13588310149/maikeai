/** 演示接口的请求上下文、返回值和流式输出（事件格式见 docs/契约.md 第 15.1 节）。 */

import { rand, sleep } from './clock'

export class DemoError extends Error {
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

export interface Ctx {
  method: string
  path: string
  params: Record<string, string>
  query: URLSearchParams
  // 请求体由各接口自己按需取字段
  body: Record<string, unknown>
  form: FormData | null
  signal?: AbortSignal
}

export type Result =
  | { kind: 'json'; status: number; data: unknown }
  | { kind: 'stream'; run: (s: Streamer) => Promise<void> }
  | { kind: 'raw'; status: number; body: string; type: string }

export const json = (data: unknown, status = 200): Result => ({ kind: 'json', status, data })
export const ok = (): Result => json({ ok: true })
export const stream = (run: (s: Streamer) => Promise<void>): Result => ({ kind: 'stream', run })

export const fail = (status: number, code: string, message: string, fields?: Record<string, string>): never => {
  throw new DemoError(status, code, message, fields)
}

export const notFound = (what = '内容'): never => fail(404, 'not_found', `${what}不存在或已删除`)

export function num(v: unknown, dflt = 0): number {
  // Number(null) 和 Number('') 都是 0，不能当成传了 0
  if (v == null || (typeof v === 'string' && v.trim() === '')) return dflt
  const n = Number(v)
  return Number.isFinite(n) ? n : dflt
}

export function str(v: unknown, dflt = ''): string {
  return typeof v === 'string' ? v : v == null ? dflt : String(v)
}

/** 查询参数里的正整数：没带、空串、不是数、不大于 0 都用默认值（`Number(null)` 和 `Number('')` 是 0，不能直接用 num） */
export function posInt(v: string | null | undefined, dflt: number, max = Infinity): number {
  if (v == null || v.trim() === '') return dflt
  const n = Math.floor(Number(v))
  return Number.isFinite(n) && n >= 1 ? Math.min(max, n) : dflt
}

/** 分页（page 从 1 起，size 默认 20，最大 100） */
export function paged<T>(items: T[], q: URLSearchParams): { total: number; page: number; items: T[] } {
  const page = Math.max(1, num(q.get('page'), 1))
  const size = Math.min(100, Math.max(1, num(q.get('size'), 20)))
  return { total: items.length, page, items: items.slice((page - 1) * size, page * size) }
}

export class Streamer {
  private push: (chunk: string) => void
  signal?: AbortSignal
  closed = false

  constructor(push: (chunk: string) => void, signal?: AbortSignal) {
    this.push = push
    this.signal = signal
  }

  send(event: string, data: unknown): void {
    if (this.closed || this.signal?.aborted) return
    this.push(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
  }

  wait(min: number, max = min): Promise<void> {
    return sleep(rand(min, max), this.signal)
  }

  /** 按打字的节奏把一段话分几个字一段推出去 */
  async type(text: string): Promise<void> {
    let i = 0
    while (i < text.length && !this.signal?.aborted) {
      const n = rand(2, 5)
      this.send('delta', { text: text.slice(i, i + n) })
      i += n
      await this.wait(30, 60)
    }
  }

  async step(key: string, label: string, work: () => void | Promise<void>, ms: [number, number] = [400, 900]): Promise<void> {
    this.send('step', { key, label, state: 'running' })
    await this.wait(ms[0], ms[1])
    await work()
    this.send('step', { key, label, state: 'done' })
  }
}
