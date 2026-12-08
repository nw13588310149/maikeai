/**
 * 账号页顶部的总开关（契约第 28.1 节的 GET /automation、POST /automation/pause|resume）。
 * 商家的急停：一句话说现在的状态，旁边是今天各动作做了多少，右边「全部暂停」。
 * 平时用次级按钮，不抢主按钮；暂停后整条换成「轮到你」的橙色语义，按钮变成「恢复」。
 * 它只管互动类操作，发布不受它管（要停发布得去团队页暂停团队），确认框里说清楚。
 * 说「正在干活」之前先看是不是真的能干：套餐到期、脉客助手都不在线、账号都要先处理时，如实说 AI 现在做不了事（见 shared.tsx 的 workState）。
 */
import { Pause, Play, ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'

import { Button, LinkButton } from '@/components/ui/button'
import { toast } from '@/components/ui/feedback'
import { useConfirm } from '@/components/ui/overlay'
import { ApiError } from '@/lib/api'
import { ACTION_ORDER, ACTION_SHORT, ACTION_UNITS, useAutomation, useToggleAutomation, type ActionKey } from '@/lib/automation'
import { cn } from '@/lib/cn'
import { relative } from '@/lib/format'
import { useAccounts, useWorkspace } from '@/lib/queries'

import { errorText, workState } from './shared'

/** 「今天：浏览 12 分钟 · 点赞 4 次」里只列做过的 */
export function todayParts(today: Partial<Record<ActionKey, number>>): string[] {
  return ACTION_ORDER.filter((a) => (today[a] ?? 0) > 0).map((a) => `${ACTION_SHORT[a]} ${today[a]} ${ACTION_UNITS[a]}`)
}

export function AutomationBar({ className }: { className?: string }) {
  const { data, isError } = useAutomation()
  const { data: ws } = useWorkspace()
  const { data: accounts } = useAccounts()
  const expired = !!ws?.subscription && !ws.subscription.active
  const toggle = useToggleAutomation()
  const confirm = useConfirm()

  // 接口还没开放时不显示这一条，不占地方也不报错
  if (isError || !data) return null

  const run = async (what: 'pause' | 'resume') => {
    try {
      await toggle.mutateAsync(what)
      toast.success(what === 'pause' ? '已全部暂停，AI 不再开始新的互动' : '已恢复，AI 接着按你的授权干活')
    } catch (e) {
      // 套餐到期由全局统一提示并带去套餐页
      if (!(e instanceof ApiError && e.code === 'subscription_required')) toast.error(errorText(e))
    }
  }

  const pause = async () => {
    const yes = await confirm.ask({
      title: '暂停所有账号的 AI 互动',
      confirmText: '全部暂停',
      body: (
        <>
          <p>暂停后，所有账号的浏览、点赞、收藏、关注、评论、回复和私信都不再开始新的；正在做的那一件会做完。</p>
          <p className="mt-2">
            发布不受它管：排好的内容还会按时发出去。要连发布一起停，去
            <Link to="/team" className="font-medium text-brand hover:text-brand-deep">
              团队页
            </Link>
            暂停团队。
          </p>
          <p className="mt-2">各账号的授权设置不会变，随时可以点「恢复」接着来。</p>
        </>
      ),
    })
    if (yes) await run('pause')
  }

  const parts = todayParts(data.today)
  const todayText = parts.length ? `今天：${parts.join(' · ')}` : '今天还没有用账号做过事。'

  // 套餐到期时团队是停着的；脉客助手都不在线、账号都要先处理时 AI 也做不了事：都不能说「正在干活」。
  // 这时仍然可以暂停（契约第 28.1 节），套餐到期的恢复要先续费
  const work = accounts ? workState(accounts) : 'working'
  const stopped = expired
    ? { title: '套餐到期了，AI 现在不会用账号做事', note: '续费后会接着按你的授权干活。' }
    : work === 'offline'
      ? { title: '脉客助手不在线，AI 现在用不了账号', note: '打开那台电脑上的脉客助手，AI 会接着按你的授权干活。' }
      : work === 'blocked'
        ? { title: '现在没有账号能用，AI 做不了事', note: '把下面的账号处理好，AI 会接着按你的授权干活。' }
        : null
  if (stopped && !data.paused) {
    return (
      <section className={cn('card flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl p-4 lg:px-5', className)} aria-label="AI 互动的总开关">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-ground-2 text-navy-3" aria-hidden>
          <Pause className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1 basis-[16em]" role="status">
          <p className="text-[15px] font-semibold leading-6 text-navy">{stopped.title}</p>
          <p className="num text-[13px] leading-5 text-navy-2">
            {stopped.note}
            {todayText}
          </p>
        </div>
        <Button variant="outline" loading={toggle.isPending} icon={<Pause className="h-4 w-4" />} onClick={() => void pause()}>
          全部暂停
        </Button>
        {confirm.node}
      </section>
    )
  }

  return (
    <section className={cn('flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl p-4 lg:px-5', data.paused ? 'bg-sun-wash' : 'card', className)} aria-label="AI 互动的总开关">
      <span className={cn('flex h-10 w-10 shrink-0 items-center justify-center rounded-xl', data.paused ? 'bg-sun-tint text-sun-deep' : 'bg-brand-tint text-brand')} aria-hidden>
        {data.paused ? <Pause className="h-5 w-5" /> : <ShieldCheck className="h-5 w-5" />}
      </span>
      <div className="min-w-0 flex-1 basis-[16em]" role="status">
        <p className={cn('text-[15px] font-semibold leading-6', data.paused ? 'text-sun-deep' : 'text-navy')}>{data.paused ? '已全部暂停' : 'AI 正在按你的授权干活'}</p>
        <p className="num text-[13px] leading-5 text-navy-2">
          {data.paused
            ? `所有账号的互动都停着${data.paused_at ? `（${relative(data.paused_at)}暂停的）` : ''}，发布不受影响。${expired ? '续费后才能恢复。' : '点「恢复」接着来。'}`
            : todayText}
        </p>
      </div>
      {data.paused && expired ? (
        <LinkButton to="/plan" variant="outline">
          去续费
        </LinkButton>
      ) : data.paused ? (
        <Button variant="outline" loading={toggle.isPending} icon={<Play className="h-4 w-4" />} onClick={() => void run('resume')}>
          恢复
        </Button>
      ) : (
        <Button variant="outline" loading={toggle.isPending} icon={<Pause className="h-4 w-4" />} onClick={() => void pause()}>
          全部暂停
        </Button>
      )}
      {confirm.node}
    </section>
  )
}
