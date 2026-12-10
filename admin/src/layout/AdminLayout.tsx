import {
  AimOutlined, ApiOutlined, ApartmentOutlined, AppstoreOutlined, AuditOutlined, BankOutlined, BarChartOutlined,
  ControlOutlined, CreditCardOutlined, DashboardOutlined, DesktopOutlined, ExportOutlined, FunnelPlotOutlined, KeyOutlined,
  LogoutOutlined, MenuFoldOutlined, MenuUnfoldOutlined, MoonOutlined, ReconciliationOutlined, ScheduleOutlined,
  SettingOutlined, ShoppingCartOutlined, SunOutlined, TeamOutlined, ThunderboltOutlined, UserOutlined, WalletOutlined,
} from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Avatar, Badge, Button, Drawer, Dropdown, Grid, Layout, Menu, Space, Tag, Tooltip, Typography, theme, type MenuProps } from 'antd'
import { Suspense, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import { Loading } from '@/App'
import { api } from '@/lib/api'
import { useAuth, useIsAdmin } from '@/lib/auth'
import { useDashboard } from '@/lib/dashboard'
import { useThemeMode } from '@/lib/theme'
import { ROLE, type Role } from '@/lib/types'

const { Header, Sider, Content } = Layout

interface Item { path: string; label: string; icon: ReactNode; admin?: boolean; badge?: 'orders' | 'withdrawals' }
const GROUPS: { label: string; items: Item[] }[] = [
  { label: '概览', items: [
    { path: '/', label: '看板', icon: <DashboardOutlined /> },
    { path: '/growth', label: '获客转化', icon: <FunnelPlotOutlined />, admin: true },
  ] },
  { label: '客户', items: [
    { path: '/users', label: '用户', icon: <TeamOutlined /> },
    { path: '/workspaces', label: '工作区', icon: <ApartmentOutlined /> },
    { path: '/platform-accounts', label: '平台账号', icon: <AppstoreOutlined /> },
  ] },
  { label: '交易', items: [
    { path: '/orders', label: '订单', icon: <ShoppingCartOutlined />, badge: 'orders' },
    { path: '/merchants', label: '收款商户', icon: <BankOutlined />, admin: true },
    { path: '/cardkeys', label: '卡密', icon: <KeyOutlined />, admin: true },
    { path: '/withdrawals', label: '提现', icon: <WalletOutlined />, admin: true, badge: 'withdrawals' },
    { path: '/reports', label: '报表', icon: <ReconciliationOutlined />, admin: true },
  ] },
  { label: '运营配置', items: [
    { path: '/catalog', label: '套餐', icon: <CreditCardOutlined />, admin: true },
    { path: '/settings', label: '站点设置', icon: <SettingOutlined />, admin: true },
    { path: '/llm', label: 'AI 服务', icon: <ApiOutlined />, admin: true },
    { path: '/media', label: '媒体生成', icon: <ThunderboltOutlined />, admin: true },
    { path: '/generations', label: '生成任务', icon: <ScheduleOutlined />, admin: true },
    { path: '/ai-usage', label: 'AI 用量', icon: <BarChartOutlined />, admin: true },
  ] },
  { label: '执行', items: [
    { path: '/runners', label: '执行端', icon: <DesktopOutlined />, admin: true },
    { path: '/jobs', label: '任务队列', icon: <ScheduleOutlined /> },
    { path: '/selectors', label: '选择器配置', icon: <ControlOutlined />, admin: true },
  ] },
  { label: '审计', items: [
    { path: '/audit', label: '审计', icon: <AuditOutlined />, admin: true },
  ] },
]

export { AimOutlined }

export function AdminLayout() {
  const { user, logout } = useAuth()
  const isAdmin = useIsAdmin()
  const { dark, toggle } = useThemeMode()
  const screens = Grid.useBreakpoint()
  const mobile = !screens.lg
  const [collapsed, setCollapsed] = useState(false)
  const [drawer, setDrawer] = useState(false)
  const nav = useNavigate()
  const loc = useLocation()
  const { token } = theme.useToken()

  const site = useQuery({
    queryKey: ['site'],
    queryFn: () => api.get<{ brand: { name: string; logo_text?: string } }>('/site'),
    staleTime: 300_000,
  })
  const dash = useDashboard(60_000)
  const counts = {
    orders: (dash.data?.todo?.transfers ?? 0) + (dash.data?.todo?.mismatch ?? 0),
    withdrawals: isAdmin ? dash.data?.todo?.withdrawals ?? 0 : 0,
  }

  const groups = GROUPS.map((g) => ({ ...g, items: g.items.filter((i) => isAdmin || !i.admin) })).filter((g) => g.items.length)
  const all = groups.flatMap((g) => g.items)
  const current = all.find((i) => i.path !== '/' && loc.pathname.startsWith(i.path)) ?? all[0]

  const menuItems: MenuProps['items'] = useMemo(() => groups.map((g) => ({
    type: 'group' as const,
    label: collapsed && !mobile ? null : g.label,
    children: g.items.map((i) => ({
      key: i.path,
      icon: i.icon,
      label: i.badge && counts[i.badge] ? <Space style={{ width: '100%', justifyContent: 'space-between' }}>{i.label}<Badge count={counts[i.badge]} size="small" /></Space> : i.label,
    })),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [isAdmin, collapsed, mobile, counts.orders, counts.withdrawals])

  const brand = site.data?.brand?.name || '脉客星球'
  const logoText = (site.data?.brand?.logo_text || brand || '脉').slice(0, 2)
  useEffect(() => {
    document.title = `${brand} · 管理后台`
  }, [brand])
  const logo = (small: boolean) => (
    <div style={{ height: 56, display: 'flex', alignItems: 'center', gap: 10, padding: small ? '0 24px' : '0 20px', color: '#fff', overflow: 'hidden', whiteSpace: 'nowrap' }}>
      <span style={{ minWidth: 30, height: 30, paddingInline: 4, borderRadius: 8, background: token.colorPrimary, display: 'grid', placeItems: 'center', fontWeight: 700, fontSize: 13, flexShrink: 0 }}>{logoText}</span>
      {!small && <span style={{ fontWeight: 600, fontSize: 15 }}>{brand} · 后台</span>}
    </div>
  )
  const menu = (
    <Menu theme="dark" mode="inline" selectedKeys={[current.path]} items={menuItems} style={{ borderInlineEnd: 0, background: 'transparent' }}
      onClick={({ key }) => { nav(key); setDrawer(false) }} />
  )

  const userMenu: MenuProps = {
    items: [
      { key: 'who', disabled: true, label: <span>{user?.phone ?? user?.username} · {ROLE[user?.role as Role]}</span> },
      { type: 'divider' },
      { key: 'site', icon: <ExportOutlined />, label: <a href="/" target="_blank" rel="noreferrer">打开商家控制台</a> },
      { key: 'logout', icon: <LogoutOutlined />, danger: true, label: '退出登录', onClick: () => { void logout().then(() => nav('/login', { replace: true })) } },
    ],
  }

  return (
    <Layout style={{ minHeight: '100vh' }}>
      {mobile ? (
        <Drawer placement="left" open={drawer} onClose={() => setDrawer(false)} size={240} closable={false}
          styles={{ body: { padding: 0, background: dark ? '#141414' : '#1f2937' } }}>
          {logo(false)}
          {menu}
        </Drawer>
      ) : (
        <Sider collapsible collapsed={collapsed} onCollapse={setCollapsed} trigger={null} width={224}
          style={{ position: 'sticky', top: 0, height: '100vh', overflow: 'auto' }}>
          {logo(collapsed)}
          {menu}
        </Sider>
      )}
      <Layout>
        <Header style={{ position: 'sticky', top: 0, zIndex: 10, display: 'flex', alignItems: 'center', gap: 12, borderBottom: `1px solid ${token.colorBorderSecondary}` }}>
          <Button type="text" aria-label="展开或收起菜单"
            icon={mobile || collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={() => (mobile ? setDrawer(true) : setCollapsed(!collapsed))} />
          <Typography.Title level={5} style={{ margin: 0, flex: 1, minWidth: 0 }} ellipsis>{current.label}</Typography.Title>
          {!isAdmin && <Tag>客服模式</Tag>}
          <Tooltip title={dark ? '切换到浅色' : '切换到深色'}>
            <Button type="text" aria-label="切换主题" icon={dark ? <SunOutlined /> : <MoonOutlined />} onClick={toggle} />
          </Tooltip>
          <Dropdown menu={userMenu} placement="bottomRight" trigger={['click']}>
            <Button type="text" style={{ paddingInline: 4 }}>
              <Space size={6}>
                <Avatar size="small" icon={<UserOutlined />} style={{ background: token.colorPrimary }} />
                {!mobile && <span>{user?.nickname || user?.phone || '管理员'}</span>}
              </Space>
            </Button>
          </Dropdown>
        </Header>
        <Content style={{ padding: mobile ? 12 : 24, minWidth: 0 }}>
          <Suspense fallback={<Loading />}>
            <Outlet />
          </Suspense>
        </Content>
      </Layout>
    </Layout>
  )
}
