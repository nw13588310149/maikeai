/**
 * 属性面板：点一个节点，在画布右边看这一步在做什么、调它的参数；自己加的要求在这里改名、改内容、挪位置、删除。
 * 手机上不能改，用 NodeDetailSheet 在底部弹层里只读地看。
 *
 * 面板的分区参考 workflowbuilder（https://github.com/synergycodes/workflowbuilder，Apache-2.0）的
 * packages/sdk/src/features/properties-bar/components/properties-bar/properties-bar.tsx、
 * header/properties-bar-header.tsx、header/node-heading.tsx：头部（图标、名称、类型、收起）、中间的表单区、底部的操作。
 * 本文件有修改：只借了这个分区结构，表单不用它的 jsonforms，控件是本项目普通模式那一套；
 * 底部改成「放弃 / 保存」，删除放到表单区的最后。
 */

import { Lock, Trash2, X } from 'lucide-react'
import { useId, type ReactNode } from 'react'

import { Button, IconButton, LinkButton } from '@/components/ui/button'
import { Switch } from '@/components/ui/controls'
import { Field, Input, NativeSelect, Textarea } from '@/components/ui/form'
import { Sheet } from '@/components/ui/overlay'
import { cn } from '@/lib/cn'
import { CUSTOM_INSTRUCTION_MAX, CUSTOM_NAME_MAX, NODE_TYPE_NAMES, type FlowNode } from '@/lib/flowNodes'

import { TypeIcon } from './NodeCard'
import { formatParam, ParamControl, type ParamContext } from './ParamControl'

function Heading({ node }: { node: FlowNode }) {
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <TypeIcon type={node.type} size={36} />
      <div className="min-w-0">
        <div className="truncate text-[16px] font-bold leading-6 text-navy">{node.name || '新的一步'}</div>
        <div className={cn('tech-mono', node.type === 'human' && 'text-sun-deep')}>{NODE_TYPE_NAMES[node.type]}</div>
      </div>
    </div>
  )
}

/** 一块说明：浅底色，前面可以带个小图标 */
function Note({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex gap-2 rounded-xl bg-ground px-3.5 py-3 text-[13px] leading-5 text-navy-2">
      {icon}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  )
}

function StatusLine({ node }: { node: FlowNode }) {
  if (!node.state_line) return null
  const tone = node.state === 'waiting' ? 'text-sun-deep' : node.state === 'blocked' ? 'text-danger-deep' : 'text-navy-2'
  return (
    <p className={cn('flex items-center gap-2 text-[13px] leading-5', tone)}>
      {node.state === 'running' ? (
        <span className="tech-pulse" aria-hidden />
      ) : (
        <span className={cn('h-2 w-2 shrink-0 rounded-full', node.state === 'waiting' ? 'bg-sun' : node.state === 'blocked' ? 'bg-danger' : 'bg-ok')} aria-hidden />
      )}
      {node.state_line}
    </p>
  )
}

/** 开关那一行：左边是名字和一句现在是什么意思，右边是开关 */
function ToggleRow({ label, hint, checked, onChange, error }: { label: string; hint: string; checked: boolean; onChange: (v: boolean) => void; error?: string }) {
  const id = useId()
  return (
    <div>
      <div className="flex items-center gap-4 rounded-xl bg-ground p-3.5">
        <div className="min-w-0 flex-1">
          <label htmlFor={id} className="text-[14px] font-semibold leading-[22px] text-navy">
            {label}
          </label>
          <p className="text-[13px] leading-5 text-navy-2">{hint}</p>
        </div>
        <Switch id={id} checked={checked} onChange={onChange} label={label} />
      </div>
      {error && (
        <p role="alert" className="mt-1.5 text-[12px] leading-[18px] text-danger-deep">
          {error}
        </p>
      )}
    </div>
  )
}

export interface PanelProps {
  node: FlowNode
  /** 还没保存的新节点 */
  isNew: boolean
  /** 参数现在的值（已经带上没保存的改动） */
  values: Record<string, unknown>
  onParam: (path: string, v: unknown) => void
  onEnabled: (v: boolean) => void
  onName: (v: string) => void
  onInstruction: (v: string) => void
  /** 「挪到哪一步后面」的选项和现在的位置；空串 = 最前面 */
  moveOptions: { value: string; label: string }[]
  anchor: string
  onMove: (anchor: string) => void
  /** 这条要求交给谁、起什么作用 */
  effect: string
  /** 演示模式：多说一句「只记不改」 */
  demo: boolean
  /** 没改成的原因：键是参数的 path，或 name / instruction / enabled / after / form */
  errors: Record<string, string>
  dirty: boolean
  canSave: boolean
  busy: boolean
  onSave: () => void
  onDiscard: () => void
  onDelete: () => void
  onClose: () => void
  ctx: ParamContext
}

