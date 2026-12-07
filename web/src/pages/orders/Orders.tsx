import { useInfiniteQuery } from '@tanstack/react-query'
import { ReceiptText } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button, LinkButton } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { Pill } from '@/components/ui/data'
import { CardSkeleton, Empty, ErrorState } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { dateTime, formatCount, yuan } from '@/lib/format'
import type { PillTone } from '@/lib/labels'
import type { Order, Paged } from '@/lib/types'

export const ORDER_TONE: Record<number, PillTone> = {
  0: 'warning',
  1: 'positive',
  2: 'neutral',
  3: 'negative',
  4: 'accent',
}

type Filter = 'all' | 'pending' | 'paid'

export default function Orders() {
  const [filter, setFilter] = useState<Filter>('all')
  const status = filter === 'pending' ? 0 : filter === 'paid' ? 1 : undefined

  const q = useInfiniteQuery({
    queryKey: ['orders', filter],
    queryFn: ({ pageParam }) => api.get<Paged<Order>>('/orders', { page: pageParam, size: 20, status }),
    initialPageParam: 1,
    getNextPageParam: (last, all) => (all.reduce((n, p) => n + p.items.length, 0) < last.total ? all.length + 1 : undefined),
  })

  const items = q.data?.pages.flatMap((p) => p.items) || []
  const total = q.data?.pages[0]?.total ?? items.length

  return (
    <div>
      <PageHeader
        title="订单记录"
        subtitle={`共 ${formatCount(total)} 笔订单，包含套餐购买、余额充值与卡密兑换记录`}
        actions={<LinkButton to="/plan" variant="primary" size="md">选购套餐</LinkButton>}
      />

      <div className="mb-4 flex items-center justify-between gap-3">
        <Segmented<Filter>
          value={filter}
          onChange={setFilter}
          options={[
            { value: 'all', label: '全部' },
            { value: 'pending', label: '待支付' },
            { value: 'paid', label: '已支付' },
          ]}
        />
      </div>

      {q.isLoading ? (
        <CardSkeleton rows={4} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : items.length === 0 ? (
        <Empty
          icon={<ReceiptText className="h-6 w-6" />}
          title="暂无订单记录"
          desc="购买或续费套餐后，订单与账单明细会集中展示在这里。"
          action={<LinkButton to="/plan" variant="primary">查看套餐</LinkButton>}
        />
      ) : (
        <>
          {/* 桌面端表格 */}
          <div className="card hidden overflow-x-auto md:block">
            <table className="mk-table">
              <thead>
                <tr>
                  <th>订单内容</th>
                  <th>订单号</th>
                  <th>状态</th>
                  <th className="num-col">金额</th>
                  <th className="num-col">下单时间</th>
                  <th className="text-right">操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((o) => {
                  const target = o.status === 0 ? `/pay/${o.order_no}` : `/orders/${o.order_no}`
                  return (
                    <tr key={o.order_no} className="hover:bg-brand-wash">
                      <td className="font-medium text-navy">
                        <Link to={target} className="hover:text-brand">{o.title}</Link>
                      </td>
                      <td className="font-mono text-[13px] text-navy-2">{o.order_no}</td>
                      <td>
                        <Pill tone={ORDER_TONE[o.status] ?? 'neutral'}>{o.status_text}</Pill>
                      </td>
                      <td className="num-col font-medium text-navy">¥{yuan(o.amount_cents)}</td>
                      <td className="num-col text-navy-2">{dateTime(o.created_at, true)}</td>
                      <td className="text-right">
                        <Link to={target} className="text-[13px] font-medium text-brand hover:underline">
                          {o.status === 0 ? '去支付' : '详情'}
                        </Link>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {/* 手机端两行卡片列表 */}
          <ul className="space-y-2.5 md:hidden">
            {items.map((o) => {
              const target = o.status === 0 ? `/pay/${o.order_no}` : `/orders/${o.order_no}`
              return (
                <li key={o.order_no}>
                  <Link to={target} className="card pressable block p-4">
                    <div className="flex items-start justify-between gap-3">
                      <span className="min-w-0 truncate text-[14px] font-medium text-navy">{o.title}</span>
                      <Pill tone={ORDER_TONE[o.status] ?? 'neutral'}>{o.status_text}</Pill>
                    </div>
                    <div className="mt-2 flex items-baseline justify-between gap-2 text-[13px] text-navy-2">
                      <span className="num">{dateTime(o.created_at)}</span>
                      <span className="text-[16px] font-semibold text-navy num">¥{yuan(o.amount_cents)}</span>
                    </div>
                    {o.status === 0 && <p className="mt-1.5 text-[13px] font-medium text-brand">去支付</p>}
                  </Link>
                </li>
              )
            })}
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
    </div>
  )
}
