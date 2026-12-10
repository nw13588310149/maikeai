/** 邀请页：邀请卡片和邀请记录；开了推广佣金的话，还有佣金概览、佣金明细和以前的提现记录。 */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BadgeCheck, Coins, Gift, UsersRound } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button, LinkButton } from '@/components/ui/button'
import { TabPanel, Tabs } from '@/components/ui/controls'
import { Avatar, Pill } from '@/components/ui/data'
import { EmptyState, ErrorState, Notice, Skeleton, toast } from '@/components/ui/feedback'
import { Field, Input } from '@/components/ui/form'
import { ConfirmDialog, Sheet } from '@/components/ui/overlay'
import { api, type ApiError } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { dateOnly, dateTime, percent, yuan } from '@/lib/format'
import type { PillTone } from '@/lib/labels'
import { keys } from '@/lib/queries'

import { Invite } from './Invite'

interface Summary {
  enabled: boolean
  is_agent: boolean
  level: number
  rate_bp: number
  invite_code: string | null
  direct_users: number
  /** 邀请的人里发出过第一条内容的 */
  active_users: number
  direct_agents: number
  pending_cents: number
  settled_cents: number
  total_cents: number
  debt_cents: number
  balance_cents: number
  has_withdrawals: boolean
  settle_days: number
  max_levels: number
  mode: string
  can_apply: boolean
  upline_rate_bp: number | null
  invite_gift_days: number
}
interface Downline {
  id: number
  name: string
  joined_at: string
  agent_level: number
  rate_bp: number | null
  paid_cents: number
  commission_cents: number
  /** 发出过第一条内容才算用起来了 */
  activated?: boolean
  first_published_at?: string | null
}
interface CommissionRow {
  id: number
  from: string
  level: number
  rate_bp: number
  base_cents: number
  amount_cents: number
  status: number
  status_text: string
  settle_at: string | null
  created_at: string
}
interface WithdrawalRow {
  id: number
  amount_cents: number
  method: string
  account: string
  real_name: string
  status: number
  status_text: string
  remark: string | null
  created_at: string
  handled_at: string | null
}
interface Paged<T> {
  total: number
  page: number
  items: T[]
}

const KEY = ['agent'] as const
const METHOD: Record<string, string> = { alipay: '支付宝', wechat: '微信', bank: '银行卡' }
// 提现：待审核、待打款都是平台在处理（蓝）；已打款（绿）；已驳回（红）
const W_TONE: Record<number, PillTone> = { 0: 'accent', 1: 'accent', 2: 'negative', 3: 'positive' }
const C_PENDING = 1
const C_REVERSED = 4
// 佣金：待结算是到期自动入账，不用你做什么（蓝）；已转入余额（绿）；已冲回（灰）
const C_TONE: Record<number, PillTone> = { [C_PENDING]: 'accent', 2: 'positive', [C_REVERSED]: 'neutral' }

const CARD_TITLE = 'text-[16px] font-bold leading-6 text-navy'
const TEXT_LINK = 'text-[13px] font-medium text-brand hover:text-brand-deep'

function useInvalidate() {
  const qc = useQueryClient()
  return () => {
    void qc.invalidateQueries({ queryKey: KEY })
    void qc.invalidateQueries({ queryKey: keys.wallet })
    void qc.invalidateQueries({ queryKey: ['me'] })
  }
}

