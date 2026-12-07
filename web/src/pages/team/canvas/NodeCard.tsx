/**
 * 画布上的节点卡片：一步工作（StepNode）和总图里的一位成员（MemberNode）。
 *
 * 卡片的骨架改自 workflowbuilder（https://github.com/synergycodes/workflowbuilder，Apache-2.0）的
 * packages/ui/src/components/node/node-panel/node-panel.tsx 和
 * packages/sdk/src/features/diagram/nodes/workflow-node-template/workflow-node-template.tsx：
 * 头部（图标块、名称、类型）、内容、底部状态行、左右连接点、选中和停用两种状态。
 * 本文件有修改：CSS Modules 和设计令牌换成了本项目的 Tailwind 类和配色；运行状态改用全局类 tech-beam / tech-pulse；
 * 去掉了折叠、插件插槽和国际化；加了锁定标记和「你加的要求」的虚线样式。
 */

import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import {
  BookOpen,
  CalendarClock,
  Camera,
  Hand,
  Images,
  Lock,
  MousePointerClick,
  PencilLine,
  ShieldCheck,
  Sparkles,
  type LucideIcon,
} from 'lucide-react'
import { memo, type ReactNode } from 'react'

import { cn } from '@/lib/cn'
import { NODE_TYPE_NAMES, type FlowNode, type FlowNodeType } from '@/lib/flowNodes'

import type { RoleBadge } from '../shared'
import { MemberAvatar } from '../StaffAvatar'

export const STEP_H = 152
export const MEMBER_H = 164

const TYPE_ICONS: Record<FlowNodeType, LucideIcon> = {
  context: BookOpen,
  ai: Sparkles,
  media: Images,
  guard: ShieldCheck,
  human: Hand,
  rule: CalendarClock,
  browser: MousePointerClick,
  evidence: Camera,
  custom: PencilLine,
}

/** 类型的图标块。属性面板的头部也用它。 */
export function TypeIcon({ type, size = 28 }: { type: FlowNodeType; size?: number }) {
  const Icon = TYPE_ICONS[type]
  return (
    <span
      aria-hidden
      // 「等你拍板」是轮到你的步骤，用暖橙；其余都是蓝
      className={cn('flex shrink-0 items-center justify-center rounded-lg', type === 'human' ? 'bg-sun-tint text-sun-deep' : 'bg-brand-tint text-brand')}
      style={{ width: size, height: size }}
    >
      <Icon style={{ width: size * 0.57, height: size * 0.57 }} />
    </span>
  )
}

/** 状态点：正在跑是蓝色涟漪，等你是橙，卡住是红，今天有动静是绿，其余是灰 */
function StateDot({ node }: { node: FlowNode }) {
  if (node.state === 'running') return <span className="tech-pulse" aria-hidden />
  const color = node.state === 'waiting' ? 'bg-sun' : node.state === 'blocked' ? 'bg-danger' : node.state === 'idle' && node.state_line ? 'bg-ok' : 'bg-mist-3'
  return <span className={cn('h-2 w-2 shrink-0 rounded-full', color)} aria-hidden />
}

/** 卡片的外框：白底、细边、12 圆角。自己加的用虚线；选中描 brand；正在跑的一圈流光。 */
function CardFrame({
  selected,
  dashed,
  running,
  dimmed,
  children,
}: {
  selected: boolean
  dashed?: boolean
  running?: boolean
  dimmed?: boolean
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        'mk-flow-card relative flex h-full w-full flex-col rounded-xl border bg-white text-left transition-[border-color,box-shadow] duration-150',
        dashed ? 'border-dashed' : 'border-solid',
        selected ? 'border-brand ring-2 ring-brand/20' : dashed ? 'border-mist-3' : 'border-mist-2',
        running && 'tech-beam is-live',
      )}
    >
      {running && <span className="tech-pulse absolute -left-1 -top-1 z-[1]" aria-hidden />}
      <div className={cn('flex min-h-0 flex-1 flex-col', dimmed && 'opacity-55')}>{children}</div>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  )
}

export type StepNodeData = {
  node: FlowNode
  /** 没有状态可写时，底部那一行写什么（参数摘要，或者一句固定的话） */
  summary: string
}

/** 岗位里的一步 */
export const StepNode = memo(function StepNode({ data, selected }: NodeProps<Node<StepNodeData>>) {
  const { node, summary } = data
  const custom = !node.system
  const closed = !node.enabled
  const footer = closed ? '已关闭' : (node.state_line ?? summary)
  return (
    <CardFrame selected={!!selected} dashed={custom} running={node.state === 'running'} dimmed={closed}>
      <div className="flex items-center gap-2 px-3 pt-2.5">
        <TypeIcon type={node.type} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-[14px] font-bold leading-5 text-navy">{node.name || '还没起名'}</div>
          <div className={cn('tech-mono truncate text-[13px] leading-5', node.type === 'human' && 'text-sun-deep')}>{NODE_TYPE_NAMES[node.type]}</div>
        </div>
        {node.locked && (
          <span title={`不能关：${node.lock_reason ?? '这一步是必须的'}`} aria-label={`不能关：${node.lock_reason ?? '这一步是必须的'}`} className="flex h-6 w-6 shrink-0 items-center justify-center text-navy-3">
            <Lock className="h-3.5 w-3.5" aria-hidden />
          </span>
        )}
      </div>
      <p className="mt-1.5 line-clamp-2 px-3 text-[14px] leading-[22px] text-navy-2">{custom ? node.instruction || '还没写要求' : node.description}</p>
      <div className="mt-auto flex items-center gap-1.5 border-t border-mist px-3 py-1.5 text-[13px] leading-5 text-navy-2">
        <StateDot node={node} />
        <span className={cn('min-w-0 truncate', node.state === 'waiting' && !closed && 'text-sun-deep', node.state === 'blocked' && !closed && 'text-danger-deep')}>{footer}</span>
      </div>
    </CardFrame>
  )
})

export type MemberNodeData = {
  id: string
  name: string
  /** 自己加的员工：虚线框 */
  staff: boolean
  badge: RoleBadge
  line: string
  /** 「5 步在生效」这样的机器味小字 */
  steps: string
  dimmed: boolean
}

/** 总图里的一位：岗位或自己加的员工 */
export const MemberNode = memo(function MemberNode({ data, selected }: NodeProps<Node<MemberNodeData>>) {
  return (
    <CardFrame selected={!!selected} dashed={data.staff} dimmed={data.dimmed}>
      <div className="flex items-center gap-2.5 px-3 pt-3">
        <MemberAvatar id={data.id} name={data.name} size={40} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-[14px] font-bold leading-5 text-navy">{data.name}</div>
          <span className={cn(data.badge.className, 'mt-0.5')}>{data.badge.label}</span>
        </div>
      </div>
      <p className="mt-2 line-clamp-2 px-3 text-[14px] leading-[22px] text-navy-2">{data.line}</p>
      <div className="mt-auto flex items-center justify-between gap-2 border-t border-mist px-3 py-1.5">
        <span className="tech-mono truncate text-[13px] leading-5">{data.steps}</span>
        {data.staff && <span className="shrink-0 text-[13px] leading-5 text-navy-2">你加的</span>}
      </div>
    </CardFrame>
  )
})
