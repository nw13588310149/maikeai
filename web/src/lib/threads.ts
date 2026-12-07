/**
 * 助手的多个对话：列表、新建、改名、删除（契约第 25.2 节）。
 * 某一条对话里的消息和流式回复仍然在 lib/chat.ts。
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, ApiError, getToken } from './api'
import type { AssistantState, Thread } from './studio'

export const THREAD_TITLE_MAX = 30
/** 每个工作区最多几条对话（超出返回 thread_limit） */
export const THREAD_LIMIT = 50

export const threadKeys = {
  list: ['assistant', 'threads'] as const,
  one: (id: number) => ['assistant', 'threads', id] as const,
}

/** 对话列表：主对话排第一，其余按 updated_at 倒序（顺序由接口保证）。 */
export function useThreads(enabled = true) {
  return useQuery({
    queryKey: threadKeys.list,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Thread[]>('/assistant/threads'),
    staleTime: 5_000,
    // 接口明确拒绝（比如真实后端还没有这个接口，返回 404）时不反复重试，界面直接按「还没开放」显示；断网之类的再试两次
    retry: (count, err) => !(err instanceof ApiError && err.status > 0) && count < 2,
  })
}

/** 新建一条对话，返回它的 AssistantState（session_id 即对话 id）。团队没搭好时接口返回 409 team_not_ready。 */
export function useCreateThread() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { title?: string } = {}) => api.post<AssistantState>('/assistant/threads', body),
    onSuccess: (state) => {
      qc.setQueryData(threadKeys.one(state.session_id), state)
      void qc.invalidateQueries({ queryKey: threadKeys.list })
    },
  })
}

/** 改名（1–30 字）。 */
export function useRenameThread() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, title }: { id: number; title: string }) => api.put<Thread>(`/assistant/threads/${id}`, { title }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: threadKeys.list })
    },
  })
}

/** 删除一条对话。主对话不能删（接口返回 main_thread）。 */
export function useDeleteThread() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.del<{ ok: boolean }>(`/assistant/threads/${id}`),
    onSuccess: (_data, id) => {
      qc.removeQueries({ queryKey: threadKeys.one(id) })
      void qc.invalidateQueries({ queryKey: threadKeys.list })
    },
  })
}
