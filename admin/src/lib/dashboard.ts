/**
 * 看板数据请求（契约第 12.4 节确定结构）。
 */
import { useQuery } from '@tanstack/react-query'

import { api } from './api'

export interface DashboardTrendItem {
  day: string
  new_users: number
  paid_cents: number
  sent: number
}

export interface DashboardData {
  today: {
    new_users: number
    paid_cents: number
    refund_cents: number
    orders: number
    sent: number
  }
  users: number
  workspaces_active: number
  runners_online: number
  ai_units_month: number
  todo: {
    transfers: number
    withdrawals: number
    mismatch: number
    refunds_pending: number
  }
  jobs: {
    job: string
    ok: boolean
    at: string | null
  }[]
  trend: DashboardTrendItem[]
}

export function useDashboard(refetchInterval?: number) {
  return useQuery({
    queryKey: ['admin', '/dashboard', {}],
    queryFn: () => api.get<DashboardData>('/admin/dashboard'),
    refetchInterval,
  })
}
