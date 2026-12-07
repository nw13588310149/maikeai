/**
 * 对话列表：顶上「新对话」，主对话固定在第一个，其余按最近更新排；悬停出现改名、删除。
 *
 * 来源：assistant-ui（https://github.com/assistant-ui/assistant-ui），MIT 许可证。
 * 参照 packages/ui/src/components/react/assistant-ui/elements/thread-list.aui.tsx 的结构
 * （ThreadListNew、ThreadListItem、ThreadListItemRename、ThreadListSkeleton）和改名输入框的键盘处理；
 * 数据不走它的 ThreadListPrimitive，直接用 lib/threads.ts（react-query）。
 */

import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/feedback'
import { inputClass } from '@/components/ui/form'
import { useThreadBusy } from '@/lib/chat'
import { cn } from '@/lib/cn'
import type { Thread } from '@/lib/studio'
import { THREAD_TITLE_MAX } from '@/lib/threads'

const ROW_BUTTON =
  'pressable hit flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-navy-3 hover:bg-white hover:text-navy cursor-pointer'

/** 改名：回车或点到别处保存，Esc 放弃。输入法选字时的回车不算。 */
function Rename({ title, onDone }: { title: string; onDone: (next: string | null) => void }) {
  const [value, setValue] = useState(title)
  const settled = useRef(false)
  const finish = (next: string | null) => {
    if (settled.current) return
    settled.current = true
    const clean = next?.trim() ?? ''
    onDone(clean && clean !== title ? clean : null)
  }
  return (
    <input
      autoFocus
      aria-label="对话的名字"
      value={value}
      maxLength={THREAD_TITLE_MAX}
      onChange={(e) => setValue(e.target.value)}
      onFocus={(e) => e.currentTarget.select()}
      onBlur={() => finish(value)}
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return
        if (e.key === 'Enter') {
          e.preventDefault()
          finish(value)
        } else if (e.key === 'Escape') {
          e.preventDefault()
          finish(null)
        }
      }}
      className={cn(inputClass, 'h-9 rounded-lg px-2.5 sm:text-[14px]')}
    />
  )
}

function Item({
  thread,
  active,
  onSelect,
  onRename,
  onDelete,
}: {
  thread: Thread
  active: boolean
  onSelect: () => void
  onRename?: (title: string) => void
  onDelete?: () => void
}) {
  const busy = useThreadBusy(thread.is_main ? null : thread.id)
  const [renaming, setRenaming] = useState(false)
  const selectRef = useRef<HTMLButtonElement>(null)
  const refocus = useRef(false)

  // 改完名把焦点还给这一行
  useEffect(() => {
    if (renaming || !refocus.current) return
    refocus.current = false
    selectRef.current?.focus()
  }, [renaming])

  if (renaming) {
    return (
      <li className="px-1 py-1">
        <Rename
          title={thread.title}
          onDone={(next) => {
            refocus.current = true
            setRenaming(false)
            if (next) onRename?.(next)
          }}
        />
      </li>
    )
  }

  const title = thread.is_main ? thread.title || '主对话' : thread.title || '新对话'
  return (
    <li className={cn('group relative rounded-xl', active ? 'bg-brand-tint' : 'hover:bg-ground focus-within:bg-ground')}>
      <button
        ref={selectRef}
        type="button"
        aria-current={active ? 'page' : undefined}
        onClick={onSelect}
        className={cn('block w-full rounded-xl px-3 py-2.5 text-left cursor-pointer', (onRename || onDelete) && 'pr-[68px] lg:pr-3 lg:group-focus-within:pr-[68px] lg:group-hover:pr-[68px]')}
      >
        <span className="flex items-center gap-2">
          <span className={cn('min-w-0 truncate text-[14px] leading-[22px]', active ? 'font-semibold text-brand-deep' : 'font-medium text-navy')}>{title}</span>
          {busy && <span className="tech-pulse" role="status" aria-label="正在回复" />}
          {thread.is_main && (
            <span className={cn('pill pill-accent', active && 'bg-white')} title="团队是在这条对话里搭起来的，所以不能删">
              团队在这里搭的
            </span>
          )}
        </span>
        <span className={cn('mt-0.5 block truncate text-[13px] leading-5', active ? 'text-brand-ink' : 'text-navy-3')}>{thread.last_text || '还没有说话'}</span>
      </button>
      {(onRename || onDelete) && (
        // 手机上常显；宽屏上悬停或键盘聚焦到这一行才出现
        <span className="absolute right-1.5 top-1/2 flex -translate-y-1/2 items-center lg:opacity-0 lg:group-focus-within:opacity-100 lg:group-hover:opacity-100">
          {onRename && (
            <button type="button" aria-label={`给「${title}」改名`} title="改名" onClick={() => setRenaming(true)} className={ROW_BUTTON}>
              <Pencil className="h-3.5 w-3.5" aria-hidden />
            </button>
          )}
          {onDelete && (
            <button type="button" aria-label={`删除「${title}」`} title="删除" onClick={onDelete} className={ROW_BUTTON}>
              <Trash2 className="h-3.5 w-3.5" aria-hidden />
            </button>
          )}
        </span>
      )}
    </li>
  )
}

export function ThreadList({
  threads,
  loading,
  activeId,
  canCreate,
  createHint,
  creating,
  onCreate,
  onSelect,
  onRename,
  onDelete,
  note,
}: {
  threads: Thread[]
  loading: boolean
  /** 当前对话的 id */
  activeId: number | null
  canCreate: boolean
  /** 不能新建时的原因（按钮上悬停能看到，下面也写一行） */
  createHint?: string
  creating: boolean
  onCreate: () => void
  onSelect: (thread: Thread) => void
  onRename: (thread: Thread, title: string) => void
  onDelete: (thread: Thread) => void
  /** 列表下面的一句说明（比如接口还没开放） */
  note?: string
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 p-3">
        <span title={canCreate ? undefined : createHint} className="block">
          <Button variant="secondary" block icon={<Plus className="h-4 w-4" />} disabled={!canCreate} loading={creating} onClick={onCreate} aria-describedby={canCreate ? undefined : 'thread-new-hint'}>
            新对话
          </Button>
        </span>
        {!canCreate && createHint && (
          <p id="thread-new-hint" className="mt-2 text-center text-[12px] leading-[18px] text-navy-3">
            {createHint}
          </p>
        )}
      </div>
      <nav aria-label="对话列表" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {loading ? (
          <div className="space-y-1 px-1" role="status" aria-label="加载中">
            {Array.from({ length: 3 }).map((_, i) => (
              <div key={i} className="space-y-2 px-2 py-2.5">
                <Skeleton className="h-3.5 w-2/5" />
                <Skeleton className="h-3 w-4/5" />
              </div>
            ))}
          </div>
        ) : (
          <ul className="space-y-0.5">
            {threads.map((t) => (
              <Item
                key={t.id}
                thread={t}
                active={t.id === activeId}
                onSelect={() => onSelect(t)}
                onRename={t.is_main ? undefined : (title) => onRename(t, title)}
                onDelete={t.is_main ? undefined : () => onDelete(t)}
              />
            ))}
          </ul>
        )}
        {note && <p className="px-3 pt-3 text-[12px] leading-[18px] text-navy-3">{note}</p>}
      </nav>
    </div>
  )
}
