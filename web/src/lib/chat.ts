/**
 * 对话的状态管理。未注册访谈（官网首屏）和登录后的助手共用同一套流式事件：
 * 用户的话先乐观地显示出来，回复按增量追加，步骤、内容、状态变化按事件更新。
 *
 * 两边存状态的地方不一样：
 * - 未注册访谈只有一条，状态跟着组件走（useGuestChat）。
 * - 登录后的助手有多条对话（契约第 25.2 节）。每条对话的消息放在 react-query 的缓存里，
 *   正在进行的流放在本文件的模块变量里、按对话分开存。所以切到别的页面、切到别的对话，
 *   进行中的回复都不会断，也不会串到别的对话里。
 */

import { useQuery, useQueryClient, type QueryClient, type QueryKey } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { api, ApiError, getToken, NOT_OPEN_TEXT } from './api'
import { streamPost, type StreamEvent } from './sse'
import type { AssetRef, AssistantState, ChatMessage, Content, StreamStep } from './studio'
import { threadKeys } from './threads'

/** 开场白要和后端 api/ai/common.py 的 INTERVIEW_OPENING 逐字一致。 */
export const GUEST_OPENING =
  '你好，我是脉客星球。先聊两句你的生意，我来帮你理清定位、搭好一支营销团队。\n\n' +
  '先说说，你是做什么行业的？比如「开了家社区烘焙店」「做少儿编程培训」「在网上卖宠物用品」，照这样说一句就行。'

const GUEST_TOKEN_KEY = 'mk_guest_token'

export function getGuestToken(): string | null {
  try {
    return localStorage.getItem(GUEST_TOKEN_KEY)
  } catch {
    return null
  }
}

function setGuestToken(token: string | null) {
  try {
    if (token) localStorage.setItem(GUEST_TOKEN_KEY, token)
    else localStorage.removeItem(GUEST_TOKEN_KEY)
  } catch {
    /* 隐私模式 */
  }
}

export interface StreamError {
  code: string
  message: string
}

export interface ChatController {
  state: AssistantState | null
  loading: boolean
  loadError: unknown
  /** 有一个流正在进行（回复还没结束，或正在搭建） */
  busy: boolean
  /** 正在流式到达的回复正文 */
  streamText: string
  /** 当前这个流里真实发生的步骤 */
  steps: StreamStep[]
  /** 搭建过程中逐条写好的内容 */
  arrivals: Content[]
  streamError: StreamError | null
  send: (text: string) => Promise<boolean>
  start: () => Promise<void>
  reload: () => void
  dismissError: () => void
  /** 只有未注册访谈有：丢掉这次访谈，从头再聊 */
  reset?: () => void
}

function localOpeningState(): AssistantState {
  return {
    session_id: 0,
    phase: 'interview',
    messages: [{ id: 0, role: 'assistant', text: GUEST_OPENING, cards: [], created_at: new Date().toISOString() }],
    profile: null,
    workflow: null,
    checklist: null,
    gift: null,
  }
}

let optimisticSeq = -1

function upsertStep(list: StreamStep[], step: StreamStep): StreamStep[] {
  const idx = list.findIndex((s) => s.key === step.key)
  if (idx < 0) return [...list, step]
  const next = list.slice()
  next[idx] = step
  return next
}

