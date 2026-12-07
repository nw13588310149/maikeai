import { useInfiniteQuery } from '@tanstack/react-query'
import { ArrowDownLeft, ArrowUpRight, ChevronRight, Gift, KeyRound, ReceiptText } from 'lucide-react'
import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button, LinkButton } from '@/components/ui/button'
import { SectionTitle } from '@/components/ui/data'
import { CardSkeleton, Empty, ErrorState } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { dateTime, yuan } from '@/lib/format'
import { keys } from '@/lib/queries'
import type { LedgerItem, Paged } from '@/lib/types'

const KIND: Record<string, string> = {
  recharge: '余额充值',
  bonus: '充值赠送',
  purchase: '购买套餐',
  admin: '客服调整',
  commission: '推广佣金',
  refund: '订单退款',
}

interface WalletResp extends Paged<LedgerItem> {
  balance_cents: number
  commission_cents?: number
  recharge_enabled: boolean
  balance_pay_enabled: boolean
}

export default function Wallet() {
  const q = useInfiniteQuery({
    queryKey: keys.wallet,
    queryFn: ({ pageParam }) => api.get<WalletResp>('/wallet', { page: pageParam, size: 20 }),
    initialPageParam: 1,
    getNextPageParam: (last, all) => (all.reduce((n, p) => n + p.items.length, 0) < last.total ? all.length + 1 : undefined),
  })
  const head = q.data?.pages[0]
  const items = q.data?.pages.flatMap((p) => p.items) || []

  return (
    <div className="space-y-6">
      <PageHeader
        title="钱包"
        subtitle="余额可用于工作区套餐开通与续费，推广结算佣金也会自动转入此处"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <LinkButton to="/redeem" variant="outline" size="md" icon={<KeyRound className="h-4 w-4" />}>
              卡密兑换
            </LinkButton>
            {head?.recharge_enabled !== false && (
              <LinkButton to="/wallet/recharge" variant="primary" size="md" icon={<ArrowDownLeft className="h-4 w-4" />}>
                账户充值
              </LinkButton>
            )}
          </div>
        }
      />

      {/* 顶部平铺数据条（无渐变、单分隔卡片） */}
      <section aria-label="余额概览" className="card overflow-hidden">
        <div className="grid divide-y divide-mist sm:grid-cols-2 sm:divide-x sm:divide-y-0">
          <div className="p-5">
            <p className="text-[13px] text-navy-2">当前可用余额</p>
            <p className="mt-1.5 text-[30px] font-semibold leading-9 text-navy num">
              {head ? `¥${yuan(head.balance_cents)}` : '—'}
            </p>
            <p className="mt-1.5 text-[12px] text-navy-2">
              下单购买或续费套餐时，可在收银台直接选择「余额支付」
            </p>
          </div>

          <Link
            to="/agent"
            className="pressable flex items-center justify-between gap-4 p-5 hover:bg-brand-wash"
          >
            <div className="min-w-0">
              <p className="flex items-center gap-1.5 text-[13px] text-navy-2">
                <Gift className="h-4 w-4 text-brand" aria-hidden />
                <span>推广与邀请返佣</span>
              </p>
              <p className="mt-1.5 text-[15px] font-medium text-navy">
                邀请同行使用，佣金到期自动转入余额
              </p>
              <p className="mt-1 text-[12px] text-navy-2">查看邀请链接、专属二维码与佣金明细</p>
            </div>
            <ChevronRight className="h-4 w-4 shrink-0 text-navy-2" aria-hidden />
          </Link>
        </div>
      </section>

      {/* 余额明细 */}
      <section aria-label="余额变动明细">
        <SectionTitle
          action={
            <Link to="/orders" className="inline-flex items-center gap-1 text-[13px] text-brand hover:underline">
              <ReceiptText className="h-3.5 w-3.5" aria-hidden />
              查看全部订单
            </Link>
          }
        >
          余额明细
        </SectionTitle>

        {q.isLoading ? (
          <CardSkeleton rows={4} />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : items.length === 0 ? (
          <Empty title="暂无余额变动记录" desc="充值、使用余额支付套餐或佣金结算入账后会记录在这里。" />
        ) : (
          <>
            <div className="card hidden overflow-x-auto md:block">
              <table className="mk-table">
                <thead>
                  <tr>
                    <th>类型与说明</th>
                    <th>关联单号</th>
                    <th className="num-col">变动金额</th>
                    <th className="num-col">变动后余额</th>
                    <th className="num-col">时间</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it) => (
                    <tr key={it.id} className="hover:bg-brand-wash">
                      <td className="font-medium text-navy">{it.remark || KIND[it.kind] || it.kind}</td>
                      <td className="font-mono text-[13px] text-navy-2">{it.ref || '—'}</td>
                      <td
                        className={cn(
                          'num-col font-medium',
                          it.delta_cents > 0 ? 'text-brand' : 'text-navy',
                        )}
                      >
                        {yuan(it.delta_cents, { sign: true })} 元
                      </td>
                      <td className="num-col text-navy-2">¥{yuan(it.balance_after)}</td>
                      <td className="num-col text-navy-2">{dateTime(it.created_at, true)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <ul className="card divide-y divide-mist md:hidden">
              {items.map((it) => (
                <li key={it.id} className="flex items-center gap-3 px-4 py-3">
                  <span
                    className={cn(
                      'flex h-8 w-8 shrink-0 items-center justify-center rounded-full',
                      it.delta_cents > 0 ? 'bg-brand-tint text-brand-deep' : 'bg-ground-2 text-navy-2',
                    )}
                  >
                    {it.delta_cents > 0 ? <ArrowDownLeft className="h-4 w-4" aria-hidden /> : <ArrowUpRight className="h-4 w-4" aria-hidden />}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-medium text-navy">{it.remark || KIND[it.kind] || it.kind}</span>
                    <span className="block text-[12px] text-navy-2 num">
                      {dateTime(it.created_at)} · 余额 ¥{yuan(it.balance_after)}
                    </span>
                  </span>
                  <span className={cn('shrink-0 font-semibold num', it.delta_cents > 0 ? 'text-brand' : 'text-navy')}>
                    {yuan(it.delta_cents, { sign: true })}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}

        {q.hasNextPage && (
          <div className="mt-4 flex justify-center">
            <Button variant="outline" loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
              加载更多
            </Button>
          </div>
        )}
      </section>
    </div>
  )
}
