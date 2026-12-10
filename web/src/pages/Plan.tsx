import { Check, CreditCard } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button, LinkButton } from '@/components/ui/button'
import { Pill } from '@/components/ui/data'
import { Empty, ErrorState, Skeleton } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { dateOnly, daysUntil, formatCount, yuan } from '@/lib/format'
import { genCostText, useGenOptions } from '@/lib/gen'
import { evaluatePlanPurchase, saleEndText } from '@/lib/plans'
import { showApiError, usePendingReviewCount, usePlans, useUsage, useWorkspace } from '@/lib/queries'
import { subscriptionNotice } from '@/lib/studio'
import { useContentCounts } from '@/lib/studioQueries'
import type { Order, Plan as PlanType, WorkspaceSubscription } from '@/lib/types'
import { FilterPills, Meter, Yuan } from '@/pages/pay/parts'

type UsageMetric = 'reply' | 'comment' | 'dm' | 'leads'

const METRIC_OPTIONS: { value: UsageMetric; label: string; unit: string }[] = [
  { value: 'leads', label: '找到线索', unit: '条' },
  { value: 'reply', label: '回复评论', unit: '条' },
  { value: 'comment', label: '评论帖子', unit: '条' },
  { value: 'dm', label: '发私信', unit: '条' },
]

/** AI 额度用到这个比例就提醒一声 */
const AI_LOW_RATIO = 0.85

/** 套餐现在的状态：没开通过 / 试用中 / 生效中 / 已到期 */
type SubState = 'none' | 'trial' | 'active' | 'expired'

/** 这一档能不能买、按钮上写什么、要不要补一句说明 */
function purchaseOf(plan: PlanType, sub: WorkspaceSubscription | null) {
  const rule = evaluatePlanPurchase(plan, sub)
  if (plan.limit_reached) return { allowed: false, label: '已达限购次数', hint: '这个套餐每个账号限购的次数已经用完了。' }
  // 新开通没有额外规则，卡片上已经写了天数，不再重复一遍
  return { allowed: rule.allowed, label: rule.buttonLabel, hint: rule.kind === 'new' ? '' : rule.hint }
}

/** 这一档包含什么：额度、账号不限数量，加上后台给这一档写的说明（老套餐里写的「N 个平台账号」不再显示） */
function factsOf(plan: PlanType): string[] {
  const features = (plan.features ?? []).filter((f) => !/\d+\s*个(平台)?账号/.test(f))
  return [`每月 AI 额度 ${formatCount(plan.ai_units)}`, '平台账号不限数量', ...features]
}

/** 价格后面的周期：30 天写「/ 月」，365 天写「/ 年」，其他写天数 */
function periodText(days: number): string {
  if (days === 30) return '/ 月'
  if (days === 365) return '/ 年'
  return `/ ${days} 天`
}

function shortDay(day: string): string {
  const parts = day.split('-')
  return parts.length === 3 ? `${Number(parts[1])}/${Number(parts[2])}` : day
}

