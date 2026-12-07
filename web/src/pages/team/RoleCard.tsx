/** 一个岗位一张卡片：头像、名字、状态、它现在在做什么、两个数字、干法和「调整」，最下面是高级模式和停用。 */

import { Workflow } from 'lucide-react'

import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button, LinkButton } from '@/components/ui/button'
import { whenLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import type { Role } from '@/lib/studio'

import { ROLE_CAPABILITIES } from './capabilities'
import { ChainBeads } from './ChainBeads'
import { CARD_ROWS, cardPlaceClass, roleAction, roleBadge } from './shared'

/** 卡片右下角那个管「停用 / 让它替我做」的按钮 */
export interface RolePower {
  label: string
  /** 让它开始干活的用浅蓝底，停下来的用不抢眼的样子 */
  tone: 'start' | 'stop'
  onClick: () => void
}

export function RoleCard({
  role,
  index,
  total,
  last,
  paused,
  summary,
  primary,
  power,
  customActive = 0,
  onAdjust,
  onAdvanced,
  onInsertAfter,
}: {
  role: Role
  /** 在链条上排第几（从 0 起），用来算右边的箭头显不显示 */
  index: number
  /** 链条上一共几位（岗位加员工），栅格按它排 */
  total: number
  last: boolean
  paused: boolean
  /** 干法摘要；团队的干法还没取到时为空，这一块先不显示 */
  summary: string
  /** 这一屏的主按钮给不给它 */
  primary: boolean
  /** 团队暂停时不给 */
  power: RolePower | null
  /** 你在这个岗位里加的要求，开着的有几条（高级模式里加的）。0 = 不显示这一句 */
  customActive?: number
  onAdjust: () => void
  onAdvanced: () => void
  /** 在它后面加一个员工（手机上卡片之间的加号）；不传 = 不能再加 */
  onInsertAfter?: () => void
}) {
  const badge = roleBadge(role, paused)
  const action = roleAction(role)
  const isYou = role.key === 'reviewer'
  // 「你来拍板」有东西等着时，整张卡片换成暖橙的浅底
  const yourTurn = isYou && role.state === 'waiting'
  const resting = role.state === 'off'
  const line = role.blocker?.text || role.status_line
  // 状态那句话里已经提到的下一件事不再重复一遍
  const nextTitle = role.next?.label.replace(/[《》]/g, '') ?? ''
  const capability = ROLE_CAPABILITIES[role.key]
  const showNext = !!role.next && !!nextTitle && !line.includes(nextTitle)

  return (
    <li className={cn('card relative p-5', CARD_ROWS, cardPlaceClass(index, total), yourTurn && 'bg-sun-wash')}>
      <div className="flex items-center gap-3.5 sm:flex-col sm:gap-3 sm:text-center">
        <RoleAvatar role={role.key} size={64} className={cn(resting && 'opacity-60 grayscale')} />
        <div className="min-w-0">
          <h2 className="text-[16px] font-bold leading-6 text-navy">{role.name}</h2>
          <span className={cn(badge.className, 'mt-1.5')}>
            {badge.live && <span className="h-1.5 w-1.5 animate-caret-blink rounded-full bg-brand" aria-hidden />}
            {badge.label}
          </span>
        </div>
      </div>

      <div className="sm:text-center">
        <p className="text-[14px] leading-[22px] text-navy [text-wrap:balance]">{line}</p>
        {customActive > 0 && (
          // 自己加的要求起没起作用，在这里有一句交代；点了进高级模式看是哪几条
          <button type="button" onClick={onAdvanced} className="hit mt-1.5 cursor-pointer text-[13px] font-medium leading-5 text-brand hover:text-brand-deep">
            {resting
              ? `你加的 ${customActive} 条要求先不生效`
              : role.key === 'publisher'
                ? `你加的 ${customActive} 条要求只做备注`
                : `你加的 ${customActive} 条要求在生效`}
          </button>
        )}
        <p className="mt-2 text-[13px] leading-5 text-navy-2">{capability.brief}</p>
        {showNext && role.next && (
          <p className="mt-1.5 text-[13px] leading-5 text-navy-3">
            接下来：{role.next.at && <span className="num">{whenLabel(role.next.at)} </span>}
            {role.next.label}
          </p>
        )}
        {action && (
          <LinkButton to={action.to} variant={primary ? 'primary' : 'secondary'} size={primary ? 'md' : 'sm'} className="mt-3">
            {action.label}
          </LinkButton>
        )}
      </div>

      {role.today.length > 0 ? (
        <dl className={cn('grid grid-cols-2 gap-3 border-t pt-4 sm:text-center', yourTurn ? 'border-sun-tint' : 'border-mist')}>
          {role.today.map((t) => (
            <div key={t.label} className="flex min-w-0 flex-col-reverse">
              <dt className="mt-1.5 text-[13px] leading-5 text-navy-2">{t.label}</dt>
              <dd className="sky-num text-[28px] leading-none text-navy">{t.value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <div aria-hidden />
      )}

      {summary ? (
        <div className={cn('rounded-xl p-3.5', yourTurn ? 'bg-white' : 'bg-ground')}>
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[13px] font-semibold leading-5 text-navy">干法</h3>
            <Button variant="outline" size="sm" className="h-7 px-3" onClick={onAdjust} aria-label={`调整${role.name}的干法`}>
              调整
            </Button>
          </div>
          <p className="mt-1.5 text-[13px] leading-5 text-navy-2">{summary}</p>
        </div>
      ) : (
        <div aria-hidden />
      )}

      <details className={cn('rounded-xl px-3.5 py-3 open:bg-brand-wash', yourTurn ? 'bg-white' : 'bg-ground')}>
        <summary className="cursor-pointer list-none text-[13px] font-semibold text-navy marker:hidden">
          <span className="flex items-center justify-between gap-2">
            专业工作法
            <span className="text-[12px] font-normal text-navy-3">{capability.title}</span>
          </span>
        </summary>
        <p className="mt-2 text-[13px] leading-5 text-navy-2">{capability.brief}</p>
        <ul className="mt-2 space-y-1 text-[13px] leading-5 text-navy-2">
          {capability.actions.map((item) => (
            <li key={item} className="flex gap-2">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-brand" aria-hidden />
              {item}
            </li>
          ))}
        </ul>
        <p className="mt-2 text-[12px] leading-5 text-navy-3">质量门禁：{capability.quality}</p>
      </details>

      <div className={cn('flex items-center justify-between gap-2 border-t pt-3', yourTurn ? 'border-sun-tint' : 'border-mist')}>
        <Button variant="ghost" size="sm" className="-ml-2.5" icon={<Workflow className="h-4 w-4" />} onClick={onAdvanced} aria-label={`${role.name}的高级模式`}>
          高级模式
        </Button>
        {power && (
          <Button variant={power.tone === 'start' ? 'secondary' : 'ghost'} size="sm" className={cn(power.tone === 'stop' && '-mr-2.5')} onClick={power.onClick}>
            {power.label}
          </Button>
        )}
      </div>

      <ChainBeads index={index} total={total} last={last} onInsert={onInsertAfter} insertLabel={`在${role.name}后面加一个员工`} />
    </li>
  )
}
