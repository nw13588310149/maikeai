/**
 * 一个平台账号的卡片：它是谁、状态怎么样、在哪台脉客助手上、AI 能用它做什么、今天用它做了几件事。
 * 主要操作是「授权设置」；需要你动手的状态（要重新登录、被平台限制）直接给出按钮；不常用的收在「更多」里。
 */
import { ExternalLink, MonitorPlay, MoreHorizontal, Pause, Play, QrCode, RefreshCw, RotateCw, Settings2, ShieldCheck, Trash2, Monitor } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { Avatar, Pill } from '@/components/ui/data'
import { ACTION_ORDER, ACTION_SHORT, useAccountToday } from '@/lib/automation'
import { cn } from '@/lib/cn'
import { platformName } from '@/lib/labels'
import type { Account, AccountPurpose, PlatformInfo } from '@/lib/types'

import { Callout, MoreMenu, PlatformTag, type MenuItem } from './bits'
import { jobName } from './LivePanel'
import { purposeLabel, purposeOf, PurposePicker, surfaceHint } from './purpose'
import { ACTION_ICONS, accountName, accountStatus, profileUrl, runnerLabel, sentence } from './shared'

export function AccountCard({
  acc,
  platform,
  loginBusy,
  resumeBusy,
  onGrants,
  onLogin,
  onWatchLogin,
  onPause,
  onResume,
  onSettings,
  onCheck,
  onRemove,
  purposeBusy,
  onPurpose,
  onLive,
  onStartRunner,
  runnerStarting,
}: {
  acc: Account
  /** 打开实时查看 */
  onLive?: () => void
  /** 请求同一台 Windows 电脑上的脉客助手上线 */
  onStartRunner?: () => void
  runnerStarting?: boolean
  purposeBusy?: boolean
  onPurpose?: (purpose: AccountPurpose) => void
  platform: PlatformInfo | undefined
  loginBusy: boolean
  resumeBusy: boolean
  onGrants: () => void
  onLogin: () => void
  onWatchLogin: () => void
  onPause: () => void
  onResume: () => void
  onSettings: () => void
  onCheck: () => void
  onRemove: () => void
}) {
  const st = accountStatus(acc)
  const name = accountName(acc)
  const pName = platform?.name || platformName(acc.platform)
  const hasRunner = !!acc.runner_id
  const offline = hasRunner && !acc.runner_online
  const where = runnerLabel(acc)
  const today = useAccountToday(acc.id)
  const loginLabel = acc.state === 'risk_paused' ? '去处理' : acc.state === 'need_login' ? '重新登录' : '去扫码'

  let notice: ReactNode = null
  if (st.needsAction) {
    notice = (
      <Callout
        tone="turn"
        icon={<QrCode className="h-4 w-4" />}
        action={
          !hasRunner ? (
            <Button size="sm" onClick={onSettings}>
              选一台电脑
            </Button>
          ) : offline && onStartRunner ? (
            <Button size="sm" loading={runnerStarting} icon={<Play className="h-3.5 w-3.5" />} onClick={onStartRunner}>
              一键上线
            </Button>
          ) : (
            <Button size="sm" loading={loginBusy} disabled={offline} onClick={onLogin}>
              {loginLabel}
            </Button>
          )
        }
      >
        {hasRunner ? sentence(st.guide) : '这个账号现在没有挂在任何电脑上。先选一台装了脉客助手的电脑，再扫码登录。'}
        {offline && `${where}上的脉客助手现在离线，先打开它再来。`}
      </Callout>
    )
  } else if (acc.state === 'login_pending') {
    notice = (
      <Callout
        tone="turn"
        icon={<QrCode className="h-4 w-4" />}
        action={
          <Button size="sm" onClick={onWatchLogin}>
            去扫码
          </Button>
        }
      >
        {st.guide}
      </Callout>
    )
  } else if (acc.state === 'paused') {
    notice = <Callout icon={<Pause className="h-4 w-4" />}>{st.guide}</Callout>
  } else if (acc.state === 'active' && (!hasRunner || offline)) {
    notice = (
      <Callout
        tone="turn"
        icon={<Monitor className="h-4 w-4" />}
        action={onStartRunner ? <Button size="sm" icon={<Play className="h-3.5 w-3.5" />} onClick={onStartRunner}>一键上线</Button> : undefined}
      >
        {hasRunner
          ? `${where}上的脉客助手现在离线。它在线的时候 AI 才能用这个账号发内容和互动；打开那台电脑上的脉客助手就行。`
          : '这个账号现在没有挂在任何电脑上，AI 用不了它。在「更多 → 账号设置」里选一台装了脉客助手的电脑。'}
      </Callout>
    )
  }

  const url = profileUrl(acc)
  const menu: MenuItem[] = [
    { key: 'settings', label: '账号设置', icon: Settings2, onSelect: onSettings },
    ...(hasRunner && (acc.state === 'active' || acc.state === 'paused') ? [{ key: 'login', label: '重新登录', icon: RefreshCw, onSelect: onLogin }] : []),
    { key: 'check', label: '检查登录状态', icon: RotateCw, onSelect: onCheck },
    ...(url ? [{ key: 'open', label: '在平台上打开', icon: ExternalLink, href: url }] : []),
    { key: 'remove', label: '解绑账号', icon: Trash2, onSelect: onRemove, danger: true },
  ]

  const grants = acc.grants
  const shown = grants ? ACTION_ORDER.filter((a) => grants[a]) : []
  const onCount = shown.filter((a) => grants?.[a]?.enabled).length

  return (
    <article className="card p-5 lg:p-6" aria-label={`${pName}账号 ${name}`}>
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-1 basis-[16em] items-center gap-3">
          <Avatar name={name} src={acc.avatar_url} size={44} />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <h3 className="min-w-0 truncate text-[16px] font-bold leading-6 text-navy">{name}</h3>
              <Pill tone={st.tone}>{st.label}</Pill>
              {acc.current_job && acc.state === 'active' && <Pill tone="accent">正在{jobName(acc.current_job)}</Pill>}
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[13px] leading-5 text-navy-2">
              <PlatformTag code={acc.platform} name={pName} />
              {acc.label && acc.nickname && (
                <>
                  <span aria-hidden>·</span>
                  <span className="min-w-0 truncate">{acc.label}</span>
                </>
              )}
              <span aria-hidden>·</span>
              {hasRunner ? (
                <span className="inline-flex min-w-0 items-center gap-1.5">
                  <span className={cn('h-1.5 w-1.5 shrink-0 rounded-full', acc.runner_online ? 'bg-ok' : 'bg-mist-3')} aria-hidden />
                  <span className="min-w-0 truncate">
                    在{where}上，{acc.runner_online ? '在线' : '离线'}
                  </span>
                </span>
              ) : (
                <span className="text-navy-3">还没选电脑</span>
              )}
            </div>
          </div>
        </div>
        <div className="-mr-1 flex shrink-0 flex-wrap items-center gap-1">
          {onLive && hasRunner && (
            <Button size="sm" variant="ghost" icon={<MonitorPlay className="h-3.5 w-3.5" />} onClick={onLive}>
              看它在干嘛
            </Button>
          )}
          <Button size="sm" variant="secondary" icon={<ShieldCheck className="h-3.5 w-3.5" />} onClick={onGrants}>
            授权设置
          </Button>
          {acc.state === 'active' && (
            <Button size="sm" variant="ghost" icon={<Pause className="h-3.5 w-3.5" />} onClick={onPause}>
              暂停
            </Button>
          )}
          {acc.state === 'paused' && (
            <Button size="sm" variant="ghost" loading={resumeBusy} icon={<Play className="h-3.5 w-3.5" />} onClick={onResume}>
              恢复
            </Button>
          )}
          <MoreMenu
            label={`「${name}」的更多操作`}
            items={menu}
            trigger={
              // Button 能接住弹出层要的 ref（IconButton 不行）
              <Button size="icon" variant="ghost" aria-label="更多操作" title="更多操作">
                <MoreHorizontal className="h-[18px] w-[18px]" />
              </Button>
            }
          />
        </div>
      </div>

      {notice && <div className="mt-4">{notice}</div>}

      <div className="mt-4 rounded-xl bg-ground p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-mist pb-3">
          <span className="text-[13px] leading-5 text-navy-3">这个号用来</span>
          {onPurpose ? (
            <PurposePicker compact label={`「${name}」用来做什么`} value={purposeOf(acc.purpose)} disabled={purposeBusy} onChange={onPurpose} />
          ) : (
            <span className="text-[13px] font-semibold leading-5 text-navy">{purposeLabel(acc.purpose)}</span>
          )}
          <p className="basis-full text-[12px] leading-[18px] text-navy-3">{surfaceHint(acc.purpose, acc.surfaces)}。改了用途要多登一面时，会提醒你重新扫码。</p>
        </div>
        {grants ? (
          <>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <span className="text-[13px] leading-5 text-navy-3">AI 能用它做的事</span>
              <span className="num text-[13px] leading-5 text-navy-3">
                开了 {onCount} 项，共 {shown.length} 项
              </span>
            </div>
            <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="已授权的动作">
              {shown.map((a) => {
                const on = !!grants[a]?.enabled
                const Icon = ACTION_ICONS[a]
                return (
                  <li
                    key={a}
                    className={cn(
                      'inline-flex h-7 items-center gap-1 rounded-full px-2.5 text-[13px] leading-none',
                      on ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-white text-navy-3 ring-1 ring-inset ring-mist-2',
                    )}
                  >
                    <Icon className="h-3.5 w-3.5" aria-hidden />
                    {ACTION_SHORT[a]}
                    <span className="sr-only">{on ? '，已授权' : '，没授权'}</span>
                  </li>
                )
              })}
            </ul>
          </>
        ) : (
          <p className="text-[13px] leading-5 text-navy-2">AI 能用它做的事还没取到，点「授权设置」看看。</p>
        )}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-mist pt-3 text-[13px] leading-5">
          <span className="text-navy-2">
            {today.notOpen ? (
              '今天的记录暂时看不了'
            ) : !today.ready ? (
              '正在数今天做了几件事'
            ) : today.done > 0 ? (
              <>
                今天 AI 用它做了 <span className="sky-num text-[15px] text-navy">{today.done}</span> 件事{today.browsing ? '，现在正在浏览' : ''}
              </>
            ) : (
              '今天 AI 还没用它做过事'
            )}
          </span>
          {!today.notOpen && (
            <Link to={`/accounts?tab=activity&account=${acc.id}`} className="font-medium text-brand hover:text-brand-deep">
              看记录
            </Link>
          )}
        </div>
      </div>
    </article>
  )
}
