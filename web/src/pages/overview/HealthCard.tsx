/**
 * 账号和脉客助手：一行说清健康状况。全部正常就是一句绿色的话；
 * 有账号要重新登录、被暂停，或者脉客助手不在线，各列一行（橙色，点了去账号页）。
 * 一个账号都没有时直接给「登录小红书 / 抖音账号」的入口。
 * 数据是 `/accounts` 和 `/runners` 两个列表，各自加载、各自出错。
 */

import { Check, ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'

import { LinkButton } from '@/components/ui/button'
import { cn } from '@/lib/cn'
import { useAccounts, useRunners } from '@/lib/queries'

import { summarizeHealth, type HealthLine } from './logic'
import { BlockError, CardHead } from './parts'

function OkMark() {
  return (
    <span className="flex h-5 w-5 items-center justify-center rounded-full bg-ok-tint text-ok-deep">
      <Check className="h-3 w-3" strokeWidth={3.5} />
    </span>
  )
}

function Line({ line }: { line: HealthLine }) {
  const body = (
    <>
      <span className="flex h-[22px] w-5 shrink-0 items-center justify-center" aria-hidden>
        {line.tone === 'ok' ? <OkMark /> : <span className={cn('h-2 w-2 rounded-full', line.tone === 'turn' ? 'bg-sun' : 'bg-mist-3')} />}
      </span>
      <span className={cn('min-w-0 flex-1 text-[14px] leading-[22px]', line.tone === 'turn' ? 'text-sun-deep' : line.tone === 'ok' ? 'text-navy' : 'text-navy-2')}>
        {line.text}
      </span>
      {line.to && <ChevronRight className="mt-[3px] h-4 w-4 shrink-0 text-navy-3" aria-hidden />}
    </>
  )
  if (line.to) {
    return (
      <li>
        <Link to={line.to} className="-mx-2 flex items-start gap-2.5 rounded-xl px-2 py-2 hover:bg-ground">
          {body}
        </Link>
      </li>
    )
  }
  return <li className="flex items-start gap-2.5 py-2">{body}</li>
}

export function HealthCard({ className }: { className?: string }) {
  const accountsQ = useAccounts()
  const runnersQ = useRunners()
  const loading = (!accountsQ.data && accountsQ.isLoading) || (!runnersQ.data && runnersQ.isLoading)
  const health = summarizeHealth(accountsQ.data, runnersQ.data)

  return (
    <section aria-label="账号和脉客助手" className={cn('card p-5', className)}>
      <CardHead title="账号和脉客助手" link={{ to: '/accounts', label: '管理' }} />
      {loading ? (
        <div className="mt-4 space-y-3" aria-hidden>
          <div className="skeleton h-4 w-4/5" />
          <div className="skeleton h-4 w-3/5" />
        </div>
      ) : health.allGood ? (
        <p className="mt-3 flex items-start gap-2.5 text-[14px] font-medium leading-[22px] text-ok-deep">
          <span className="flex h-[22px] shrink-0 items-center" aria-hidden>
            <OkMark />
          </span>
          账号都正常，脉客助手在线
        </p>
      ) : (
        <>
          <ul className="mt-1.5">
            {health.lines.map((line) => (
              <Line key={line.key} line={line} />
            ))}
          </ul>
          {health.noAccounts && (
            <LinkButton to="/accounts?connect=1" variant="secondary" size="sm" className="mt-2">
              登录小红书 / 抖音账号
            </LinkButton>
          )}
          {!accountsQ.data && !!accountsQ.error && <BlockError className="mt-2" what="账号的情况" error={accountsQ.error} onRetry={() => void accountsQ.refetch()} />}
          {!runnersQ.data && !!runnersQ.error && <BlockError className="mt-2" what="脉客助手的状态" error={runnersQ.error} onRetry={() => void runnersQ.refetch()} />}
        </>
      )}
    </section>
  )
}
