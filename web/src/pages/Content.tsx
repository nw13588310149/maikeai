/**
 * 内容页：团队做出来的所有内容。
 * 三个页签：内容（按进度筛选的卡片）、日历（哪天几点发什么）、选题（接下来两周讲什么）。
 */

import { useQueryClient } from '@tanstack/react-query'
import {
  CalendarClock,
  Check,
  ChevronLeft,
  ChevronRight,
  LayoutList,
  Lightbulb,
  PenLine,
  Plus,
  Send,
  ShieldCheck,
  Sparkles,
  ThumbsUp,
} from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { takeComposeDraft, type ComposeDraft } from '@/components/content/composeDraft'
import ContentStudioSheet from '@/components/content/ContentStudioSheet'
import { ProgressSteps } from '@/components/studio/bits'
import { ContentCoverBox, ContentStagePill, approvedMessage, approvedNowMessage, usePlatformLabel } from '@/components/studio/ContentBits'
import { ContentDrawer } from '@/components/studio/ContentDrawer'
import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button, LinkButton } from '@/components/ui/button'
import { FilterChips, Tabs } from '@/components/ui/controls'
import { Empty, ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { Field, Input, NativeSelect, Textarea } from '@/components/ui/form'
import { Sheet, useConfirm } from '@/components/ui/overlay'
import { ApiError, api, mediaUrl } from '@/lib/api'
import { addDays, beijingTime, dayFromIso, dayLabel, dayParts, whenLabel, type DayParts } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import { studioPath } from '@/lib/gen'
import { friendlyError } from '@/lib/labels'
import { showApiError } from '@/lib/queries'
import {
  FORMAT_NAMES,
  PUBLICATION_STATE_NAMES,
  STAGE_NAMES,
  type Content,
  type ContentFormat,
  type ContentStage,
  type Publication,
  type Topic,
} from '@/lib/studio'
import { useContentCounts, useContentPlatforms, useContents, usePublications, useTopics, useWorkflow } from '@/lib/studioQueries'
import PublishSheet from '@/components/content/PublishSheet'

type View = 'board' | 'calendar' | 'plan'
const STAGES: ContentStage[] = ['review', 'producing', 'scheduled', 'published', 'problem']

const EMPTY_TEXT: Record<ContentStage, { title: string; desc: string; icon: ReactNode }> = {
  review: { title: '没有等你拍板的内容', desc: '团队做好新内容之后，会先放在这里等你看。', icon: <ThumbsUp /> },
  producing: { title: '现在没有正在做的内容', desc: '策划排好的选题，会在发布前一天开始做。想现在就要，可以自己做一条；只要图或视频，用右上角的「AI 生成图片 / 视频」。', icon: <PenLine /> },
  scheduled: { title: '还没有排好期的内容', desc: '你通过的内容会排到最近的发布时段。', icon: <CalendarClock /> },
  published: { title: '还没有发出去的内容', desc: '发出去的每一条都会留在这里，带着发布时的截图。', icon: <Send /> },
  problem: { title: '没有要处理的问题', desc: '做失败的、没发成的、要你核对的内容会出现在这里。', icon: <ShieldCheck /> },
}

const FORMAT_OPTIONS: { value: ContentFormat; label: string }[] = [
  { value: 'image_text', label: '图文' },
  { value: 'mix_cut', label: '混剪视频' },
  { value: 'ai_video', label: 'AI 视频' },
]

function useRefresh() {
  const qc = useQueryClient()
  return () => {
    for (const key of ['contents', 'content-counts', 'publications', 'topics', 'team', 'checklist']) void qc.invalidateQueries({ queryKey: [key] })
  }
}

// ───────── 内容 ─────────

/** 卡片上状态标签下面的那一行：发到哪、什么时候发，或者哪里出了问题。每个账号只看最新的一条（和后端看板分栏一致）。 */
function cardNote(c: Content, platformLabel: (code: string) => string): { text: string; tone?: 'bad' | 'turn' } | null {
  if (c.status === 'generating' || c.status === 'draft') return null
  if (c.status === 'failed') return { text: friendlyError(null, c.error, '没做成，点开可以重新做'), tone: 'bad' }
  const latestByAccount = new Map<number, Publication>()
  for (const p of c.publications) {
    if (p.state === 'cancelled') continue
    const prev = latestByAccount.get(p.account.id)
    if (!prev || p.id > prev.id) latestByAccount.set(p.account.id, p)
  }
  const pubs = Array.from(latestByAccount.values())
  const uncertain = pubs.find((p) => p.state === 'uncertain')
  if (uncertain) return { text: `要你核对：${platformLabel(uncertain.platform)}上发出去没有`, tone: 'turn' }
  const failed = pubs.find((p) => p.state === 'failed')
  if (failed) return { text: friendlyError(failed.error_code, failed.error, `${platformLabel(failed.platform)}没发出去`), tone: 'bad' }
  const next = pubs
    .filter((p) => p.state === 'scheduled' || p.state === 'queued' || p.state === 'publishing')
    .sort((a, b) => ((a.scheduled_at || '') < (b.scheduled_at || '') ? -1 : 1))[0]
  if (next) {
    if (next.state === 'scheduled' && next.wait_reason) {
      return { text: `${platformLabel(next.platform)} · ${next.wait_reason}`, tone: 'turn' }
    }
    return { text: `${platformLabel(next.platform)} · ${next.state === 'scheduled' ? whenLabel(next.scheduled_at) : PUBLICATION_STATE_NAMES[next.state]}` }
  }
  const done = pubs.filter((p) => p.state === 'published').sort((a, b) => ((a.published_at || '') > (b.published_at || '') ? -1 : 1))[0]
  if (done) return { text: `${platformLabel(done.platform)} · ${whenLabel(done.published_at)} 发出` }
  if (c.status === 'approved') return { text: '还没有能发布的账号' }
  return null
}

function ContentCard({
  content,
  platformLabel,
  approving,
  onOpen,
  onApprove,
}: {
  content: Content
  platformLabel: (code: string) => string
  /** 正在通过的是哪种：按排期（plan）还是现在发（now） */
  approving: 'plan' | 'now' | null
  onOpen: (id: number) => void
  onApprove: (c: Content, now: boolean) => void
}) {
  const note = cardNote(content, platformLabel)
  const blocked = content.check?.hits.some((h) => h.level === 'block') ?? false
  return (
    <li className="card relative flex min-w-0 flex-col p-2.5 transition-[box-shadow,transform] duration-200 ease-out hover:-translate-y-0.5 hover:shadow-float-sm sm:p-3">
      <ContentCoverBox content={content} />
      <div className="flex min-w-0 flex-1 flex-col px-0.5 pb-0.5 pt-3">
        {/* 整张卡片都能点：标题是按钮，它的 ::after 铺满卡片；卡片上别的按钮要抬到它上面 */}
        <button
          type="button"
          onClick={() => onOpen(content.id)}
          className="text-left outline-none after:absolute after:inset-0 after:rounded-2xl focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-brand cursor-pointer"
        >
          <span className="line-clamp-2 min-h-[44px] text-[14px] font-semibold leading-[22px] text-navy">
            {content.title || (content.status === 'generating' ? '正在生成' : '未命名')}
          </span>
        </button>
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1">
          <ContentStagePill stage={content.stage} />
          <span className="text-[13px] leading-5 text-navy-3">
            {FORMAT_NAMES[content.format]}
            {content.origin === 'gift' && ' · 见面礼'}
          </span>
        </div>
        {!!content.platforms?.length && (
          <p className="mt-1 truncate text-[12px] leading-[18px] text-navy-2">发到 {content.platforms.map(platformLabel).join('、')}</p>
        )}
        {content.status === 'generating' ? (
          <ProgressSteps progress={content.progress} className="mt-2.5" />
        ) : (
          note && (
            <p className={cn('mt-1.5 line-clamp-2 text-[13px] leading-5', note.tone === 'bad' ? 'text-danger-deep' : note.tone === 'turn' ? 'text-sun-deep' : 'text-navy-2')}>
              {note.text}
            </p>
          )
        )}
        {content.status === 'draft' &&
          (blocked ? (
            <p className="mt-auto pt-3 text-[13px] leading-5 text-danger-deep">文案里有必须改的词，点开改</p>
          ) : (
            <div className="mt-auto grid grid-cols-2 gap-2 pt-3">
              <Button
                size="sm"
                variant="secondary"
                block
                className="relative z-[1]"
                loading={approving === 'plan'}
                disabled={approving === 'now'}
                title="通过，排到最近的发布时段"
                onClick={() => onApprove(content, false)}
              >
                按排期发
              </Button>
              <Button
                size="sm"
                variant="outline"
                block
                className="relative z-[1]"
                loading={approving === 'now'}
                disabled={approving === 'plan'}
                title="通过，自己选发到哪个账号，现在发或者定个时间"
                onClick={() => onApprove(content, true)}
              >
                选账号发
              </Button>
            </div>
          ))}
      </div>
    </li>
  )
}

const GRID = 'grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4 lg:gap-5 xl:grid-cols-5'

function GridSkeleton() {
  return (
    <div className={GRID} role="status" aria-label="加载中">
      {Array.from({ length: 5 }).map((_, i) => (
        <div key={i} className={cn('card p-2.5 sm:p-3', i > 1 && 'hidden md:block', i > 2 && 'md:hidden lg:block', i > 3 && 'lg:hidden xl:block')}>
          <Skeleton className="aspect-[3/4] w-full rounded-xl" />
          <Skeleton className="mt-3.5 h-4 w-4/5" />
          <Skeleton className="mt-2 h-4 w-3/5" />
          <Skeleton className="mb-1 mt-3.5 h-[22px] w-16 rounded-full" />
        </div>
      ))}
    </div>
  )
}

function Board({
  stage,
  platform,
  canCreate,
  onStage,
  onOpen,
  onCreate,
  onPlan,
}: {
  stage: ContentStage
  /** 平台代码、`none`（还没定平台）或空（全部） */
  platform: string
  canCreate: boolean
  onStage: (s: ContentStage) => void
  onOpen: (id: number) => void
  onCreate: () => void
  onPlan: () => void
}) {
  const refresh = useRefresh()
  const platformLabel = usePlatformLabel()
  const { data: counts } = useContentCounts(true, platform || undefined)
  const [page, setPage] = useState(1)
  const [approving, setApproving] = useState<{ id: number; now: boolean } | null>(null)
  const [publishing, setPublishing] = useState<Content | null>(null)
  const size = 24
  const { data, isLoading, error, refetch } = useContents({ stage, page, size, platform: platform || undefined })
  useEffect(() => setPage(1), [platform])
  const total = data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / size))

  // 这一页的内容都处理完了（通过、删除），退回到还有内容的那一页
  useEffect(() => {
    if (data && page > pages) setPage(pages)
  }, [data, page, pages])

  /** `now` 为真时打开发布面板（选账号、现在发或定时）；否则直接通过，按排期时段发 */
  const approve = async (c: Content, now: boolean) => {
    if (now) {
      setPublishing(c)
      return
    }
    setApproving({ id: c.id, now })
    try {
      const res = await api.post<Content>(`/contents/${c.id}/approve`, now ? { scheduled_at: new Date().toISOString() } : {})
      toast.success(now ? approvedNowMessage(res) : approvedMessage(res))
      refresh()
    } catch (e) {
      showApiError(e)
    } finally {
      setApproving(null)
    }
  }

  const options = STAGES.map((s) => {
    const n = counts?.[s] ?? 0
    const turn = s === 'review' && n > 0
    const bad = s === 'problem' && n > 0
    return {
      value: s,
      label: turn ? (
        <>
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-sun" aria-hidden />
          {STAGE_NAMES[s]}
        </>
      ) : (
        STAGE_NAMES[s]
      ),
      count: <span className={cn(turn && 'text-sun-deep', bad && 'text-danger-deep')}>{n}</span>,
    }
  })

  const empty = EMPTY_TEXT[stage]

  return (
    <div className="space-y-5">
      <FilterChips
        value={stage}
        onChange={(s) => {
          setPage(1)
          onStage(s)
        }}
        options={options}
      />

      {isLoading ? (
        <GridSkeleton />
      ) : error ? (
        <div className="card">
          <ErrorState error={error} onRetry={() => void refetch()} />
        </div>
      ) : data?.items.length ? (
        <>
          <ul className={GRID}>
            {data.items.map((c) => (
              <ContentCard key={c.id} content={c} platformLabel={platformLabel} approving={approving?.id === c.id ? (approving.now ? 'now' : 'plan') : null} onOpen={onOpen} onApprove={(x, now) => void approve(x, now)} />
            ))}
          </ul>
          {pages > 1 && (
            <div className="flex items-center justify-center gap-3 pt-1">
              <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                上一页
              </Button>
              <span className="sky-num text-[13px] text-navy-2">
                {page} / {pages}
              </span>
              <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
                下一页
              </Button>
            </div>
          )}
        </>
      ) : (
        <div className="card">
          <Empty
            icon={empty.icon}
            title={empty.title}
            desc={empty.desc}
            action={
              stage === 'review' ? (
                <Button variant="secondary" onClick={onPlan}>
                  看看接下来的选题
                </Button>
              ) : stage === 'producing' && canCreate ? (
                <Button variant="secondary" icon={<Plus className="h-4 w-4" />} onClick={onCreate}>
                  做一条内容
                </Button>
              ) : undefined
            }
          />
        </div>
      )}
      {publishing && <PublishSheet content={publishing} open onOpenChange={(v) => !v && setPublishing(null)} onDone={() => refresh()} />}
    </div>
  )
}

