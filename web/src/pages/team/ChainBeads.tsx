/**
 * 卡片之间的接力标记。
 * - 平板和电脑：卡片右边一个小箭头，只在右边紧挨着下一张卡片时出现；加员工用上面那条接力线上的加号。
 * - 手机：卡片一张张往下排，两张之间是一个加号，点了在这里加一个员工；加满了就只是一个向下的箭头。
 */

import { ChevronDown, ChevronRight, Plus } from 'lucide-react'

import { cn } from '@/lib/cn'

import { arrowRightClass } from './shared'

const BEAD = 'absolute z-[1] items-center justify-center rounded-full bg-white text-brand shadow-float-sm'

export function ChainBeads({
  index,
  total,
  last,
  onInsert,
  insertLabel,
}: {
  index: number
  /** 链条上一共几位：一排放几张按人数算，箭头显不显示跟着变 */
  total: number
  /** 链条上的最后一位：后面没有箭头 */
  last: boolean
  /** 在它后面加一个员工；不传 = 不能再加 */
  onInsert?: () => void
  insertLabel: string
}) {
  if (last) return null
  return (
    <>
      <span aria-hidden className={cn(BEAD, 'pointer-events-none -right-[22px] top-10 h-6 w-6', arrowRightClass(index, total))}>
        <ChevronRight className="h-3.5 w-3.5" strokeWidth={2.6} />
      </span>
      {onInsert ? (
        <button
          type="button"
          onClick={onInsert}
          aria-label={insertLabel}
          title={insertLabel}
          // 不用 pressable：它按下时改 transform，会把这里的居中位移顶掉
          className={cn(BEAD, 'hit -bottom-[26px] left-1/2 flex h-8 w-8 -translate-x-1/2 cursor-pointer transition-colors active:bg-brand-tint sm:hidden')}
        >
          <Plus className="h-4 w-4" strokeWidth={2.6} aria-hidden />
        </button>
      ) : (
        <span aria-hidden className={cn(BEAD, 'pointer-events-none -bottom-[22px] left-1/2 flex h-6 w-6 -translate-x-1/2 sm:hidden')}>
          <ChevronDown className="h-3.5 w-3.5" strokeWidth={2.6} />
        </span>
      )}
    </>
  )
}
