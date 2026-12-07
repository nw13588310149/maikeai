/**
 * 接力线：五个岗位加自己加的员工，按一条内容走过的先后从左排到右。
 * 相邻两位之间有一个小加号，点了在这里加一个员工；右上角另有一个「加一个员工」给找不到加号的人。
 * 加满 6 个时加号不出现，并说明原因。手机上不显示这一条：卡片本身就是从上到下的一条链，加号在卡片之间。
 */

import { ChevronRight, Plus } from 'lucide-react'
import { Fragment } from 'react'

import { Button } from '@/components/ui/button'
import { cn } from '@/lib/cn'
import { MAX_STAFF } from '@/lib/studio'

import type { Member } from './shared'
import { MemberAvatar } from './StaffAvatar'

/** 状态点的颜色：在干活蓝、干完了绿、等你橙、卡住了红、没开灰（DESIGN.md 第 2 节） */
function dotClass(m: Member, paused: boolean, active: number): string {
  if (m.kind === 'staff') {
    // 停用、暂停，或者一条开着的要求都没有：它现在什么都不做
    if (!m.staff.enabled || paused || active === 0) return 'bg-mist-3'
    return m.staff.state === 'working' ? 'bg-brand' : 'bg-ok'
  }
  const s = m.role.state
  if (s === 'working') return 'bg-brand'
  if (s === 'waiting') return 'bg-sun'
  if (s === 'blocked') return 'bg-danger'
  if (s === 'off') return 'bg-mist-3'
  return m.role.key === 'reviewer' ? 'bg-mist-3' : 'bg-ok'
}

export function TeamChain({
  members,
  paused,
  full,
  activeSteps,
  onPick,
  onInsert,
  onAdd,
}: {
  members: Member[]
  paused: boolean
  /** 这个员工开着的要求有几条 */
  activeSteps: (staffId: string) => number
  /** 员工已经加满 */
  full: boolean
  /** 点了链条上的一位 */
  onPick: (m: Member) => void
  /** 在这一位后面加一个员工 */
  onInsert: (afterId: string) => void
  /** 右上角的「加一个员工」 */
  onAdd: () => void
}) {
  const nameOf = (m: Member) => (m.kind === 'role' ? m.role.name : m.staff.name)
  return (
    <section className="card mb-5 hidden p-4 sm:block lg:px-5" aria-labelledby="team-chain-title">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h2 id="team-chain-title" className="text-[16px] font-bold leading-6 text-navy">
            接力顺序
          </h2>
          <p className="text-[13px] leading-5 text-navy-2">
            {full ? `最多加 ${MAX_STAFF} 个员工，已经加满了。撤掉一个才能再加。` : '一条内容从左走到右。点两位之间的加号，可以在那里加一个自己的员工。'}
          </p>
        </div>
        {!full && (
          <Button variant="secondary" size="sm" icon={<Plus className="h-4 w-4" />} onClick={onAdd}>
            加一个员工
          </Button>
        )}
      </div>

      <ol className="scrollbar-none -mx-1 mt-3 flex items-start overflow-x-auto px-1 pb-1">
        {members.map((m, i) => {
          const name = nameOf(m)
          const next = members[i + 1]
          return (
            <Fragment key={m.id}>
              <li className="shrink-0">
                <button
                  type="button"
                  onClick={() => onPick(m)}
                  title={m.kind === 'role' ? `调整${name}的干法` : `编辑员工${name}`}
                  className="pressable flex w-[72px] cursor-pointer flex-col items-center gap-1.5 rounded-xl px-0.5 py-2 hover:bg-ground"
                >
                  <span className="relative">
                    <MemberAvatar id={m.id} name={name} size={40} className={cn(m.kind === 'staff' && 'ring-1 ring-inset ring-brand/20')} />
                    <span className={cn('absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full ring-2 ring-white', dotClass(m, paused, m.kind === 'staff' ? activeSteps(m.id) : 1))} aria-hidden />
                  </span>
                  <span className="line-clamp-2 w-full break-words text-center text-[13px] leading-[18px] text-navy">{name}</span>
                </button>
              </li>
              {next && (
                <li className="relative mt-2 flex h-10 min-w-[24px] flex-1 items-center" aria-hidden={full || undefined}>
                  <span className="h-px w-full bg-mist-2" aria-hidden />
                  {full ? (
                    <ChevronRight className="absolute left-1/2 h-4 w-4 -translate-x-1/2 bg-white text-navy-3" aria-hidden />
                  ) : (
                    <button
                      type="button"
                      onClick={() => onInsert(m.id)}
                      aria-label={`在${name}和${nameOf(next)}之间加一个员工`}
                      title={`在${name}和${nameOf(next)}之间加一个员工`}
                      className="hit absolute left-1/2 flex h-6 w-6 -translate-x-1/2 cursor-pointer items-center justify-center rounded-full bg-white text-brand ring-1 ring-inset ring-mist-2 transition-colors hover:bg-brand-tint hover:ring-brand"
                    >
                      <Plus className="h-3.5 w-3.5" strokeWidth={2.6} aria-hidden />
                    </button>
                  )}
                </li>
              )}
            </Fragment>
          )
        })}
      </ol>
    </section>
  )
}