export default function Agent() {
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<Summary>('/agent') })
  const [rulesOpen, setRulesOpen] = useState(false)
  const s = q.data
  // 邀请码一直能用（注册页认它）；佣金那一套只在运营方开了推广计划时才有
  const agent = !!s && s.enabled && s.is_agent
  const canJoin = !!s && s.enabled && !s.is_agent

  return (
    <>
      <PageHeader title="邀请好友" subtitle="把邀请码或链接发给也在做生意的朋友。对方注册后，会出现在下面的邀请记录里。" />

      {q.isLoading ? (
        <PageSkeleton />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !s ? null : !s.invite_code ? (
        <EmptyState
          icon={<Gift />}
          title="邀请还没有开放"
          desc="开放后，你的邀请码和邀请记录会出现在这里。"
          action={
            <LinkButton to="/" variant="outline">
              回到助手
            </LinkButton>
          }
        />
      ) : (
        <div className="space-y-5">
          <Invite s={s} onShowRules={s.enabled ? () => setRulesOpen(true) : undefined} />
          {agent && <Earnings s={s} />}
          <div className={cn('grid gap-5', canJoin && 'lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start')}>
            <Records s={s} />
            {canJoin && <Join s={s} />}
          </div>
          <RulesSheet s={s} open={rulesOpen} onOpenChange={setRulesOpen} />
        </div>
      )}
    </>
  )
}

/** 加载时的骨架：上面一张邀请卡片，下面一张记录卡片，和加载完的样子对得上。 */
function PageSkeleton() {
  return (
    <div className="space-y-5" role="status" aria-label="加载中">
      <div className="card p-5 lg:p-6">
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_200px] lg:gap-8">
          <div className="space-y-4">
            <Skeleton className="h-5 w-24" />
            <Skeleton className="h-10 w-48 rounded-xl" />
            <Skeleton className="h-4 w-full max-w-[420px]" />
            <Skeleton className="h-10 w-full rounded-xl" />
          </div>
          <Skeleton className="h-[136px] rounded-xl lg:h-[232px]" />
        </div>
      </div>
      <div className="card p-5 lg:p-6">
        <Skeleton className="h-5 w-24" />
        <RowsSkeleton />
      </div>
    </div>
  )
}

function RowsSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="divide-y divide-mist" role="status" aria-label="加载中">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-center gap-3 py-3.5">
          <Skeleton className="h-10 w-10 shrink-0 rounded-full" />
          <div className="min-w-0 flex-1 space-y-2">
            <Skeleton className={cn('h-3.5', ['w-2/5', 'w-1/3', 'w-1/2'][i % 3])} />
            <Skeleton className={cn('h-3', ['w-3/5', 'w-2/3', 'w-1/2'][i % 3])} />
          </div>
        </div>
      ))}
    </div>
  )
}

/** 还不是代理：说清楚成为代理能得到什么，给一个申请入口。 */
function Join({ s }: { s: Summary }) {
  const inv = useInvalidate()
  const { refresh } = useAuth()
  const apply = useMutation({
    mutationFn: () => api.post<Summary>('/agent/apply'),
    onSuccess: (r) => {
      toast.success(`已成为 ${r.level} 级代理，佣金比例 ${percent(r.rate_bp)}`)
      inv()
      refresh()
    },
    onError: (e: ApiError) => toast.error(e.message),
  })
  return (
    <section aria-labelledby="join-title" className="card p-5 lg:p-6">
      <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-tint text-brand">
        <Coins className="h-5 w-5" aria-hidden />
      </span>
      <h2 id="join-title" className={cn(CARD_TITLE, 'mt-3')}>
        成为代理，好友付款你有佣金
      </h2>
      <p className="mt-1.5 text-[14px] leading-[22px] text-navy-2">
        好友每次真实付款开通或续费套餐，你按比例拿佣金，满 {s.settle_days} 天自动转入余额，可以用来开通或续费套餐。
      </p>
      <p className="mt-2 text-[13px] leading-5 text-navy-3">已经邀请的好友也算：成为代理后，他们之后的付款开始计佣。</p>
      {s.can_apply ? (
        <Button
          variant="secondary"
          className="mt-4"
          loading={apply.isPending}
          onClick={() => apply.mutate()}
          icon={<BadgeCheck className="h-4 w-4" aria-hidden />}
        >
          申请成为代理
        </Button>
      ) : (
        <>
          <Notice className="mt-4">代理资格要找客服开通。开通之前邀请的好友，也会留在你名下。</Notice>
          <LinkButton to="/help" variant="outline" size="sm" className="mt-3">
            联系客服
          </LinkButton>
        </>
      )}
    </section>
  )
}

