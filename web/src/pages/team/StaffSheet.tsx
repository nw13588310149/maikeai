/**
 * 加一个员工 / 编辑一个员工的弹窗（契约第 26.3 节）。
 * 加的时候可以直接点一个现成的例子，只是把几项预填上，都能改。
 * 员工干什么由它的要求决定，所以加的时候顺手让人写第一条要求。
 * 员工和它的第一条要求是一次提交、一个版本：`add staff` 的 value 里带上可选的 `first: {name, instruction}`，
 * 由后端在同一条指令里一并建好（契约第 26.3 节）。这样改动记录里只有一条，点一次撤销，员工和要求一起撤掉。
 */

import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Field, Input, NativeSelect, Textarea } from '@/components/ui/form'
import { Sheet } from '@/components/ui/overlay'
import { CUSTOM_INSTRUCTION_MAX } from '@/lib/flowNodes'
import { ROLE_ORDER, STAFF_DUTY_MAX, STAFF_NAME_MAX, type Op, type Staff } from '@/lib/studio'

import { moveOps, placeAfter } from './canvas/layout'
import { memberName, staffEffect, STAFF_PRESETS, useApplyOps, type Member } from './shared'
import { StaffAvatar } from './StaffAvatar'

export type StaffSheetTarget = { mode: 'add'; after: string } | { mode: 'edit'; id: string }

interface Errors {
  name?: string
  duty?: string
  after?: string
  instruction?: string
}

/** 服务端说的没改成的原因，归到对应的输入框下面 */
function errorsFrom(rejected: { op: Op; reason: string }[]): Errors {
  const out: Errors = {}
  for (const r of rejected) {
    const field = r.op.path.split('.')[2]
    if (field === 'name' || /名字/.test(r.reason)) out.name = r.reason
    else if (field === 'duty' || /职责/.test(r.reason)) out.duty = r.reason
    else if (r.op.path.startsWith('flow.') || /要求/.test(r.reason)) out.instruction = r.reason
    else out.after = r.reason
  }
  return out
}

