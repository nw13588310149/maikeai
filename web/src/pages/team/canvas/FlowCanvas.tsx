/**
 * 画布的外壳：一条从左到右的线，点阵底纹，能平移和缩放，带缩放按钮；岗位画布和总图都用它。
 *
 * 选中哪个节点由外面说了算（`selectedId`）：React Flow 报上来的选中变化只当成「想选这个」，
 * 交给 `onSelect`，外面可以先问一句「改动还没保存」再决定换不换。用键盘也一样：
 * Tab 走到节点上，回车或空格选中，Esc 取消选中（这几样是 React Flow 自带的）。
 */

import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  ReactFlow,
  type Edge,
  type EdgeTypes,
  type Node,
  type NodeTypes,
  type OnNodesChange,
  type ReactFlowInstance,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

import { cn } from '@/lib/cn'

import { HoveredEdgeContext } from './AddEdge'
import './canvas.css'
import { NODE_GAP } from './layout'

/**
 * 打开时的缩放：卡片上的正文是 14px，缩小了就不到 14px，所以最小就是 1；
 * 线短的放大到占满可用宽度（最多 MAX_FIT_ZOOM，也不超出画布高度），放不下的从最左边开始，剩下的靠拖
 */
const MIN_FIT_ZOOM = 1
const MAX_FIT_ZOOM = 1.25
const PAD = 24

const reducedMotion = () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

/** 连线的样子：灰色细线加箭头；正在跑的那一段是蓝色，带流动效果 */
export function edgeLook(running: boolean): Pick<Edge, 'animated' | 'className' | 'markerEnd'> {
  const color = running ? '#1f5eff' : '#7b8cab'
  return { animated: running, className: running ? 'is-running' : undefined, markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 } }
}

