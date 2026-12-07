import { ExternalLink, KeyRound } from 'lucide-react'

import { LinkButton, buttonClass } from '@/components/ui/button'
import { Pill } from '@/components/ui/data'
import { Notice } from '@/components/ui/feedback'
import { cn } from '@/lib/cn'

import { redeemPath } from './payGuide'

/**
 * 卡密引导：收银台和充值页最上面的一块浅蓝色块，放在卡片里用。
 * 卡密兑换后马上到账，不用等客服核对。这一块的按钮不做主按钮，主按钮留给页面自己的「去付款」。
 */
export function CardKeyGuide({
  kind,
  orderNo,
  shopUrl,
  balancePay,
  className,
}: {
  kind: 'plan' | 'recharge'
  orderNo?: string | null
  shopUrl?: string | null
  balancePay?: boolean
  className?: string
}) {
  const title = kind === 'recharge' ? '卡密充值' : '卡密支付'
  const steps = [
    shopUrl ? (kind === 'plan' ? '去官方小铺购买卡密（套餐卡或余额卡）' : '去官方小铺购买余额卡') : '向客服或代理购买卡密',
    '回到本站「兑换卡密」，输入卡密',
    kind === 'recharge'
      ? orderNo
        ? '余额马上到账，这笔充值订单不用再付'
        : '余额马上到账'
      : balancePay
        ? '套餐卡直接延长套餐有效期；余额卡到账后回到这笔订单，选「余额支付」'
        : '套餐卡直接延长套餐有效期，这笔订单不用再付',
  ]
  return (
    <section aria-label={title} className={cn('rounded-xl bg-brand-wash p-4', className)}>
      <div className="flex items-start gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-tint text-brand" aria-hidden>
          <KeyRound className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="flex flex-wrap items-center gap-2 text-[15px] font-bold leading-6 text-navy">
            <span>{title}</span>
            <Pill tone="accent">推荐</Pill>
          </h2>
          <p className="text-[13px] leading-5 text-navy-2">兑换后马上到账，不用等客服核对，什么时候都能用。</p>
        </div>
      </div>
      <ol className="mt-3.5 space-y-2">
        {steps.map((text, i) => (
          <li key={text} className="flex gap-2.5 text-[13px] leading-5 text-navy">
            <span className="sky-num flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-white text-[12px] leading-none text-brand-deep" aria-hidden>
              {i + 1}
            </span>
            <span className="min-w-0">{text}</span>
          </li>
        ))}
      </ol>
      <div className="mt-4 flex flex-wrap gap-2">
        {shopUrl && (
          <a href={shopUrl} target="_blank" rel="noopener noreferrer" className={buttonClass('secondary', 'md')}>
            去小铺买卡密
            <ExternalLink className="h-4 w-4" aria-hidden />
          </a>
        )}
        <LinkButton to={redeemPath(orderNo)} variant={shopUrl ? 'outline' : 'secondary'}>
          {shopUrl ? '已有卡密，去兑换' : '用卡密兑换'}
        </LinkButton>
      </div>
    </section>
  )
}

/** 微信、支付宝要人工核对时的提醒：选之前、付之前都要看得到 */
export function SlowPayNotice({ hours, className }: { hours?: string | null; className?: string }) {
  return (
    <Notice kind="info" className={className}>
      微信、支付宝付款后要等客服人工核对，<strong className="font-semibold">不能及时到账</strong>
      {hours ? `（客服时间：${hours}，其余时间要等客服上线）` : ''}。着急用的话请用卡密，兑换后马上到账。
    </Notice>
  )
}
