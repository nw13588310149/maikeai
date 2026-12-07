import * as Popover from '@radix-ui/react-popover'
import {
  Bell,
  ChevronLeft,
  ChevronRight,
  ChevronsUpDown,
  CreditCard,
  Ellipsis,
  Gift,
  HelpCircle,
  Images,
  LayoutDashboard,
  LayoutList,
  LogOut,
  MessageSquareText,
  MonitorSmartphone,
  ReceiptText,
  Settings,
  Shield,
  Smartphone,
  UserRoundSearch,
  UsersRound,
  Wallet,
} from 'lucide-react'
import { useEffect, useState, type ComponentType, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'

import { BrandMark } from '@/components/brand/BrandMark'
import { AnnouncementBar, SubscriptionBar } from '@/components/shell/Banners'
import { VerifyAlert } from '@/components/shell/VerifyAlert'
import { buttonClass } from '@/components/ui/button'
import { Avatar } from '@/components/ui/data'
import { Sheet } from '@/components/ui/overlay'
import { useAuth, useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { useAccounts, usePendingReviewCount, useUnread, useWorkspace } from '@/lib/queries'
import { AssistantProvider, useContentCounts } from '@/lib/studioQueries'

type BadgeKey = 'content' | 'leads' | 'accounts'

interface NavItem {
  to: string
  label: string
  icon: ComponentType<{ className?: string }>
  end?: boolean
  badgeKey?: BadgeKey
}

/** 七个主入口，顺序固定（契约第 25.1 节）。套餐、订单、设置这些在账号菜单里。 */
const NAV: NavItem[] = [
  { to: '/', label: '助手', icon: MessageSquareText, end: true },
  { to: '/overview', label: '总览', icon: LayoutDashboard },
  { to: '/team', label: '团队', icon: UsersRound },
  { to: '/content', label: '内容', icon: LayoutList, badgeKey: 'content' },
  { to: '/assets', label: '素材', icon: Images },
  { to: '/leads', label: '客户', icon: UserRoundSearch, badgeKey: 'leads' },
  { to: '/accounts', label: '账号', icon: MonitorSmartphone, badgeKey: 'accounts' },
]

/** 手机底栏放得下五个：助手、总览、内容、客户，加一个「更多」。其余三个主入口和账号菜单收在「更多」里。 */
const TAB_PATHS = ['/', '/overview', '/content', '/leads']
const TABS = NAV.filter((item) => TAB_PATHS.includes(item.to))
const MORE_NAV = NAV.filter((item) => !TAB_PATHS.includes(item.to))

/** 这几个页面自己占满内容区、自己管滚动（助手页、生成工作台），外壳给它们一个固定高度的框。 */
const FULL_HEIGHT_PATHS = ['/', '/content/studio']

const MENU: { to: string; label: string; icon: ComponentType<{ className?: string }> }[][] = [
  [
    { to: '/plan', label: '套餐与用量', icon: CreditCard },
    { to: '/orders', label: '订单', icon: ReceiptText },
    { to: '/wallet', label: '钱包', icon: Wallet },
    { to: '/agent', label: '邀请', icon: Gift },
  ],
  [
    { to: '/settings', label: '设置', icon: Settings },
    { to: '/me/security', label: '账号安全', icon: Shield },
    { to: '/me/devices', label: '登录设备', icon: Smartphone },
    { to: '/help', label: '帮助与客服', icon: HelpCircle },
  ],
]

/** 暖橙数字：有东西等你拍板。 */
function TurnBadge({ count, className }: { count: number; className?: string }) {
  if (count <= 0) return null
  return (
    <span
      className={cn(
        'sky-num inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-sun-strong px-1.5 text-[12px] leading-none text-white',
        className,
      )}
      aria-label={`${count} 件事等你处理`}
    >
      {count > 99 ? '99+' : count}
    </span>
  )
}

/** 账号菜单。`variant="card"` 是侧栏底部那张账号卡片，`variant="avatar"` 是手机顶栏的头像。 */
function UserMenu({ variant }: { variant: 'card' | 'avatar' }) {
  const { user, logout } = useAuth()
  const { data: ws } = useWorkspace(!!user)
  const [open, setOpen] = useState(false)
  const loc = useLocation()
  const nav = useNavigate()

  // 每次跳转都收起菜单（同一路径换查询参数也算），否则在 /accounts?tab=runners 上点「账号与脉客助手」菜单不收
  useEffect(() => {
    setOpen(false)
  }, [loc.key])

  if (!user) return null
  const name = user.nickname || user.username || user.phone || '商家'
  const shop = ws?.name || name
  const sub = ws?.subscription
  const planLabel = sub?.active ? sub.plan_name : '套餐未开通'

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      {variant === 'card' ? (
        <Popover.Trigger
          aria-label="账号菜单"
          className="pressable flex w-full items-center gap-2.5 rounded-xl p-2 text-left hover:bg-ground data-[state=open]:bg-ground cursor-pointer"
        >
          <Avatar name={shop} size={36} />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[14px] font-semibold leading-5 text-navy">{shop}</span>
            <span className={cn('block truncate text-[12px] leading-[18px]', sub?.active ? 'text-navy-3' : 'text-sun-deep')}>{planLabel}</span>
          </span>
          <ChevronsUpDown className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
        </Popover.Trigger>
      ) : (
        <Popover.Trigger
          aria-label="账号菜单"
          className="hit flex h-9 w-9 items-center justify-center rounded-full cursor-pointer"
        >
          <Avatar name={shop} size={30} />
        </Popover.Trigger>
      )}
      <Popover.Portal>
        <Popover.Content
          side={variant === 'card' ? 'top' : 'bottom'}
          align={variant === 'card' ? 'start' : 'end'}
          sideOffset={8}
          collisionPadding={8}
          className="z-modal w-[264px] overflow-hidden rounded-2xl bg-white shadow-pop animate-fade-in"
        >
          <div className="bg-brand-wash px-4 py-3">
            <div className="truncate text-[14px] font-semibold text-navy">{shop}</div>
            <div className="mt-0.5 flex items-center justify-between gap-2 text-[12px] text-navy-2">
              <span className="num truncate">{user.phone || user.username || ''}</span>
              <span className={cn('shrink-0', !sub?.active && 'text-sun-deep')}>{planLabel}</span>
            </div>
          </div>
          {MENU.map((group, gi) => (
            <ul key={gi} className={cn('p-1.5', gi > 0 && 'border-t border-mist')}>
              {group.map((item) => {
                const Icon = item.icon
                return (
                  <li key={item.to}>
                    <Link to={item.to} className="flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[14px] text-navy hover:bg-ground">
                      <Icon className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
                      <span>{item.label}</span>
                    </Link>
                  </li>
                )
              })}
            </ul>
          ))}
          <div className="border-t border-mist p-1.5">
            <button
              type="button"
              onClick={async () => {
                await logout()
                nav('/', { replace: true })
              }}
              className="flex h-9 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[14px] text-navy hover:bg-ground cursor-pointer"
            >
              <LogOut className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
              <span>退出登录</span>
            </button>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

/** 手机底栏的「更多」：没放进底栏的三个主入口，加上账号菜单里的那些项。 */
function MoreSheet({ open, onOpenChange, badges }: { open: boolean; onOpenChange: (v: boolean) => void; badges: Record<BadgeKey, number> }) {
  const { logout } = useAuth()
  const nav = useNavigate()
  const loc = useLocation()

  // 点了里面任何一项跳走之后收起来
  useEffect(() => {
    onOpenChange(false)
  }, [loc.key, onOpenChange])

  return (
    <Sheet open={open} onOpenChange={onOpenChange} title="更多">
      <ul className="grid grid-cols-3 gap-2.5">
        {MORE_NAV.map((item) => {
          const Icon = item.icon
          const count = item.badgeKey ? badges[item.badgeKey] : 0
          return (
            <li key={item.to}>
              <NavLink
                to={item.to}
                className={({ isActive }) =>
                  cn(
                    'pressable flex min-h-[84px] flex-col items-center justify-center gap-1.5 rounded-2xl text-[14px]',
                    isActive ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-ground text-navy',
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    <span className="relative">
                      <Icon className={cn('h-6 w-6 stroke-[1.8]', isActive ? 'text-brand' : 'text-navy-2')} aria-hidden />
                      {count > 0 && <TurnBadge count={count} className="absolute -right-3.5 -top-2 h-[18px] min-w-[18px] px-1 text-[11px]" />}
                    </span>
                    <span>{item.label}</span>
                  </>
                )}
              </NavLink>
            </li>
          )
        })}
      </ul>
      {MENU.map((group, gi) => (
        <ul key={gi} className="mt-4 divide-y divide-mist border-t border-mist">
          {group.map((item) => {
            const Icon = item.icon
            return (
              <li key={item.to}>
                <Link to={item.to} className="flex h-12 items-center gap-3 text-[15px] text-navy">
                  <Icon className="h-[18px] w-[18px] shrink-0 text-navy-3" aria-hidden />
                  <span className="min-w-0 flex-1">{item.label}</span>
                  <ChevronRight className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
                </Link>
              </li>
            )
          })}
        </ul>
      ))}
      <div className="mt-4 border-t border-mist">
        <button
          type="button"
          onClick={async () => {
            onOpenChange(false)
            await logout()
            nav('/', { replace: true })
          }}
          className="flex h-12 w-full items-center gap-3 text-left text-[15px] text-navy cursor-pointer"
        >
          <LogOut className="h-[18px] w-[18px] shrink-0 text-navy-3" aria-hidden />
          <span>退出登录</span>
        </button>
      </div>
    </Sheet>
  )
}

const sideLink = (active: boolean) =>
  cn(
    'pressable flex h-11 items-center gap-3 rounded-xl px-3 text-[15px]',
    active ? 'bg-brand-tint font-semibold text-brand-deep' : 'text-navy-2 hover:bg-ground hover:text-navy',
  )

const sideSubLink = (active: boolean) =>
  cn(
    'pressable flex h-10 items-center gap-3 rounded-xl px-3 text-[14px]',
    active ? 'bg-ground font-medium text-navy' : 'text-navy-2 hover:bg-ground hover:text-navy',
  )

/**
 * 商家端外壳：
 * - 宽屏（≥ 1024px）：左边一条白色侧栏，上面是标志和七个入口，下面是 AI 额度、消息、帮助和账号卡片
 * - 窄屏：顶部一条白色细栏（标志、消息、头像），底部五个：助手、总览、内容、客户、更多
 * - 页面直接铺在浅蓝灰的底色上，内容放进白色卡片
 * - 助手页和生成工作台（FULL_HEIGHT_PATHS）拿到的是一个固定高度的框（视口减去顶栏、到期提示和底部导航），
 *   页面根节点写 `flex min-h-0 flex-1 flex-col`，里面自己滚动；其余页面跟着整页滚动
 */
export function WorkbenchLayout() {
  const { user } = useAuth()
  const location = useLocation()
  const { data: site } = useSite()
  const { data: ws } = useWorkspace(!!user)
  const { data: pendingReplies = 0 } = usePendingReviewCount()
  const { data: counts } = useContentCounts(!!user)
  const { data: unread = 0 } = useUnread()
  const { data: accounts } = useAccounts()
  const [moreOpen, setMoreOpen] = useState(false)

  const brandName = site?.brand?.name || '脉客星球'
  const badges: Record<BadgeKey, number> = {
    content: (counts?.review ?? 0) + (counts?.problem ?? 0),
    leads: pendingReplies,
    // 要重新登录、被平台限制的账号都得商家自己处理
    accounts: (accounts ?? []).filter((a) => a.state === 'need_login' || a.state === 'risk_paused').length,
  }
  const path = location.pathname
  const fullHeight = FULL_HEIGHT_PATHS.includes(path)
  const under = (to: string) => path === to || path.startsWith(`${to}/`)
  // 「更多」里的页面打开着时，底栏亮「更多」
  const moreActive = MORE_NAV.some((item) => under(item.to)) || MENU.some((group) => group.some((item) => under(item.to)))
  const moreCount = MORE_NAV.reduce((sum, item) => sum + (item.badgeKey ? badges[item.badgeKey] : 0), 0)
  const sub = ws?.subscription
  const unitsLeft = sub ? Math.max(0, sub.ai_units - sub.ai_used) : 0

  return (
    <AssistantProvider>
      <div className="sky-app min-h-screen">
        {/* 宽屏侧栏 */}
        <aside className="fixed inset-y-0 left-0 z-sticky hidden w-[232px] flex-col border-r border-mist bg-white lg:flex">
          <Link to="/" className="flex h-[68px] shrink-0 items-center gap-2.5 px-5" aria-label={`${brandName} 首页`}>
            <BrandMark size={30} />
            <span className="sky-display text-[20px] leading-none text-navy">{brandName}</span>
          </Link>

          <nav aria-label="主导航" className="flex flex-col gap-1 px-3 pt-1">
            {NAV.map((item) => {
              const Icon = item.icon
              return (
                <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => sideLink(isActive)}>
                  {({ isActive }) => (
                    <>
                      <Icon className={cn('h-5 w-5 shrink-0 stroke-[1.8]', isActive ? 'text-brand' : 'text-navy-3')} aria-hidden />
                      <span className="min-w-0 flex-1">{item.label}</span>
                      {item.badgeKey && <TurnBadge count={badges[item.badgeKey]} />}
                    </>
                  )}
                </NavLink>
              )
            })}
          </nav>

          <div className="mt-auto flex flex-col gap-1 px-3 pb-3">
            {sub && (
              <Link to="/plan" className="pressable mb-1 flex items-center justify-between gap-2 rounded-xl bg-brand-wash px-3 py-2.5 hover:bg-brand-tint">
                <span className="text-[13px] text-navy-2">AI 额度还剩</span>
                <span className="sky-num text-[16px] leading-none text-brand-deep">{unitsLeft.toLocaleString('zh-CN')}</span>
              </Link>
            )}
            <NavLink to="/messages" className={({ isActive }) => sideSubLink(isActive)} aria-label={unread > 0 ? `消息，${unread} 条未读` : '消息'}>
              <Bell className="h-[18px] w-[18px] shrink-0 text-navy-3" aria-hidden />
              <span className="min-w-0 flex-1">消息</span>
              {unread > 0 && (
                <span className="sky-num inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-brand-tint px-1.5 text-[12px] leading-none text-brand-deep" aria-hidden>
                  {unread > 99 ? '99+' : unread}
                </span>
              )}
            </NavLink>
            <NavLink to="/help" className={({ isActive }) => sideSubLink(isActive)}>
              <HelpCircle className="h-[18px] w-[18px] shrink-0 text-navy-3" aria-hidden />
              <span>帮助与客服</span>
            </NavLink>
            <div className="mt-2 border-t border-mist pt-2">
              <UserMenu variant="card" />
            </div>
          </div>
        </aside>

        {/* 窄屏顶栏 */}
        <header
          className="sticky top-0 z-sticky border-b border-mist bg-white lg:hidden"
          style={{ paddingTop: 'var(--safe-top)' }}
        >
          <div className="flex h-14 items-center gap-2 px-4">
            <Link to="/" className="flex items-center gap-2" aria-label={`${brandName} 首页`}>
              <BrandMark size={28} />
              <span className="sky-display text-[18px] leading-none text-navy">{brandName}</span>
            </Link>
            <div className="ml-auto flex items-center gap-1">
              <Link
                to="/messages"
                aria-label={unread > 0 ? `消息，${unread} 条未读` : '消息'}
                className="hit relative flex h-9 w-9 items-center justify-center rounded-full text-navy-2 hover:bg-ground hover:text-navy"
              >
                <Bell className="h-5 w-5" aria-hidden />
                {unread > 0 && <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-brand ring-2 ring-white" aria-hidden />}
              </Link>
              <UserMenu variant="avatar" />
            </div>
          </div>
        </header>

        <div
          className={cn(
            'flex flex-col pb-[calc(var(--tabbar-h)+var(--safe-bottom))] lg:pb-0 lg:pl-[232px]',
            fullHeight ? 'h-[calc(100dvh-56px-var(--safe-top))] overflow-hidden lg:h-screen' : 'min-h-[calc(100dvh-56px)] lg:min-h-screen',
          )}
        >
          <SubscriptionBar />
          <Outlet />
        </div>

        {/* 发评论时平台要求验证：哪个页面上都弹出来 */}
        <VerifyAlert accounts={accounts} />

        {/* 窄屏：底部五个，最后一个是「更多」 */}
        <nav
          aria-label="底部导航"
          className="fixed inset-x-0 bottom-0 z-tabbar grid grid-cols-5 border-t border-mist bg-white lg:hidden"
          style={{ paddingBottom: 'var(--safe-bottom)' }}
        >
          {TABS.map((item) => {
            const Icon = item.icon
            const count = item.badgeKey ? badges[item.badgeKey] : 0
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn('flex min-h-[58px] flex-col items-center justify-center gap-0.5 text-[11px]', isActive ? 'font-semibold text-brand-deep' : 'text-navy-2')
                }
              >
                {({ isActive }) => (
                  <>
                    <span className={cn('relative flex h-7 w-12 items-center justify-center rounded-full', isActive && 'bg-brand-tint')}>
                      <Icon className={cn('h-[22px] w-[22px] stroke-[1.8]', isActive && 'text-brand')} aria-hidden />
                      {count > 0 && <TurnBadge count={count} className="absolute -right-1.5 -top-1.5 h-[18px] min-w-[18px] px-1 text-[11px]" />}
                    </span>
                    <span>{item.label}</span>
                  </>
                )}
              </NavLink>
            )
          })}
          <button
            type="button"
            aria-haspopup="dialog"
            aria-expanded={moreOpen}
            onClick={() => setMoreOpen(true)}
            className={cn(
              'flex min-h-[58px] flex-col items-center justify-center gap-0.5 text-[11px] cursor-pointer',
              moreActive ? 'font-semibold text-brand-deep' : 'text-navy-2',
            )}
          >
            <span className={cn('relative flex h-7 w-12 items-center justify-center rounded-full', moreActive && 'bg-brand-tint')}>
              <Ellipsis className={cn('h-[22px] w-[22px] stroke-[1.8]', moreActive && 'text-brand')} aria-hidden />
              {moreCount > 0 && <TurnBadge count={moreCount} className="absolute -right-1.5 -top-1.5 h-[18px] min-w-[18px] px-1 text-[11px]" />}
            </span>
            <span>更多</span>
          </button>
        </nav>
        <MoreSheet open={moreOpen} onOpenChange={setMoreOpen} badges={badges} />
      </div>
    </AssistantProvider>
  )
}

/** 常规页面的容器：页面直接铺在底色上，内容自己放进卡片。助手页和生成工作台不用它，自己铺满。 */
export function SheetOutlet() {
  return (
    <main className="mx-auto w-full max-w-[1240px] flex-1 px-4 pb-12 pt-5 lg:px-8 lg:pt-8">
      <AnnouncementBar />
      <Outlet />
    </main>
  )
}

/** 没登录也能看的页面（帮助）用的外框：一条带标志的顶栏，下面是内容。 */
export function PublicFrame({ children }: { children: ReactNode }) {
  const { data: site } = useSite()
  const brandName = site?.brand?.name || '脉客星球'
  return (
    <div className="sky-app min-h-screen">
      <header className="border-b border-mist bg-white">
        <div className="mx-auto flex h-[60px] w-full max-w-[1080px] items-center gap-3 px-4 lg:px-8">
          <Link to="/" className="flex items-center gap-2.5" aria-label={`${brandName} 首页`}>
            <BrandMark size={28} />
            <span className="sky-display text-[19px] leading-none text-navy">{brandName}</span>
          </Link>
          <div className="ml-auto flex items-center gap-2">
            <Link to="/login" className={buttonClass('ghost', 'sm')}>登录</Link>
            <Link to="/register" className={buttonClass('primary', 'sm')}>注册</Link>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-[1080px] px-4 pb-12 pt-6 lg:px-8 lg:pt-8">{children}</main>
    </div>
  )
}

/** 统一页面标题行：每个屏幕一个 h1，右侧最多一个主操作。 */
export function PageHeader({
  title,
  subtitle,
  back,
  actions,
  className,
}: {
  title: ReactNode
  subtitle?: ReactNode
  back?: string | true
  actions?: ReactNode
  className?: string
}) {
  const nav = useNavigate()
  return (
    <div className={cn('mb-6 flex flex-wrap items-end justify-between gap-x-4 gap-y-3', className)}>
      <div className="min-w-0">
        {back && (
          <button
            type="button"
            onClick={() => (typeof back === 'string' ? nav(back) : nav(-1))}
            className="hit -ml-1 mb-2 inline-flex items-center gap-0.5 rounded-full pr-2 text-[13px] text-navy-2 hover:text-brand cursor-pointer"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden />
            <span>返回</span>
          </button>
        )}
        <h1 className="sky-display text-[26px] leading-9 text-navy">{title}</h1>
        {subtitle && <p className="mt-1 max-w-[40em] text-[14px] leading-[22px] text-navy-2">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

/** 沿用页面（订单、钱包、收银台、消息等）的标题栏兼容封装 */
export function TopBar({ title, back, right }: { title: string; back?: string; right?: ReactNode }) {
  return <PageHeader title={title} back={back ?? true} actions={right} />
}

export function PageTitle({ title, subtitle, right }: { title: string; subtitle?: string; right?: ReactNode }) {
  return <PageHeader title={title} subtitle={subtitle} actions={right} />
}

/** 页面底部的操作行（表单页的保存、取消）。 */
export function BottomBar({ children }: { children: ReactNode }) {
  return <div className="mt-6 flex items-center justify-end gap-3 border-t border-mist pt-4">{children}</div>
}
