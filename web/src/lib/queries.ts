import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { toast } from '@/components/ui/feedback'

import { api, ApiError, getToken } from './api'
import { translateErrorCode } from './labels'
import type {
  Account,
  AccountDetail,
  BlacklistEntry,
  Campaign,
  Lead,
  LeadDetail,
  LeadPipeline,
  OutreachAction,
  Overview,
  Paged,
  Plan,
  PlatformInfo,
  Product,
  Runner,
  RunnerDownload,
  UsageSummary,
  Workspace,
} from './types'

export const keys = {
  workspace: ['workspace'] as const,
  platforms: ['platforms'] as const,
  overview: ['overview'] as const,
  usage: ['usage'] as const,
  runners: ['runners'] as const,
  runnerDownload: ['runner-download'] as const,
  accounts: ['accounts'] as const,
  account: (id: number) => ['accounts', id] as const,
  products: ['products'] as const,
  product: (id: number) => ['products', id] as const,
  campaigns: ['campaigns'] as const,
  campaign: (id: number) => ['campaigns', id] as const,
  leads: ['leads'] as const,
  lead: (id: number) => ['leads', id] as const,
  actions: ['actions'] as const,
  reviewCount: ['actions', 'draft-count'] as const,
  blacklist: ['blacklist'] as const,
  plans: ['plans'] as const,
  wallet: ['wallet'] as const,
  orders: ['orders'] as const,
  messages: ['messages'] as const,
  unread: ['unread'] as const,
}

export function showApiError(err: unknown) {
  if (err instanceof ApiError) {
    toast.error(err.message || translateErrorCode(err.code))
  } else {
    toast.error((err as Error)?.message || '操作失败，请稍后重试')
  }
}

export function useWorkspace(enabled = true) {
  return useQuery({
    queryKey: keys.workspace,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Workspace>('/workspace'),
    staleTime: 15_000,
  })
}

export function usePlatforms() {
  return useQuery({
    queryKey: keys.platforms,
    enabled: !!getToken(),
    queryFn: () => api.get<PlatformInfo[]>('/platforms'),
    staleTime: 5 * 60_000,
  })
}

export function useOverview() {
  return useQuery({
    queryKey: keys.overview,
    enabled: !!getToken(),
    queryFn: () => api.get<Overview>('/overview'),
    refetchInterval: 15_000,
  })
}

export function useUsage() {
  return useQuery({
    queryKey: keys.usage,
    enabled: !!getToken(),
    queryFn: () => api.get<UsageSummary>('/usage'),
    staleTime: 30_000,
  })
}

export function useRunners(polling = false) {
  return useQuery({
    queryKey: keys.runners,
    enabled: !!getToken(),
    queryFn: () => api.get<Runner[]>('/runners'),
    refetchInterval: polling ? 3_000 : 15_000,
  })
}

export function useRunnerDownload() {
  return useQuery({
    queryKey: keys.runnerDownload,
    enabled: !!getToken(),
    queryFn: () => api.get<RunnerDownload>('/runners/download'),
    staleTime: 5 * 60_000,
  })
}

export function useAccounts() {
  return useQuery({
    queryKey: keys.accounts,
    enabled: !!getToken(),
    queryFn: () => api.get<Account[]>('/accounts'),
    staleTime: 0,
    refetchOnWindowFocus: 'always',
    refetchInterval: (q) => (q.state.data?.some((a) => a.state === 'login_pending' || !!a.current_job?.verify) ? 1_200 : 15_000),
  })
}

export function useAccountPolling(id: number | null, expectedJobId?: number | null) {
  return useQuery({
    queryKey: id ? keys.account(id) : ['accounts', 'none'],
    enabled: !!id && !!getToken(),
    queryFn: () => api.get<AccountDetail>(`/accounts/${id}`),
    staleTime: 0,
    refetchOnWindowFocus: 'always',
    refetchOnReconnect: 'always',
    refetchInterval: (q) => {
      const data = q.state.data
      if (expectedJobId && data?.login?.job_id !== expectedJobId) return 800
      const st = data?.state
      const jobSt = data?.login?.status
      const stage = data?.login?.stage
      if (st === 'login_pending' || jobSt === 'queued' || jobSt === 'leased') {
        return stage === 'scanned' || stage === 'opening' ? 800 : 1_000
      }
      return false
    },
  })
}

export function useProducts() {
  return useQuery({
    queryKey: keys.products,
    enabled: !!getToken(),
    queryFn: () => api.get<Product[]>('/products'),
    staleTime: 15_000,
  })
}