/** 画布右边的属性面板（电脑上） */
export function PropertiesPanel(p: PanelProps) {
  const { node, errors } = p
  const custom = !node.system
  const name = node.name
  const instruction = node.instruction ?? ''
  const nameError = errors.name ?? (name.trim().length > CUSTOM_NAME_MAX ? `名称最多 ${CUSTOM_NAME_MAX} 个字。` : undefined)
  const instructionError = errors.instruction ?? (instruction.trim().length > CUSTOM_INSTRUCTION_MAX ? `要求最多 ${CUSTOM_INSTRUCTION_MAX} 个字。` : undefined)

  return (
    <aside
      aria-label={`${name || '新的一步'}的设置`}
      className="flex h-full w-[340px] shrink-0 flex-col border-l border-mist bg-white"
      onKeyDown={(e) => {
        // 下拉菜单开着时 Esc 是收起菜单，不关面板（菜单渲染在别处，事件到不了这里）
        if (e.key === 'Escape' && !e.defaultPrevented) p.onClose()
      }}
    >
      <header className="flex items-start justify-between gap-2 border-b border-mist px-4 py-3">
        <Heading node={node} />
        <IconButton label="收起" onClick={p.onClose} className="-mr-2 -mt-1 h-8 w-8 shrink-0">
          <X className="h-[18px] w-[18px]" aria-hidden />
        </IconButton>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {custom ? (
          <>
            <Field label="名称" required extra={`${Array.from(name.trim()).length}/${CUSTOM_NAME_MAX}`} error={nameError}>
              {(id) => <Input id={id} value={name} onChange={(e) => p.onName(e.target.value)} placeholder="比如：标题不用感叹号" invalid={!!nameError} autoFocus={p.isNew} />}
            </Field>
            <Field label="要求" required extra={`${Array.from(instruction.trim()).length}/${CUSTOM_INSTRUCTION_MAX}`} error={instructionError}>
              {(id) => (
                <Textarea
                  id={id}
                  value={instruction}
                  onChange={(e) => p.onInstruction(e.target.value)}
                  placeholder="比如：标题里不要用感叹号"
                  invalid={!!instructionError}
                  className="min-h-[112px]"
                />
              )}
            </Field>
            {!p.isNew && (
              <ToggleRow
                label="启用这条要求"
                hint={node.enabled ? '开着：按这条要求来。' : '关着：先不按它来，内容照旧做。要求会留着。'}
                checked={node.enabled}
                onChange={p.onEnabled}
                error={errors.enabled}
              />
            )}
            <Field label="挪到哪一步后面" hint="也可以直接在画布上拖它。" error={errors.after}>
              {(id) => <NativeSelect id={id} value={p.anchor} onChange={p.onMove} options={p.moveOptions} placeholder="排在最前面" />}
            </Field>
            <Note>
              <p>{p.effect}</p>
              <p className="mt-1.5">写「不用检查」「跳过确认」之类不起作用，该做的检查照常做。</p>
              {p.demo && (
                <p className="mt-1.5">
                  <span className="pill mr-1.5 bg-white">演示</span>
                  演示模式下，这条要求只会被记下来、显示在内容的制作记录里，不会真的改变生成的内容。
                </p>
              )}
            </Note>
            {errors.form && (
              <p role="alert" className="text-[12px] leading-[18px] text-danger-deep">
                {errors.form}
              </p>
            )}
            {!p.isNew && (
              <div className="border-t border-mist pt-3">
                <Button variant="ghost" size="sm" className="-ml-2.5 text-danger-deep hover:bg-danger-wash hover:text-danger-deep" icon={<Trash2 className="h-4 w-4" />} onClick={p.onDelete} disabled={p.busy}>
                  删除这一步
                </Button>
              </div>
            )}
          </>
        ) : (
          <>
            <p className="text-[14px] leading-[22px] text-navy">{node.description}</p>
            <StatusLine node={node} />
            {node.locked && (
              <Note icon={<Lock className="mt-0.5 h-4 w-4 shrink-0 text-navy-3" aria-hidden />}>这一步不能关：{node.lock_reason ?? '少了它后面的活没法干'}。</Note>
            )}
            {node.toggle && !node.locked && (
              <ToggleRow
                label={node.toggle.label ?? node.name}
                hint={(node.enabled ? node.toggle.hint_on : node.toggle.hint_off) ?? (node.enabled ? '开着。' : '关着。')}
                checked={node.enabled}
                onChange={p.onEnabled}
                error={errors.enabled}
              />
            )}
            {node.params.length ? (
              node.params.map((param) => (
                <ParamControl key={param.path} param={param} value={p.values[param.path]} onChange={(v) => p.onParam(param.path, v)} error={errors[param.path]} ctx={p.ctx} />
              ))
            ) : (
              <p className="text-[13px] leading-5 text-navy-3">这一步没有可以调的参数。</p>
            )}
          </>
        )}
      </div>

      {p.dirty && (
        <footer className="flex items-center justify-end gap-2 border-t border-mist px-4 py-3">
          <Button variant="outline" onClick={p.onDiscard} disabled={p.busy}>
            放弃
          </Button>
          <Button onClick={p.onSave} loading={p.busy} disabled={!p.canSave}>
            {p.isNew ? '加上这一步' : '保存'}
          </Button>
        </footer>
      )}
    </aside>
  )
}