// ───────── 日历 ─────────

/** 一次发布在日历上的颜色：排着、在发是蓝，发出去是绿，没发出去是红，要你核对是橙。 */
function entryTone(pub: Publication): { text: string; dot: string } {
  if (pub.state === 'published') return { text: 'text-ok-deep', dot: 'bg-ok' }
  if (pub.state === 'failed') return { text: 'text-danger-deep', dot: 'bg-danger' }
  if (pub.state === 'uncertain') return { text: 'text-sun-deep', dot: 'bg-sun' }
  if (pub.state === 'cancelled') return { text: 'text-navy-3', dot: 'bg-mist-3' }
  return { text: 'text-brand-deep', dot: 'bg-brand' }
}

function EntryThumb({ pub, className }: { pub: Publication; className?: string }) {
  return (
    <span className={cn('block shrink-0 overflow-hidden rounded-lg bg-ground-2', className)}>
      {pub.content.cover_thumb_url && <img src={mediaUrl(pub.content.cover_thumb_url)} alt="" loading="lazy" className="h-full w-full object-cover" />}
    </span>
  )
}

/** 日历里的一条：时间、平台、标题、状态。`wide` 是手机上按天排的那种横条。 */
function CalendarEntry({
  pub,
  wide,
  platformLabel,
  onOpen,
}: {
  pub: Publication
  wide?: boolean
  platformLabel: (code: string) => string
  onOpen: (id: number) => void
}) {
  const tone = entryTone(pub)
  const time = beijingTime(pub.state === 'published' ? pub.published_at : pub.scheduled_at)
  const state = (
    <span className={cn('flex items-center gap-1.5 text-[12px] font-medium leading-[18px]', tone.text)}>
      <span className={cn('h-1.5 w-1.5 shrink-0 rounded-full', tone.dot)} aria-hidden />
      {PUBLICATION_STATE_NAMES[pub.state]}
    </span>
  )
  if (wide) {
    return (
      <button
        type="button"
        onClick={() => onOpen(pub.content_id)}
        className={cn('pressable flex w-full items-center gap-3 rounded-xl bg-ground p-2 text-left hover:bg-ground-2 cursor-pointer', pub.state === 'cancelled' && 'opacity-60')}
      >
        <EntryThumb pub={pub} className="h-14 w-[42px]" />
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2">
            <span className="sky-num text-[15px] leading-5 text-navy">{time}</span>
            <span className="truncate text-[12px] leading-[18px] text-navy-3">{platformLabel(pub.platform)}</span>
          </span>
          <span className="mt-0.5 line-clamp-1 text-[14px] leading-[22px] text-navy">{pub.content.title || '未命名'}</span>
          {state}
        </span>
      </button>
    )
  }
  return (
    <button
      type="button"
      onClick={() => onOpen(pub.content_id)}
      className={cn('pressable block w-full rounded-lg bg-white p-2 text-left hover:shadow-float-sm cursor-pointer', pub.state === 'cancelled' && 'opacity-60')}
    >
      <span className="flex items-center gap-2">
        <EntryThumb pub={pub} className="h-10 w-[30px]" />
        <span className="min-w-0 flex-1">
          <span className="sky-num block text-[15px] leading-5 text-navy">{time}</span>
          <span className="block truncate text-[12px] leading-[18px] text-navy-3">{platformLabel(pub.platform)}</span>
        </span>
      </span>
      <span className="mt-1.5 line-clamp-2 text-[13px] leading-5 text-navy">{pub.content.title || '未命名'}</span>
      <span className="mt-1 block">{state}</span>
    </button>
  )
}

