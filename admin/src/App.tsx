import { Spin } from 'antd'
import { lazy, Suspense, type ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'

import { AdminLayout } from './layout/AdminLayout'
import { RequireAdmin, RequireStaff } from './lib/auth'

const Login = lazy(() => import('./pages/Login'))
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Growth = lazy(() => import('./pages/Growth'))
const Users = lazy(() => import('./pages/Users'))
const Workspaces = lazy(() => import('./pages/Workspaces'))
const PlatformAccounts = lazy(() => import('./pages/PlatformAccounts'))
const Orders = lazy(() => import('./pages/Orders'))
const Merchants = lazy(() => import('./pages/Merchants'))
const CardKeys = lazy(() => import('./pages/CardKeys'))
const Withdrawals = lazy(() => import('./pages/Withdrawals'))
const Reports = lazy(() => import('./pages/Reports'))
const Catalog = lazy(() => import('./pages/Catalog'))
const Settings = lazy(() => import('./pages/Settings'))
const Llm = lazy(() => import('./pages/Llm'))
const Media = lazy(() => import('./pages/Media'))
const Generations = lazy(() => import('./pages/Generations'))
const AiUsage = lazy(() => import('./pages/AiUsage'))
const Runners = lazy(() => import('./pages/Runners'))
const Jobs = lazy(() => import('./pages/Jobs'))
const Selectors = lazy(() => import('./pages/Selectors'))
const Audit = lazy(() => import('./pages/Audit'))

export const Loading = () => <div style={{ display: 'grid', placeItems: 'center', minHeight: 320 }}><Spin /></div>

const admin = (el: ReactNode) => <RequireAdmin>{el}</RequireAdmin>

export function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route element={<RequireStaff><AdminLayout /></RequireStaff>}>
          <Route index element={<Dashboard />} />
          <Route path="growth" element={admin(<Growth />)} />
          <Route path="users" element={<Users />} />
          <Route path="workspaces" element={<Workspaces />} />
          <Route path="platform-accounts" element={<PlatformAccounts />} />
          <Route path="orders" element={<Orders />} />
          <Route path="merchants" element={admin(<Merchants />)} />
          <Route path="cardkeys" element={admin(<CardKeys />)} />
          <Route path="withdrawals" element={admin(<Withdrawals />)} />
          <Route path="reports" element={admin(<Reports />)} />
          <Route path="catalog" element={admin(<Catalog />)} />
          <Route path="settings" element={admin(<Settings />)} />
          <Route path="llm" element={admin(<Llm />)} />
          <Route path="media" element={admin(<Media />)} />
          <Route path="generations" element={admin(<Generations />)} />
          <Route path="ai-usage" element={admin(<AiUsage />)} />
          <Route path="runners" element={admin(<Runners />)} />
          <Route path="jobs" element={<Jobs />} />
          <Route path="selectors" element={admin(<Selectors />)} />
          <Route path="audit" element={admin(<Audit />)} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  )
}
