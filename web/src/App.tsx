import { lazy, Suspense, useEffect } from 'react'
import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'

import { PublicFrame, SheetOutlet, WorkbenchLayout } from '@/components/shell/AppShell'
import { VersionBanner } from '@/components/shell/Banners'
import { PageBoundary } from '@/components/shell/ErrorBoundary'
import { PageLoading, Toaster } from '@/components/ui/feedback'
import { RequireAuth, useAuth } from '@/lib/auth'

// 公开页与认证页
const Landing = lazy(() => import('@/pages/sky/Landing'))
const Industry = lazy(() => import('@/pages/sky/Industry'))
// 登录和注册共用一个外框（一整屏天空 + 磨砂面板），来回切换时外框不重建
const AuthShell = lazy(() => import('@/pages/auth/AuthLayout').then((m) => ({ default: m.AuthShell })))
const Login = lazy(() => import('@/pages/auth/Login'))
const Register = lazy(() => import('@/pages/auth/Register'))
const Agreement = lazy(() => import('@/pages/auth/Agreement'))

// 商家控制台核心工作区
const Assistant = lazy(() => import('@/pages/Assistant'))
const Overview = lazy(() => import('@/pages/Overview'))
const Team = lazy(() => import('@/pages/Team'))
const Content = lazy(() => import('@/pages/Content'))
const Studio = lazy(() => import('@/pages/studio/Studio'))
const Assets = lazy(() => import('@/pages/Assets'))
const Customers = lazy(() => import('@/pages/Customers'))
const Accounts = lazy(() => import('@/pages/Accounts'))
const Blacklist = lazy(() => import('@/pages/Blacklist'))
const Plan = lazy(() => import('@/pages/Plan'))
const Settings = lazy(() => import('@/pages/Settings'))

// 支付、订单、钱包、邀请、消息与账号安全
const Cashier = lazy(() => import('@/pages/pay/Cashier'))
const MockPay = lazy(() => import('@/pages/pay/MockPay'))
const Orders = lazy(() => import('@/pages/orders/Orders'))
const OrderDetail = lazy(() => import('@/pages/orders/OrderDetail'))
const Wallet = lazy(() => import('@/pages/wallet/Wallet'))
const Recharge = lazy(() => import('@/pages/wallet/Recharge'))
const Redeem = lazy(() => import('@/pages/wallet/Redeem'))
const Agent = lazy(() => import('@/pages/agent/Agent'))
const Messages = lazy(() => import('@/pages/me/Messages'))
const Devices = lazy(() => import('@/pages/me/Devices'))
const Security = lazy(() => import('@/pages/me/Security'))
const Help = lazy(() => import('@/pages/me/Help'))
const NotFound = lazy(() => import('@/pages/NotFound'))
function ScrollTop() {
  const { pathname } = useLocation()
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [pathname])
  return null
}

/**
 * 统一入口壳：
 * - 未登录访问 `/` 时直接展示产品落地页（Landing）；
 * - 未登录访问 `/help` 时展示独立公开版帮助页；
 * - 已登录时保持 WorkbenchLayout 持久挂载，页面切换不闪屏；
 * - 未登录访问其余受保护路径时由 RequireAuth 跳转 `/login?next=...`。
 */
function WorkspaceShellGate() {
  const { user, loading } = useAuth()
  const { pathname } = useLocation()
  if (loading) return <PageLoading />
  if (!user && pathname === '/') return <Landing />
  if (!user && pathname === '/help') {
    return (
      <PublicFrame>
        <Outlet />
      </PublicFrame>
    )
  }
  return (
    <RequireAuth>
      <WorkbenchLayout />
    </RequireAuth>
  )
}

export function App() {
  return (
    <>
      <ScrollTop />
      <PageBoundary>
        <Suspense fallback={<PageLoading />}>
          <Routes>
            {/* 公开与认证 */}
            <Route path="/welcome" element={<Landing />} />
            <Route path="/for/:key" element={<Industry />} />
            <Route element={<AuthShell />}>
              <Route path="/login" element={<Login />} />
              <Route path="/register" element={<Register />} />
            </Route>
            <Route path="/agreement/:kind" element={<Agreement />} />

            {/* 工作台主路由 */}
            <Route element={<WorkspaceShellGate />}>
              {/* 助手页和生成工作台占满内容区、自己管布局，不进统一的页面容器（契约第 25.1 节） */}
              <Route path="/" element={<Assistant />} />
              <Route path="/content/studio" element={<Studio />} />
              <Route element={<SheetOutlet />}>
                <Route path="/overview" element={<Overview />} />
                <Route path="/team" element={<Team />} />
                <Route path="/content" element={<Content />} />
                <Route path="/assets" element={<Assets />} />
                <Route path="/leads" element={<Customers />} />
                <Route path="/leads/blacklist" element={<Blacklist />} />
                <Route path="/accounts" element={<Accounts />} />
                <Route path="/plan" element={<Plan />} />
                <Route path="/settings" element={<Settings />} />
                <Route path="/orders" element={<Orders />} />
                <Route path="/orders/:no" element={<OrderDetail />} />
                <Route path="/pay/mock/:no" element={<MockPay />} />
                <Route path="/pay/:no" element={<Cashier />} />
                <Route path="/wallet" element={<Wallet />} />
                <Route path="/wallet/recharge" element={<Recharge />} />
                <Route path="/redeem" element={<Redeem />} />
                <Route path="/agent" element={<Agent />} />
                <Route path="/messages" element={<Messages />} />
                <Route path="/me/devices" element={<Devices />} />
                <Route path="/me/security" element={<Security />} />
                <Route path="/help" element={<Help />} />
              </Route>

              <Route path="/assistant" element={<Navigate to="/" replace />} />
              <Route path="/review" element={<Navigate to="/leads?tab=drafts" replace />} />
              <Route path="/actions" element={<Navigate to="/leads?tab=sent" replace />} />
              <Route path="/runners" element={<Navigate to="/accounts?tab=runners" replace />} />
              <Route path="/blacklist" element={<Navigate to="/leads/blacklist" replace />} />
              <Route path="/campaigns/*" element={<Navigate to="/team?role=engager" replace />} />
              <Route path="/products/*" element={<Navigate to="/team?role=engager" replace />} />

              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </Suspense>
      </PageBoundary>
      <Toaster />
      <VersionBanner />
    </>
  )
}