/** 流式事件的公共处理。`apply` 负责把状态的变化写回调用方的存储。 */
function useStreamRunner(apply: (fn: (prev: AssistantState | null) => AssistantState | null) => void) {
  const [busy, setBusy] = useState(false)
  const [streamText, setStreamText] = useState('')
  const [steps, setSteps] = useState<StreamStep[]>([])
  const [arrivals, setArrivals] = useState<Content[]>([])
  const [streamError, setStreamError] = useState<StreamError | null>(null)
  const busyRef = useRef(false)
  const aliveRef = useRef(true)

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
    }
  }, [])

  const onEvent = useCallback(
    (ev: StreamEvent) => {
      if (!aliveRef.current) return
      const data = ev.data
      if (ev.event === 'delta') {
        setStreamText((t) => t + String(data.text ?? ''))
      } else if (ev.event === 'step') {
        setSteps((list) => upsertStep(list, data as unknown as StreamStep))
      } else if (ev.event === 'content') {
        const content = data.content as Content | undefined
        if (content) setArrivals((list) => [...list.filter((c) => c.id !== content.id), content])
      } else if (ev.event === 'state') {
        apply((prev) => (prev ? { ...prev, ...(data as Partial<AssistantState>) } : prev))
      } else if (ev.event === 'message') {
        const message = data.message as ChatMessage | undefined
        if (message) {
          apply((prev) => (prev ? { ...prev, messages: [...prev.messages.filter((m) => m.id !== message.id), message] } : prev))
          setStreamText('')
        }
      } else if (ev.event === 'error') {
        setStreamError({ code: String(data.code ?? 'error'), message: String(data.message ?? '出了点问题，请再试一次') })
        setStreamText('')
      }
    },
    [apply],
  )

  /** 发起一个流。请求在开始之前就被拒绝（限流、未登录等）时抛出 ApiError。 */
  const run = useCallback(
    async (path: string, body: unknown) => {
      if (busyRef.current) return
      busyRef.current = true
      setBusy(true)
      setStreamText('')
      setSteps([])
      setStreamError(null)
      try {
        await streamPost(path, body, onEvent)
      } finally {
        busyRef.current = false
        if (aliveRef.current) {
          setBusy(false)
          setStreamText('')
        }
      }
    },
    [onEvent],
  )

  return { busy, busyRef, streamText, steps, arrivals, streamError, setStreamError, run }
}

function appendUserMessage(prev: AssistantState | null, text: string, id: number = optimisticSeq--, attachments: AssetRef[] = []): AssistantState | null {
  if (!prev) return prev
  const message: ChatMessage = { id, role: 'user', text, cards: [], created_at: new Date().toISOString() }
  if (attachments.length) message.attachments = attachments
  return { ...prev, messages: [...prev.messages, message] }
}

function dropOptimistic(prev: AssistantState | null): AssistantState | null {
  if (!prev) return prev
  return { ...prev, messages: prev.messages.filter((m) => m.id >= 0) }
}

/** 官网首屏的未注册访谈。第一句话发出去时才建会话，避免每个访客都占一条。 */
export function useGuestChat(): ChatController {
  const [state, setState] = useState<AssistantState | null>(localOpeningState)
  const [loading, setLoading] = useState<boolean>(() => !!getGuestToken())
  const tokenRef = useRef<string | null>(getGuestToken())
  const apply = useCallback((fn: (prev: AssistantState | null) => AssistantState | null) => setState(fn), [])
  const runner = useStreamRunner(apply)

  const restore = useCallback(() => {
    const token = tokenRef.current
    if (!token) {
      setLoading(false)
      return
    }
    setLoading(true)
    api
      .get<AssistantState>(`/guest/sessions/${token}`)
      .then((s) => setState(s))
      .catch(() => {
        // 会话过期或已被认领：从头开始
        tokenRef.current = null
        setGuestToken(null)
        setState(localOpeningState())
      })
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    restore()
  }, [restore])

  const send = useCallback(
    async (text: string) => {
      if (runner.busyRef.current) return false
      try {
        if (!tokenRef.current) {
          const created = await api.post<{ token: string; state: AssistantState }>('/guest/sessions')
          tokenRef.current = created.token
          setGuestToken(created.token)
          setState(created.state)
        }
        setState((prev) => appendUserMessage(prev, text))
        await runner.run(`/guest/sessions/${tokenRef.current}/messages`, { text })
        return true
      } catch (e) {
        setState(dropOptimistic)
        const err = e as ApiError
        const message = err.status === 429 ? '聊得有点快，稍等一分钟再发。' : err.message || '发送失败，请再试一次'
        runner.setStreamError({ code: err.code || 'error', message })
        return false
      }
    },
    [runner],
  )

  return {
    state,
    loading,
    loadError: null,
    busy: runner.busy,
    streamText: runner.streamText,
    steps: runner.steps,
    arrivals: runner.arrivals,
    streamError: runner.streamError,
    send,
    start: async () => undefined,
    reload: restore,
    dismissError: () => runner.setStreamError(null),
    reset: () => {
      if (runner.busyRef.current) return
      tokenRef.current = null
      setGuestToken(null)
      runner.setStreamError(null)
      setState(localOpeningState())
    },
  }
}

