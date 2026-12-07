/**
 * 团队接力：五个岗位加上商家自己加的员工，按一条内容走过的先后排成一条线
 * （策划 → 创作 → 你来拍板 → 发布 → 获客）。宽屏横排，手机竖排。点哪一位就去团队页看它。
 * 状态和那句话都是 `/team` 给的，这里不加工。
 */

import { ChevronRight } from 'lucide-react'
import type { CSSProperties } from 'react'
import { Link } from 'react-router-dom'

import { RoleStatePill } from '@/components/studio/bits'
import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { whenLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import type { Staff } from '@/lib/studio'
import { useTeam } from '@/lib/studioQueries'

import { buildChain, columnsFor, type ChainMember } from './logic'
import { BlockError, CardHead } from './parts'

/** 正在干活的那一位：蓝色的涟漪点。 */
function Working() {
  return (
    <span className="inline-flex items-center gap-1.5 text-[12px] font-medium leading-[18px] text-brand-deep">
      <span className="tech-pulse" aria-hidden />
      在干活
    </span>
  )
}

/** 自己加的员工没有形象图，用名字的第一个字，虚线圈和固定岗位区分开。 */
function StaffAvatar({ staff }: { staff: Staff }) {
  return (
    <span
      aria-hidden
      className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-dashed border-mist-3 bg-brand-wash text-[16px] font-bold text-brand-deep"
    >
      {Array.from(staff.name.trim())[0] ?? '员'}
    </span>
  )
}

function Member({ member, last }: { member: ChainMember; last: boolean }) {
  const isRole = member.kind === 'role'
  const name = isRole ? member.role.name : member.staff.name
  const state = isRole ? member.role.state : member.staff.state
  const needsYou = isRole && (state === 'waiting' || state === 'blocked')
  const line = isRole ? member.role.blocker?.text || member.role.status_line : member.staff.status_line
  const when = isRole && member.role.next?.at ? whenLabel(member.role.next.at) : ''

  return (
    <li className="relative min-w-0">
      <Link to={`/team?role=${encodeURIComponent(member.id)}`} className="-mx-2 flex gap-3 rounded-xl px-2 py-2 hover:bg-ground md:mx-0 md:block md:py-2.5">
        <div className="flex shrink-0 items-center md:gap-2">
          {isRole ? <RoleAvatar role={member.role.key} size={40} /> : <StaffAvatar staff={member.staff} />}
          {!last && (
            <>
              <span aria-hidden className="hidden h-px min-w-0 flex-1 bg-mist-2 md:block" />
              <ChevronRight aria-hidden className="-ml-2.5 -mr-1 hidden h-3.5 w-3.5 shrink-0 text-mist-3 md:block" />
            </>
          )}
        </div>
        <div className="min-w-0 flex-1 md:mt-2.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-[14px] font-semibold leading-[22px] text-navy">{name}</span>
            {state === 'working' ? (
              <Working />
            ) : isRole ? (
              <RoleStatePill state={member.role.state} />
            ) : (
              <span className="pill">{state === 'off' ? '已停用' : '待命'}</span>
            )}
          </div>
          <p className={cn('mt-1 line-clamp-3 text-[13px] leading-5', needsYou ? 'text-sun-deep' : 'text-navy-2')}>{line}</p>
          {when && <p className="mt-0.5 text-[12px] leading-[18px] text-navy-3">下一步 {when}</p>}
          {!isRole && <p className="mt-0.5 text-[12px] leading-[18px] text-navy-3">你加的员工</p>}
        </div>
      </Link>
      {/* 手机竖排时，头像之间的那条竖线 */}
      {!last && <span aria-hidden className="absolute -bottom-1 left-[19px] top-[52px] w-px bg-mist-2 md:hidden" />}
    </li>
  )
}

export function TeamRelay({ className }: { className?: string }) {
  const { data: team, error, refetch } = useTeam()
  const chain = buildChain(team)

  return (
    <section aria-label="团队接力" className={cn('card p-5 lg:p-6', className)}>
      <CardHead title="团队接力" extra={team?.workflow_status === 'paused' && <span className="pill">已暂停</span>} link={{ to: '/team', label: '调整团队' }} />
      {team ? (
        <ol
          className="mt-3 md:-mx-2 md:grid md:grid-cols-[repeat(var(--relay-md),minmax(0,1fr))] md:gap-x-2 md:gap-y-3 xl:grid-cols-[repeat(var(--relay-xl),minmax(0,1fr))]"
          style={{ '--relay-md': columnsFor(chain.length, 5), '--relay-xl': columnsFor(chain.length, 7) } as CSSProperties}
        >
          {chain.map((m, i) => (
            <Member key={m.id} member={m} last={i === chain.length - 1} />
          ))}
        </ol>
      ) : error ? (
        <BlockError className="mt-3" what="团队的状态" error={error} onRetry={() => void refetch()} />
      ) : (
        <div className="mt-4 space-y-4 md:grid md:grid-cols-5 md:gap-4 md:space-y-0" aria-hidden>
          {[0, 1, 2, 3, 4].map((i) => (
            <div key={i} className="flex gap-3 md:block">
              <div className="skeleton h-10 w-10 shrink-0 rounded-full" />
              <div className="flex-1 space-y-2 pt-1 md:pt-3">
                <div className="skeleton h-4 w-1/2" />
                <div className="skeleton h-3.5 w-4/5" />
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
