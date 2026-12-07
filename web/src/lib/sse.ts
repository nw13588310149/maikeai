/** 流式接口的读取：POST 之后按 text/event-stream 逐个事件回调（EventSource 不支持 POST，所以自己解析）。 */

import { ApiError, getToken, notifyApiError } from './api'

export interface StreamEvent {
  event: string
  data: Record<string, unknown>
}

/** 把一段文本里完整的事件解析出来，返回事件和还没收完的尾巴。 */
export function parseSseChunk(buffer: string): { events: StreamEvent[]; rest: string } {
  const events: StreamEvent[] = []
  const normalized = buffer.replace(/\r\n/g, '\n')
  const blocks = normalized.split('\n\n')
  const rest = blocks.pop() ?? ''
  for (const block of blocks) {
    let event = 'message'
    const dataLines: string[] = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).replace(/^ /, ''))
    }
    if (!dataLines.length) continue
    try {
      const data = JSON.parse(dataLines.join('\n'))
      events.push({ event, data: data && typeof data === 'object' ? data : {} })
    } catch {
      /* 丢掉解析不了的事件，不中断整个流 */
    }
  }
  return { events, rest }
}

export async function streamPost(
  path: string,
  body: unknown,
  onEvent: (ev: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const headers: Record<string, string> = { Accept: 'text/event-stream', 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let res: Response
  try {
    res = await fetch(`/api/v1${path}`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body ?? {}),
      signal,
      credentials: 'same-origin',
    })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'network', '网络连接失败，请检查网络后重试')
  }
  if (!res.ok) {
    let payload: { error?: { code?: string; message?: string } } | null = null
    try {
      payload = await res.json()
    } catch {
      payload = null
    }
    const err = new ApiError(
      res.status,
      payload?.error?.code || `http_${res.status}`,
      payload?.error?.message || (res.status >= 500 ? '服务器开小差了，请稍后再试' : '请求失败'),
    )
    notifyApiError(err, !!token)
    throw err
  }
  if (!res.body) {
    // 很老的浏览器拿不到流：整段读完再解析
    const { events } = parseSseChunk((await res.text()) + '\n\n')
    events.forEach(onEvent)
    return
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parsed = parseSseChunk(buffer)
    buffer = parsed.rest
    parsed.events.forEach(onEvent)
  }
  buffer += decoder.decode()
  if (buffer.trim()) parseSseChunk(buffer + '\n\n').events.forEach(onEvent)
}