export function FlowCanvas({
  nodes,
  edges,
  nodeTypes,
  edgeTypes,
  nodeW,
  nodeH,
  gap = NODE_GAP,
  minFitZoom = MIN_FIT_ZOOM,
  selectedId,
  onSelect,
  onDrop,
  ariaLabel,
  className,
  children,
}: {
  /** 位置已经排好的节点；`draggable` 由外面逐个定 */
  nodes: Node[]
  edges: Edge[]
  nodeTypes: NodeTypes
  edgeTypes: EdgeTypes
  nodeW: number
  nodeH: number
  /** 两个节点之间的空隙，要和排位置时用的一致 */
  gap?: number
  /** 打开时最多缩到多小 */
  minFitZoom?: number
  selectedId: string | null
  onSelect: (id: string | null) => void
  /** 拖完松手：节点 id 和落点的 x。不管外面接不接受，画布都会把节点放回按顺序排好的位置 */
  onDrop?: (id: string, x: number) => void
  ariaLabel: string
  className?: string
  /** 盖在画布上的东西（比如「还没有要求」的提示） */
  children?: ReactNode
}) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const flowRef = useRef<ReactFlowInstance<Node, Edge> | null>(null)
  const [hoveredEdge, setHoveredEdge] = useState<string | null>(null)

  const laidOut = useMemo(
    () => nodes.map((n) => ({ ...n, width: nodeW, height: nodeH, selected: n.id === selectedId, focusable: true, connectable: false, deletable: false })),
    [nodes, nodeW, nodeH, selectedId],
  )
  const laidOutRef = useRef(laidOut)
  laidOutRef.current = laidOut
  const selectedRef = useRef(selectedId)
  selectedRef.current = selectedId

  // React Flow 要自己记着量出来的尺寸和拖动中的位置，所以节点另存一份；外面的顺序、内容一变就对齐过来
  const [rfNodes, setRfNodes] = useState<Node[]>(laidOut)
  const reset = useCallback(() => {
    setRfNodes((prev) =>
      laidOutRef.current.map((n) => {
        const old = prev.find((p) => p.id === n.id)
        return old?.measured ? { ...n, measured: old.measured } : n
      }),
    )
  }, [])
  useEffect(reset, [laidOut, reset])

  const onNodesChange = useCallback<OnNodesChange<Node>>(
    (changes) => {
      let want: string | null = null
      let cleared = false
      for (const c of changes.toArray()) {
        if (c.type !== 'select') continue
        if (c.selected) want = c.id
        else if (c.id === selectedRef.current) cleared = true
      }
      // 选中状态以外面为准：React Flow 自己改的选中先不认
      setRfNodes((prev) => changes.applyTo(prev).map((n) => (!!n.selected === (n.id === selectedRef.current) ? n : { ...n, selected: n.id === selectedRef.current })))
      if (want && want !== selectedRef.current) onSelect(want)
      else if (!want && cleared) onSelect(null)
    },
    [onSelect],
  )

  /** 打开时的视口：放得下就整条居中，放不下就从最左边开始 */
  const fitStart = useCallback(() => {
    const el = wrapRef.current
    const flow = flowRef.current
    const count = laidOutRef.current.length
    if (!el || !flow || !count) return
    const width = count * nodeW + (count - 1) * gap
    const most = Math.max(minFitZoom, Math.min(MAX_FIT_ZOOM, (el.clientHeight - PAD * 4) / nodeH))
    const zoom = Math.max(minFitZoom, Math.min(most, (el.clientWidth - PAD * 2) / width))
    const fits = width * zoom + PAD * 2 <= el.clientWidth + 1
    void flow.setViewport({ x: fits ? (el.clientWidth - width * zoom) / 2 : PAD, y: (el.clientHeight - nodeH * zoom) / 2, zoom })
  }, [nodeW, nodeH, gap, minFitZoom])

  // 选中的节点要看得见：属性面板打开会把画布挤窄，新加的节点可能排在视口外面。等布局稳了再算
  const selectedX = laidOut.find((n) => n.id === selectedId)?.position.x
  useEffect(() => {
    if (selectedX === undefined) return
    const t = window.setTimeout(() => {
      const el = wrapRef.current
      const flow = flowRef.current
      if (!el || !flow) return
      const { x, zoom } = flow.getViewport()
      const left = selectedX * zoom + x
      const right = left + nodeW * zoom
      if (left < 12 || right > el.clientWidth - 12) {
        void flow.setCenter(selectedX + nodeW / 2, nodeH / 2, { zoom, duration: reducedMotion() ? 0 : 220 })
      }
    }, 80)
    return () => window.clearTimeout(t)
  }, [selectedX, selectedId, nodeW, nodeH])

  return (
    <div ref={wrapRef} className={cn('mk-flow relative h-full w-full', className)}>
      <HoveredEdgeContext.Provider value={hoveredEdge}>
        <ReactFlow
          nodes={rfNodes}
          edges={edges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onNodesChange={onNodesChange}
          onNodeDragStop={(_, node) => {
            onDrop?.(node.id, node.position.x)
            reset()
          }}
          onEdgeMouseEnter={(_, edge) => setHoveredEdge(edge.id)}
          onEdgeMouseLeave={() => setHoveredEdge(null)}
          onInit={(instance) => {
            flowRef.current = instance
            fitStart()
          }}
          nodesConnectable={false}
          edgesFocusable={false}
          selectNodesOnDrag={false}
          deleteKeyCode={null}
          selectionKeyCode={null}
          multiSelectionKeyCode={null}
          // 滚轮留给页面滚动；缩放用左下角的按钮，或者触控板、手机上双指捏合
          zoomOnScroll={false}
          zoomOnDoubleClick={false}
          preventScrolling={false}
          nodeDragThreshold={4}
          minZoom={0.4}
          maxZoom={1.25}
          aria-label={ariaLabel}
        >
          <Background variant={BackgroundVariant.Dots} gap={16} size={1.5} color="#c9d5ea" bgColor="#f4f7fd" />
          <Controls showInteractive={false} fitViewOptions={{ padding: 0.08, maxZoom: MAX_FIT_ZOOM }} />
        </ReactFlow>
      </HoveredEdgeContext.Provider>
      {children}
    </div>
  )
}
