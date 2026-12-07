import { Ban, PenLine, RotateCcw, Search, SlidersHorizontal, ThumbsUp } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button, LinkButton } from '@/components/ui/button'
import { TabPanel, Tabs } from '@/components/ui/controls'
import { Pill } from '@/components/ui/data'
import { Skeleton } from '@/components/ui/feedback'
import type { PillTone } from '@/lib/labels'
import { useAccounts, useLeads, usePendingReviewCount } from '@/lib/queries'
import { ROLE_STATE_NAMES, type Role, type RoleState } from '@/lib/studio'
import { useTeam } from '@/lib/studioQueries'

import { ENGAGER_PATH } from './customers/bits'
import DraftsPanel from './customers/DraftsPanel'
import LeadsPanel from './customers/LeadsPanel'
import SentPanel from './customers/SentPanel'
import { CUSTOMER_TABS, customerTabParams, parseCustomerTab, type CustomerTab } from './customers/tab'

const SUBTITLE = '团队在评论区找到想买的人，替你写好回复，你点头了才发。'

const TAB_LABELS: Record<CustomerTab, string> = { leads: '意向客户', drafts: '等你确认', sent: '已发出' }

/** 岗位状态的颜色：在干活是蓝，等你、缺条件都是轮到你（橙），其余是灰 */
const STATE_TONE: Record<RoleState, PillTone> = { working: 'accent', idle: 'neutral', waiting: 'warning', blocked: 'warning', off: 'neutral' }

/** 页签上方的一行小结：获客现在在做什么、今天的数；缺条件时说缺什么、去哪补。数字都来自团队接口。 */
function EngagerStrip({ role, loading, error, onRetry }: { role: Role | null; loading: boolean; error: boolean; onRetry: () => void }) {
  if (loading) {
    return (
      <div className="card flex items-center gap-3 p-4 lg:px-5">
        <Skeleton className="h-11 w-11 shrink-0 rounded-full" />
        <div className="min-w-0 flex-1 space-y-2">
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-3.5 w-full max-w-[320px]" />
        </div>
      </div>
    )
  }
  if (error) {
    return (
      <div className="card flex flex-wrap items-center gap-x-3 gap-y-2 p-4 lg:px-5">
        <RoleAvatar role="engager" size={44} />
        <p className="min-w-0 flex-1 basis-[200px] text-[14px] leading-[22px] text-navy-2">获客现在在做什么，这次没取到。下面的客户和回复不受影响。</p>
        <Button size="sm" variant="outline" icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={onRetry}>
          重试
        </Button>
      </div>
    )
  }
  if (!role) return null
  const blocked = role.state === 'blocked' && role.blocker
  return (
    <section aria-label="获客岗位现在的情况" className="card flex flex-wrap items-center gap-x-4 gap-y-3 p-4 lg:px-5">
      <RoleAvatar role="engager" size={44} />
      <div className="min-w-0 flex-1 basis-[200px]">
        <div className="flex items-center gap-2">
          <span className="text-[15px] font-bold leading-6 text-navy">{role.name || '获客'}</span>
          <Pill tone={STATE_TONE[role.state] ?? 'neutral'}>{ROLE_STATE_NAMES[role.state] ?? role.state}</Pill>
        </div>
        <p className="mt-0.5 break-words text-[14px] leading-[22px] text-navy-2">{blocked ? role.blocker?.text : role.status_line}</p>
      </div>
      {blocked && role.blocker ? (
        <LinkButton to={role.blocker.cta_path} size="sm">
          {role.blocker.cta_label}
        </LinkButton>
      ) : role.state === 'off' ? (
        <LinkButton to={ENGAGER_PATH} size="sm" variant="outline">
          去团队页看看
        </LinkButton>
      ) : (
        role.today.length > 0 && (
          <dl className="hidden shrink-0 gap-8 pr-1 sm:flex">
            {role.today.map((s) => (
              <div key={s.label} className="flex flex-col-reverse">
                <dt className="mt-1.5 text-[13px] leading-5 text-navy-2">{s.label}</dt>
                <dd className="sky-num text-[28px] leading-none text-navy">{s.value}</dd>
              </div>
            ))}
          </dl>
        )
      )}
    </section>
  )
}

const DUTIES = [
  { icon: Search, title: '找人', text: '按你定的关键词，到小红书、抖音相关内容的评论区找想买的人' },
  { icon: PenLine, title: '写回复', text: '给每个人打意向分，起草一条回复' },
  { icon: ThumbsUp, title: '等你点头', text: '你确认了才发，用的是你自己的账号' },
]

