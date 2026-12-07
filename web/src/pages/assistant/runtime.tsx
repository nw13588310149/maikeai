/**
 * 把 lib/chat.ts 的对话状态接到 assistant-ui 上。
 * 消息仍然由 lib/chat.ts 管（react-query 缓存加流式状态），这里只做两件事：
 * 把我们的消息转成它认得的形状，把它的发送、停止、重新回答、编辑接回 lib/chat.ts。
 *
 * 来源：assistant-ui（https://github.com/assistant-ui/assistant-ui），MIT 许可证。
 * 改自 examples/with-external-store/app/MyRuntimeProvider.tsx（useExternalStoreRuntime 的接法），
 * 各回调的含义对照 packages/core/src/runtimes/external-store/external-store-adapter.ts。
 */

import {
  AssistantRuntimeProvider,
  MessageNotSentError,
  useExternalStoreRuntime,
  type AppendMessage,
  type ThreadMessageLike,
} from '@assistant-ui/react'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

import { toast } from '@/components/ui/feedback'
import type { ThreadChatController } from '@/lib/chat'
import type { AssetRef, AssistantPhase, ChatMessage, StreamStep } from '@/lib/studio'

/** 一条消息最多带几张图、最多多少字（契约第 25.2、15.2 节） */
export const MAX_ATTACHMENTS = 4
export const MAX_TEXT = 500

export interface UiMessage extends ChatMessage {
  /** 正在流式输出、还没落库的那一条 */
  live?: boolean
  /** 搭建做到一半停下来的那一条：下面给「接着搭」 */
  resume?: boolean
}

/** 两条只在界面上存在的消息用的 id（服务端的 id 是正数，本地先显示的是小的负数） */
const LIVE_ID = -900_000_001
const RESUME_ID = -900_000_002

const REWIND_TEXT = '这一步已经改了团队的设置，想改回去请点撤销'

/**
 * 这条回复为什么不能丢掉重来；能丢就返回 null。
 * 带生效的修改卡片的不能丢（契约第 25.2 节，服务端返回 cannot_rewind）。另外按步骤的 key 认两类已经做了事的回复：
 * 撤销、暂停、恢复（动了团队的设置），和开始做内容、提交生成、补选题（重答会再做一次）。
 * 这些 key 是演示层用的；真实后端用别的 key 时这里认不出来，以服务端的拒绝为准。
 */
export function rewindReason(m: ChatMessage): string | null {
  const did = (keys: string[]) => !!m.steps?.some((s) => s.state === 'done' && keys.includes(s.key))
  if (m.cards?.some((c) => c.type === 'change' && c.revision !== null) || did(['undo', 'pause', 'resume'])) return REWIND_TEXT
  if (did(['create', 'generate', 'topics'])) return '这一步团队已经照着做了，不能重来。想再做一次，直接再说一遍'
  return null
}

/** 这条回复已经做了事：不给「重新回答」 */
export const hasChange = (m: ChatMessage) => rewindReason(m) !== null

/** 助手消息里什么都没有（没字、没卡片、没步骤、也不是停下来的）就不显示 */
function visible(m: ChatMessage): boolean {
  if (m.role === 'user') return true
  return !!m.text || !!m.cards?.length || !!m.steps?.length || !!m.stopped
}

function mergeSteps(saved: StreamStep[] = [], live: StreamStep[]): StreamStep[] {
  const out = saved.slice()
  for (const s of live) {
    const i = out.findIndex((x) => x.key === s.key)
    if (i < 0) out.push(s)
    else out[i] = s
  }
  return out
}

/** 搭建的进度消息：只有步骤、还没有正文的助手消息 */
const isProgress = (m: ChatMessage | undefined): m is ChatMessage => !!m && m.role === 'assistant' && !m.text && !!m.steps?.length

/** 界面上要显示的消息：服务端的消息，加上正在流式输出的那一条，或者「搭到一半」的那一条 */
function uiMessages(chat: ThreadChatController, liveAt: string): UiMessage[] {
  const state = chat.state
  if (!state) return []
  let list: UiMessage[] = state.messages.filter(visible)
  // 另开的对话：开头那句开场白由欢迎页代替，不再重复显示
  if (!chat.isMain && list[0]?.role === 'assistant' && !list[0].cards?.length) list = list.slice(1)
  const last = list[list.length - 1]
  if (chat.busy && !chat.settled) {
    if (chat.runKind === 'build' && isProgress(last)) {
      // 接着搭：上次做完的步骤留在那条进度消息上，这次的步骤并进去
      list = [...list.slice(0, -1), { ...last, steps: mergeSteps(last.steps, chat.steps), live: true }]
    } else {
      list = [...list, { id: LIVE_ID, role: 'assistant', text: chat.streamText, cards: [], steps: chat.steps, created_at: liveAt, live: true }]
    }
  } else if (!chat.busy && state.phase === 'building') {
    if (isProgress(last)) list = [...list.slice(0, -1), { ...last, resume: true }]
    else list = [...list, { id: RESUME_ID, role: 'assistant', text: '', cards: [], created_at: liveAt, resume: true }]
  }
  return list
}

