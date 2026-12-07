/**
 * 自己加的员工的卡片。和岗位卡片是一家人（同样六行、同样的块），但用虚线边框、名字的第一个字做头像、
 * 带一个「你加的」标签，一眼能分开。卡片上：名字、接在谁后面、几条要求在生效、职责、开关、编辑、撤掉。
 */

import { Workflow } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/controls'
import { cn } from '@/lib/cn'
import type { Staff } from '@/lib/studio'

import { ChainBeads } from './ChainBeads'
import { CARD_ROWS, cardPlaceClass, staffBadge } from './shared'
import { StaffAvatar } from './StaffAvatar'

export function StaffCard({
  staff,
  index,
  total,
  last,
  paused,
  afterName,
  effect,
  noteOnly,
  steps,
  busy,
  onToggle,
  onEdit,
  onRemove,
  onAdvanced,
  onInsertAfter,
}: {
  staff: Staff
  index: number
  /** 链条上一共几位（岗位加员工），栅格按它排 */
  total: number
  last: boolean
  paused: boolean
  /** 它接在谁后面，写好的名字（岗位名，或带引号的员工名） */
  afterName: string
  /** 它的要求交给谁、起什么作用，一句话 */
  effect: string
  /** 接在发布后面：它的要求只做备注 */
  noteOnly: boolean
  steps: { total: number; active: number; names: string[] }
  /** 开关正在提交 */
  busy: boolean
  onToggle: (enabled: boolean) => void
  onEdit: () => void
  onRemove: () => void
  onAdvanced: () => void
  onInsertAfter?: () => void
}) {
  const badge = staffBadge(staff, paused, steps.active)
  const off = !staff.enabled
  const line = !steps.total
    ? `接在${afterName}后面，还没有要求`
    : !steps.active
      ? `接在${afterName}后面，${steps.total} 条要求都关着`
      : `接在${afterName}后面，${steps.active} 条要求${noteOnly ? '只做备注' : '在生效'}`
  const shown = steps.names.slice(0, 3)

  return (
    <li className={cn('relative rounded-2xl border border-dashed border-mist-3 bg-white p-5', CARD_ROWS, cardPlaceClass(index, total))}>
      <div className="flex items-center gap-3.5 sm:flex-col sm:gap-3 sm:text-center">
        <StaffAvatar name={staff.name} size={64} className={cn(off && 'opacity-60 grayscale')} />
        <div className="min-w-0">
          <h2 className="break-words text-[16px] font-bold leading-6 text-navy">{staff.name}</h2>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 sm:justify-center">
            <span className="pill">你加的</span>
            <span className={badge.className}>
              {badge.live && <span className="h-1.5 w-1.5 animate-caret-blink rounded-full bg-brand" aria-hidden />}
              {badge.label}
            </span>
          </div>
        </div>
      </div>
      <div className="absolute right-4 top-4">
        <Switch checked={staff.enabled} onChange={onToggle} disabled={busy} label={`${staff.enabled ? '停用' : '启用'}员工${staff.name}`} />
      </div>

      <div className="sm:text-center">
        <p className="text-[14px] leading-[22px] text-navy [text-wrap:balance]">{off ? `已停用，它的要求先不生效。接在${afterName}后面。` : line}</p>
        <p className="mt-2 text-[13px] leading-5 text-navy-2">{effect}</p>
      </div>

      <dl className="grid grid-cols-2 gap-3 border-t border-mist pt-4 sm:text-center">
        <div className="flex min-w-0 flex-col-reverse">
          <dt className="mt-1.5 text-[13px] leading-5 text-navy-2">{noteOnly ? '开着的要求' : '生效的要求'}</dt>
          <dd className="sky-num text-[28px] leading-none text-navy">{off ? 0 : steps.active}</dd>
        </div>
        <div className="flex min-w-0 flex-col-reverse">
          <dt className="mt-1.5 text-[13px] leading-5 text-navy-2">一共几条</dt>
          <dd className="sky-num text-[28px] leading-none text-navy">{steps.total}</dd>
        </div>
      </dl>

      <div className="rounded-xl bg-ground p-3.5">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[13px] font-semibold leading-5 text-navy">职责</h3>
          <Button variant="outline" size="sm" className="h-7 px-3" onClick={onEdit} aria-label={`编辑员工${staff.name}`}>
            编辑
          </Button>
        </div>
        <p className="mt-1.5 break-words text-[13px] leading-5 text-navy-2">{staff.duty || '还没写职责。'}</p>
      </div>

      <div className="rounded-xl bg-ground px-3.5 py-3">
        <h3 className="text-[13px] font-semibold leading-5 text-navy">它照着做的要求</h3>
        {shown.length ? (
          <ul className="mt-1.5 space-y-1 text-[13px] leading-5 text-navy-2">
            {shown.map((name, i) => (
              <li key={i} className="flex gap-2">
                <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-brand" aria-hidden />
                <span className="min-w-0 break-words">{name}</span>
              </li>
            ))}
            {steps.total > shown.length && <li className="text-navy-3">还有 {steps.total - shown.length} 条，在高级模式里看</li>}
          </ul>
        ) : (
          <p className="mt-1.5 text-[13px] leading-5 text-navy-2">
            还没有要求，它现在什么都不做。
            <button type="button" onClick={onAdvanced} className="ml-1 cursor-pointer font-medium text-brand hover:text-brand-deep">
              加第一步
            </button>
          </p>
        )}
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-mist pt-3">
        <Button variant="ghost" size="sm" className="-ml-2.5" icon={<Workflow className="h-4 w-4" />} onClick={onAdvanced} aria-label={`${staff.name}的高级模式`}>
          高级模式
        </Button>
        <Button variant="ghost" size="sm" className="-mr-2.5" onClick={onRemove} aria-label={`撤掉员工${staff.name}`}>
          撤掉
        </Button>
      </div>

      <ChainBeads index={index} total={total} last={last} onInsert={onInsertAfter} insertLabel={`在${staff.name}后面加一个员工`} />
    </li>
  )
}