function Stat({ value, label, hint }: { value: ReactNode; label: string; hint?: string }) {
  return (
    <div className="min-w-0">
      <p className="sky-num text-[28px] leading-none text-navy">{value}</p>
      <p className="mt-1.5 text-[13px] leading-5 text-navy-2">{label}</p>
      {hint && <p className="text-[12px] leading-[18px] text-navy-3">{hint}</p>}
    </div>
  )
}

/** 代理的佣金概览。佣金不能提现，到期自动转入余额。 */
function Earnings({ s }: { s: Summary }) {
  return (
    <section aria-labelledby="earn-title" className="card p-5 lg:p-6">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 id="earn-title" className={CARD_TITLE}>
            推广佣金
          </h2>
          <Pill tone="accent">
            {s.level} 级代理 · 佣金比例 {percent(s.rate_bp)}
          </Pill>
        </div>
        <Link to="/wallet" className={cn(TEXT_LINK, 'hit')}>
          余额明细
        </Link>
      </div>

      <div className="mt-5 grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-4">
        <Stat value={`¥${yuan(s.settled_cents)}`} label="已转入余额" />
        <Stat value={`¥${yuan(s.pending_cents)}`} label="待结算" hint={`满 ${s.settle_days} 天自动入账`} />
        <Stat value={`¥${yuan(s.total_cents)}`} label="累计佣金" />
        <Stat value={`¥${yuan(s.balance_cents)}`} label="现在的余额" />
      </div>

      <div className="mt-5 flex flex-wrap items-center justify-between gap-x-4 gap-y-3 rounded-xl bg-ground p-4">
        <p className="min-w-0 flex-1 basis-[260px] text-[13px] leading-5 text-navy-2">
          佣金满 {s.settle_days} 天自动转入余额，不能提现。余额可以直接用来开通或续费套餐，付款时选「余额支付」。
        </p>
        <LinkButton to="/plan" variant="outline" size="sm">
          用余额续费套餐
        </LinkButton>
      </div>

      {s.debt_cents > 0 && (
        <Notice className="mt-3">
          有好友退款，要退回的佣金比当时的余额多，还差 <span className="sky-num">¥{yuan(s.debt_cents)}</span>。之后到账的佣金会先补上这一部分。
        </Notice>
      )}
    </section>
  )
}

type Tab = 'downlines' | 'commissions' | 'withdrawals'

/** 邀请记录。代理多两个页签：佣金明细、以前的提现记录（提现已经停用，只有提过的人才看得到）。 */
function Records({ s }: { s: Summary }) {
  const [tab, setTab] = useState<Tab>('downlines')
  const agent = s.enabled && s.is_agent
  const count = <span className="sky-num text-[13px] text-navy-3">{s.direct_users}</span>

  if (!agent) {
    return (
      <section aria-labelledby="records-title" className="card p-5 lg:p-6">
        <div className="mb-1 flex items-baseline justify-between gap-3">
          <h2 id="records-title" className={CARD_TITLE}>
            邀请记录
          </h2>
          <p className="text-[13px] leading-5 text-navy-2">
            已邀请 <span className="sky-num text-[16px] text-navy">{s.direct_users}</span> 人
            {s.direct_users > 0 && (
              <>
                ，其中 <span className="sky-num text-[16px] text-navy">{s.active_users ?? 0}</span> 人已发出内容
              </>
            )}
          </p>
        </div>
        <Downlines s={s} />
      </section>
    )
  }

  const items: { value: Tab; label: string; badge?: ReactNode }[] = [
    { value: 'downlines', label: '邀请的好友', badge: count },
    { value: 'commissions', label: '佣金明细' },
  ]
  if (s.has_withdrawals) items.push({ value: 'withdrawals', label: '提现记录' })
  return (
    <section aria-labelledby="records-title" className="card p-5 lg:p-6">
      <h2 id="records-title" className={CARD_TITLE}>
        邀请记录
      </h2>
      <Tabs className="mt-3" value={tab} onChange={(v) => setTab(v as Tab)} items={items}>
        <TabPanel value="downlines" className="mt-1.5 focus-visible:outline-none">
          <Downlines s={s} />
        </TabPanel>
        <TabPanel value="commissions" className="mt-1.5 focus-visible:outline-none">
          <Commissions />
        </TabPanel>
        {s.has_withdrawals && (
          <TabPanel value="withdrawals" className="mt-1.5 focus-visible:outline-none">
            <Withdrawals />
          </TabPanel>
        )}
      </Tabs>
    </section>
  )
}

