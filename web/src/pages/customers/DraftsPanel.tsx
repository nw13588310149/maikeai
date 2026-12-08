import { CalendarClock, CheckCheck, Clock, ExternalLink, ImagePlus, RefreshCw, Send, ShieldAlert, TriangleAlert, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button, LinkButton } from '@/components/ui/button'
import { Avatar } from '@/components/ui/data'
import { ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { Checkbox, Textarea } from '@/components/ui/form'
import { ConfirmDialog } from '@/components/ui/overlay'
import { AssetPicker, AttachmentThumb } from '@/pages/assistant/AssetPicker'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { platformName, splitTextByHits } from '@/lib/labels'
import { keys, useActions, useMutateAction } from '@/lib/queries'
import type { AssetRef } from '@/lib/studio'
import type { BatchResult, OutreachAction, TextCheckHit } from '@/lib/types'

import { BarButton, BatchBar, EmptyBlock, IntentPill, MISSING_RECORD, SENT_PATH, actionSourceText, displayDate, kindNoun } from './bits'

/** 评论/回复一次最多带几张附图（和后端 MAX_COMMENT_IMAGES 对齐） */
const MAX_COMMENT_IMAGES = 1

function canAttachImage(kind: OutreachAction['kind']): boolean {
  return kind === 'reply' || kind === 'comment'
}

function DraftImages({ images, onClear }: { images: AssetRef[]; onClear?: (id: number) => void }) {
  if (!images.length) return null
  return (
    <ul className="mt-2 flex flex-wrap gap-2">
      {images.map((img) => (
        <li key={img.id} className="relative h-20 w-20 overflow-hidden rounded-xl bg-ground-2">
          <AttachmentThumb item={img} />
          {onClear && (
            <button
              type="button"
              aria-label="去掉这张图"
              onClick={() => onClear(img.id)}
              className="absolute right-1 top-1 flex h-6 w-6 items-center justify-center rounded-full bg-navy/70 text-white hover:bg-navy cursor-pointer"
            >
              <X className="h-3.5 w-3.5" aria-hidden />
            </button>
          )}
        </li>
      ))}
    </ul>
  )
}

const IS_DEMO = import.meta.env.VITE_DEMO === '1'

/** 把检查命中的词说成人话：问题在哪、要不要紧 */
function hitText(hit: TextCheckHit, text: string): string {
  if (hit.kind === 'length') return '写得偏长，容易被平台折叠或当成广告，建议改短一点。'
  const quoted = hit.word ? `「${hit.word}」` : ''
  if (hit.level === 'block') {
    // 联系方式命中的不一定是原文里的词，原文里找不到就不引用
    if (hit.kind === 'contact') return `里面有联系方式${text.includes(hit.word) ? quoted : ''}（手机号、微信号这类）。发在评论里很容易被平台删掉，甚至封号，改掉才能发。`
    if (hit.kind === 'banned') return `用了你设过的禁用词${quoted}，改掉才能发。`
    return `有平台的敏感词${quoted}，直接发容易被拦，改掉才能发。`
  }
  if (hit.kind === 'own_link') return `带了你写在引导话里的网址${quoted}。平台对评论里的网址管得很严，带网址的评论更容易被删、被限流，严重时会限制账号。确认要带，可以照样发。`
  return `${quoted}这类说法容易被平台限流，建议换个更自然的说法。你觉得没问题，也可以照样发。`
}

/** 回复正文，检查命中的词用红色标出来 */
function HighlightedDraftText({ action }: { action: OutreachAction }) {
  const segments = useMemo(() => splitTextByHits(action.text, action.check?.hits), [action.text, action.check?.hits])
  return (
    <span className="block whitespace-pre-wrap break-words text-[14px] leading-[22px] text-navy">
      {segments.map((seg, idx) =>
        seg.hit ? (
          <mark
            key={idx}
            title={hitText(seg.hit, action.text)}
            className={cn(
              'rounded px-0.5 font-medium text-danger-deep underline decoration-danger underline-offset-4',
              seg.hit.level === 'block' ? 'bg-danger-tint decoration-wavy' : 'bg-danger-wash',
            )}
          >
            {seg.text}
          </mark>
        ) : (
          <span key={idx}>{seg.text}</span>
        ),
      )}
    </span>
  )
}

/** 快捷键只在没有聚焦到输入框、按钮、链接、页签和弹窗时生效，免得按回车点按钮时顺手通过了一条。 */
function shortcutBlocked(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || typeof el.closest !== 'function') return false
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName) || el.isContentEditable) return true
  return Boolean(el.closest('button, a, [role="tab"], [role="dialog"], [role="radio"], [role="menu"]'))
}

