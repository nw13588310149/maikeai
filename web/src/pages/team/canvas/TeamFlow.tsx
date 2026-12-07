/**
 * 整个团队的总图：每个岗位和自己加的员工是一个大节点，按接力的先后连起来。
 * 回答「我的团队是怎么接力的」：每一位此刻的状态、有几步在生效；点一位进它自己的画布；连线上的加号在那里加一个员工。
 */

import type { Edge, Node } from '@xyflow/react'
import { Plus } from 'lucide-react'
import { useCallback, useMemo, useRef } from 'react'

import { Button } from '@/components/ui/button'
import { MAX_STAFF, type Team, type Workflow } from '@/lib/studio'

import { roleBadge, staffBadge, staffSteps, type Member } from '../shared'
import { AddEdge, type AddEdgeData } from './AddEdge'
import { edgeLook, FlowCanvas } from './FlowCanvas'
import { MEMBER_GAP, MEMBER_W, positionOf } from './layout'
import { MEMBER_H, MemberNode, type MemberNodeData } from './NodeCard'

const NODE_TYPES = { member: MemberNode }
const EDGE_TYPES = { add: AddEdge }

export function TeamFlow({
  team,
  wf,
  members,
  paused,
  desktop,
  onOpen,
  onAddStaff,
}: {
  team: Team
  wf: Workflow | undefined
  members: Member[]
  paused: boolean
  desktop: boolean
  /** 进这一位自己的画布 */
  onOpen: (id: string) => void
  /** 在这一位后面加一个员工 */
  onAddStaff: (after: string) => void
}) {
  const full = members.filter((m) => m.kind === 'staff').length >= MAX_STAFF
  const latest = useRef({ onOpen, onAddStaff })
  latest.current = { onOpen, onAddStaff }

  const nodes = useMemo<Node<MemberNodeData>[]>(
    () =>
      members.map((m, i) => {
        let data: MemberNodeData
        if (m.kind === 'role') {
          const r = m.role
          const steps = team.flows?.[r.key]?.nodes ?? []
          const custom = steps.filter((n) => !n.system && n.enabled).length
          const on = steps.filter((n) => n.enabled).length
          data = {
            id: r.key,
            name: r.name,
            staff: false,
            badge: roleBadge(r, paused),
            line: r.blocker?.text || r.status_line,
            steps: custom ? `${on} 步在生效 · ${custom} 步是你加的` : `${on} 步在生效`,
            dimmed: r.state === 'off',
          }
        } else {
          const s = m.staff
          const steps = staffSteps(s.id, team, wf)
          data = {
            id: s.id,
            name: s.name,
            staff: true,
            badge: staffBadge(s, paused, steps.active),
            line: s.status_line || s.duty || '还没写职责',
            steps: !steps.total ? '还没有要求' : s.enabled ? `${steps.active} 条要求在生效` : `${steps.total} 条要求，都没生效`,
            dimmed: !s.enabled,
          }
        }
        return { id: m.id, type: 'member', position: positionOf(i, MEMBER_W, MEMBER_GAP), data, draggable: false, ariaLabel: `${data.name}，${data.badge.label}，回车进它的画布` }
      }),
    [members, team, wf, paused],
  )

  const edges = useMemo<Edge<AddEdgeData>[]>(() => {
    const out: Edge<AddEdgeData>[] = []
    for (let i = 0; i < members.length - 1; i++) {
      const a = members[i]
      const b = members[i + 1]
      const nameOf = (m: Member) => (m.kind === 'role' ? m.role.name : m.staff.name)
      // 下一位正在干活：这一段连线亮起来
      const live = !paused && (b.kind === 'role' ? b.role.state === 'working' : b.staff.state === 'working')
      out.push({
        id: `${a.id}>${b.id}`,
        source: a.id,
        target: b.id,
        type: 'add',
        selectable: false,
        ...edgeLook(live),
        data: desktop && !full ? { onAdd: () => latest.current.onAddStaff(a.id), label: `在${nameOf(a)}和${nameOf(b)}之间加一个员工`, always: true } : {},
      })
    }
    return out
  }, [members, paused, desktop, full])

  const onSelect = useCallback((id: string | null) => {
    if (id) latest.current.onOpen(id)
  }, [])

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b border-mist px-4 py-3">
        <div className="min-w-0 flex-1 basis-[300px] text-[13px] leading-5 text-navy-2">
          <p>这张图是你的团队怎么接力：一条内容从左走到右，每一块是一位。点一位，进去看它每一步怎么干；{desktop ? '连线上的加号，在那里加一个自己的员工。' : '加员工请回团队页。'}</p>
        </div>
        {desktop && (
          <div className="flex shrink-0 flex-col items-end gap-1">
            <Button variant="outline" size="sm" icon={<Plus className="h-4 w-4" />} disabled={full} onClick={() => onAddStaff('creator')}>
              加一个员工
            </Button>
            {full && <p className="text-[12px] leading-[18px] text-navy-3">最多加 {MAX_STAFF} 个员工，已经加满了</p>}
          </div>
        )}
      </div>
      <div className="h-[min(52dvh,420px)] lg:h-[clamp(440px,calc(100dvh-380px),600px)]">
        <FlowCanvas nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} edgeTypes={EDGE_TYPES} nodeW={MEMBER_W} nodeH={MEMBER_H} gap={MEMBER_GAP} selectedId={null} onSelect={onSelect} ariaLabel="整个团队的接力顺序" />
      </div>
    </>
  )
}
