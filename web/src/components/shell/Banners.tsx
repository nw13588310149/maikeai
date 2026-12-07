import { Megaphone, RefreshCw, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'

import { Button, buttonClass } from '@/components/ui/button'
import { useAuth, useSite } from '@/lib/auth'
import { usePendingReviewCount, useWorkspace } from '@/lib/queries'
import { subscriptionNotice } from '@/lib/studio'
import { useContentCounts } from '@/lib/studioQueries'
import { hardReload, watchVersion } from '@/lib/version'

export function AnnouncementBar() {
  const { data } = useSite()
  const text = data?.announcement?.enabled ? data.announcement.text : ''
  const key = `mk_ann_closed_${text.length}_${text.slice(0, 16)}`
  const [closed, setClosed] = useState(() => {
    try { return !!sessionStorage.getItem(key) } catch { return false }
  })
  if (!text || closed) return null
  return (
    <div className="mb-5 flex items-start gap-2.5 rounded-2xl bg-brand-tint px-4 py-3 text-[14px] text-navy">
      <Megaphone className="mt-0.5 h-4 w-4 shrink-0 text-brand" aria-hidden />
      <p className="min-w-0 flex-1 leading-[22px]">{text}</p>
      <button
        type="button"
        aria-label="关闭公告"
        className="hit -mr-1.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-navy-2 hover:bg-white hover:text-navy cursor-pointer"
        onClick={() => {
          setClosed(true)
          try { sessionStorage.setItem(key, '1') } catch { /* 忽略 */ }
        }}
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  )
}

/**
 * 套餐状态条（契约 22.4）：到期后只说真实会停下来的东西——排好没发的内容、等你确认的回复，不做倒计时。
 * 快到期（3 天内）时提前说一声。在套餐页和支付流程里不重复出现。
 * 到期是一件要你拿主意的事，用暖橙；快到期只是提醒，用浅蓝。
 */
export function SubscriptionBar() {
  const { user } = useAuth()
  const { data: ws } = useWorkspace(!!user)
  const { data: counts } = useContentCounts(!!user)
  const { data: pendingReplies } = usePendingReviewCount()
  const { pathname } = useLocation()
  const notice = subscriptionNotice(ws?.subscription, { scheduled: counts?.scheduled, replies: pendingReplies })
  if (!notice || /^\/(plan|pay|orders|wallet|redeem)/.test(pathname)) return null

  const expired = notice.kind === 'expired'
  return (
    <div className={expired ? 'bg-sun-tint text-sun-deep' : 'bg-brand-tint text-navy'} role="status">
      <div className="mx-auto flex w-full max-w-[1240px] flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5 text-[14px] lg:px-8">
        <p className="min-w-0 flex-1 font-medium">{notice.text}</p>
        <Link to="/plan" className={buttonClass(expired ? 'primary' : 'accent', 'sm', 'shrink-0')}>
          {expired ? '恢复团队' : '看看套餐'}
        </Link>
      </div>
    </div>
  )
}

export function VersionBanner() {
  const [next, setNext] = useState<string | null>(null)
  useEffect(() => watchVersion(setNext), [])
  if (!next) return null
  return (
    <div
      role="status"
      className="fixed bottom-4 right-4 z-toast flex max-w-sm items-center gap-3 rounded-2xl bg-navy py-3 pl-4 pr-3 text-[14px] text-white shadow-pop"
    >
      <RefreshCw className="h-4 w-4 shrink-0" aria-hidden />
      <p className="min-w-0 flex-1">发现新版本，刷新后即可使用</p>
      <Button size="sm" variant="accent" onClick={hardReload}>立即刷新</Button>
    </div>
  )
}