// ───────── 登录后的助手：多条对话 ─────────

export const assistantKey = ['assistant'] as const

/** 主对话的缓存键是 assistantKey（别处按这个键让它失效），另开的对话是 threadKeys.one(id)。 */
function stateKeyOf(threadId: number | null): QueryKey {
  return threadId == null ? assistantKey : threadKeys.one(threadId)
}

/** 一条对话里正在进行的流。`kind`：reply 是一轮回复，build 是搭建团队。 */
interface RunState {
  busy: boolean
  kind: 'reply' | 'build' | null
  /** 这一轮落库的那条助手消息已经到了（流还没关，但正文不会再变） */
  settled: boolean
  streamText: string
  steps: StreamStep[]
  arrivals: Content[]
  streamError: StreamError | null
}

const IDLE_RUN: RunState = { busy: false, kind: null, settled: false, streamText: '', steps: [], arrivals: [], streamError: null }

/**
 * 流的状态放在模块里而不是组件里：助手页卸载（切到别的页面）、换到另一条对话时流都接着走，
 * 回来时还能看到。键是对话 id，主对话固定用 'main'（它的 id 要等状态取回来才知道）。
 */
const runStates = new Map<string, RunState>()
const runAborts = new Map<string, AbortController>()
const runListeners = new Set<() => void>()

const runKeyOf = (threadId: number | null) => (threadId == null ? 'main' : String(threadId))
const getRun = (key: string): RunState => runStates.get(key) ?? IDLE_RUN

function setRun(key: string, patch: Partial<RunState> | ((prev: RunState) => Partial<RunState>)): void {
  const prev = getRun(key)
  runStates.set(key, { ...prev, ...(typeof patch === 'function' ? patch(prev) : patch) })
  runListeners.forEach((fn) => fn())
}

function subscribeRuns(fn: () => void): () => void {
  runListeners.add(fn)
  return () => {
    runListeners.delete(fn)
  }
}

/** 某条对话是不是正在回复（对话列表里用来标「正在回复」）。主对话传 null。 */
export function useThreadBusy(threadId: number | null): boolean {
  const key = runKeyOf(threadId)
  return useSyncExternalStore(subscribeRuns, () => getRun(key).busy)
}

type Apply = (fn: (prev: AssistantState | null) => AssistantState | null) => void

function isAbort(e: unknown): boolean {
  return (e as { name?: string } | null)?.name === 'AbortError'
}

function toStreamError(e: unknown, fallback: string): StreamError {
  const err = e as Partial<ApiError>
  // 按对话 id 的接口（带图、另开的对话、重新回答、编辑）真实后端这一轮还没有：路由不存在时返回的是不带业务错误码的 404
  if ((err.status === 404 || err.status === 405) && (err.code ?? '').startsWith('http_')) {
    return { code: 'not_open', message: `${NOT_OPEN_TEXT}，开放之后就能用。现在可以在主对话里只发文字。` }
  }
  return { code: err.code || 'error', message: err.message || fallback }
}

/**
 * 发起一个流，事件写进这条对话的流状态和缓存。
 * 返回 'done'（正常结束）或 'stopped'（被 stop() 断开）；请求在开始之前就被拒绝时抛出 ApiError。
 */
