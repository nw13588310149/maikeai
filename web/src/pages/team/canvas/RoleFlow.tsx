/**
 * 一个岗位（或一个自己加的员工）的画布：把它从头到尾怎么干活画出来，每一步一个节点。
 *
 * 改动先记在本地（draft），在属性面板底部点「保存」才一次提交；同一时间只改一个节点：
 * 手上有没保存的改动时，换节点、换岗位、退出都会先问一句。
 * - 调参数、开关：走第 14.2 节白名单里的字段，和普通模式的表单是同一件事
 * - 自己加的步骤：加、改名、改要求、开关、挪位置、删除，走第 26.2 节的 flow.* 指令
 * - 挪位置：拖动和面板里的「挪到哪一步后面」是同一件事，都只是改画布上的顺序，保存时再换算成指令
 */

import type { Edge, Node } from '@xyflow/react'
import { Plus } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { toast } from '@/components/ui/feedback'
import { useConfirm } from '@/components/ui/overlay'
import {
  CUSTOM_INSTRUCTION_MAX,
  CUSTOM_NAME_MAX,
  customNodesOf,
  isRoleKey,
  MAX_CUSTOM_NODES,
  paramValue,
  type FlowNode,
  type RoleFlow as RoleFlowData,
} from '@/lib/flowNodes'
import type { Op, StaffDef, Workflow } from '@/lib/studio'
import { useProfile } from '@/lib/studioQueries'
import type { Account, PlatformInfo } from '@/lib/types'

import { publishAccounts, staffEffect, useApplyOps } from '../shared'
import { AddEdge, type AddEdgeData } from './AddEdge'
import { edgeLook, FlowCanvas } from './FlowCanvas'
import { leftNeighbor, moveOps, NODE_W, placeAfter, positionOf } from './layout'
import { STEP_H, StepNode, type StepNodeData } from './NodeCard'
import { formatParam, paramError, paramPayload, type ParamContext } from './ParamControl'
import { NodeDetailSheet, PropertiesPanel } from './PropertiesPanel'

/** 还没保存的新节点在画布上用的临时 id */
const NEW_ID = 'new-step'

const NODE_TYPES = { step: StepNode }
const EDGE_TYPES = { add: AddEdge }

/** 选中的那个节点上还没保存的改动 */
interface Draft {
  /** 改过的参数：path → 新值 */
  values: Record<string, unknown>
  enabled?: boolean
  name?: string
  instruction?: string
  /** 挪到谁后面（空串 = 最前面）；新节点一定有 */
  anchor?: string
  isNew?: boolean
}

const EMPTY: Draft = { values: {} }
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

function isDirty(d: Draft): boolean {
  return !!d.isNew || Object.keys(d.values).length > 0 || d.enabled !== undefined || d.name !== undefined || d.instruction !== undefined || d.anchor !== undefined
}

