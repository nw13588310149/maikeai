/** 总览页各区块共用的小零件：卡片头、出错的一行。 */

import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { isNotOpen, NOT_OPEN_TEXT } from '@/lib/api'
import { cn } from '@/lib/cn'

export const TEXT_LINK = 'hit inline-flex shrink-0 items-center gap-1 text-[13px] font-medium text-brand hover:text-brand-deep'
export const CARD_TITLE = 'text-[16px] font-bold leading-6 text-navy'

/** 卡片头：左边标题（可带数字或标签），右边最多一个文字链接。 */
export function CardHead({ title, extra, link }: { title: string; extra?: ReactNode; link?: { to: string; label: string } }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <div className="flex min-w-0 items-center gap-2">
        <h2 className={CARD_TITLE}>{title}</h2>
        {extra}
      </div>
      {link && (
        <Link to={link.to} className={TEXT_LINK}>
          {link.label}
        </Link>
      )}
    </div>
  )
}

interface QueryLike {
  data: unknown
  isLoading: boolean
  isError: boolean
  failureCount: number
}

/**
 * 第一次请求还没回来。请求失败后 react-query 会自己再试几次（前后要好几秒），那段时间不算「还在加载」：
 * 不能因为一个接口出错，就让依赖它的区块一直停在骨架上。
 */
export function firstLoading(q: QueryLike): boolean {
  return q.isLoading && q.failureCount === 0
}

/** 没拿到数据，而且已经失败过（包括还在自动重试的那段时间）。 */
export function failing(q: QueryLike): boolean {
  return q.data === undefined && (q.isError || q.failureCount > 0)
}

/**
 * 一个区块自己没加载出来时的那一行：说清是哪一块，给「重试」。
 * 接口还没上线（404）时换成「这个功能还没开放」，不给重试，重试也没用。
 */
export function BlockError({ what, error, onRetry, className }: { what: string; error: unknown; onRetry: () => void; className?: string }) {
  const notOpen = isNotOpen(error)
  return (
    <div role="alert" className={cn('flex flex-wrap items-center justify-between gap-x-3 gap-y-2', className)}>
      <p className={cn('min-w-0 text-[14px] leading-[22px]', notOpen ? 'text-navy-2' : 'text-danger-deep')}>
        {notOpen ? `${what}：${NOT_OPEN_TEXT}。` : `${what}没加载出来，可能是网络不太稳。`}
      </p>
      {!notOpen && (
        <Button size="sm" variant="outline" onClick={onRetry}>
          重试
        </Button>
      )}
    </div>
  )
}