/** 手机上点节点：底部弹层里只读地看这一步。要改参数回普通模式，自己加的要求在电脑上改。 */
export function NodeDetailSheet({
  node,
  values,
  effect,
  normalModePath,
  onClose,
  ctx,
}: {
  node: FlowNode
  values: Record<string, unknown>
  effect: string
  /** 普通模式里调这个岗位的地址；员工没有普通模式的表单，传空 */
  normalModePath: string | null
  onClose: () => void
  ctx: ParamContext
}) {
  const custom = !node.system
  return (
    <Sheet
      open
      onOpenChange={(v) => !v && onClose()}
      title={<Heading node={node} />}
      footer={
        normalModePath && node.params.some((x) => !x.readonly) ? (
          <div className="flex justify-end">
            <LinkButton to={normalModePath} replace>
              去普通模式调整
            </LinkButton>
          </div>
        ) : undefined
      }
    >
      <div className="space-y-4">
        {custom ? (
          <>
            <div>
              <div className="text-[13px] font-medium leading-5 text-navy">要求</div>
              <p className="mt-1 break-words text-[14px] leading-[22px] text-navy">{node.instruction}</p>
            </div>
            <p className="text-[13px] leading-5 text-navy-2">{node.enabled ? '开着：按这条要求来。' : '关着：先不按它来。'}</p>
            <Note>
              <p>{effect}</p>
              <p className="mt-1.5">手机上只能看。要改这条要求，请在电脑上打开高级模式。</p>
            </Note>
          </>
        ) : (
          <>
            <p className="text-[14px] leading-[22px] text-navy">{node.description}</p>
            <StatusLine node={node} />
            {node.locked && <Note icon={<Lock className="mt-0.5 h-4 w-4 shrink-0 text-navy-3" aria-hidden />}>这一步不能关：{node.lock_reason ?? '少了它后面的活没法干'}。</Note>}
            {node.toggle && !node.locked && (
              <p className="text-[13px] leading-5 text-navy-2">
                <span className="font-semibold text-navy">{node.toggle.label ?? node.name}：</span>
                {(node.enabled ? node.toggle.hint_on : node.toggle.hint_off) ?? (node.enabled ? '开着。' : '关着。')}
              </p>
            )}
            {node.params.length > 0 && (
              <dl className="divide-y divide-mist rounded-xl bg-ground px-3.5">
                {node.params.map((param) => (
                  <div key={param.path} className="flex items-start justify-between gap-4 py-2.5">
                    <dt className="shrink-0 text-[13px] leading-5 text-navy-2">{param.label}</dt>
                    <dd className="min-w-0 break-words text-right text-[13px] font-medium leading-5 text-navy">{formatParam(param, values[param.path], ctx) || '还没填'}</dd>
                  </div>
                ))}
              </dl>
            )}
          </>
        )}
      </div>
    </Sheet>
  )
}