function convertMessage(m: UiMessage): ThreadMessageLike {
  return {
    id: String(m.id),
    role: m.role,
    content: [{ type: 'text', text: m.text }],
    createdAt: new Date(m.created_at),
    ...(m.role === 'assistant' ? { status: m.live ? { type: 'running' as const } : { type: 'complete' as const, reason: 'stop' as const } } : {}),
    // 原始消息带在 custom 里：卡片、步骤、附件、建议这些它不认得的东西，由我们自己的组件从这里读
    metadata: { custom: { raw: m } },
  }
}

const textOf = (message: AppendMessage) =>
  message.content
    .map((part) => (part.type === 'text' ? part.text : ''))
    .join('\n')
    .trim()
    .slice(0, MAX_TEXT)

interface AssistantUi {
  chat: ThreadChatController
  phase: AssistantPhase
  /** 输入框里已经选好、还没发出去的图 */
  attachments: AssetRef[]
  setAttachments: (next: AssetRef[]) => void
  /** 团队在搭建中（或搭到一半）：这时不能发消息 */
  building: boolean
}

const UiContext = createContext<AssistantUi | null>(null)

export function useAssistantUi(): AssistantUi {
  const ctx = useContext(UiContext)
  if (!ctx) throw new Error('useAssistantUi 要在 AssistantRuntime 里使用')
  return ctx
}

export function AssistantRuntime({ chat, children }: { chat: ThreadChatController; children: ReactNode }) {
  const state = chat.state
  const phase = state?.phase ?? 'interview'
  const ready = phase === 'ready'
  const building = phase === 'building' || chat.runKind === 'build'
  const [attachments, setAttachments] = useState<AssetRef[]>([])
  const attachmentsRef = useRef(attachments)
  attachmentsRef.current = attachments
  const chatRef = useRef(chat)
  chatRef.current = chat

  // 正在输出的那条消息的时间：一轮里保持不变，免得每来几个字就变一次
  const liveAt = useMemo(() => new Date().toISOString(), [chat.busy]) // eslint-disable-line react-hooks/exhaustive-deps
  const messages = useMemo(
    () => uiMessages(chat, liveAt),
    // 只列出会影响显示的几项；chat 对象本身每次渲染都是新的
    [chat.state, chat.busy, chat.settled, chat.runKind, chat.streamText, chat.steps, chat.isMain, liveAt], // eslint-disable-line react-hooks/exhaustive-deps
  )
  const messagesRef = useRef(messages)
  messagesRef.current = messages

  // 服务端拒绝回退（要丢掉的消息里有已经生效的修改）：用轻提示说明，不占着对话区
  useEffect(() => {
    if (chat.streamError?.code === 'cannot_rewind') {
      toast.error(chat.streamError.message || REWIND_TEXT)
      chat.dismissError()
    }
  }, [chat.streamError]) // eslint-disable-line react-hooks/exhaustive-deps

  const onNew = useCallback(async (message: AppendMessage) => {
    const text = textOf(message)
    if (!text) throw new MessageNotSentError('没有要发的内容')
    const picked = attachmentsRef.current
    setAttachments([])
    const ok = await chatRef.current.send(text, picked)
    if (!ok) {
      // 没发出去：图放回去；抛这个错之后 assistant-ui 会把文字放回输入框
      setAttachments(picked)
      throw new MessageNotSentError('发送失败')
    }
  }, [])

  const onEdit = useCallback(async (message: AppendMessage) => {
    const text = textOf(message)
    const list = messagesRef.current
    let index = message.sourceId ? list.findIndex((m) => String(m.id) === message.sourceId) : -1
    if (index < 0) index = message.parentId ? list.findIndex((m) => String(m.id) === message.parentId) + 1 : 0
    const target = list[index]
    if (!text || !target || target.role !== 'user') throw new MessageNotSentError('没有找到要改的那句话')
    // 没改字就当没点过
    if (text === target.text) return
    const blocked = list.slice(index + 1).map(rewindReason).find(Boolean)
    if (blocked) {
      toast.error(blocked)
      throw new MessageNotSentError(blocked)
    }
    await chatRef.current.edit(target.id, text)
  }, [])

  const onReload = useCallback(async () => {
    const list = messagesRef.current
    const last = list[list.length - 1]
    const blocked = last ? rewindReason(last) : null
    if (blocked) {
      toast.error(blocked)
      return
    }
    await chatRef.current.regenerate()
  }, [])

  const onCancel = useCallback(async () => {
    chatRef.current.stop()
  }, [])

  const runtime = useExternalStoreRuntime<UiMessage>({
    messages,
    convertMessage,
    isRunning: chat.busy,
    isLoading: chat.loading,
    // 搭建期间整个输入区停用（不能输入、不能发）
    isDisabled: building,
    onNew,
    onCancel,
    // 按契约，访谈、定位卡、搭建阶段不提供重新回答和编辑
    onEdit: ready ? onEdit : undefined,
    onReload: ready ? onReload : undefined,
  })

  const ui = useMemo<AssistantUi>(() => ({ chat, phase, attachments, setAttachments, building }), [chat, phase, attachments, building])

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <UiContext.Provider value={ui}>{children}</UiContext.Provider>
    </AssistantRuntimeProvider>
  )
}
