/**
 * 总览页最上面的「今天这一件事」：一句问候，一句话说清现在最该做什么，配这一屏唯一的主按钮。
 * 没有要商家动手的事时不硬塞主按钮，换成一句「今天不用你操心」和一个次级按钮。
 */

import { ArrowRight, RefreshCw } from 'lucide-react'
import { useMemo, type ReactNode } from 'react'

import { Button, LinkButton } from '@/components/ui/button'
import { useAuth } from '@/lib/auth'
import { dayParts } from '@/lib/calendar'
import { useAccounts, usePendingReviewCount, useWorkspace } from '@/lib/queries'
import { subscriptionNotice } from '@/lib/studio'
import { useChecklist, useContentCounts, useContents, useTeam } from '@/lib/studioQueries'

import { greetingWord, pickTodo } from './logic'
import { failing, firstLoading } from './parts'

/** 问候那一行：钟点、称呼、今天几月几日星期几；轮到商家时带一个橙色的「轮到你」。 */
export function Greeting({ name, turn }: { name: string; turn?: boolean }) {
  const today = useMemo(() => dayParts(), [])
  return (
    <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[14px] leading-[22px] text-navy-2">
      <span>
        {greetingWord()}
        {name ? `，${name}` : ''}
      </span>
      <span aria-hidden className="h-1 w-1 rounded-full bg-mist-3" />
      <span>
        {today.month}月{today.day}日 {today.weekdayName}
      </span>
      {turn && (
        <span className="pill pill-warning">
          <span className="h-1.5 w-1.5 rounded-full bg-sun" aria-hidden />
          轮到你
        </span>
      )}
    </p>
  )
}

function HeroFrame({ greeting, title, note, action }: { greeting: ReactNode; title: ReactNode; note: ReactNode; action?: ReactNode }) {
  return (
    <section aria-label="今天这一件事" className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
      <div className="min-w-0 flex-1 basis-[320px]">
        {greeting}
        {/* 标题里会带账号名，手机上可能折成两行：均衡折行，不让最后一行只剩一个字 */}
        <div className="sky-display mt-1.5 text-[24px] leading-8 text-navy [text-wrap:balance] sm:text-[28px] sm:leading-9">{title}</div>
        <div className="mt-1 max-w-[40em] text-[14px] leading-[22px] text-navy-2 [text-wrap:pretty]">{note}</div>
      </div>
      {action && <div className="w-full shrink-0 sm:w-auto">{action}</div>}
    </section>
  )
}

const WIDE = 'w-full sm:w-auto'

export function TodayHero({ onPreview }: { onPreview: (id: number) => void }) {
  const { user } = useAuth()
  const wsQ = useWorkspace(!!user)
  const checklistQ = useChecklist()
  const countsQ = useContentCounts()
  const repliesQ = usePendingReviewCount()
  const teamQ = useTeam()
  // 只用来把「接账号」那句话说准（是没接过，还是接过的要重新登录）；它没回来不挡这一块
  const accountsQ = useAccounts()
  // 和「等你拍板」用同一个查询，主按钮直接打开排在最前面的那一条
  const draftsQ = useContents({ stage: 'review', size: 3 })

  const name = wsQ.data?.name || user?.nickname || user?.username || ''
  const sources = [checklistQ, countsQ, repliesQ, teamQ]
  const loading = firstLoading(wsQ) || sources.some(firstLoading)

  if (loading) {
    return (
      <HeroFrame
        greeting={<Greeting name={name} />}
        title={<div className="skeleton h-8 w-[min(320px,80%)] sm:h-9" aria-hidden />}
        note={<div className="skeleton mt-2 h-4 w-[min(420px,95%)]" aria-hidden />}
      />
    )
  }

  const expired = subscriptionNotice(wsQ.data?.subscription, {})?.kind === 'expired'
  const todo = pickTodo({ checklist: checklistQ.data, counts: countsQ.data, replies: repliesQ.data, team: teamQ.data, expired, accounts: accountsQ.data })
  const failed = sources.filter(failing)

  // 有数据没拿到时，不能凭剩下的一半就说「今天不用你操心」
  if (failed.length > 0 && !todo.turn) {
    return (
      <HeroFrame
        greeting={<Greeting name={name} />}
        title="今天的情况没加载全"
        note="有几项数据没拿到，可能是网络不太稳。下面能看的先看，或者点一下重试。"
        action={
          <Button variant="outline" size="lg" className={WIDE} icon={<RefreshCw className="h-4 w-4" />} onClick={() => failed.forEach((q) => void q.refetch())}>
            重试
          </Button>
        }
      />
    )
  }

  const arrow = <ArrowRight className="h-4 w-4" aria-hidden />
  const firstDraft = draftsQ.data?.items[0]
  let action: ReactNode
  if (todo.kind === 'expired' && todo.cta) {
    // 到期提示条里已经有主按钮「恢复团队」，这里只放一个去处，不再放第二个主按钮
    action = (
      <LinkButton to={todo.cta.to} variant="outline" size="lg" className={WIDE}>
        {todo.cta.label}
      </LinkButton>
    )
  } else if (todo.kind === 'approve' && firstDraft) {
    action = (
      <Button size="lg" className={`${WIDE} flex-row-reverse`} icon={arrow} onClick={() => onPreview(firstDraft.id)}>
        {(countsQ.data?.review ?? 0) > 1 ? '看第一条' : '看这一条'}
      </Button>
    )
  } else if (todo.cta) {
    action = (
      <LinkButton to={todo.cta.to} size="lg" className={`${WIDE} flex-row-reverse`} icon={arrow}>
        {todo.cta.label}
      </LinkButton>
    )
  } else {
    action = (
      <LinkButton to="/" variant="secondary" size="lg" className={WIDE}>
        跟助手说点什么
      </LinkButton>
    )
  }

  return <HeroFrame greeting={<Greeting name={name} turn={todo.turn} />} title={todo.title} note={todo.note} action={action} />
}