export function RoleFlow({
  owner,
  ownerName,
  flow,
  wf,
  staff,
  accounts,
  platforms,
  desktop,
  demo,
  guardRef,
}: {
  /** 岗位 key 或员工 id */
  owner: string
  /** 写在句子里的名字：岗位名，或带引号的员工名 */
  ownerName: string
  flow: RoleFlowData
  wf: Workflow | undefined
  staff: StaffDef[]
  accounts: Account[] | undefined
  platforms: PlatformInfo[] | undefined
  /** 电脑上能改；手机上只读 */
  desktop: boolean
  demo: boolean
  /** 外面换岗位、退出之前调它：有没保存的改动就先问，返回能不能走 */
  guardRef: { current: (() => Promise<boolean>) | null }
}) {
  const { data: profile } = useProfile()
  const { submit, busy } = useApplyOps()
  const confirm = useConfirm()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [draft, setDraft] = useState<Draft>(EMPTY)
  const [errors, setErrors] = useState<Record<string, string>>({})

  const isRole = isRoleKey(owner)
  const serverOrder = useMemo(() => flow.nodes.map((n) => n.id), [flow])
  const customCount = flow.nodes.filter((n) => !n.system).length
  const full = customCount >= MAX_CUSTOM_NODES
  const dirty = isDirty(draft)
  const ctx: ParamContext = useMemo(() => ({ accounts: publishAccounts(accounts, platforms), platforms }), [accounts, platforms])
  const effect = staffEffect(owner, staff, '这条要求').text

  // 选中的节点被别处删掉了（撤销、另一个窗口）：收起面板
  useEffect(() => {
    if (selectedId && selectedId !== NEW_ID && !serverOrder.includes(selectedId)) {
      setSelectedId(null)
      setDraft(EMPTY)
      setErrors({})
    }
  }, [selectedId, serverOrder])

  /** 画布上的顺序：服务端的顺序，带上没保存的挪动和新节点 */
  const order = useMemo(() => {
    if (draft.isNew) {
      const at = draft.anchor ? serverOrder.indexOf(draft.anchor) + 1 : 0
      return [...serverOrder.slice(0, at), NEW_ID, ...serverOrder.slice(at)]
    }
    if (selectedId && draft.anchor !== undefined) return placeAfter(serverOrder, selectedId, draft.anchor)
    return serverOrder
  }, [serverOrder, draft.isNew, draft.anchor, selectedId])

  /** 画布上的节点：服务端的节点，选中的那个带上没保存的改动 */
  const viewNodes = useMemo(() => {
    const out: FlowNode[] = []
    for (const id of order) {
      if (id === NEW_ID) {
        out.push({
          id: NEW_ID,
          name: draft.name ?? '',
          description: '',
          type: 'custom',
          system: false,
          enabled: true,
          locked: false,
          lock_reason: null,
          toggle: null,
          params: [],
          instruction: draft.instruction ?? '',
          state: 'idle',
          state_line: null,
        })
        continue
      }
      const n = flow.nodes.find((x) => x.id === id)
      if (!n) continue
      if (id !== selectedId) out.push(n)
      else out.push({ ...n, enabled: draft.enabled ?? n.enabled, name: draft.name ?? n.name, instruction: n.system ? n.instruction : (draft.instruction ?? n.instruction) })
    }
    return out
  }, [order, flow, selectedId, draft])

  const selected = viewNodes.find((n) => n.id === selectedId) ?? null
  const serverValue = (path: string) => paramValue(path, wf?.definition, profile)
  const valueOf = (path: string) => (path in draft.values ? draft.values[path] : serverValue(path))
  const values = Object.fromEntries((selected?.params ?? []).map((p) => [p.path, valueOf(p.path)]))

  /** 手上有没保存的改动时先问一句。返回 true = 可以走（没有改动，或者选了放弃） */
  const leave = async (): Promise<boolean> => {
    if (!dirty) return true
    const ok = await confirm.ask({
      title: `「${selected?.name || '新的一步'}」的改动还没保存`,
      body: '现在离开，这些改动就不要了。想留着，先点「取消」再保存。',
      confirmText: '放弃改动',
      danger: true,
    })
    if (ok) {
      setDraft(EMPTY)
      setErrors({})
      if (selectedId === NEW_ID) setSelectedId(null)
    }
    return ok
  }
  guardRef.current = leave

  const select = async (id: string | null) => {
    if (id === selectedId) return
    if (!(await leave())) return
    setSelectedId(id)
  }

  const discard = () => {
    setDraft(EMPTY)
    setErrors({})
    if (selectedId === NEW_ID) setSelectedId(null)
  }

  const patch = (next: Partial<Draft>, clearError?: string) => {
    setDraft((d) => ({ ...d, ...next }))
    if (clearError) setErrors((e) => (clearError in e ? Object.fromEntries(Object.entries(e).filter(([k]) => k !== clearError)) : e))
  }

  const setParam = (path: string, v: unknown) => {
    setDraft((d) => {
      const rest = Object.fromEntries(Object.entries(d.values).filter(([k]) => k !== path))
      return { ...d, values: same(v, serverValue(path)) ? rest : { ...rest, [path]: v } }
    })
    setErrors((e) => Object.fromEntries(Object.entries(e).filter(([k]) => k !== path)))
  }

  const original = selectedId ? flow.nodes.find((n) => n.id === selectedId) : undefined
  const setEnabled = (v: boolean) => patch({ enabled: original && v === original.enabled ? undefined : v }, 'enabled')
  const setName = (v: string) => patch({ name: original && v === original.name ? undefined : v }, 'name')
  const setInstruction = (v: string) => patch({ instruction: original && v === (original.instruction ?? '') ? undefined : v }, 'instruction')

  /** 现在排在这个节点前面的那一位（空串 = 它是第一个） */
  const anchorOf = (list: string[], id: string) => list[list.indexOf(id) - 1] ?? ''

  const moveTo = (id: string, anchor: string) => {
    if (id === NEW_ID) patch({ anchor }, 'after')
    else patch({ anchor: anchor === anchorOf(serverOrder, id) ? undefined : anchor }, 'after')
  }

  /** 在 afterId 后面加一步（空串 = 加在最前面，只有员工的画布会这样） */
  const addStep = (afterId: string) => {
    if (full) return
    if (dirty) {
      toast('先保存或放弃手上的改动，再加新的一步')
      return
    }
    setErrors({})
    setDraft({ values: {}, isNew: true, anchor: afterId, name: '', instruction: '' })
    setSelectedId(NEW_ID)
  }

  /** 拖完松手：按落点找它左边最近的那一位，排到它后面 */
  const drop = (id: string, x: number) => {
    if (dirty && id !== selectedId) {
      toast('先保存或放弃手上的改动，再挪别的步骤')
      return
    }
    const anchor = leftNeighbor(order, id, x)
    if (anchor === '' && isRole) {
      toast('自己加的步骤不能排在第一步前面，已经放回原位')
      return
    }
    if (anchor === anchorOf(order, id)) return
    if (id !== selectedId) setSelectedId(id)
    moveTo(id, anchor)
  }

  // ───────── 保存 ─────────

  const nameText = (selected?.name ?? '').trim()
  const instructionText = (selected?.instruction ?? '').trim()
  const customValid = !selected || selected.system || (nameText.length >= 1 && nameText.length <= CUSTOM_NAME_MAX && instructionText.length >= 1 && instructionText.length <= CUSTOM_INSTRUCTION_MAX)
  const paramsValid = (selected?.params ?? []).every((p) => !paramError(p, valueOf(p.path)))
  const canSave = dirty && customValid && paramsValid

  const save = async () => {
    if (!selected || !canSave) return
    const ops: Op[] = []
    for (const p of selected.params) if (p.path in draft.values) ops.push({ op: 'set', path: p.path, value: paramPayload(p, draft.values[p.path]) })
    if (draft.isNew) {
      ops.push({ op: 'add', path: `flow.${owner}.custom`, value: { name: nameText, instruction: instructionText, after: anchorOf(order, NEW_ID) } })
    } else {
      const base = `flow.${owner}.node.${selected.id}`
      if (draft.enabled !== undefined) {
        if (selected.toggle) ops.push({ op: 'set', path: selected.toggle.path, value: draft.enabled ? selected.toggle.on : selected.toggle.off })
        else if (!selected.system) ops.push({ op: 'set', path: `${base}.enabled`, value: draft.enabled })
      }
      if (!selected.system) {
        if (draft.name !== undefined) ops.push({ op: 'set', path: `${base}.name`, value: nameText })
        if (draft.instruction !== undefined) ops.push({ op: 'set', path: `${base}.instruction`, value: instructionText })
        if (draft.anchor !== undefined && !same(order, serverOrder)) {
          // 已保存的自定义节点各自排在谁后面：干法里有就用干法里的；干法还没取到时按现在的先后推
          const defs = wf ? customNodesOf(wf.definition, owner) : null
          const saved = Object.fromEntries(flow.nodes.filter((n) => !n.system).map((n) => [n.id, defs?.find((c) => c.id === n.id)?.after ?? anchorOf(serverOrder, n.id)]))
          ops.push(...moveOps(owner, order, saved, new Set(flow.nodes.filter((n) => n.system).map((n) => n.id))))
        }
      }
    }
    const before = serverOrder
    const r = await submit(ops, { quiet: true })
    if (!r.ok) return
    if (!r.rejected.length) {
      if (draft.isNew) {
        // 新节点的 id 是后端给的：保存后找出多出来的那个，接着选中它
        const created = r.team?.flows?.[owner]?.nodes.find((n) => !before.includes(n.id))
        setSelectedId(created?.id ?? null)
      }
      setDraft(EMPTY)
      setErrors({})
      return
    }
    // 有没改成的：改成了的清掉，没改成的留在面板上，原因写在对应的控件下面
    const errs: Record<string, string> = {}
    const keep: Draft = { values: {} }
    for (const { op, reason } of r.rejected) {
      if (op.op === 'add') {
        Object.assign(keep, { isNew: true, anchor: draft.anchor, name: draft.name, instruction: draft.instruction })
        errs[/名称/.test(reason) ? 'name' : /要求/.test(reason) ? 'instruction' : 'form'] = reason
      } else if (op.path.startsWith(`flow.${owner}.node.`)) {
        const field = op.path.split('.').pop() as 'name' | 'instruction' | 'enabled' | 'after'
        errs[field] = reason
        if (field === 'after') keep.anchor = draft.anchor
        else if (field === 'enabled') keep.enabled = draft.enabled
        else keep[field] = draft[field]
      } else if (selected.toggle?.path === op.path) {
        errs.enabled = reason
        keep.enabled = draft.enabled
      } else {
        errs[op.path] = reason
        keep.values[op.path] = draft.values[op.path]
      }
    }
    setDraft(keep)
    setErrors(errs)
  }

  const remove = async () => {
    if (!selected || selected.system) return
    const ok = await confirm.ask({
      title: `删除「${selected.name}」`,
      body: `删掉之后，${ownerName}不再按这条要求来。删错了可以马上点「撤销」，或者到「改动记录」里找回。`,
      confirmText: '删除',
      danger: true,
    })
    if (!ok) return
    const r = await submit([{ op: 'remove', path: `flow.${owner}.custom`, value: selected.id }])
    if (r.ok && !r.rejected.length) {
      setSelectedId(null)
      setDraft(EMPTY)
      setErrors({})
    }
  }

  // ───────── 画布上的节点和连线 ─────────

  const summaryOf = (n: FlowNode): string => {
    if (!n.system) return n.id === NEW_ID ? '还没保存' : '照这条要求来'
    const parts = n.params
      .slice(0, 2)
      .map((p) => formatParam(p, n.id === selectedId ? valueOf(p.path) : serverValue(p.path), ctx))
      .filter(Boolean)
    return parts.length ? parts.join(' · ') : '每次都做'
  }

  // 画布上的回调都经过这个引用取最新的：节点和连线的对象只在内容变了才重建，不跟着每次渲染换
  const latest = useRef({ select, addStep, drop })
  latest.current = { select, addStep, drop }
  useEffect(
    () => () => {
      guardRef.current = null
    },
    [guardRef],
  )

  const summaries = viewNodes.map(summaryOf).join('\n')
  const hasNew = !!draft.isNew
  const nodes = useMemo<Node<StepNodeData>[]>(() => {
    const lines = summaries.split('\n')
    return viewNodes.map((n, i) => ({
      id: n.id,
      type: 'step',
      position: positionOf(i),
      data: { node: n, summary: lines[i] ?? '' },
      // 系统节点先后固定，不能拖；自己加的可以拖着换位置（手机上只读）
      draggable: desktop && !n.system,
      ariaLabel: `${n.name || '新的一步'}，${n.system ? '系统步骤' : '你加的要求'}`,
    }))
  }, [viewNodes, summaries, desktop])

  const edges = useMemo<Edge<AddEdgeData>[]>(() => {
    const out: Edge<AddEdgeData>[] = []
    for (let i = 0; i < viewNodes.length - 1; i++) {
      const a = viewNodes[i]
      const b = viewNodes[i + 1]
      const canAdd = desktop && !full && !hasNew
      out.push({
        id: `${a.id}>${b.id}`,
        source: a.id,
        target: b.id,
        type: 'add',
        selectable: false,
        ...edgeLook(b.state === 'running'),
        data: canAdd ? { onAdd: () => latest.current.addStep(a.id), label: `在「${a.name}」和「${b.name}」之间加一步` } : {},
      })
    }
    return out
  }, [viewNodes, desktop, full, hasNew])

  const moveOptions = useMemo(() => {
    if (!selected || selected.system) return []
    const others = viewNodes.filter((n) => n.id !== selected.id && n.id !== NEW_ID)
    const list = others.map((n) => ({ value: n.id, label: `「${n.name}」后面` }))
    return isRole ? list : [{ value: '', label: '排在最前面' }, ...list]
  }, [viewNodes, selected, isRole])

  const lastId = viewNodes.length ? viewNodes[viewNodes.length - 1].id : ''
  const empty = viewNodes.length === 0
  const onSelect = useCallback((id: string | null) => void latest.current.select(id), [])
  const onDrop = useCallback((id: string, x: number) => latest.current.drop(id, x), [])

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b border-mist px-4 py-3">
        <div className="min-w-0 flex-1 basis-[300px] text-[13px] leading-5 text-navy-2">
          <p>
            {isRole
              ? `这张图是${ownerName}从头到尾怎么干活：每一块是一步，从左做到右。点一步看它在做什么、能调什么；两步之间可以加你自己的要求。`
              : `这是${ownerName}照着做的要求，从左到右一条条来。${staffEffect(owner, staff).text}`}
          </p>
          {demo && (
            <p className="mt-1">
              <span className="pill mr-1.5">演示</span>
              演示模式下，你加的要求只会被记下来、显示在内容的制作记录里，不会真的改变生成的内容。
            </p>
          )}
          {!desktop && <p className="mt-1">手机上只能看：点一步看详情。要加要求、挪位置，请在电脑上打开。</p>}
        </div>
        {desktop && !empty && (
          <div className="flex shrink-0 flex-col items-end gap-1">
            <Button variant="outline" size="sm" icon={<Plus className="h-4 w-4" />} disabled={full || hasNew} onClick={() => addStep(lastId)}>
              加一步要求
            </Button>
            {full && <p className="text-[12px] leading-[18px] text-navy-3">最多加 {MAX_CUSTOM_NODES} 步，已经加满了</p>}
          </div>
        )}
      </div>

      {/* 高度跟着视口走：手机上留出底部导航，电脑上尽量一屏看全（DESIGN.md 说的 560 左右） */}
      <div className="flex h-[min(52dvh,420px)] lg:h-[clamp(440px,calc(100dvh-380px),600px)]">
        <div className="relative min-w-0 flex-1">
          <FlowCanvas
            nodes={nodes}
            edges={edges}
            nodeTypes={NODE_TYPES}
            edgeTypes={EDGE_TYPES}
            nodeW={NODE_W}
            nodeH={STEP_H}
            selectedId={selectedId}
            onSelect={onSelect}
            onDrop={desktop ? onDrop : undefined}
            ariaLabel={`${ownerName}的工作步骤`}
          >
            {empty && (
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center px-6 text-center">
                <p className="max-w-[26em] text-[14px] leading-[22px] text-navy-2">{ownerName}还没有要求，现在什么都不做。给它加第一步，写上你要它照着做的事。</p>
                {desktop ? (
                  <Button className="pointer-events-auto mt-4" icon={<Plus className="h-4 w-4" />} onClick={() => addStep('')}>
                    加第一步
                  </Button>
                ) : (
                  <p className="mt-2 text-[13px] leading-5 text-navy-3">加要求请在电脑上打开。</p>
                )}
              </div>
            )}
          </FlowCanvas>
        </div>
        {desktop && selected && (
          <PropertiesPanel
            key={selected.id}
            node={selected}
            isNew={selected.id === NEW_ID}
            values={values}
            onParam={setParam}
            onEnabled={setEnabled}
            onName={setName}
            onInstruction={setInstruction}
            moveOptions={moveOptions}
            anchor={anchorOf(order, selected.id)}
            onMove={(anchor) => moveTo(selected.id, anchor)}
            effect={effect}
            demo={demo}
            errors={errors}
            dirty={dirty}
            canSave={canSave}
            busy={busy}
            onSave={() => void save()}
            onDiscard={discard}
            onDelete={() => void remove()}
            onClose={() => void select(null)}
            ctx={ctx}
          />
        )}
      </div>

      {!desktop && selected && (
        <NodeDetailSheet node={selected} values={values} effect={effect} normalModePath={isRole ? `/team?role=${owner}` : null} onClose={() => setSelectedId(null)} ctx={ctx} />
      )}
      {confirm.node}
    </>
  )
}