function usePaged<T>(path: string) {
  return useInfiniteQuery({
    queryKey: [...KEY, path],
    queryFn: ({ pageParam }) => api.get<Paged<T>>(path, { page: pageParam, size: 20 }),
    initialPageParam: 1,
    getNextPageParam: (last, all) => (all.reduce((n, p) => n + p.items.length, 0) < last.total ? all.length + 1 : undefined),
  })
}

function PagedList<T extends { id: number }>({
  q,
  empty,
  render,
}: {
  q: ReturnType<typeof usePaged<T>>
  empty: ReactNode
  render: (row: T) => ReactNode
}) {
  const items = q.data?.pages.flatMap((p) => p.items) ?? []
  if (q.isLoading) return <RowsSkeleton />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!items.length) return <>{empty}</>
  return (
    <>
      <ul className="divide-y divide-mist">
        {items.map((r) => (
          <li key={r.id} className="py-3.5">
            {render(r)}
          </li>
        ))}
      </ul>
      {q.hasNextPage && (
        <div className="flex justify-center border-t border-mist pt-4">
          <Button variant="outline" size="sm" loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
            再看 20 条
          </Button>
        </div>
      )}
    </>
  )
}

function Downlines({ s }: { s: Summary }) {
  const q = usePaged<Downline>('/agent/downlines')
  const inv = useInvalidate()
  const [promote, setPromote] = useState<Downline | null>(null)
  const [rate, setRate] = useState<Downline | null>(null)
  const agent = s.enabled && s.is_agent
  const canPromote = agent && s.level < s.max_levels

  return (
    <>
      <PagedList
        q={q}
        empty={
          <EmptyState
            icon={<UsersRound />}
            title="还没有人用你的邀请码注册"
            desc="把上面的邀请链接发给朋友，对方注册后会出现在这里。"
          />
        }
        render={(d) => (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2.5">
            <Avatar name={d.name} size={40} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="min-w-0 truncate text-[14px] font-semibold leading-[22px] text-navy">{d.name}</span>
                {d.activated ? (
                  <Pill tone="positive">{d.first_published_at ? `${dateOnly(d.first_published_at)} 发出第一条` : '已发出第一条'}</Pill>
                ) : (
                  <Pill tone="neutral">还没发出内容</Pill>
                )}
                {d.agent_level > 0 && (
                  <Pill tone="accent">
                    {d.agent_level} 级代理 · {percent(d.rate_bp)}
                  </Pill>
                )}
              </div>
              <p className="text-[13px] leading-5 text-navy-3">
                <span className="whitespace-nowrap">{dateOnly(d.joined_at)} 加入</span>
                {s.enabled && (
                  <>
                    {' · '}
                    <span className="whitespace-nowrap">
                      累计付款 <span className="sky-num text-navy-2">¥{yuan(d.paid_cents)}</span>
                    </span>
                  </>
                )}
                {agent && (
                  <>
                    {' · '}
                    <span className="whitespace-nowrap">
                      带来佣金 <span className="sky-num text-navy-2">¥{yuan(d.commission_cents)}</span>
                    </span>
                  </>
                )}
              </p>
            </div>
            {/* 手机上按钮换到下一行，和名字对齐 */}
            {agent && (d.agent_level > 0 || canPromote) && (
              <div className="basis-full pl-[52px] sm:basis-auto sm:pl-0">
                {d.agent_level > 0 ? (
                  <Button size="sm" variant="outline" onClick={() => setRate(d)}>
                    调整比例
                  </Button>
                ) : (
                  <Button size="sm" variant="outline" onClick={() => setPromote(d)}>
                    设为下级代理
                  </Button>
                )}
              </div>
            )}
          </div>
        )}
      />
      {promote && (
        <ConfirmDialog
          open
          onOpenChange={(v) => !v && setPromote(null)}
          title={`把「${promote.name}」设为下级代理？`}
          confirmText="设为下级代理"
          onConfirm={async () => {
            try {
              await api.post(`/agent/downlines/${promote.id}/promote`)
              toast.success(`「${promote.name}」已经是你的下级代理`)
              inv()
            } catch (e) {
              toast.error((e as Error).message)
            }
          }}
        >
          对方会成为 {s.level + 1} 级代理，佣金比例默认比你的 {percent(s.rate_bp)} 低。
          {s.mode === 'diff' ? '之后对方邀请的好友付款时，对方按自己的比例拿佣金，你拿比例的差额。' : '之后对方邀请的好友付款时，佣金归对方。'}
          这一步在页面上撤不回来。
        </ConfirmDialog>
      )}
      {rate && <RateSheet d={rate} mine={s.rate_bp} onClose={() => setRate(null)} />}
    </>
  )
}

