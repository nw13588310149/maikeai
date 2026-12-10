/** 运营工作台的数据读取（react-query）。 */

import { useQuery } from '@tanstack/react-query'
import { createContext, createElement, useContext, type ReactNode } from 'react'

import { api, getToken } from './api'
import { useAssistantChat, type ChatController } from './chat'
import type {
  Asset,
  AssetUsage,
  Checklist,
  Content,
  ContentCounts,
  ContentStage,
  Profile,
  Publication,
  Report,
  ReportDay,
  Revision,
  Team,
  Topic,
  Workflow,
} from './studio'
import type { Paged } from './types'

export const studioKeys = {
  team: ['team'] as const,
  checklist: ['checklist'] as const,
  workflow: ['workflow'] as const,
  revisions: ['workflow', 'revisions'] as const,
  profile: ['profile'] as const,
  topics: ['topics'] as const,
  contents: ['contents'] as const,
  content: (id: number) => ['contents', 'one', id] as const,
  counts: ['content-counts'] as const,
  publications: ['publications'] as const,
  assets: ['assets'] as const,
  assetUsage: ['assets', 'usage'] as const,
  report: ['report'] as const,
}

const AssistantCtx = createContext<ChatController | null>(null)

/** 助手的对话状态挂在外壳上：切到别的页面时，正在进行的回复和搭建不会中断。 */
export function AssistantProvider({ children }: { children: ReactNode }) {
  const chat = useAssistantChat()
  return createElement(AssistantCtx.Provider, { value: chat }, children)
}

export function useAssistant(): ChatController {
  const ctx = useContext(AssistantCtx)
  if (!ctx) throw new Error('useAssistant 要在 AssistantProvider 里使用')
  return ctx
}

export function useTeam(enabled = true) {
  return useQuery({
    queryKey: studioKeys.team,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Team>('/team'),
    refetchInterval: 15_000,
  })
}

export function useChecklist(enabled = true) {
  return useQuery({
    queryKey: studioKeys.checklist,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Checklist>('/checklist'),
    refetchInterval: 20_000,
  })
}

export function useWorkflow(enabled = true) {
  return useQuery({
    queryKey: studioKeys.workflow,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Workflow>('/workflow'),
    retry: false,
  })
}

export function useRevisions(enabled = true) {
  return useQuery({
    queryKey: studioKeys.revisions,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Paged<Revision>>('/workflow/revisions', { page: 1, size: 20 }),
  })
}

export function useProfile(enabled = true) {
  return useQuery({
    queryKey: studioKeys.profile,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Profile>('/profile'),
    retry: false,
  })
}

export function useTopics(from?: string, to?: string) {
  return useQuery({
    queryKey: [...studioKeys.topics, from ?? '', to ?? ''],
    enabled: !!getToken(),
    queryFn: () => api.get<Topic[]>('/topics', { from, to }),
    staleTime: 15_000,
  })
}

export interface ContentsQuery {
  stage?: ContentStage | ''
  format?: string
  /** 平台代码；`none` 是还没定平台的 */
  platform?: string
  q?: string
  page?: number
  size?: number
}

/** 有内容正在制作时轮询得快一些，界面上能看到真实的进度一步步推进。 */
export function useContents(params: ContentsQuery, enabled = true) {
  return useQuery({
    queryKey: [...studioKeys.contents, params],
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Paged<Content>>('/contents', params as Record<string, string | number | undefined>),
    refetchInterval: (q) => (q.state.data?.items.some((c) => c.status === 'generating') ? 2_500 : 15_000),
  })
}

export function useContentCounts(enabled = true, platform?: string) {
  return useQuery({
    queryKey: platform ? [...studioKeys.counts, platform] : studioKeys.counts,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<ContentCounts>('/contents/counts', platform ? { platform } : undefined),
    refetchInterval: 15_000,
  })
}

/** 内容页的平台分栏：`all` 全部、`none` 还没定平台、其余是平台代码。旧后端没有这个接口，出错时不显示分栏 */
export function useContentPlatforms(enabled = true) {
  return useQuery({
    queryKey: ['content-platforms'],
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Record<string, number>>('/contents/platforms'),
    refetchInterval: 30_000,
    retry: false,
  })
}

export function useContent(id: number | null) {
  return useQuery({
    queryKey: id ? studioKeys.content(id) : ['contents', 'one', 'none'],
    enabled: !!id && !!getToken(),
    queryFn: () => api.get<Content>(`/contents/${id}`),
    refetchInterval: (q) => {
      const data = q.state.data
      if (!data) return false
      if (data.status === 'generating') return 2_000
      if (data.publications.some((p) => p.state === 'queued' || p.state === 'publishing')) return 3_000
      return false
    },
  })
}

export function usePublications(from: string, to: string, enabled = true) {
  return useQuery({
    queryKey: [...studioKeys.publications, from, to],
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Publication[]>('/publications', { from, to }),
    refetchInterval: 15_000,
  })
}

export interface AssetsQuery {
  kind?: string
  source?: string
  q?: string
  /** 带 1 时只返回生成工作台的草稿结果；不带时不返回草稿（契约第 27 节） */
  draft?: 1
  page?: number
  size?: number
}

export function useAssets(params: AssetsQuery, enabled = true) {
  return useQuery({
    queryKey: [...studioKeys.assets, params],
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Paged<Asset>>('/assets', params as Record<string, string | number | undefined>),
    refetchInterval: (q) => (q.state.data?.items.some((a) => a.status === 'processing') ? 3_000 : false),
  })
}

export function useAssetUsage() {
  return useQuery({
    queryKey: studioKeys.assetUsage,
    enabled: !!getToken(),
    queryFn: () => api.get<AssetUsage>('/assets/usage'),
  })
}

export function useReport(day?: string, enabled = true) {
  return useQuery({
    queryKey: [...studioKeys.report, day ?? 'today'],
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Report>('/report', { day }),
    refetchInterval: day ? false : 30_000,
  })
}

export function useReportRecent(days = 7, enabled = true) {
  return useQuery({
    queryKey: [...studioKeys.report, 'recent', days],
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<ReportDay[]>('/report/recent', { days }),
    staleTime: 60_000,
  })
}