function Calendar({ onOpen, platform }: { onOpen: (id: number) => void; platform: string }) {
  const platformLabel = usePlatformLabel()
  const today = dayParts()
  // 一周从周一排到周日
  const mondayOffset = (today.weekday + 6) % 7
  const [week, setWeek] = useState(0)
  const start = addDays(today.iso, -mondayOffset + week * 7)
  const end = addDays(start, 6)
  const days = Array.from({ length: 7 }, (_, i) => dayFromIso(addDays(start, i)))
  const { data, isLoading, error, refetch } = usePublications(start, end)
  const first = days[0]
  const last = days[6]

  const byDay = useMemo(() => {
    const map: Record<string, Publication[]> = {}
    for (const p of data ?? []) {
      // 日历上是一条条发布记录，「还没定平台」的内容本来就没有排期
      if (platform && p.platform !== platform) continue
      const at = p.state === 'published' ? p.published_at : p.scheduled_at
      if (!at) continue
      const iso = dayParts(new Date(at)).iso
      ;(map[iso] ||= []).push(p)
    }
    for (const list of Object.values(map)) list.sort((a, b) => ((a.scheduled_at || '') < (b.scheduled_at || '') ? -1 : 1))
    return map
  }, [data, platform])

  const shown = Object.values(byDay).flat()
  const sent = shown.filter((p) => p.state === 'published').length
  const summary = isLoading
    ? ''
    : shown.length
      ? `${week === 0 ? '这一周' : '那一周'}排了 ${shown.length} 条${sent ? `，已经发出 ${sent} 条` : ''}`
      : `${week === 0 ? '这一周' : '那一周'}还没有排期。你通过的内容会自动排进来。`

  const dayName = (d: DayParts) => (d.iso === today.iso ? '今天' : d.weekdayShort)

  return (
    <section className="card p-5 lg:p-6" aria-label="发布日历">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <div className="min-w-0">
          <h2 className="text-[16px] font-bold leading-6 text-navy">
            <span className="sky-num">
              {first.month}月{first.day}日 – {last.month}月{last.day}日
            </span>
          </h2>
          <p className="mt-0.5 min-h-5 text-[13px] leading-5 text-navy-3">{summary}</p>
        </div>
        <div className="flex items-center gap-1.5">
          <Button variant="outline" size="sm" className="w-8 min-w-0 px-0" onClick={() => setWeek((w) => w - 1)} disabled={week <= -8} aria-label="上一周">
            <ChevronLeft className="h-4 w-4" aria-hidden />
          </Button>
          <Button variant="outline" size="sm" onClick={() => setWeek(0)} disabled={week === 0}>
            回到本周
          </Button>
          <Button variant="outline" size="sm" className="w-8 min-w-0 px-0" onClick={() => setWeek((w) => w + 1)} disabled={week >= 8} aria-label="下一周">
            <ChevronRight className="h-4 w-4" aria-hidden />
          </Button>
        </div>
      </div>

      {error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <>
          {/* 宽屏：一周七栏 */}
          <ol className="mt-5 hidden grid-cols-7 gap-2 md:grid" aria-busy={isLoading}>
            {days.map((d) => {
              const list = byDay[d.iso] ?? []
              const isToday = d.iso === today.iso
              return (
                <li key={d.iso} className={cn('flex min-h-[248px] min-w-0 flex-col rounded-xl p-2', isToday ? 'bg-brand-tint' : 'bg-ground')}>
                  <div className="flex items-center justify-between gap-1 pb-2 pl-1">
                    <span className={cn('text-[13px] leading-5', isToday ? 'font-semibold text-brand-deep' : 'text-navy-2')}>{dayName(d)}</span>
                    <span
                      className={cn(
                        'sky-num flex h-7 min-w-7 items-center justify-center rounded-full px-1.5 text-[15px] leading-none',
                        isToday ? 'bg-brand text-white' : d.iso < today.iso ? 'text-navy-3' : 'text-navy',
                      )}
                    >
                      {d.day}
                    </span>
                  </div>
                  <div className="flex flex-col gap-1.5">
                    {isLoading ? (
                      <Skeleton className="h-[92px] rounded-lg bg-white" />
                    ) : list.length ? (
                      list.map((p) => <CalendarEntry key={p.id} pub={p} platformLabel={platformLabel} onOpen={onOpen} />)
                    ) : (
                      <p className="px-1 text-[12px] leading-[18px] text-navy-3">没有安排</p>
                    )}
                  </div>
                </li>
              )
            })}
          </ol>

          {/* 手机：按天往下排 */}
          <ol className="mt-4 divide-y divide-mist md:hidden" aria-busy={isLoading}>
            {days.map((d) => {
              const list = byDay[d.iso] ?? []
              const isToday = d.iso === today.iso
              return (
                <li key={d.iso} className="flex gap-3 py-3 last:pb-0">
                  <div className="flex w-10 shrink-0 flex-col items-center gap-1">
                    <span className={cn('text-[12px] leading-[18px]', isToday ? 'font-semibold text-brand-deep' : 'text-navy-3')}>{dayName(d)}</span>
                    <span
                      className={cn(
                        'sky-num flex h-8 w-8 items-center justify-center rounded-full text-[16px] leading-none',
                        isToday ? 'bg-brand text-white' : d.iso < today.iso ? 'text-navy-3' : 'text-navy',
                      )}
                    >
                      {d.day}
                    </span>
                  </div>
                  <div className="flex min-w-0 flex-1 flex-col justify-center gap-2">
                    {isLoading ? (
                      <Skeleton className="h-[72px] rounded-xl" />
                    ) : list.length ? (
                      list.map((p) => <CalendarEntry key={p.id} pub={p} wide platformLabel={platformLabel} onOpen={onOpen} />)
                    ) : (
                      <p className="text-[13px] leading-5 text-navy-3">没有安排</p>
                    )}
                  </div>
                </li>
              )
            })}
          </ol>

          <p className="mt-4 text-[13px] leading-5 text-navy-3">时间是北京时间。点一条可以改时间、撤回，或者现在就发。</p>
        </>
      )}
    </section>
  )
}