export function useProduct(id: number | null) {
  return useQuery({
    queryKey: id ? keys.product(id) : ['products', 'new'],
    enabled: !!id && !!getToken(),
    queryFn: () => api.get<Product>(`/products/${id}`),
  })
}

export function useCampaigns() {
  return useQuery({
    queryKey: keys.campaigns,
    enabled: !!getToken(),
    queryFn: () => api.get<Campaign[]>('/campaigns'),
    refetchInterval: 15_000,
  })
}

export function useCampaign(id: number | null) {
  return useQuery({
    queryKey: id ? keys.campaign(id) : ['campaigns', 'new'],
    enabled: !!id && !!getToken(),
    queryFn: () => api.get<Campaign>(`/campaigns/${id}`),
    refetchInterval: 15_000,
  })
}

export interface LeadsQuery {
  campaign_id?: number | ''
  platform?: string
  status?: string
  min_score?: number | ''
  q?: string
  sort?: 'score' | 'time'
  page?: number
  size?: number
  /** 养号互动走到哪一步（契约第 30.2 节）：waiting 或状态名，逗号隔开 */
  nurture_state?: string
  /** 省份，如「浙江」；评论里写城市（杭州）也算这个省 */
  province?: string
  /** 时间筛选预设（today / week / month / year / custom）及起止日期（YYYY-MM-DD） */
  time_range?: string
  date_from?: string
  date_to?: string
}

/** 找客户到互动这一圈各有多少人。旧后端没有这个接口，取不到就不显示。 */
export function useLeadPipeline() {
  return useQuery({
    queryKey: [...keys.leads, 'pipeline'],
    enabled: !!getToken(),
    queryFn: () => api.get<LeadPipeline>('/leads/pipeline'),
    refetchInterval: (q) => (q.state.error ? false : 15_000),
    retry: false,
  })
}

export function useLeads(params: LeadsQuery) {
  return useQuery({
    queryKey: [...keys.leads, params],
    enabled: !!getToken(),
    queryFn: () => api.get<Paged<Lead>>('/leads', params as Record<string, string | number | undefined>),
    refetchInterval: 15_000,
  })
}

export function useLeadDetail(id: number | null) {
  return useQuery({
    queryKey: id ? keys.lead(id) : ['leads', 'none'],
    enabled: !!id && !!getToken(),
    queryFn: () => api.get<LeadDetail>(`/leads/${id}`),
  })
}

export interface ActionsQuery {
  state?: string
  campaign_id?: number | ''
  account_id?: number | ''
  kind?: string
  origin?: string
  page?: number
  size?: number
}

export function useActions(params: ActionsQuery) {
  return useQuery({
    queryKey: [...keys.actions, params],
    enabled: !!getToken(),
    queryFn: () => api.get<Paged<OutreachAction>>('/actions', params as Record<string, string | number | undefined>),
    refetchInterval: 15_000,
  })
}

export function usePendingReviewCount() {
  return useQuery({
    queryKey: keys.reviewCount,
    enabled: !!getToken(),
    queryFn: () => api.get<Paged<OutreachAction>>('/actions', { state: 'draft', page: 1, size: 1 }).then((r) => r.total),
    refetchInterval: 15_000,
  })
}

export function useBlacklist() {
  return useQuery({
    queryKey: keys.blacklist,
    enabled: !!getToken(),
    queryFn: () => api.get<BlacklistEntry[]>('/blacklist'),
  })
}

export function usePlans() {
  return useQuery({
    queryKey: keys.plans,
    queryFn: () => api.get<{ items: Plan[] }>('/plans').then((r) => r.items),
    staleTime: 5 * 60_000,
  })
}

export function useUnread() {
  return useQuery({
    queryKey: keys.unread,
    queryFn: () => api.get<{ unread: number }>('/messages/unread-count').then((r) => r.unread),
    enabled: !!getToken(),
    refetchInterval: 30_000,
  })
}

export function useMutateAction<T = unknown, V = void>(
  fn: (v: V) => Promise<T>,
  opts: { invalidate?: readonly (readonly unknown[])[]; success?: string } = {},
) {
  const qc = useQueryClient()
  return useMutation<T, Error, V>({
    mutationFn: fn,
    onSuccess: () => {
      opts.invalidate?.forEach((key) => {
        void qc.invalidateQueries({ queryKey: [...key] })
      })
      if (opts.success) toast.success(opts.success)
    },
    onError: showApiError,
  })
}
