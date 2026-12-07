import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Result, Spin } from 'antd'
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'

import { api, ApiError, getToken, onAuthError, setToken } from './api'
import { notify } from './feedback'
import type { Me } from './types'

interface AuthCtx {
  user: Me | null
  loading: boolean
  error: unknown
  login: (token: string, user: Me) => void
  logout: () => Promise<void>
  refresh: () => void
}

const Ctx = createContext<AuthCtx>(null as unknown as AuthCtx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const me = useQuery({
    queryKey: ['me'],
    queryFn: () => api.get<Me>('/me'),
    enabled: !!getToken(),
    staleTime: 60_000,
    retry: (n, e) => !(e instanceof ApiError && e.status === 401) && n < 2,
  })

  useEffect(() => onAuthError(({ code }) => {
    setToken(null)
    qc.clear()
    notify.warning(code === 'session_kicked' ? '账号已在其他设备登录，请重新登录' : '登录已失效，请重新登录')
  }), [qc])

  const login = useCallback((token: string, user: Me) => {
    setToken(token)
    qc.setQueryData(['me'], user)
  }, [qc])

  const logout = useCallback(async () => {
    try { await api.post('/auth/logout') } catch { /* 本地无论如何都退出 */ }
    setToken(null)
    qc.clear()
  }, [qc])

  const value = useMemo<AuthCtx>(() => ({
    user: getToken() ? (me.data ?? null) : null,
    loading: !!getToken() && me.isLoading,
    error: getToken() && !me.data ? me.error : null,
    login,
    logout,
    refresh: () => { void me.refetch() },
  }), [me, login, logout])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useAuth = () => useContext(Ctx)
export const useIsAdmin = () => useAuth().user?.role === 'admin'

/** 只有客服和管理员能进后台；普通商家账号即使登录成功也拦在外面 */
export function RequireStaff({ children }: { children: ReactNode }) {
  const { user, loading, error, refresh, logout } = useAuth()
  const loc = useLocation()
  if (loading) return <div style={{ display: 'grid', placeItems: 'center', height: '100vh' }}><Spin size="large" /></div>
  if (error) return <Result status="error" title="无法连接服务器" subTitle={(error as Error).message} extra={<Button type="primary" onClick={refresh}>重试</Button>} />
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />
  if (user.role === 'user') {
    return <Result status="403" title="没有后台权限" subTitle="这个账号是普通商家账号，请使用管理员或客服账号登录。"
      extra={<Button type="primary" onClick={() => void logout()}>换个账号</Button>} />
  }
  return <>{children}</>
}

export function RequireAdmin({ children }: { children: ReactNode }) {
  return useIsAdmin() ? <>{children}</> : <Result status="403" title="仅管理员可见" subTitle="客服账号不能访问此页面。" />
}