// ───────── 选题 ─────────

function TopicSheet({ topic, open, onOpenChange }: { topic: Topic | null; open: boolean; onOpenChange: (v: boolean) => void }) {
  const refresh = useRefresh()
  const today = dayParts().iso
  const [title, setTitle] = useState(topic?.title ?? '')
  const [angle, setAngle] = useState(topic?.angle ?? '')
  const [format, setFormat] = useState<ContentFormat>(topic?.format ?? 'image_text')
  const [date, setDate] = useState(topic?.planned_date ?? addDays(today, 1))
  const [errors, setErrors] = useState<{ title?: string; date?: string }>({})
  const [busy, setBusy] = useState(false)

  const save = async () => {
    const found: typeof errors = {}
    if (!title.trim()) found.title = '先写上这一条要讲什么。'
    if (!date) found.date = '选一个发布的日子。'
    else if (date < today && date !== topic?.planned_date) found.date = '这一天已经过了，选今天或者之后的日子。'
    setErrors(found)
    if (found.title || found.date) return
    setBusy(true)
    try {
      const body = { title: title.trim(), angle: angle.trim(), format, planned_date: date }
      if (topic) await api.put(`/topics/${topic.id}`, body)
      else await api.post('/topics', body)
      toast.success(topic ? '选题改好了' : '选题加上了')
      refresh()
      onOpenChange(false)
    } catch (e) {
      if (e instanceof ApiError && e.fields) setErrors({ title: e.fields.title, date: e.fields.planned_date })
      showApiError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(v) => !busy && onOpenChange(v)}
      title={topic ? '改选题' : '加一个选题'}
      description={topic ? undefined : '加上之后，创作会在发布的前一天把它做出来。'}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
            取消
          </Button>
          <Button loading={busy} onClick={() => void save()}>
            {topic ? '保存修改' : '加上选题'}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <Field label="讲什么" error={errors.title}>
          {(id, desc) => (
            <Input
              id={id}
              aria-describedby={desc}
              invalid={!!errors.title}
              value={title}
              onChange={(e) => {
                setTitle(e.target.value)
                if (errors.title) setErrors((prev) => ({ ...prev, title: undefined }))
              }}
              maxLength={60}
              placeholder="比如：新到的三款耳环怎么搭"
            />
          )}
        </Field>
        <Field label="从哪个角度讲" extra="可以不填">
          {(id) => <Textarea id={id} value={angle} onChange={(e) => setAngle(e.target.value)} rows={3} maxLength={200} placeholder="比如：从一位老顾客的故事讲起" />}
        </Field>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 sm:gap-3">
          <Field label="哪天发" error={errors.date}>
            {(id, desc) => (
              <Input
                id={id}
                aria-describedby={desc}
                invalid={!!errors.date}
                type="date"
                value={date}
                min={today}
                onChange={(e) => {
                  setDate(e.target.value)
                  if (errors.date) setErrors((prev) => ({ ...prev, date: undefined }))
                }}
                className="num"
              />
            )}
          </Field>
          <Field label="做成什么">{(id) => <NativeSelect id={id} value={format} onChange={(v) => setFormat(v as ContentFormat)} options={FORMAT_OPTIONS} />}</Field>
        </div>
      </div>
    </Sheet>
  )
}