async function runStream(key: string, apply: Apply, path: string, body: unknown, kind: 'reply' | 'build'): Promise<'done' | 'stopped'> {
  const ctrl = new AbortController()
  runAborts.set(key, ctrl)
  setRun(key, { busy: true, kind, settled: false, streamText: '', steps: [], streamError: null })
  let gotMessage = false
  const onEvent = (ev: StreamEvent) => {
    // 断开之后浏览器里可能还有读到一半的事件：不再往界面上写
    if (ctrl.signal.aborted) return
    const data = ev.data
    if (ev.event === 'delta') {
      setRun(key, (prev) => ({ streamText: prev.streamText + String(data.text ?? '') }))
    } else if (ev.event === 'step') {
      setRun(key, (prev) => ({ steps: upsertStep(prev.steps, data as unknown as StreamStep) }))
    } else if (ev.event === 'content') {
      const content = data.content as Content | undefined
      if (content) setRun(key, (prev) => ({ arrivals: [...prev.arrivals.filter((c) => c.id !== content.id), content] }))
    } else if (ev.event === 'state') {
      apply((prev) => (prev ? { ...prev, ...(data as Partial<AssistantState>) } : prev))
    } else if (ev.event === 'message') {
      const message = data.message as ChatMessage | undefined
      if (message) {
        gotMessage = true
        apply((prev) => (prev ? { ...prev, messages: [...prev.messages.filter((m) => m.id !== message.id), message] } : prev))
        setRun(key, { settled: true, streamText: '', steps: [] })
      }
    } else if (ev.event === 'error') {
      setRun(key, { streamError: { code: String(data.code ?? 'error'), message: String(data.message ?? '出了点问题，请再试一次') }, streamText: '' })
    }
  }
  try {
    await streamPost(path, body, onEvent, ctrl.signal)
    return 'done'
  } catch (e) {
    if (!isAbort(e)) throw e
    // 停下时已经写出的部分先留在界面上，随后重新取一次状态，换成服务端落库的那一条（stopped=true）
    if (!gotMessage) {
      const run = getRun(key)
      const partial: ChatMessage = { id: optimisticSeq--, role: 'assistant', text: run.streamText, cards: [], stopped: true, created_at: new Date().toISOString() }
      if (run.steps.length) partial.steps = run.steps.map((s) => (s.state === 'running' ? { ...s, state: 'failed' as const } : s))
      apply((prev) => (prev ? { ...prev, messages: [...prev.messages, partial] } : prev))
    }
    return 'stopped'
  } finally {
    if (runAborts.get(key) === ctrl) runAborts.delete(key)
    setRun(key, { busy: false, kind: null, settled: false, streamText: '', steps: [] })
  }
}

/** 对话可能改了团队配置、建了内容、用了额度：相关的数据都重新取 */
function refreshAround(qc: QueryClient): void {
  for (const key of ['team', 'checklist', 'workflow', 'contents', 'content-counts', 'topics', 'report', 'workspace', 'generations']) {
    void qc.invalidateQueries({ queryKey: [key] })
  }
  void qc.invalidateQueries({ queryKey: threadKeys.list, exact: true })
}

/** 认领到已出定位卡的访谈：不用再点一次，直接开工。助手页和外壳各有一个 hook，谁先看到谁开工，只开一次。 */
let pendingAutoStart = false

/** 登录后的助手多出来的能力（契约第 25.2 节）。 */
export interface ThreadChatController extends ChatController {
  /** 对话 id（即 AssistantState.session_id）。状态还没取回来时为 null */
  threadId: number | null
  isMain: boolean
  /** 正在进行的流是哪一种：reply 一轮回复，build 搭建团队；没有流时为 null */
  runKind: 'reply' | 'build' | null
  /** 这一轮落库的助手消息已经到了，流只是还没关 */
  settled: boolean
  /** 发一句话，可以带最多 4 张素材库里的图 */
  send: (text: string, attachments?: AssetRef[]) => Promise<boolean>
  /** 停止正在进行的回复。已经写出的部分会留下来 */
  stop: () => void
  /** 丢掉最后一条助手消息，重新回答。只在 ready 阶段可用 */
  regenerate: () => Promise<boolean>
  /** 把一条用户消息改成新的文字，丢掉它之后的消息，重新回答。只在 ready 阶段可用 */
  edit: (messageId: number, text: string) => Promise<boolean>
}

