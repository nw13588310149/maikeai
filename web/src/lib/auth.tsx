import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'

import { ErrorState, toast } from '@/components/ui/feedback'

import { api, ApiError, getToken, onAuthError, onSubscriptionError, setToken } from './api'
import type { SiteInfo, User } from './types'

interface AuthCtx {
  user: User | null
  loading: boolean
  /** 有登录凭证但读取账号失败（断网、服务重启），不能当作已退出 */
  error: unknown
  login: (token: string, user: User) => void
  logout: () => Promise<void>
  refresh: () => void
}

const Ctx = createContext<AuthCtx>(null as unknown as AuthCtx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const [token, setTokenState] = useState<string | null>(getToken)

  const me = useQuery({
    queryKey: ['me'],
    queryFn: () => api.get<User>('/me'),
    enabled: !!token,
    staleTime: 30_000,
    retry: (n, e) => !(e instanceof ApiError && e.status === 401) && n < 2,
  })

  useEffect(() => onAuthError(({ code }) => {
    setToken(null)
    setTokenState(null)
    qc.setQueryData(['me'], null)
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== 'site' && q.queryKey[0] !== 'me' })
    if (code === 'session_kicked') toast.error('你的账号已在其他设备登录，请重新登录')
    else toast('登录已失效，请重新登录')
  }), [qc])

  useEffect(() => onSubscriptionError((err) => {
    toast.error(err.message || '当前套餐已到期，请先开通或续费套餐')
    nav('/plan')
  }), [nav])

  const login = useCallback((nextToken: string, user: User) => {
    setToken(nextToken)
    setTokenState(nextToken)
    qc.setQueryData(['me'], user)
  }, [qc])

  const logout = useCallback(async () => {
    try { await api.post('/auth/logout') } catch { /* 无论服务端结果如何，本地都要退出 */ }
    setToken(null)
    setTokenState(null)
    qc.clear()
  }, [qc])

  const value = useMemo<AuthCtx>(() => ({
    user: token ? (me.data ?? null) : null,
    loading: !!token && me.isLoading,
    error: token && !me.data ? me.error : null,
    login,
    logout,
    refresh: () => { void me.refetch() },
  }), [token, me.data, me.isLoading, me, login, logout])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useAuth = () => useContext(Ctx)

export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading, error, refresh } = useAuth()
  const loc = useLocation()
  if (loading) return null
  if (error) return <div className="pt-24"><ErrorState error={error} onRetry={refresh} /></div>
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />
  return <>{children}</>
}

export function useSite() {
  return useQuery({ queryKey: ['site'], queryFn: () => api.get<SiteInfo>('/site'), staleTime: 5 * 60_000 })
}