function PlanSkeleton() {
  return (
    <div className="card p-5 lg:p-6" role="status" aria-label="加载中">
      <Skeleton className="h-5 w-40" />
      <Skeleton className="mt-4 h-[72px] w-full rounded-xl" />
      <div className="mt-2 divide-y divide-mist">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="flex items-center gap-4 py-3.5">
            <div className="w-[68px] shrink-0 space-y-1.5">
              <Skeleton className="h-4 w-10" />
              <Skeleton className="h-3 w-14" />
            </div>
            <div className="min-w-0 flex-1 space-y-2">
              <Skeleton className={cn('h-4', i % 2 ? 'w-1/2' : 'w-2/5')} />
              <Skeleton className={cn('h-3', i % 2 ? 'w-2/5' : 'w-3/5')} />
            </div>
            <Skeleton className="hidden h-8 w-24 shrink-0 rounded-full sm:block" />
          </div>
        ))}
      </div>
    </div>
  )
}

function Plan({ onOpen }: { onOpen: (id: number) => void }) {
  const refresh = useRefresh()
  const confirm = useConfirm()
  const today = dayParts().iso
  const { data: wf } = useWorkflow()
  const { data, isLoading, error, refetch } = useTopics(today, addDays(today, 13))
  const [busy, setBusy] = useState<string | null>(null)
  const [editing, setEditing] = useState<Topic | 'new' | null>(null)

  const act = async (key: string, fn: () => Promise<unknown>, success: string) => {
    setBusy(key)
    try {
      await fn()
      toast.success(success)
      refresh()
    } catch (e) {
      showApiError(e)
    } finally {
      setBusy(null)
    }
  }

  const remove = async (t: Topic) => {
    const ok = await confirm.ask({
      title: '删除这个选题？',
      body: `《${t.title}》删掉之后，创作不会再做这一条。以后想讲，可以再加回来。`,
      danger: true,
      confirmText: '删除',
    })
    if (ok) await act(`skip-${t.id}`, () => api.del(`/topics/${t.id}`), '选题删掉了')
  }

  if (isLoading) return <PlanSkeleton />
  if (error)
    return (
      <div className="card">
        <ErrorState error={error} onRetry={() => void refetch()} />
      </div>
    )

  const topics = (data ?? []).filter((t) => t.status !== 'skipped')
  const generate = (
    <Button
      variant="outline"
      size="sm"
      icon={<Sparkles className="h-3.5 w-3.5" />}
      loading={busy === 'generate'}
      disabled={!wf}
      onClick={() => void act('generate', () => api.post('/topics/generate'), '本周的选题补齐了')}
    >
      补齐本周选题
    </Button>
  )

  return (
    <section className="card p-5 lg:p-6" aria-label="选题">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[16px] font-bold leading-6 text-navy">
          接下来两周的选题
          {topics.length > 0 && <span className="sky-num ml-2 text-[15px] text-navy-3">{topics.length}</span>}
        </h2>
        <Button variant="secondary" size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setEditing('new')}>
          加一个选题
        </Button>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2.5 rounded-xl bg-brand-wash p-4">
        <RoleAvatar role="planner" size={40} />
        <p className="min-w-0 flex-1 basis-[240px] text-[14px] leading-[22px] text-navy">
          这些是策划排的选题。创作会在发布的前一天把它做出来；想早点看到，点「做成内容」。
        </p>
        {generate}
      </div>

      {topics.length ? (
        <ul className="mt-2 divide-y divide-mist">
          {topics.map((t) => {
            const day = dayFromIso(t.planned_date)
            const label = dayLabel(t.planned_date, today)
            const dated = `${day.month}月${day.day}日`
            return (
              <li key={t.id} className="flex flex-wrap items-center gap-x-4 gap-y-2.5 py-3.5 last:pb-0">
                <div className="w-[68px] shrink-0">
                  <div className="text-[14px] font-semibold leading-[22px] text-navy">{label}</div>
                  <div className="num text-[12px] leading-[18px] text-navy-3">{label === dated ? day.weekdayShort : dated}</div>
                </div>
                <div className="min-w-0 flex-1 basis-[220px]">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="text-[15px] font-semibold leading-6 text-navy">{t.title}</span>
                    {t.status === 'used' ? <span className="pill pill-positive">已做成内容</span> : <span className="pill">还没做</span>}
                  </div>
                  <p className="mt-0.5 text-[13px] leading-5 text-navy-2">{[t.pillar, FORMAT_NAMES[t.format]].filter(Boolean).join(' · ')}</p>
                  {t.angle && <p className="line-clamp-2 text-[13px] leading-5 text-navy-3">{t.angle}</p>}
                </div>
                <div className="flex w-full items-center gap-1.5 pl-[84px] sm:w-auto sm:pl-0">
                  {t.status === 'used' ? (
                    t.content_id && (
                      <Button size="sm" variant="outline" icon={<Check className="h-3.5 w-3.5" />} onClick={() => onOpen(t.content_id as number)}>
                        看这条内容
                      </Button>
                    )
                  ) : (
                    <>
                      <Button
                        size="sm"
                        variant="secondary"
                        loading={busy === `make-${t.id}`}
                        onClick={() => void act(`make-${t.id}`, () => api.post('/contents', { format: t.format, topic_id: t.id }), '开始做了，做好会放进「等你拍板」')}
                      >
                        做成内容
                      </Button>
                      <Button size="sm" variant="ghost" aria-label={`改选题：${t.title}`} onClick={() => setEditing(t)}>
                        改
                      </Button>
                      <Button size="sm" variant="ghost" aria-label={`删选题：${t.title}`} loading={busy === `skip-${t.id}`} onClick={() => void remove(t)}>
                        删
                      </Button>
                    </>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      ) : (
        <Empty
          icon={<Lightbulb />}
          title="接下来两周还没有选题"
          desc="让策划先把本周的排上，或者自己加一个想讲的。"
          action={
            <Button icon={<Plus className="h-4 w-4" />} onClick={() => setEditing('new')}>
              加一个选题
            </Button>
          }
        />
      )}

      {editing && <TopicSheet key={editing === 'new' ? 'new' : editing.id} topic={editing === 'new' ? null : editing} open onOpenChange={(v) => !v && setEditing(null)} />}
      {confirm.node}
    </section>
  )
}

// ───────── 平台分栏 ─────────

/** 内容按平台分开看：全部、各平台、还没定平台。平台顺序固定小红书、抖音在前，没有内容的平台不出现 */
function PlatformBar({
  value,
  counts,
  label,
  calendar,
  onChange,
}: {
  value: string
  counts: Record<string, number>
  label: (code: string) => string
  calendar: boolean
  onChange: (p: string) => void
}) {
  const order = ['xhs', 'douyin']
  const codes = Object.keys(counts)
    .filter((c) => c !== 'all' && c !== 'none' && counts[c] > 0)
    .sort((a, b) => (order.indexOf(a) === -1 ? 99 : order.indexOf(a)) - (order.indexOf(b) === -1 ? 99 : order.indexOf(b)))
  // 只有一种情况时不用分栏
  if (!codes.length) return null
  const items = [
    { value: '', label: '全部平台', n: counts.all ?? 0 },
    ...codes.map((c) => ({ value: c, label: label(c), n: counts[c] })),
    ...(!calendar && (counts.none ?? 0) > 0 ? [{ value: 'none', label: '还没定平台', n: counts.none }] : []),
  ]
  return (
    <div className="scrollbar-none mb-4 flex gap-1.5 overflow-x-auto" role="tablist" aria-label="按平台看">
      {items.map((it) => {
        const on = value === it.value || (it.value === '' && !items.some((x) => x.value === value))
        return (
          <button
            key={it.value || 'all'}
            type="button"
            role="tab"
            aria-selected={on}
            onClick={() => onChange(it.value)}
            className={cn(
              'hit flex h-9 shrink-0 items-center gap-1.5 rounded-full px-4 text-[14px] transition-colors cursor-pointer',
              on ? 'bg-navy font-semibold text-white' : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy',
            )}
          >
            {it.label}
            <span className={cn('sky-num text-[13px]', on ? 'text-white/80' : 'text-navy-3')}>{it.n}</span>
          </button>
        )
      })}
    </div>
  )
}

// ───────── 做一条 ─────────

export default function ContentPage() {
  const [params, setParams] = useSearchParams()
  const view: View = params.get('view') === 'calendar' ? 'calendar' : params.get('view') === 'plan' ? 'plan' : 'board'
  const stageParam = params.get('stage') as ContentStage | null
  const stage: ContentStage = stageParam && STAGES.includes(stageParam) ? stageParam : 'review'
  const openId = Number(params.get('id')) || null
  const platform = params.get('p') || ''
  const { data: platformCounts } = useContentPlatforms()
  const platformLabel = usePlatformLabel()
  const [creating, setCreating] = useState(false)
  const [restore, setRestore] = useState<ComposeDraft | null>(null)
  const { data: wf, error: wfError } = useWorkflow()

  // 做内容时去生成工作台出图，回来接着写：把走之前填的取回来，重新打开弹窗
  useEffect(() => {
    const draft = takeComposeDraft()
    if (!draft) return
    setRestore(draft)
    setCreating(true)
  }, [])
  const { data: counts } = useContentCounts()
  const refresh = useRefresh()

  const patch = (next: Record<string, string | null>) => {
    const merged = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) {
      if (v === null) merged.delete(k)
      else merged.set(k, v)
    }
    setParams(merged, { replace: true })
  }
  const open = (id: number) => patch({ id: String(id) })

  const noTeam = !wf && !!wfError
  const nothingYet = noTeam && counts && STAGES.every((s) => !counts[s])

  return (
    <>
      <PageHeader
        title="内容"
        subtitle="团队做的内容都在这儿。等你拍板的看一眼、点通过，到点就发出去。"
        actions={
          <>
            {/* 单独要一张图、一段视频，不用先做成一条内容（契约第 27 节） */}
            <LinkButton to={studioPath()} variant="secondary" icon={<Sparkles className="h-4 w-4" />}>
              AI 生成图片 / 视频
            </LinkButton>
            <Button icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)} disabled={noTeam}>
              做一条
            </Button>
          </>
        }
      />

      {nothingYet ? (
        <div className="card">
          <Empty
            icon={<LayoutList />}
            size="lg"
            title="还没有内容"
            desc="先和助手聊几句你的生意。团队搭好之后，本周的选题和 3 条可以直接发的图文会出现在这里。只想要一张图或一段视频，点右上角的「AI 生成图片 / 视频」。"
            action={<LinkButton to="/">去和助手聊聊</LinkButton>}
          />
        </div>
      ) : (
        <>
          <Tabs
            className="mb-4"
            value={view}
            onChange={(v) => patch({ view: v === 'board' ? null : v })}
            items={[
              { value: 'board', label: '内容' },
              { value: 'calendar', label: '日历' },
              { value: 'plan', label: '选题' },
            ]}
          />
          {view !== 'plan' && platformCounts && (
            <PlatformBar
              value={platform}
              counts={platformCounts}
              label={platformLabel}
              calendar={view === 'calendar'}
              onChange={(p) => patch({ p: p || null })}
            />
          )}
          {view === 'board' && (
            <Board
              stage={stage}
              platform={platform}
              canCreate={!noTeam}
              onStage={(s) => patch({ stage: s })}
              onOpen={open}
              onCreate={() => setCreating(true)}
              onPlan={() => patch({ view: 'plan' })}
            />
          )}
          {view === 'calendar' && <Calendar onOpen={open} platform={platform === 'none' ? '' : platform} />}
          {view === 'plan' && <Plan onOpen={open} />}
        </>
      )}

      <ContentDrawer id={openId} onClose={() => patch({ id: null })} />
      <ContentStudioSheet
        open={creating}
        restore={restore}
        onOpenChange={(v) => {
          setCreating(v)
          if (!v) setRestore(null)
        }}
        onCreated={(c) => {
          refresh()
          open(c.id)
        }}
      />
    </>
  )
}
