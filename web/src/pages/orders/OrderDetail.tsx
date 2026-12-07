import { useQuery } from '@tanstack/react-query'
import { Copy } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { LinkButton } from '@/components/ui/button'
import { KV, Pill } from '@/components/ui/data'
import { ErrorState, PageLoading } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { dateTime, yuan } from '@/lib/format'
import type { Order } from '@/lib/types'
import { copyText } from '@/pages/me/Help'

import { ORDER_TONE } from './Orders'

const CHANNEL: Record<string, string> = {
  alipay: '支付宝',
  wechat: '微信支付',
  wechatAppPay: '微信 App 支付',
  shengpay: '盛付通',
  lakalapay: '拉卡拉',
  bank: '银行转账',
  admin: '后台开通',
  balance: '账户余额',
  cardkey: '卡密兑换',
  mock: '模拟支付',
  invite: '邀请赠送',
}

export default function OrderDetail() {
  const { no = '' } = useParams()
  const q = useQuery({ queryKey: ['order', no], queryFn: () => api.get<Order>(`/orders/${no}`) })

  if (q.isLoading) {
    return (
      <div className="page-narrow">
        <PageHeader title="订单详情" back="/orders" />
        <PageLoading />
      </div>
    )
  }
  if (q.isError || !q.data) {
    return (
      <div className="page-narrow">
        <PageHeader title="订单详情" back="/orders" />
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      </div>
    )
  }

  const o = q.data
  return (
    <div className="page-narrow space-y-4">
      <PageHeader title="订单详情" back="/orders" />

      <section className="card p-5 text-center">
        <Pill tone={ORDER_TONE[o.status] ?? 'neutral'}>{o.status_text}</Pill>
        <p className="mt-2 text-[14px] text-navy-2">{o.title}</p>
        <p className="mt-1 text-[30px] font-semibold text-navy num">¥{yuan(o.amount_cents)}</p>
        {o.refunded_cents > 0 && <p className="mt-1 text-[13px] text-sun-deep num">已退款 ¥{yuan(o.refunded_cents)}</p>}
      </section>

      <section className="card divide-y divide-mist px-5">
        <KV label="订单号">
          <button
            type="button"
            className="inline-flex items-center gap-1.5 font-mono text-[13px] cursor-pointer"
            onClick={() => void copyText(o.order_no, '订单号已复制')}
          >
            {o.order_no}
            <Copy className="h-3.5 w-3.5 text-navy-2" aria-hidden />
          </button>
        </KV>
        {o.days > 0 && <KV label="套餐有效天数">{o.days} 天</KV>}
        {o.bonus_cents > 0 && <KV label="充值赠送">¥{yuan(o.bonus_cents)}</KV>}
        {o.pay_channel && <KV label="支付方式">{CHANNEL[o.pay_channel] || o.pay_channel}</KV>}
        <KV label="下单时间">{dateTime(o.created_at, true)}</KV>
        {o.paid_at && <KV label="支付时间">{dateTime(o.paid_at, true)}</KV>}
        {o.closed_at && <KV label="关闭时间">{dateTime(o.closed_at, true)}</KV>}
      </section>

      {o.status === 0 && (
        <LinkButton to={`/pay/${o.order_no}`} block size="lg" variant="primary">
          继续支付
        </LinkButton>
      )}
      <p className="text-center text-[12px] text-navy-2">
        对这笔订单有疑问？请前往
        <Link to="/help" className="mx-1 text-brand hover:underline">帮助与客服</Link>
        并提供订单号。
      </p>
    </div>
  )
}