export default function Plan() {
  const nav = useNavigate()
  const wsQ = useWorkspace()
  const usageQ = useUsage()
  const plansQ = usePlans()
  const countsQ = useContentCounts()
  const { data: pendingReplies } = usePendingReviewCount()
  const genOptionsQ = useGenOptions()

  const [metric, setMetric] = useState<UsageMetric>('leads')
  const [buyingId, setBuyingId] = useState<number | null>(null)
  const plansRef = useRef<HTMLElement>(null)

  const sub = wsQ.data?.subscription ?? null
  const usage = usageQ.data
  const plans = useMemo(() => plansQ.data ?? [], [plansQ.data])

  // 时长最短的一组做成并排卡片，更长的排成下面的紧凑列表（和官网价格区一个排法）
  const baseDays = plans.length ? Math.min(...plans.map((p) => p.days)) : 0
  const mainPlans = plans.filter((p) => p.days === baseDays)
  const longerPlans = plans.filter((p) => p.days !== baseDays)
  // 主按钮只给一档：带角标、现在又能买的第一档
  const primaryId = mainPlans.find((p) => p.badge && purchaseOf(p, sub).allowed)?.id

  const dailySeries = useMemo(() => (usage?.daily ?? []).map((r) => ({ day: r.day, value: r[metric] })), [usage?.daily, metric])
  const dailyTotal = dailySeries.reduce((sum, r) => sum + r.value, 0)
  const metricMeta = METRIC_OPTIONS.find((m) => m.value === metric) ?? METRIC_OPTIONS[0]

  const aiQuota = usage?.ai.quota ?? sub?.ai_units ?? 0
  const aiUsed = usage?.ai.used ?? sub?.ai_used ?? 0
  const aiLeft = Math.max(0, aiQuota - aiUsed)
  const aiRatio = aiQuota > 0 ? aiUsed / aiQuota : 0
  // 生成图片、视频最费额度，按 GET /generations/options 的模型算；接口没开放时不提
  const genCost = genCostText(genOptionsQ.data?.models ?? [])

  const daysLeft = daysUntil(sub?.expire_at)
  const state: SubState = !sub ? 'none' : !sub.active || (daysLeft !== null && daysLeft <= 0) ? 'expired' : sub.tier === 0 ? 'trial' : 'active'
  const notice = subscriptionNotice(sub, { scheduled: countsQ.data?.scheduled, replies: pendingReplies })
  const aiLow = state !== 'expired' && state !== 'none' && aiQuota > 0 && aiRatio >= AI_LOW_RATIO

  // 标出当前套餐：先按套餐代号对，对不上（比如那一档下架了）再按档位对
  const codeOnSale = !!sub?.plan_code && plans.some((p) => p.code === sub.plan_code)
  const isCurrent = (p: PlanType) =>
    (state === 'active' || state === 'trial') && !!sub && sub.tier > 0 && (codeOnSale ? p.code === sub.plan_code : p.tier === sub.tier)

  const handleBuy = async (plan: PlanType) => {
    setBuyingId(plan.id)
    try {
      const order = await api.post<Order>('/orders', { kind: 'plan', plan_id: plan.id })
      nav(`/pay/${order.order_no}`)
    } catch (err) {
      showApiError(err)
    } finally {
      setBuyingId(null)
    }
  }

  const toPlans = () => {
    const calm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    plansRef.current?.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' })
  }

  const isLoading = wsQ.isLoading || plansQ.isLoading
  const error = wsQ.error || plansQ.error

  return (
    <div>
      <PageHeader
        title="套餐与用量"
        subtitle="现在用的是哪个套餐、额度还剩多少，都在这里。"
        actions={
          <>
            <LinkButton to="/redeem" variant="outline">
              兑换卡密
            </LinkButton>
            <LinkButton to="/orders" variant="outline">
              订单
            </LinkButton>
          </>
        }
      />

      {isLoading ? (
        <div className="space-y-5" aria-busy="true" aria-label="正在加载">
          <div className="card grid gap-6 p-5 lg:grid-cols-3 lg:p-6">
            {[0, 1, 2].map((i) => (
              <div key={i}>
                <Skeleton className="h-4 w-24" />
                <Skeleton className="mt-4 h-8 w-32" />
                <Skeleton className="mt-4 h-3.5 w-full" />
              </div>
            ))}
          </div>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(260px,1fr))] gap-5">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-[360px] rounded-2xl" />
            ))}
          </div>
        </div>
      ) : error ? (
        <ErrorState
          error={error}
          onRetry={() => {
            void wsQ.refetch()
            void usageQ.refetch()
            void plansQ.refetch()
          }}
        />
      ) : (
        <div className="space-y-5">
          {/* 当前状态：套餐、AI 额度、能接的账号 */}
          <section aria-label="当前套餐和用量" className="card p-5 lg:p-6">
            <div className="grid gap-5 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,0.85fr)] lg:gap-0">
              <div className="order-1 min-w-0 lg:pr-6">
                <div className="flex items-center gap-2.5">
                  <h2 className="text-[16px] font-bold leading-6 text-navy">当前套餐</h2>
                  {state === 'expired' && <Pill tone="warning">已到期</Pill>}
                  {state === 'trial' && <Pill tone="accent">试用中</Pill>}
                  {state === 'active' && <Pill tone="positive">生效中</Pill>}
                </div>
                <p className="sky-display mt-3 text-[26px] leading-9 text-navy">{sub?.plan_name || '还没有套餐'}</p>
                <p className="mt-1 text-[14px] leading-[22px] text-navy-2">
                  {state === 'none' && '选一个套餐，团队就能开工。'}
                  {state === 'trial' && `试用到 ${dateOnly(sub?.expire_at)}，还有 ${daysLeft} 天。到期不会自动扣费。`}
                  {state === 'active' && `有效期到 ${dateOnly(sub?.expire_at)}${daysLeft !== null ? `，还有 ${daysLeft} 天` : ''}。到期不会自动扣费。`}
                  {state === 'expired' && (sub?.expire_at ? `${dateOnly(sub.expire_at)} 到期了。` : '已经到期了。')}
                </p>
              </div>

              <div className="order-3 min-w-0 border-t border-mist pt-5 lg:order-2 lg:border-l lg:border-t-0 lg:px-6 lg:pt-0">
                <div className="flex items-baseline justify-between gap-3">
                  <h3 className="text-[14px] font-semibold leading-6 text-navy">本月 AI 额度</h3>
                  <span className="text-[13px] text-navy-3">每月 1 日重置</span>
                </div>
                <p className="mt-2 flex items-baseline gap-1.5">
                  <span className="sky-num text-[28px] leading-none text-navy">{formatCount(aiUsed)}</span>
                  <span className="text-[14px] text-navy-2">/ {formatCount(aiQuota)} 已用</span>
                </p>
                <div className="mt-3">
                  <Meter value={aiUsed} max={aiQuota} label="本月 AI 额度已用比例" tone={aiLow ? 'turn' : 'brand'} />
                </div>
                {aiLow ? (
                  <p className="mt-2.5 text-[13px] leading-5 text-sun-deep">
                    {aiLeft > 0
                      ? `快用完了，还剩 ${formatCount(aiLeft)}。用完后会暂停生成图片和视频、给新线索打分和起草回复，下月 1 日恢复；`
                      : '这个月的额度用完了，生成图片和视频、给新线索打分和起草回复已经暂停，下月 1 日恢复；'}
                    换更高一档的套餐可以马上提高额度。
                  </p>
                ) : (
                  <p className="mt-2.5 text-[13px] leading-5 text-navy-3">
                    还剩 {formatCount(aiLeft)}。{genCost && `${genCost}；`}评估一条评论 1 点，起草一条回复 5 点，AI 填资料或推荐关键词 10 点。
                  </p>
                )}
              </div>

              <div className="order-4 min-w-0 border-t border-mist pt-5 lg:order-3 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
                <div className="flex items-baseline justify-between gap-3">
                  <h3 className="text-[14px] font-semibold leading-6 text-navy">能接的账号</h3>
                  <Link to="/accounts" className="hit text-[13px] font-medium text-brand hover:text-brand-deep">
                    管理账号
                  </Link>
                </div>
                <p className="mt-2 flex items-baseline gap-1.5">
                  <span className="sky-num text-[28px] leading-none text-navy">{formatCount(sub?.seats_used.local ?? 0)}</span>
                  <span className="text-[14px] text-navy-2">个已接，不限数量</span>
                </p>
                <p className="mt-2.5 text-[13px] leading-5 text-navy-3">账号在你电脑上的脉客助手里运行，可以分成发内容的号和找客户的号。</p>
              </div>

              {/* 手机上紧跟在套餐名下面，宽屏上占满卡片最下面一行 */}
              {/* 到期了：只说真实停下来的东西，数据都还在。轮到商家拿主意，所以是暖橙 */}
              {state === 'expired' && (
                <div className="order-2 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl bg-sun-wash p-4 lg:order-4 lg:col-span-3 lg:mt-5">
                  <div className="min-w-[16em] flex-1">
                    <p className="text-[14px] font-semibold leading-[22px] text-sun-deep">{notice?.text ?? '套餐到期了，团队停下来了。'}</p>
                    <p className="mt-0.5 text-[14px] leading-[22px] text-navy-2">你的定位、内容和素材都还在，选一个套餐，团队就接着干。</p>
                  </div>
                  <Button size="lg" onClick={toPlans}>
                    恢复团队
                  </Button>
                </div>
              )}
              {/* 快到期：只是提前说一声，用浅蓝 */}
              {notice?.kind === 'expiring' && (
                <p className="order-2 rounded-xl bg-brand-wash px-4 py-3 text-[14px] leading-[22px] text-navy lg:order-4 lg:col-span-3 lg:mt-5">
                  {notice.text}
                  {state === 'active' && `续同一档的话，有效期从 ${dateOnly(sub?.expire_at)} 往后顺延。`}
                </p>
              )}
            </div>
          </section>

          {/* 套餐选择 */}
          <section ref={plansRef} aria-labelledby="plans-title" className="scroll-mt-20 pt-1 lg:scroll-mt-6">
            <h2 id="plans-title" className="text-[16px] font-bold leading-6 text-navy">
              {state === 'active' ? '续费或换套餐' : '选一个套餐'}
            </h2>
            <p className="mt-1 max-w-[46em] text-[13px] leading-5 text-navy-2">
              {state === 'active'
                ? '续同一档，有效期往后顺延；换更高一档马上生效，剩下的时长会折算进去；想换低一档，要等现在的套餐到期。'
                : '付款后马上生效。到期不会自动扣费，想接着用再续。'}
            </p>

            {plans.length === 0 ? (
              <Empty
                className="mt-4"
                icon={<CreditCard className="h-6 w-6" />}
                title="现在没有可以买的套餐"
                desc="可以用卡密兑换，或者联系客服开通。"
                action={<LinkButton to="/redeem">兑换卡密</LinkButton>}
              />
            ) : (
              <>
                <ul className="mt-4 grid grid-cols-[repeat(auto-fit,minmax(260px,1fr))] gap-5">
                  {mainPlans.map((p) => {
                    const buy = purchaseOf(p, sub)
                    const endText = saleEndText(p.ends_at)
                    return (
                      <li
                        key={p.id}
                        className={cn(
                          'flex flex-col rounded-2xl p-5 ring-inset transition-shadow duration-200 hover:shadow-float-sm lg:p-6',
                          p.badge ? 'bg-gradient-to-b from-brand-wash to-white ring-2 ring-brand' : 'bg-white ring-1 ring-mist-2',
                        )}
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-[18px] font-bold leading-7 text-navy">{p.name}</h3>
                          {p.badge && <span className="rounded-full bg-brand px-2.5 text-[12px] font-semibold leading-[22px] text-white">{p.badge}</span>}
                          {isCurrent(p) && <Pill tone="accent" className="ml-auto">当前套餐</Pill>}
                        </div>
                        {/* 说明固定占一行高，几张卡片的价格才对得齐 */}
                        <p className="mt-1 min-h-[22px] text-[14px] leading-[22px] text-navy-2">{p.description}</p>
                        <div className="mt-5 flex flex-wrap items-baseline gap-x-1">
                          <Yuan cents={p.price_cents} />
                          <span className="text-[14px] font-medium text-navy-2">{periodText(p.days)}</span>
                          {!!p.original_cents && p.original_cents > p.price_cents && (
                            <span className="sky-num ml-2 text-[14px] font-medium text-navy-3 line-through">¥{yuan(p.original_cents)}</span>
                          )}
                        </div>
                        <p className="mt-1.5 min-h-5 text-[13px] leading-5 text-navy-3">
                          {p.per_day_cents > 0 && `合每天 ¥${yuan(p.per_day_cents)}`}
                          {endText && `${p.per_day_cents > 0 ? ' · ' : ''}卖到 ${endText}`}
                        </p>
                        <ul className="mb-6 mt-5 space-y-2.5 border-t border-mist pt-5">
                          {factsOf(p).map((f) => (
                            <li key={f} className="flex gap-2.5 text-[14px] leading-[22px] text-navy-2">
                              <Check className="mt-[3px] h-4 w-4 shrink-0 text-brand" strokeWidth={2.6} aria-hidden />
                              {f}
                            </li>
                          ))}
                        </ul>
                        <div className="mt-auto">
                          {buy.hint && <p className="mb-3 text-[12px] leading-[18px] text-navy-3">{buy.hint}</p>}
                          <Button
                            block
                            size="lg"
                            variant={p.id === primaryId ? 'primary' : 'outline'}
                            disabled={!buy.allowed}
                            loading={buyingId === p.id}
                            onClick={() => void handleBuy(p)}
                          >
                            {buy.label}
                          </Button>
                        </div>
                      </li>
                    )
                  })}
                </ul>

                {longerPlans.length > 0 && (
                  <ul className="mt-5 divide-y divide-mist rounded-2xl bg-white px-5 py-1 ring-1 ring-inset ring-mist-2 lg:px-6">
                    {longerPlans.map((p) => {
                      const buy = purchaseOf(p, sub)
                      const endText = saleEndText(p.ends_at)
                      return (
                        <li key={p.id} className="py-4 sm:flex sm:items-center sm:gap-6">
                          <div className="min-w-0 sm:flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <h3 className="text-[16px] font-bold leading-6 text-navy">{p.name}</h3>
                              {p.badge && <span className="rounded-full bg-brand px-2.5 text-[12px] font-semibold leading-[22px] text-white">{p.badge}</span>}
                              {isCurrent(p) && <Pill tone="accent">当前套餐</Pill>}
                            </div>
                            <p className="mt-0.5 text-[13px] leading-5 text-navy-2">
                              {p.days} 天{p.description ? ` · ${p.description}` : ''}
                              {endText && ` · 卖到 ${endText}`}
                            </p>
                            <p className="mt-0.5 text-[13px] leading-5 text-navy-3">{factsOf(p).join(' · ')}</p>
                            {buy.hint && <p className="mt-1 text-[12px] leading-[18px] text-navy-3">{buy.hint}</p>}
                          </div>
                          {/* 手机上价格和按钮另起一行，左右分开 */}
                          <div className="mt-3 flex items-center justify-between gap-4 sm:mt-0 sm:gap-6">
                            <div className="sm:text-right">
                              <div className="flex items-baseline sm:justify-end">
                                <Yuan cents={p.price_cents} size="md" />
                                {!!p.original_cents && p.original_cents > p.price_cents && (
                                  <span className="sky-num ml-1.5 text-[13px] font-medium text-navy-3 line-through">¥{yuan(p.original_cents)}</span>
                                )}
                              </div>
                              {p.per_day_cents > 0 && <p className="mt-1 text-[13px] leading-5 text-navy-2">合每天 ¥{yuan(p.per_day_cents)}</p>}
                            </div>
                            <Button variant="outline" disabled={!buy.allowed} loading={buyingId === p.id} onClick={() => void handleBuy(p)}>
                              {buy.label}
                            </Button>
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </>
            )}
          </section>

          {/* 最近 14 天的用量 */}
          <section aria-labelledby="usage-title" className="card p-5 lg:p-6">
            <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
              <div className="min-w-0">
                <h2 id="usage-title" className="text-[16px] font-bold leading-6 text-navy">
                  最近 14 天的用量
                </h2>
                <p className="mt-1 text-[13px] leading-5 text-navy-3">
                  14 天一共{metricMeta.label} {formatCount(dailyTotal)} {metricMeta.unit}，按北京时间算。
                </p>
              </div>
              <FilterPills<UsageMetric>
                label="看哪一项用量"
                value={metric}
                onChange={setMetric}
                options={METRIC_OPTIONS.map((m) => ({ value: m.value, label: m.label }))}
              />
            </div>
            <div className="mt-5">
              {usageQ.isLoading ? (
                <Skeleton className="h-[204px] rounded-xl" />
              ) : usageQ.isError ? (
                <ErrorState error={usageQ.error} onRetry={() => usageQ.refetch()} />
              ) : (
                <UsageBars rows={dailySeries} label={metricMeta.label} unit={metricMeta.unit} />
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  )
}

/** 每天一根柱子：按真实比例画，0 的那天不画假短柱，数字标在柱顶。 */
function UsageBars({ rows, label, unit }: { rows: { day: string; value: number }[]; label: string; unit: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  const last = rows.length - 1
  const summary = rows.filter((r) => r.value > 0).map((r) => `${shortDay(r.day)} ${r.value} ${unit}`)
  return (
    <div role="img" aria-label={`最近 14 天每天${label}：${summary.length ? summary.join('，') : '都是 0'}`}>
      <div className="flex h-[176px] items-end gap-1 border-b border-mist sm:gap-2.5" aria-hidden>
        {rows.map((r) => (
          <div key={r.day} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1.5">
            {r.value > 0 && (
              <>
                <span className="sky-num text-[12px] leading-none text-navy-2">{r.value}</span>
                <span className="w-full max-w-[40px] rounded-t-md bg-brand" style={{ height: `${(r.value / max) * 84}%` }} />
              </>
            )}
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-1 sm:gap-2.5" aria-hidden>
        {rows.map((r, i) => (
          // 手机上隔一天标一个日期，从最后一天往前数；位置留着，日期才对得上柱子
          <span key={r.day} className={cn('flex min-w-0 flex-1 justify-center', (last - i) % 2 !== 0 && 'invisible sm:visible')}>
            <span className="num whitespace-nowrap text-[12px] leading-[18px] text-navy-3">{shortDay(r.day)}</span>
          </span>
        ))}
      </div>
    </div>
  )
}
