/**
 * 两个节点之间的连线：平滑的细线加箭头，中点一个加号（岗位画布里是「在这里加一步」，总图里是「在这里加一个员工」）。
 *
 * 改自 workflowbuilder（https://github.com/synergycodes/workflowbuilder，Apache-2.0）的
 * packages/sdk/src/features/diagram/edges/label-edge/label-edge.tsx 和
 * packages/sdk/src/features/diagram/edges/edge-label-renderer/edge-label-renderer.tsx：
 * 用 getSmoothStepPath 算路径，标签用 EdgeLabelRenderer 放在中点，线和标签共用一个悬停状态。
 * 本文件有修改：标签换成了一个加号按钮；悬停状态不走它的 zustand store，改用 React 上下文；去掉了自连接的线。
 */

import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type Edge, type EdgeProps } from '@xyflow/react'
import { Plus } from 'lucide-react'
import { createContext, useContext } from 'react'

import { cn } from '@/lib/cn'

/** 鼠标现在停在哪条线上（FlowCanvas 提供）。线在 SVG 里，加号在另一棵 DOM 里，CSS 的悬停连不起来。 */
export const HoveredEdgeContext = createContext<string | null>(null)

export type AddEdgeData = {
  /** 点加号做什么；不给就没有加号（加满了、只读） */
  onAdd?: () => void
  /** 加号的说明（读屏和悬停提示） */
  label?: string
  /** 加号一直看得见（总图）；否则悬停才出现 */
  always?: boolean
}

export function AddEdge({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, markerEnd, style, data }: EdgeProps<Edge<AddEdgeData>>) {
  const hovered = useContext(HoveredEdgeContext) === id
  const [path, labelX, labelY] = getSmoothStepPath({ sourceX, sourceY, sourcePosition, targetX, targetY, targetPosition, borderRadius: 16 })
  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} interactionWidth={28} />
      {data?.onAdd && (
        <EdgeLabelRenderer>
          <button
            type="button"
            // nodrag / nopan：点它不要被当成拖节点或拖画布
            className={cn('mk-flow-add nodrag nopan', hovered && 'is-shown', data.always && 'is-always')}
            style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
            onClick={data.onAdd}
            aria-label={data.label}
            title={data.label}
          >
            <Plus className="h-3.5 w-3.5" strokeWidth={2.6} aria-hidden />
          </button>
        </EdgeLabelRenderer>
      )}
    </>
  )
}