function RateSheet({ d, mine, onClose }: { d: Downline; mine: number; onClose: () => void }) {
  const inv = useInvalidate()
  const [v, setV] = useState(String((d.rate_bp ?? 0) / 100))
  const bp = /^\d+(\.\d{1,2})?$/.test(v.trim()) ? Math.round(Number(v) * 100) : null
  const err = bp == null ? '请填一个数字，最多两位小数，比如 12.5' : bp >= mine ? `要比你自己的 ${percent(mine)} 低` : ''
  const m = useMutation({
    mutationFn: () => api.patch(`/agent/downlines/${d.id}/rate`, { rate_bp: bp }),
    onSuccess: () => {
      toast.success(`比例改成 ${percent(bp)} 了，之后的订单按这个算`)
      inv()
      onClose()
    },
    onError: (e: ApiError) => toast.error(e.message),
  })
  return (
    <Sheet
      open
      onOpenChange={(o) => !o && !m.isPending && onClose()}
      title={`调整「${d.name}」的佣金比例`}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={m.isPending}>
            取消
          </Button>
          <Button disabled={!!err} loading={m.isPending} onClick={() => m.mutate()}>
            保存
          </Button>
        </div>
      }
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!err && !m.isPending) m.mutate()
        }}
      >
        <Field label="佣金比例（%）" error={err || undefined} hint={`要比你自己的 ${percent(mine)} 低。只对之后的订单生效，已经算好的佣金不变。`}>
          {(id, desc) => (
            <Input
              id={id}
              aria-describedby={desc}
              inputMode="decimal"
              autoComplete="off"
              value={v}
              onChange={(e) => setV(e.target.value)}
              invalid={!!err}
              className="sky-num"
            />
          )}
        </Field>
      </form>
    </Sheet>
  )
}

