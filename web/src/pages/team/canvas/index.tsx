/**
 * 高级模式：占满团队页内容区的一张画布。
 * 顶部是这一位的头像、名字、状态和「退出高级模式」，一排小头像用来切换（第一个是整个团队的总图）；
 * 下面是画布，点节点在右边开属性面板（手机上是底部弹层，只读）。
 * 只有在这里对商家说「节点」「画布」。这个文件和它引的 React Flow 是懒加载的（见 Team.tsx）。
 */

import { ChevronLeft, History, Network, Pause } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/feedback'
import { NOT_OPEN_TEXT } from '@/lib/api'
import { cn } from '@/lib/cn'
import { isRoleKey } from '@/lib/flowNodes'
import type { Staff, Team, Workflow } from '@/lib/studio'
import type { Account, PlatformInfo } from '@/lib/types'

import { memberName, roleBadge, staffBadge, WHOLE_TEAM, type Member } from '../shared'
import { MemberAvatar } from '../StaffAvatar'
import { RoleFlow } from './RoleFlow'
import { TeamFlow } from './TeamFlow'

const DEMO = import.meta.env.VITE_DEMO === '1'

/** 够不够宽放下画布加属性面板。不够（手机、竖着的平板）就只读 */
function useDesktop(): boolean {
  const query = '(min-width: 1024px)'
  const [ok, setOk] = useState(() => typeof window === 'undefined' || !window.matchMedia || window.matchMedia(query).matches)
  useEffect(() => {
    const mq = window.matchMedia?.(query)
    if (!mq) return
    const on = () => setOk(mq.matches)
    on()
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])
  return ok
}

export default function AdvancedMode({
  team,
  wf,
  target,
  members,
  staff,
  accounts,
  platforms,
  paused,
  onSwitch,
  onExit,
  onAddStaff,
  onEditStaff,
  onHistory,
}: {
  team: Team
  wf: Workflow | undefined
  /** 岗位 key、员工 id，或 WHOLE_TEAM（总图）。不认识的当成总图 */
  target: string
  members: Member[]
  staff: Staff[]
  accounts: Account[] | undefined
  platforms: PlatformInfo[] | undefined
  paused: boolean
  onSwitch: (target: string) => void
  onExit: () => void
  onAddStaff: (after: string) => void
  onEditStaff: (id: string) => void
  onHistory: () => void
}) {
  const desktop = useDesktop()
  // 画布上有没保存的改动时，换岗位、退出之前先问一句（由 RoleFlow 填进来）
  const guardRef = useRef<(() => Promise<boolean>) | null>(null)
  const guarded = (fn: () => void) => async () => {
    if (guardRef.current && !(await guardRef.current())) return
    fn()
  }

  const current = members.find((m) => m.id === target) ?? null
  const whole = !current

  const exit = (
    <Button variant="ghost" size="sm" className="-ml-2.5" icon={<ChevronLeft className="h-4 w-4" />} onClick={() => void guarded(onExit)()}>
      退出高级模式
    </Button>
  )

  // 旧后端的 GET /team 里还没有 flows：说清楚，不白屏
  if (!team.flows) {
    return (
      <>
        <div className="mb-4">{exit}</div>
        <section className="tech-panel">
          <EmptyState icon={<Network />} title={NOT_OPEN_TEXT} desc="高级模式要等团队的每一步都能看到之后才能用。现在可以先在团队页用「调整」改各个岗位的干法。" />
        </section>
      </>
    )
  }

  const name = current ? (current.kind === 'role' ? current.role.name : current.staff.name) : '整个团队'
  const badge = current
    ? current.kind === 'role'
      ? roleBadge(current.role, paused)
      : staffBadge(current.staff, paused, team.flows[current.id]?.nodes.filter((n) => n.enabled).length ?? 0)
    : null
  const line = !current
    ? `${members.length} 位在接力：五个固定岗位${staff.length ? `，加上你加的 ${staff.length} 个员工` : ''}。`
    : current.kind === 'role'
      ? current.role.blocker?.text || current.role.status_line
      : current.staff.status_line || current.staff.duty
  const flow = current ? (team.flows[current.id] ?? { role: current.id, nodes: [] }) : null

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        {exit}
        <Button variant="outline" size="sm" icon={<History className="h-4 w-4" />} onClick={onHistory}>
          改动记录
        </Button>
      </div>

      <div className="mb-4 flex items-center gap-3.5">
        {current ? (
          <MemberAvatar id={current.id} name={name} size={52} />
        ) : (
          <span className="flex h-[52px] w-[52px] shrink-0 items-center justify-center rounded-full bg-brand-tint text-brand" aria-hidden>
            <Network className="h-6 w-6" />
          </span>
        )}
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <h1 className="sky-display text-[24px] leading-8 text-navy">{name}</h1>
            {badge && (
              <span className={badge.className}>
                {badge.live && <span className="h-1.5 w-1.5 animate-caret-blink rounded-full bg-brand" aria-hidden />}
                {badge.label}
              </span>
            )}
            {current?.kind === 'staff' && <span className="pill">你加的</span>}
            {paused && badge?.label !== '已暂停' && (
              <span className="pill">
                <Pause className="h-3 w-3" aria-hidden />
                团队暂停中
              </span>
            )}
          </div>
          <p className="mt-0.5 text-[14px] leading-[22px] text-navy-2">{line}</p>
        </div>
        {current?.kind === 'staff' && desktop && (
          <Button variant="outline" size="sm" className="ml-auto shrink-0 self-start" onClick={() => void guarded(() => onEditStaff(current.id))()}>
            编辑
          </Button>
        )}
      </div>

      <nav aria-label="切换到别的岗位" className="scrollbar-none -mx-1 mb-4 flex gap-1.5 overflow-x-auto px-1 py-1">
        <SwitchChip on={whole} label="整个团队" onClick={() => void guarded(() => onSwitch(WHOLE_TEAM))()}>
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-tint text-brand" aria-hidden>
            <Network className="h-4 w-4" />
          </span>
        </SwitchChip>
        {members.map((m) => {
          const label = m.kind === 'role' ? m.role.name : m.staff.name
          return (
            <SwitchChip key={m.id} on={m.id === current?.id} label={label} onClick={() => void guarded(() => onSwitch(m.id))()}>
              <MemberAvatar id={m.id} name={label} size={28} />
            </SwitchChip>
          )
        })}
      </nav>

      <section className="tech-panel overflow-hidden" aria-label={whole ? '整个团队的总图' : `${name}的画布`}>
        {current && flow ? (
          <RoleFlow
            key={current.id}
            owner={current.id}
            ownerName={isRoleKey(current.id) ? name : memberName(current.id, staff)}
            flow={flow}
            wf={wf}
            staff={staff}
            accounts={accounts}
            platforms={platforms}
            desktop={desktop}
            demo={DEMO}
            guardRef={guardRef}
          />
        ) : (
          <TeamFlow team={team} wf={wf} members={members} paused={paused} desktop={desktop} onOpen={onSwitch} onAddStaff={onAddStaff} />
        )}
      </section>
    </>
  )
}

function SwitchChip({ on, label, onClick, children }: { on: boolean; label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={on ? 'page' : undefined}
      className={cn(
        'pressable flex h-10 shrink-0 cursor-pointer items-center gap-2 rounded-full pl-1.5 pr-3.5 text-[13px]',
        on ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy hover:ring-mist-3',
      )}
    >
      {children}
      <span className="max-w-[9em] truncate">{label}</span>
    </button>
  )
}