function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-md bg-ground-2 px-1 font-sans text-[12px] font-medium text-navy">{children}</kbd>
}

const AFTER = [
  { icon: Clock, text: '不会一下子全发出去：每个账号按每天的上限，隔几分钟发一条。' },
  { icon: CalendarClock, text: '只在你设定的时段里发。' },
  { icon: Send, text: '发完在「已发出」里看结果，没发出去的会说明原因。' },
]

function DraftSkeleton() {
  return (
    <div className="card space-y-4 p-5 lg:p-6" aria-hidden>
      <div className="flex items-center gap-3">
        <Skeleton className="h-9 w-9 shrink-0 rounded-full" />
        <div className="flex-1 space-y-2">
          <Skeleton className="h-4 w-32" />
          <Skeleton className="h-3 w-48 max-w-full" />
        </div>
      </div>
      <Skeleton className="h-12 w-full rounded-xl" />
      <Skeleton className="h-16 w-full rounded-xl" />
      <div className="flex justify-end gap-2">
        <Skeleton className="h-8 w-16 rounded-full" />
        <Skeleton className="h-8 w-24 rounded-full" />
      </div>
    </div>
  )
}

/** 等你确认：团队起草好的回复，你点头了才会发。 */
export default function DraftsPanel() {
  const actionsQ = useActions({ state: 'draft', page: 1, size: 50 })
  const items = actionsQ.data?.items ?? []
  const total = actionsQ.data?.total ?? 0

  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [focusedIdx, setFocusedIdx] = useState(0)
  // 用过一次键盘才把当前这条圈出来，免得一进来第一张卡片就带着蓝框
  const [kbdOn, setKbdOn] = useState(false)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editText, setEditText] = useState('')
  const [editImages, setEditImages] = useState<AssetRef[]>([])
  const [pickOpen, setPickOpen] = useState(false)
  const [warnConfirm, setWarnConfirm] = useState<{ ids: number[]; reasons: string[] } | null>(null)

  const invalidate = [keys.actions, keys.reviewCount, keys.leads, keys.overview]

  const batchMut = useMutateAction<BatchResult, { ids: number[]; op: 'approve' | 'reject'; force?: boolean }>(
    (payload) => api.post<BatchResult>('/actions/batch', payload),
    { invalidate },
  )

  const saveEditMut = useMutateAction<OutreachAction, { id: number; text: string; image_ids: number[] }>(
    ({ id, text, image_ids }) => api.put<OutreachAction>(`/actions/${id}`, { text, image_ids }),
    { invalidate, success: '改好了，已经重新检查过一遍' },
  )

  const regenMut = useMutateAction<OutreachAction, number>(
    (id) => api.post<OutreachAction>(`/actions/${id}/regenerate`, {}),
    { invalidate, success: '换了一个写法' },
  )

  useEffect(() => {
    if (focusedIdx >= items.length && items.length > 0) setFocusedIdx(items.length - 1)
  }, [items.length, focusedIdx])

  const hasBlock = (a: OutreachAction) => Boolean(a.check?.hits.some((h) => h.level === 'block'))
  const hasWarn = (a: OutreachAction) => !hasBlock(a) && Boolean(a.check?.hits.some((h) => h.level === 'warn'))

  const approveIds = useCallback(
    async (ids: number[], force = false) => {
      if (!ids.length) return
      const targets = items.filter((a) => ids.includes(a.id))
      const blocked = targets.filter(hasBlock)
      const usable = targets.filter((a) => !hasBlock(a))

      if (usable.length === 0) {
        toast.error('选中的回复里有不能发的词，先改一下再通过')
        return
      }

      const warned = usable.filter(hasWarn)
      if (warned.length > 0 && !force) {
        const reasons = Array.from(
          new Set(warned.flatMap((a) => (a.check?.hits ?? []).filter((h) => h.level === 'warn').map((h) => hitText(h, a.text)))),
        )
        setWarnConfirm({ ids: usable.map((a) => a.id), reasons })
        return
      }

      try {
        const res = await batchMut.mutateAsync({ ids: usable.map((a) => a.id), op: 'approve', force })
        setSelectedIds((prev) => prev.filter((id) => !ids.includes(id)))
        if (blocked.length > 0) {
          toast(`通过了 ${res.ok} 条；另有 ${blocked.length} 条有不能发的词，先跳过了`)
        } else if (res.failed.length > 0) {
          const why = res.failed[0]?.message
          toast(`通过了 ${res.ok} 条，${res.failed.length} 条没通过${why ? `。${why}` : ''}`, res.ok > 0 ? 'info' : 'error')
        } else {
          toast.success(`通过了 ${res.ok} 条，会陆续发出去`)
        }
      } catch {
        // 出错的提示由 useMutateAction 统一给
      }
    },
    [items, batchMut],
  )

  const rejectIds = useCallback(
    async (ids: number[]) => {
      if (!ids.length) return
      try {
        const res = await batchMut.mutateAsync({ ids, op: 'reject' })
        setSelectedIds((prev) => prev.filter((id) => !ids.includes(id)))
        toast.success(ids.length === 1 && res.ok === 1 ? '这条不发了' : `${res.ok} 条不发了`)
      } catch {
        // 出错的提示由 useMutateAction 统一给
      }
    },
    [batchMut],
  )

  const startEdit = useCallback((act: OutreachAction) => {
    setEditingId(act.id)
    setEditText(act.text)
    setEditImages(act.images ?? [])
    setPickOpen(false)
  }, [])

  // 键盘快速确认：↑/↓ 切换，Enter 通过，E 修改，X 不发
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (editingId !== null || warnConfirm !== null) return
      if (e.altKey || e.metaKey || e.ctrlKey) return
      if (shortcutBlocked(e.target)) return
      if (items.length === 0) return

      const current = items[focusedIdx]
      if (!current) return
      const key = e.key.length === 1 ? e.key.toLowerCase() : e.key
      if (!['ArrowDown', 'ArrowUp', 'Enter', 'j', 'k', 'e', 'x'].includes(key)) return
      e.preventDefault()

      // 第一下只把当前这条圈出来，看清楚选的是哪条再动手
      if (!kbdOn) {
        setKbdOn(true)
        return
      }
      if (key === 'ArrowDown' || key === 'j') setFocusedIdx((i) => Math.min(items.length - 1, i + 1))
      else if (key === 'ArrowUp' || key === 'k') setFocusedIdx((i) => Math.max(0, i - 1))
      else if (key === 'Enter') void approveIds([current.id])
      else if (key === 'e') startEdit(current)
      else if (key === 'x') void rejectIds([current.id])
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [items, focusedIdx, kbdOn, editingId, warnConfirm, approveIds, rejectIds, startEdit])

  // 圈出来的那条跟着滚进视野
  useEffect(() => {
    if (!kbdOn) return
    document.querySelector(`[data-draft-idx="${focusedIdx}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [kbdOn, focusedIdx])

  const selected = selectedIds.filter((id) => items.some((a) => a.id === id))
  const approvable = items.filter((a) => !hasBlock(a))
  const approvableSelected = selected.filter((id) => approvable.some((a) => a.id === id))
  const allSelected = items.length > 0 && selected.length === items.length
  const pendingOp = batchMut.isPending ? batchMut.variables : undefined
  const busyOne = (id: number, op: 'approve' | 'reject') => pendingOp?.op === op && pendingOp.ids.length === 1 && pendingOp.ids[0] === id

  if (actionsQ.isLoading) {
    return (
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-5">
          <DraftSkeleton />
          <DraftSkeleton />
        </div>
      </div>
    )
  }
  if (actionsQ.isError) {
    return (
      <div className="card p-5">
        <ErrorState error={actionsQ.error} onRetry={() => actionsQ.refetch()} />
      </div>
    )
  }
  if (items.length === 0) {
    return (
      <EmptyBlock
        className="card"
        icon={<CheckCheck className="h-6 w-6" />}
        title="回复都处理完了"
        desc="团队起草了新的回复会放到这里，你点头了才会发。已经通过的，在「已发出」里看进度。"
        action={
          <LinkButton to={SENT_PATH} variant="outline">
            看已发出的
          </LinkButton>
        }
      />
    )
  }

  return (
    <div className={cn('grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_320px]', selected.length > 0 && 'pb-14')}>
      <div className="min-w-0">
        {/* 全选和一次全部通过 */}
        <div className="mb-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-1">
          <Checkbox checked={allSelected} onChange={() => setSelectedIds(allSelected ? [] : items.map((a) => a.id))}>
            <span className="num">{total > items.length ? `全选这 ${items.length} 条（共 ${total} 条）` : `全选，共 ${items.length} 条`}</span>
          </Checkbox>
          <Button
            size="sm"
            variant="outline"
            disabled={approvable.length === 0}
            loading={batchMut.isPending && pendingOp?.op === 'approve' && (pendingOp?.ids.length ?? 0) > 1}
            onClick={() => void approveIds(approvable.map((a) => a.id))}
          >
            全部通过（{approvable.length}）
          </Button>
        </div>

        <ul className="space-y-5">
          {items.map((act, idx) => {
            const blocked = hasBlock(act)
            const hits = act.check?.hits ?? []
            const isEditing = editingId === act.id
            const name = act.lead?.nickname || act.target_name || MISSING_RECORD
            // 浏览时起草的评论：没有客人，评论的是一条内容
            const post = !act.lead && act.target ? act.target : null
            const noun = kindNoun(act.kind)
            const regenning = regenMut.isPending && regenMut.variables === act.id

            return (
              <li
                key={act.id}
                data-draft-idx={idx}
                onClick={() => setFocusedIdx(idx)}
                className={cn('card min-w-0 scroll-my-24 p-5 lg:p-6', kbdOn && focusedIdx === idx && 'shadow-card ring-2 ring-brand')}
              >
                {/* 客人是谁、在哪说的 */}
                <div className="flex items-start gap-2.5">
                  <Checkbox
                    checked={selected.includes(act.id)}
                    onChange={() => setSelectedIds((prev) => (prev.includes(act.id) ? prev.filter((x) => x !== act.id) : [...prev, act.id]))}
                  >
                    <span className="sr-only">
                      选择给 {name} 的{noun}
                    </span>
                  </Checkbox>
                  <div className="flex min-w-0 flex-1 items-start gap-2.5">
                    <Avatar name={name} size={36} />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="min-w-0 truncate text-[15px] font-bold leading-5 text-navy">{name}</span>
                        <span className="pill">{platformName(act.platform)}</span>
                        {post ? (
                          <>
                            <span className="pill">浏览时看到的</span>
                            {IS_DEMO && <span className="pill">演示</span>}
                          </>
                        ) : act.lead?.score != null ? (
                          <IntentPill score={act.lead.score} />
                        ) : (
                          <span className="text-[12px] text-navy-3">AI 记录：{MISSING_RECORD}</span>
                        )}
                      </div>
                      <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-[12px] leading-[18px] text-navy-3">
                        <span className="min-w-0 truncate">{post ? `作者：${post.author}` : `来源：${actionSourceText(act.lead?.item_title)}`}</span>
                        <span>AI 起草于 {displayDate(act.created_at)}</span>
                        {(post?.url || act.lead?.item_url) && (
                          <a
                            href={post?.url || act.lead?.item_url || undefined}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex shrink-0 items-center gap-0.5 font-medium text-brand hover:text-brand-deep"
                          >
                            看原帖
                            <ExternalLink className="h-3 w-3" aria-hidden />
                          </a>
                        )}
                      </div>
                    </div>
                  </div>
                </div>

                {/* 他说了什么；浏览时起草的评论换成要评论的那条内容和 AI 想评论的原因 */}
                {post ? (
                  <div className="mt-2 rounded-xl bg-ground px-4 py-3">
                    <p className="break-words text-[14px] font-medium leading-[22px] text-navy">《{post.title || MISSING_RECORD}》</p>
                    {post.reason && <p className="mt-0.5 break-words text-[13px] leading-5 text-navy-2">为什么想评论：{post.reason}</p>}
                  </div>
                ) : (
                  <blockquote className="mt-2 rounded-xl bg-ground px-4 py-3">
                    <p className="whitespace-pre-wrap break-words text-[14px] leading-[22px] text-navy">{act.lead?.content || MISSING_RECORD}</p>
                  </blockquote>
                )}

                {/* 团队起草的回复，点一下直接改 */}
                <div className="mt-4 flex flex-wrap items-center gap-x-2 gap-y-1">
                  <RoleAvatar role="engager" size={24} />
                  <span className="text-[13px] font-semibold leading-5 text-navy">AI 起草的{noun}</span>
                  <span className="text-[12px] leading-5 text-navy-3">
                    用「{act.account.nickname || MISSING_RECORD}」发{act.edited ? ' · 你改过' : ''}
                  </span>
                  {!isEditing && (
                    <button
                      type="button"
                      disabled={regenMut.isPending}
                      onClick={() => regenMut.mutate(act.id)}
                      className="hit ml-auto inline-flex items-center gap-1 text-[13px] font-medium text-brand hover:text-brand-deep disabled:opacity-50 cursor-pointer"
                    >
                      <RefreshCw className={cn('h-3.5 w-3.5', regenning && 'animate-spin')} aria-hidden />
                      换个写法
                    </button>
                  )}
                </div>

                {isEditing ? (
                  <div className="mt-2">
                    <Textarea value={editText} onChange={(e) => setEditText(e.target.value)} rows={4} autoFocus aria-label={`修改给 ${name} 的${noun}`} />
                    {canAttachImage(act.kind) && (
                      <div className="mt-2">
                        <DraftImages images={editImages} onClear={(id) => setEditImages((list) => list.filter((x) => x.id !== id))} />
                        {editImages.length < MAX_COMMENT_IMAGES && (
                          <Button size="sm" variant="outline" className="mt-2" icon={<ImagePlus className="h-3.5 w-3.5" />} onClick={() => setPickOpen(true)}>
                            从素材里选图
                          </Button>
                        )}
                      </div>
                    )}
                    <p className="mt-1.5 text-[12px] leading-[18px] text-navy-3 num">
                      现在 {editText.trim().length} 字{editImages.length ? `，附图 ${editImages.length} 张` : ''}。保存后会重新检查一遍。
                    </p>
                  </div>
                ) : (
                  <button
                    type="button"
                    title="点一下直接改"
                    aria-label={`改一改给 ${name} 的${noun}`}
                    onClick={() => startEdit(act)}
                    className="mt-2 block w-full cursor-text rounded-xl border border-mist-3 bg-white px-3.5 py-2.5 text-left transition-colors duration-150 hover:border-brand"
                  >
                    {act.text ? <HighlightedDraftText action={act} /> : (act.images?.length ? null : <span className="text-navy-2">{MISSING_RECORD}</span>)}
                    <DraftImages images={act.images ?? []} />
                  </button>
                )}

                {hits.length > 0 && !isEditing && (
                  <div className="mt-3 rounded-xl bg-danger-wash px-4 py-3">
                    <div className="flex items-center gap-2 text-[13px] font-semibold leading-5 text-danger-deep">
                      {blocked ? <ShieldAlert className="h-4 w-4 shrink-0 text-danger" aria-hidden /> : <TriangleAlert className="h-4 w-4 shrink-0 text-danger" aria-hidden />}
                      {blocked ? '这条现在发不了，要先改' : '发之前建议再看一眼'}
                    </div>
                    <ul className="mt-1.5 space-y-1 pl-6 text-[13px] leading-5 text-danger-deep">
                      {hits.map((h, i) => (
                        <li key={`${h.word}-${i}`}>{hitText(h, act.text)}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
                  {isEditing ? (
                    <>
                      <Button size="sm" variant="outline" disabled={saveEditMut.isPending} onClick={() => setEditingId(null)}>
                        取消
                      </Button>
                      <Button
                        size="sm"
                        loading={saveEditMut.isPending}
                        disabled={!editText.trim() && editImages.length === 0}
                        onClick={async () => {
                          try {
                            await saveEditMut.mutateAsync({
                              id: act.id,
                              text: editText.trim(),
                              image_ids: canAttachImage(act.kind) ? editImages.map((x) => x.id) : [],
                            })
                            setEditingId(null)
                            setPickOpen(false)
                          } catch {
                            // 没存上时留在编辑状态，提示由 useMutateAction 统一给
                          }
                        }}
                      >
                        保存修改
                      </Button>
                    </>
                  ) : (
                    <>
                      <Button size="sm" variant="ghost" loading={busyOne(act.id, 'reject')} onClick={() => void rejectIds([act.id])}>
                        不发
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => startEdit(act)}>
                        改一改
                      </Button>
                      <Button
                        size="sm"
                        disabled={blocked}
                        title={blocked ? '先把标红的地方改掉' : undefined}
                        loading={busyOne(act.id, 'approve')}
                        onClick={() => void approveIds([act.id])}
                      >
                        通过并发送
                      </Button>
                    </>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      </div>

      {/* 通过之后会怎样 */}
      <aside className="card p-5 xl:sticky xl:top-6">
        <h2 className="text-[16px] font-bold leading-6 text-navy">通过之后</h2>
        <ul className="mt-3 space-y-3">
          {AFTER.map((it) => (
            <li key={it.text} className="flex items-start gap-3">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand-tint text-brand">
                <it.icon className="h-4 w-4" aria-hidden />
              </span>
              <p className="min-w-0 pt-[5px] text-[13px] leading-[22px] text-navy-2">{it.text}</p>
            </li>
          ))}
        </ul>
        <p className="mt-4 hidden border-t border-mist pt-4 text-[13px] leading-6 text-navy-2 xl:block">
          用键盘更快：
          <Kbd>↑</Kbd>
          <Kbd>↓</Kbd>
          选一条，
          <Kbd>Enter</Kbd>
          通过，
          <Kbd>E</Kbd>
          改，
          <Kbd>X</Kbd>
          不发。
        </p>
      </aside>

      {selected.length > 0 && (
        <BatchBar count={selected.length} onClear={() => setSelectedIds([])}>
          <Button size="sm" variant="accent" loading={batchMut.isPending} disabled={approvableSelected.length === 0} onClick={() => void approveIds(selected)}>
            通过并发送{approvableSelected.length < selected.length ? `（${approvableSelected.length}）` : ''}
          </Button>
          <BarButton disabled={batchMut.isPending} onClick={() => void rejectIds(selected)}>
            都不发
          </BarButton>
        </BatchBar>
      )}

      <ConfirmDialog
        open={warnConfirm !== null}
        onOpenChange={(open) => {
          if (!open) setWarnConfirm(null)
        }}
        title={warnConfirm && warnConfirm.ids.length > 1 ? '有的说法可能被限流，还是要发吗？' : '这条的说法可能被限流，还是要发吗？'}
        confirmText="照样发送"
        onConfirm={async () => {
          if (!warnConfirm) return
          await approveIds(warnConfirm.ids, true)
          setWarnConfirm(null)
        }}
      >
        <div className="space-y-3">
          <p>平台对这类说法比较敏感，可能会少给曝光。建议先改一改；你觉得没问题，也可以照样发。</p>
          <ul className="space-y-1 rounded-xl bg-danger-wash px-4 py-3 text-[13px] leading-5 text-danger-deep">
            {warnConfirm?.reasons.map((r) => <li key={r}>{r}</li>)}
          </ul>
        </div>
      </ConfirmDialog>

      <AssetPicker
        open={pickOpen}
        onOpenChange={setPickOpen}
        room={Math.max(0, MAX_COMMENT_IMAGES - editImages.length)}
        taken={editImages.map((x) => x.id)}
        kinds={['image']}
        onPick={(items) => setEditImages((list) => [...list, ...items.filter((x) => x.kind === 'image')].slice(0, MAX_COMMENT_IMAGES))}
      />
    </div>
  )
}