function Commissions() {
  const q = usePaged<CommissionRow>('/agent/commissions')
  return (
    <PagedList
      q={q}
      empty={<EmptyState icon={<Coins />} title="还没有佣金" desc="你邀请的好友付款开通或续费套餐后，佣金会记在这里。" />}
      render={(c) => (
        <div className="flex items-center gap-3">
          <div className="min-w-0 flex-1">
            <p className="truncate text-[14px] font-medium leading-[22px] text-navy">
              {c.from} 付款 <span className="sky-num">¥{yuan(c.base_cents)}</span>
            </p>
            <p className="text-[13px] leading-5 text-navy-3">
              {dateTime(c.created_at)} · 比例 {percent(c.rate_bp)}
              {c.status === C_PENDING && c.settle_at ? ` · ${dateOnly(c.settle_at)} 入账` : ''}
            </p>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <span className={cn('sky-num text-[16px] leading-6', c.status === C_REVERSED ? 'text-navy-3 line-through' : 'text-navy')}>
              +¥{yuan(c.amount_cents)}
            </span>
            <Pill tone={C_TONE[c.status] ?? 'neutral'}>{c.status_text}</Pill>
          </div>
        </div>
      )}
    />
  )
}

function Withdrawals() {
  const q = useQuery({ queryKey: [...KEY, 'withdrawals'], queryFn: () => api.get<{ items: WithdrawalRow[] }>('/agent/withdrawals') })
  const items = q.data?.items ?? []
  if (q.isLoading) return <RowsSkeleton />
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!items.length) return <EmptyState icon={<Coins />} title="没有提现记录" desc="佣金现在到期自动转入余额，不用再申请提现。" />
  return (
    <ul className="divide-y divide-mist">
      {items.map((w) => (
        <li key={w.id} className="flex items-center gap-3 py-3.5">
          <div className="min-w-0 flex-1">
            <p className="text-[14px] font-medium leading-[22px] text-navy [overflow-wrap:anywhere]">
              提现到{METHOD[w.method] ?? w.method} · {w.account}
            </p>
            <p className="text-[13px] leading-5 text-navy-3">
              {dateTime(w.created_at)} 申请
              {w.handled_at ? ` · ${dateTime(w.handled_at)} 处理` : ''}
            </p>
            {w.remark && <p className="text-[13px] leading-5 text-navy-2 [overflow-wrap:anywhere]">备注：{w.remark}</p>}
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <span className="sky-num text-[16px] leading-6 text-navy">¥{yuan(w.amount_cents)}</span>
            <Pill tone={W_TONE[w.status] ?? 'neutral'}>{w.status_text}</Pill>
          </div>
        </li>
      ))}
    </ul>
  )
}

/** 完整规则：数字都来自接口返回的站点设置。 */
function RulesSheet({ s, open, onOpenChange }: { s: Summary; open: boolean; onOpenChange: (v: boolean) => void }) {
  const rules = [
    `好友用你的邀请码或链接注册，就和你绑定了，一直有效。${s.invite_gift_days > 0 ? `注册成功时，你和好友的套餐各顺延 ${s.invite_gift_days} 天。` : ''}`,
    '好友用支付宝、微信这类真实付款开通或续费套餐时才计佣。用余额、卡密付的，以及邀请赠送、客服调账，都不计佣。',
    `${s.mode === 'diff' ? '离付款人最近的代理按自己的比例拿佣金，上级代理拿比例的差额。' : '每笔订单只给离付款人最近的那一位代理计佣。'}最多 ${s.max_levels} 级代理，下级的比例要比上级低。`,
    `佣金先记为「待结算」，满 ${s.settle_days} 天自动转入余额。这期间好友退款的，佣金按比例退回。`,
    '佣金不能提现。转入余额后，可以直接用来开通或续费套餐。',
  ]
  return (
    <Sheet open={open} onOpenChange={onOpenChange} title="邀请和佣金的规则" className="sm:w-[520px]">
      <ol className="space-y-3.5">
        {rules.map((r, i) => (
          <li key={i} className="flex items-start gap-3">
            <span className="sky-num flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-tint text-[12px] leading-none text-brand-deep">
              {i + 1}
            </span>
            <p className="min-w-0 text-[14px] leading-[22px] text-navy">{r}</p>
          </li>
        ))}
      </ol>
    </Sheet>
  )
}