/**
 * 登录后的助手。不传 id 是主对话（走原来的 /assistant），传 id 是另开的对话。
 * 状态放在 react-query 的缓存里，切换页面再回来不会丢。
 * 主对话进来时如果带着官网访谈的令牌，先认领；认领到的会话已经出了定位卡，就直接开始搭建。
 */
export function useAssistantChat(threadId: number | null = null): ThreadChatController {
  const qc = useQueryClient()
  const isMain = threadId == null
  const runKey = runKeyOf(threadId)
  const stateKey = stateKeyOf(threadId)

  const query = useQuery({
    queryKey: stateKey,
    enabled: !!getToken(),
    staleTime: 30_000,
    // 另开的对话不存在（被删了，或者后端还没有这个接口）时不用重试
    retry: isMain ? undefined : false,
    queryFn: async () => {
      if (!isMain) return api.get<AssistantState>(`/assistant/threads/${threadId}`)
      const guest = getGuestToken()
      if (guest) {
        setGuestToken(null)
        try {
          const res = await api.post<{ claimed: boolean; state: AssistantState }>('/assistant/claim', { guest_token: guest })
          if (res.claimed && res.state.phase === 'card') pendingAutoStart = true
          return res.state
        } catch {
          /* 令牌失效就当没有，照常读取 */
        }
      }
      return api.get<AssistantState>('/assistant')
    },
  })

  const run = useSyncExternalStore(subscribeRuns, () => getRun(runKey))

  const apply = useCallback<Apply>(
    (fn) => {
      qc.setQueryData<AssistantState | null>(stateKeyOf(threadId), (prev) => fn(prev ?? null))
    },
    [qc, threadId],
  )

  /** 一轮结束后重新取这条对话：乐观写进去的用户消息换成服务端的（有了真实的 id 才能编辑），停下的那条换成落库的 */
  const resync = useCallback(() => {
    void qc.invalidateQueries({ queryKey: stateKeyOf(threadId), exact: true })
    refreshAround(qc)
  }, [qc, threadId])

  /** 这条对话在接口里的 id：主对话要从已经取回的状态里拿 */
  const idOf = useCallback((): number | null => threadId ?? qc.getQueryData<AssistantState | null>(assistantKey)?.session_id ?? null, [qc, threadId])

  const send = useCallback(
    async (text: string, attachments: AssetRef[] = []) => {
      if (getRun(runKey).busy) return false
      // 上一轮结束后的重新取数如果还没回来，先取消，免得它回来时把刚写进去的这句话盖掉
      await qc.cancelQueries({ queryKey: stateKeyOf(threadId), exact: true })
      const optimisticId = optimisticSeq--
      apply((prev) => appendUserMessage(prev, text, optimisticId, attachments))
      try {
        const id = idOf()
        // 主对话只发文字时走原来的 /assistant/messages（旧后端也认）；带图或另开的对话走按 id 的接口
        const plain = isMain && !attachments.length
        if (!plain && id == null) throw new ApiError(0, 'not_ready', '对话还没准备好，稍等一下再发')
        const body = attachments.length ? { text, asset_ids: attachments.map((a) => a.id) } : { text }
        await runStream(runKey, apply, plain ? '/assistant/messages' : `/assistant/threads/${id}/messages`, body, 'reply')
        resync()
        return true
      } catch (e) {
        apply((prev) => (prev ? { ...prev, messages: prev.messages.filter((m) => m.id !== optimisticId) } : prev))
        setRun(runKey, { streamError: toStreamError(e, '发送失败，请再试一次') })
        return false
      }
    },
    [apply, idOf, isMain, qc, resync, runKey, threadId],
  )

  const stop = useCallback(() => {
    // 搭建团队不能中途停（做了一半的步骤会留下半截数据），只停回复
    if (getRun(runKey).kind !== 'reply') return
    runAborts.get(runKey)?.abort()
  }, [runKey])

  const regenerate = useCallback(async () => {
    if (getRun(runKey).busy) return false
    const id = idOf()
    if (id == null) return false
    await qc.cancelQueries({ queryKey: stateKeyOf(threadId), exact: true })
    apply((prev) => {
      if (!prev) return prev
      const last = prev.messages[prev.messages.length - 1]
      return last?.role === 'assistant' ? { ...prev, messages: prev.messages.slice(0, -1) } : prev
    })
    try {
      await runStream(runKey, apply, `/assistant/threads/${id}/messages`, { regenerate: true }, 'reply')
      resync()
      return true
    } catch (e) {
      setRun(runKey, { streamError: toStreamError(e, '没能重新回答，请再试一次') })
      // 被拒绝了：把刚才先拿掉的那条消息取回来
      void qc.invalidateQueries({ queryKey: stateKeyOf(threadId), exact: true })
      return false
    }
  }, [apply, idOf, qc, resync, runKey, threadId])

  const edit = useCallback(
    async (messageId: number, text: string) => {
      if (getRun(runKey).busy) return false
      const id = idOf()
      if (id == null) return false
      let targetId = messageId
      if (targetId < 0) {
        // 这条消息还是本地先显示出来的那一条，没有服务端的 id：先同步一次，按位置对上
        const before = qc.getQueryData<AssistantState | null>(stateKeyOf(threadId))
        const index = before?.messages.findIndex((m) => m.id === messageId) ?? -1
        await qc.refetchQueries({ queryKey: stateKeyOf(threadId), exact: true })
        const synced = qc.getQueryData<AssistantState | null>(stateKeyOf(threadId))?.messages[index]
        if (!synced || synced.role !== 'user' || synced.id < 0) {
          setRun(runKey, { streamError: { code: 'not_synced', message: '这条消息还没同步好，稍等一下再改' } })
          return false
        }
        targetId = synced.id
      }
      await qc.cancelQueries({ queryKey: stateKeyOf(threadId), exact: true })
      apply((prev) => {
        if (!prev) return prev
        const index = prev.messages.findIndex((m) => m.id === targetId)
        if (index < 0) return prev
        return { ...prev, messages: [...prev.messages.slice(0, index), { ...prev.messages[index], text }] }
      })
      try {
        await runStream(runKey, apply, `/assistant/threads/${id}/messages`, { text, edit_of: targetId }, 'reply')
        resync()
        return true
      } catch (e) {
        setRun(runKey, { streamError: toStreamError(e, '没能改成，请再试一次') })
        void qc.invalidateQueries({ queryKey: stateKeyOf(threadId), exact: true })
        return false
      }
    },
    [apply, idOf, qc, resync, runKey, threadId],
  )

  const start = useCallback(async () => {
    if (!isMain || getRun(runKey).busy) return
    apply((prev) => (prev ? { ...prev, phase: 'building' } : prev))
    try {
      await runStream(runKey, apply, '/assistant/start', {}, 'build')
    } catch (e) {
      setRun(runKey, { streamError: toStreamError(e, '搭建没有完成，请再点一次') })
    } finally {
      void qc.invalidateQueries({ queryKey: assistantKey, exact: true })
      refreshAround(qc)
    }
  }, [apply, isMain, qc, runKey])

  useEffect(() => {
    if (isMain && pendingAutoStart && query.data?.phase === 'card') {
      pendingAutoStart = false
      void start()
    }
  }, [isMain, query.data?.phase, start])

  return {
    threadId: threadId ?? query.data?.session_id ?? null,
    isMain,
    runKind: run.kind,
    settled: run.settled,
    state: query.data ?? null,
    loading: query.isLoading,
    loadError: query.error,
    busy: run.busy,
    streamText: run.streamText,
    steps: run.steps,
    arrivals: run.arrivals,
    streamError: run.streamError,
    send,
    stop,
    regenerate,
    edit,
    start,
    reload: () => void query.refetch(),
    dismissError: () => setRun(runKey, { streamError: null }),
  }
}
