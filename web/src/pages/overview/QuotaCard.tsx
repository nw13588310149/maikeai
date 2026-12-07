/**
 * AI 额度：这个月还剩多少、用了多少，一条细进度条。整张卡片点了去套餐页。
 * 数字是 `/workspace` 订阅信息里的 `ai_units`、`ai_used`（按自然月累计，契约第 1 节），不写死。
 */

import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'

import { ProgressBar } from '@/components/ui/feedback'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { useWorkspace } from '@/lib/queries'

import { quotaOf } from './logic'
import { BlockError, CARD_TITLE } from './parts'

const count = (n: number) => n.toLocaleString('zh-CN')

export function QuotaCard({ className }: { className?: string }) {
  const { user } = useAuth()
  const { data: ws, error, refetch } = useWorkspace(!!user)

  if (!ws) {
    return (
      <section aria-label="本月 AI 额度" className={cn('card p-5', className)}>
        <h2 className={CARD_TITLE}>本月 AI 额度</h2>
        {error ? (
          <BlockError className="mt-3" what="额度" error={error} onRetry={() => void refetch()} />
        ) : (
          <div className="mt-4 space-y-3" aria-hidden>
            <div className="skeleton h-7 w-28" />
            <div className="skeleton h-1.5 w-full rounded-full" />
          </div>
        )}
      </section>
    )
  }

  const quota = quotaOf(ws.subscription)
  return (
    <Link to="/plan" aria-label="本月 AI 额度，去套餐与用量看明细" className={cn('card pressable block p-5 hover:shadow-float', className)}>
      <div className="flex items-center justify-between gap-3">
        <h2 className={CARD_TITLE}>本月 AI 额度</h2>
        <span className="inline-flex shrink-0 items-center gap-0.5 text-[13px] font-medium text-brand">
          套餐与用量
          <ChevronRight className="h-3.5 w-3.5" aria-hidden />
        </span>
      </div>
      {quota ? (
        <>
          <p className="mt-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="flex items-baseline gap-1.5">
              <span className="text-[13px] leading-5 text-navy-2">还剩</span>
              <span className="sky-num text-[28px] leading-none text-navy">{count(quota.left)}</span>
            </span>
            <span className="num text-[13px] leading-5 text-navy-3">
              已用 {count(quota.used)} / {count(quota.total)}
            </span>
          </p>
          <ProgressBar className="mt-3" value={quota.used} max={quota.total} label="本月 AI 额度已用比例" tone={quota.low ? 'alert' : 'work'} />
          {quota.low && (
            <p className="mt-2.5 text-[13px] leading-5 text-sun-deep">
              {quota.left > 0 ? '快用完了。用完后 AI 的活会停下，下月 1 日恢复；换高一档的套餐可以马上提高。' : '这个月的额度用完了，AI 的活已经停下，下月 1 日恢复；换高一档的套餐可以马上提高。'}
            </p>
          )}
        </>
      ) : (
        <p className="mt-3 text-[14px] leading-[22px] text-navy-2">还没有套餐。选一个，团队就能开工。</p>
      )}
    </Link>
  )
}