/** 获客没开、也还没有任何客户时：说清楚这个岗位做什么、怎么开，只给一个主按钮。 */
function EngagerIntro({ role, paused }: { role: Role; paused: boolean }) {
  const accountsQ = useAccounts()
  const noAccount = accountsQ.isSuccess && !accountsQ.data.some((a) => a.state === 'active')
  // 团队还没搭时，接口会带着去助手那里的去向；按钮上的字全站统一写「去和助手聊聊」，不用接口给的
  const notBuilt = !paused && !!role.blocker

  const title = notBuilt ? '先把团队搭起来，获客才能开工' : paused ? '团队暂停了，获客也跟着停了' : '获客岗位还没打开'
  const desc = notBuilt
    ? '获客是团队里的一个岗位。先在助手里聊几句你的生意，团队搭好之后再来打开它。'
    : paused
      ? '恢复团队之后，获客会接着去评论区找想买的人。'
      : '打开之后，它每天去评论区找想买的人，写好回复放在这里，等你点头。'

  return (
    <section className="card grid gap-6 p-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,420px)] lg:items-center lg:gap-10 lg:p-8">
      <div className="flex flex-col items-start">
        <RoleAvatar role="engager" size={56} />
        <h2 className="sky-display mt-4 text-[22px] leading-8 text-navy">{title}</h2>
        <p className="mt-2 max-w-[30em] text-[14px] leading-[22px] text-navy-2">{desc}</p>
        <div className="mt-5">
          {notBuilt && role.blocker ? (
            <LinkButton to={role.blocker.cta_path} size="lg">
              去和助手聊聊
            </LinkButton>
          ) : (
            <LinkButton to={paused ? '/team' : ENGAGER_PATH} size="lg">
              {paused ? '去团队页恢复' : '去团队页打开获客'}
            </LinkButton>
          )}
        </div>
        {!notBuilt && noAccount && (
          <p className="mt-4 text-[13px] leading-5 text-navy-3">
            回复要用你自己的账号发。还没接账号的话，
            <Link to="/accounts?connect=1" className="font-medium text-brand hover:text-brand-deep">
              先去接上一个
            </Link>
            。
          </p>
        )}
      </div>

      <div className="rounded-xl bg-ground p-5">
        <h3 className="text-[14px] font-bold leading-6 text-navy">打开之后，它替你做三件事</h3>
        <ul className="mt-3 space-y-3.5">
          {DUTIES.map((d) => (
            <li key={d.title} className="flex items-start gap-3">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-tint text-brand">
                <d.icon className="h-5 w-5" aria-hidden />
              </span>
              <div className="min-w-0">
                <div className="text-[14px] font-semibold leading-[22px] text-navy">{d.title}</div>
                <p className="text-[13px] leading-5 text-navy-2">{d.text}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

/**
 * 获客没开的时候：以前找到过客人就照常显示（暂停、关掉之后还得能看、能确认），
 * 一位都没有才换成整页的说明。
 */
function OffGate({ role, paused, page }: { role: Role; paused: boolean; page: ReactNode }) {
  const probe = useLeads({ page: 1, size: 1 })
  const pendingQ = usePendingReviewCount()
  const hasData = (probe.data?.total ?? 0) > 0 || (pendingQ.data ?? 0) > 0
  if (hasData) return <>{page}</>
  return (
    <div>
      <PageHeader title="客户" subtitle={SUBTITLE} />
      {probe.isLoading ? (
        <div className="card space-y-4 p-5 lg:p-8">
          <Skeleton className="h-14 w-14 rounded-full" />
          <Skeleton className="h-6 w-56 max-w-full" />
          <Skeleton className="h-4 w-full max-w-[420px]" />
          <Skeleton className="h-11 w-40 rounded-full" />
        </div>
      ) : (
        <EngagerIntro role={role} paused={paused} />
      )}
    </div>
  )
}

export default function Customers() {
  const [params, setParams] = useSearchParams()
  const tab = parseCustomerTab(params)
  const teamQ = useTeam()
  const pendingQ = usePendingReviewCount()
  const engager = teamQ.data?.roles.find((r) => r.key === 'engager') ?? null
  const pending = pendingQ.data ?? 0

  const items = CUSTOMER_TABS.map((t) => ({
    value: t.value,
    label: TAB_LABELS[t.value],
    badge:
      t.value === 'drafts' && pending > 0 ? (
        <span
          className="sky-num inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-sun-strong px-1.5 text-[12px] leading-none text-white"
          aria-label={`${pending} 条等你确认`}
        >
          {pending > 99 ? '99+' : pending}
        </span>
      ) : undefined,
  }))

  const page = (
    <div>
      <PageHeader
        title="客户"
        subtitle={SUBTITLE}
        actions={
          <>
            <LinkButton to={ENGAGER_PATH} variant="outline" icon={<SlidersHorizontal className="h-4 w-4" />}>
              调整找客户的方式
            </LinkButton>
            <LinkButton to="/leads/blacklist" variant="ghost" icon={<Ban className="h-4 w-4" />}>
              黑名单
            </LinkButton>
          </>
        }
      />
      <div className="space-y-5">
        <EngagerStrip role={engager} loading={teamQ.isLoading} error={teamQ.isError} onRetry={() => void teamQ.refetch()} />
        <Tabs value={tab} onChange={(v) => setParams(customerTabParams(v as CustomerTab))} items={items}>
          <TabPanel value="leads" className="pt-5 focus-visible:outline-none">
            <LeadsPanel />
          </TabPanel>
          <TabPanel value="drafts" className="pt-5 focus-visible:outline-none">
            <DraftsPanel />
          </TabPanel>
          <TabPanel value="sent" className="pt-5 focus-visible:outline-none">
            <SentPanel />
          </TabPanel>
        </Tabs>
      </div>
    </div>
  )

  if (engager?.state === 'off') {
    return <OffGate role={engager} paused={teamQ.data?.workflow_status === 'paused'} page={page} />
  }
  return page
}