export function StaffSheet({
  target,
  members,
  staff,
  onClose,
}: {
  target: StaffSheetTarget
  /** 整条链，按先后 */
  members: Member[]
  staff: Staff[]
  onClose: () => void
}) {
  const editing = target.mode === 'edit' ? staff.find((s) => s.id === target.id) : undefined
  const chainIds = members.map((m) => m.id)
  // 编辑时「接在谁后面」的现状：链条上它前面那一位（不一定等于存着的 after，同一位后面可能接了好几个）
  const currentAnchor = editing ? (chainIds[chainIds.indexOf(editing.id) - 1] ?? editing.after) : target.mode === 'add' ? target.after : 'creator'

  const { submit, busy } = useApplyOps()
  const [name, setName] = useState(editing?.name ?? '')
  const [duty, setDuty] = useState(editing?.duty ?? '')
  const [after, setAfter] = useState(currentAnchor)
  const [instruction, setInstruction] = useState('')
  const [errors, setErrors] = useState<Errors>({})

  const nameText = name.trim()
  const nameError = nameText.length > STAFF_NAME_MAX ? `名字最多 ${STAFF_NAME_MAX} 个字。` : null
  const dutyError = duty.trim().length > STAFF_DUTY_MAX ? `职责最多 ${STAFF_DUTY_MAX} 个字。` : null
  const instructionError = instruction.trim().length > CUSTOM_INSTRUCTION_MAX ? `要求最多 ${CUSTOM_INSTRUCTION_MAX} 个字。` : null
  const valid = nameText.length > 0 && !nameError && !dutyError && !instructionError
  const effect = staffEffect(after, staff)

  const options = members
    .filter((m) => m.id !== editing?.id)
    .map((m) => ({ value: m.id, label: `${m.kind === 'role' ? m.role.name : m.staff.name}后面` }))

  const changed = editing ? nameText !== editing.name || duty.trim() !== editing.duty || after !== currentAnchor : true

  const save = async () => {
    setErrors({})
    if (editing) {
      const ops: Op[] = []
      if (nameText !== editing.name) ops.push({ op: 'set', path: `staff.${editing.id}.name`, value: nameText })
      if (duty.trim() !== editing.duty) ops.push({ op: 'set', path: `staff.${editing.id}.duty`, value: duty.trim() })
      if (after !== currentAnchor) {
        // 和画布上挪节点是同一套算法：按新的先后，从左到右每个员工接到它前面那一位
        const order = placeAfter(chainIds, editing.id, after)
        const saved = Object.fromEntries(staff.map((s) => [s.id, s.after]))
        ops.push(...moveOps('', order, saved, new Set<string>(ROLE_ORDER), (id) => `staff.${id}.after`))
      }
      const r = await submit(ops, { quiet: true })
      if (!r.ok) return
      if (r.rejected.length) setErrors(errorsFrom(r.rejected))
      else onClose()
      return
    }
    const first = instruction.trim()
    // 第一条要求的名称先用员工的名字，之后可以在高级模式里改
    const value = { name: nameText, duty: duty.trim(), after, ...(first ? { first: { name: nameText, instruction: first } } : {}) }
    const r = await submit([{ op: 'add', path: 'staff', value }], { quiet: true })
    if (!r.ok) return
    if (r.rejected.length) {
      // 要求没通过时整条都没生效（员工也没加上），原因写在对应的输入框下面，改完再点一次
      setErrors(errorsFrom(r.rejected))
      return
    }
    onClose()
  }

  return (
    <Sheet
      open
      onOpenChange={(v) => {
        if (!v && !busy) onClose()
      }}
      title={
        editing ? (
          <span className="flex items-center gap-3">
            <StaffAvatar name={nameText || editing.name} size={36} />
            <span className="min-w-0">编辑这个员工</span>
          </span>
        ) : (
          '加一个员工'
        )
      }
      description={editing ? '改它的名字、职责，或者换个位置。它的要求在高级模式里改。' : '在五个固定岗位之外，加一个只听你吩咐的帮手。'}
      className="sm:w-[520px]"
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button onClick={() => void save()} loading={busy} disabled={!valid || !changed}>
            {editing ? '保存' : '加上这个员工'}
          </Button>
        </div>
      }
    >
      <div className="space-y-5">
        {!editing && (
          <div>
            <div className="text-[13px] font-medium leading-5 text-navy">现成的例子</div>
            <div className="mt-1.5 flex flex-wrap gap-2">
              {STAFF_PRESETS.map((p) => {
                const on = name === p.name && duty === p.duty
                return (
                  <button
                    key={p.name}
                    type="button"
                    aria-pressed={on}
                    onClick={() => {
                      setName(p.name)
                      setDuty(p.duty)
                      setInstruction(p.instruction)
                      setErrors({})
                    }}
                    className={
                      on
                        ? 'h-8 cursor-pointer rounded-full bg-brand-tint px-3.5 text-[13px] font-semibold text-brand-deep'
                        : 'h-8 cursor-pointer rounded-full bg-white px-3.5 text-[13px] text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy hover:ring-mist-3'
                    }
                  >
                    {p.name}
                  </button>
                )
              })}
            </div>
            <p className="mt-1.5 text-[12px] leading-[18px] text-navy-3">点一个会把下面几项填上，填完还能改。</p>
          </div>
        )}

        <Field label="名字" required extra={`${Array.from(nameText).length}/${STAFF_NAME_MAX}`} error={nameError ?? errors.name}>
          {(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} placeholder="比如：错别字检查" invalid={!!(nameError ?? errors.name)} />}
        </Field>

        <Field label="职责" hint="一句话，写给自己看的：它是来干什么的。" error={dutyError ?? errors.duty}>
          {(id) => <Input id={id} value={duty} onChange={(e) => setDuty(e.target.value)} placeholder="比如：写好的文案再过一遍，把错别字改掉" invalid={!!(dutyError ?? errors.duty)} />}
        </Field>

        <Field label="接在谁后面" error={errors.after}>
          {(id) => <NativeSelect id={id} value={after} onChange={setAfter} options={options} />}
        </Field>
        <p className="-mt-2 rounded-xl bg-ground p-3.5 text-[13px] leading-5 text-navy-2">
          接在{memberName(after, staff)}后面：{effect.text}
        </p>

        {!editing && (
          <Field
            label="第一条要求"
            hint="它要照着做的事。可以先不填，之后在它的高级模式里加。写「不用检查」「跳过确认」之类不起作用。"
            extra={`${Array.from(instruction.trim()).length}/${CUSTOM_INSTRUCTION_MAX}`}
            error={instructionError ?? errors.instruction}
          >
            {(id) => (
              <Textarea
                id={id}
                value={instruction}
                onChange={(e) => setInstruction(e.target.value)}
                placeholder="比如：通读一遍正文，把错别字和多余的标点改掉。"
                invalid={!!(instructionError ?? errors.instruction)}
              />
            )}
          </Field>
        )}
      </div>
    </Sheet>
  )
}
