/**
 * 生成工作台右侧的结果区：例子、筛选、按天分组的任务卡片，往下滚动加载更多。
 *
 * 按天分组和「全部 / 图片 / 视频」的筛选参考
 * open-generative-studio（MIT，Copyright (c) 2026 PoYo AI）的 src/components/Gallery.tsx；
 * 它的瀑布流和本地存储没有搬，这里每条任务是一张卡片，数据来自 GET /generations。
 */

import { useQueryClient } from '@tanstack/react-query'
import { BookmarkCheck, Film, ImageIcon, Lightbulb, Sparkles } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { FilterChips } from '@/components/ui/controls'
import { ErrorState, Skeleton } from '@/components/ui/feedback'
import { isNotOpen, NOT_OPEN_TEXT } from '@/lib/api'
import { dayLabel, dayParts } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import { GEN_KIND_NAMES, genActive, genKeys, useGenerationPages, type Generation, type GenKind } from '@/lib/gen'

import type { GenExample } from './examples'
import { GenerationCard, type GenCardHandlers } from './GenerationCard'

type KindFilter = 'all' | GenKind

function ExampleChip({ example, onPick }: { example: GenExample; onPick: (e: GenExample) => void }) {
  const Icon = example.kind === 'video' ? Film : ImageIcon
  return (
    <button
      type="button"
      title={`填进左边：${example.prompt}`}
      onClick={() => onPick(example)}
      className="pressable hit flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full bg-ground px-3 text-[13px] leading-none text-navy-2 hover:bg-brand-tint hover:text-brand-deep cursor-pointer"
    >
      <Icon className="h-3.5 w-3.5" aria-hidden />
      {example.title}
    </button>
  )
}

/** 一条生成记录都没有时：说清这里能做什么，给几个贴合这家店的例子 */
function Welcome({ examples, shop, onPick }: { examples: GenExample[]; shop: string; onPick: (e: GenExample) => void }) {
  return (
    <div className="relative mx-auto max-w-[720px] pt-2 lg:pt-10">
      <div className="tech-glow left-1/2 top-0 h-[320px] w-[560px] -translate-x-1/2" aria-hidden />
      <section className="card relative p-5 lg:p-7" aria-label="开始生成">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-tint text-brand" aria-hidden>
          <Sparkles className="h-5 w-5" />
        </span>
        <h2 className="sky-display mt-4 text-[22px] leading-8 text-navy lg:text-[26px] lg:leading-9">写一句话，出一张图或一段视频</h2>
        <p className="mt-1.5 max-w-[36em] text-[14px] leading-[22px] text-navy-2">
          做好的结果会留在这里，可以存进素材库，也可以直接做成一条内容。不知道怎么写，点一个{shop ? `适合「${shop}」的` : ''}例子：描述和参数会填到左边，改一改再生成。
        </p>
        <ul className="mt-5 grid gap-2.5 sm:grid-cols-2">
          {examples.map((e) => (
            <li key={e.title}>
              <button
                type="button"
                onClick={() => onPick(e)}
                className="pressable flex h-full w-full flex-col rounded-xl bg-ground p-4 text-left hover:bg-brand-wash cursor-pointer"
              >
                <span className="flex items-center gap-2">
                  <span className="text-[14px] font-semibold leading-[22px] text-navy">{e.title}</span>
                  <span className="tech-mono ml-auto shrink-0">
                    {GEN_KIND_NAMES[e.kind]} {e.ratio}
                  </span>
                </span>
                <span className="mt-1 line-clamp-2 text-[13px] leading-5 text-navy-2">{e.prompt}</span>
              </button>
            </li>
          ))}
        </ul>
        <p className="mt-4 text-[12px] leading-[18px] text-navy-3">这些只是起个头的例句，点了不会直接生成，也不会用额度。</p>
      </section>
    </div>
  )
}

function FeedSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="正在加载生成记录">
      {[0, 1].map((i) => (
        <div key={i} className="card p-4 lg:p-5">
          <Skeleton className="h-4 w-3/5" />
          <Skeleton className="mt-2 h-3 w-2/5" />
          <div className="mt-4 flex gap-2">
            <Skeleton className="h-[180px] w-[135px] rounded-xl" />
            <Skeleton className="h-[180px] w-[135px] rounded-xl" />
          </div>
        </div>
      ))}
    </div>
  )
}

export function Feed({
  examples,
  shop,
  onExample,
  handlers,
  topRef,
}: {
  examples: GenExample[]
  /** 店名，用在空状态的说明里 */
  shop: string
  onExample: (e: GenExample) => void
  handlers: GenCardHandlers
  /** 结果区的顶部：提交之后滚回这里，新任务就在眼前 */
  topRef?: React.RefObject<HTMLDivElement>
}) {
  const qc = useQueryClient()
  const [filter, setFilter] = useState<KindFilter>('all')
  const [savedOnly, setSavedOnly] = useState(false)
  const pages = useGenerationPages({ kind: filter === 'all' ? '' : filter })
  const sentinel = useRef<HTMLDivElement>(null)

  const items = useMemo(() => pages.data?.pages.flatMap((p) => p.items) ?? [], [pages.data])
  const shown = useMemo(() => (savedOnly ? items.filter((g) => g.results.some((r) => r.saved)) : items), [items, savedOnly])
  const groups = useMemo(() => {
    const today = dayParts().iso
    const out: { day: string; label: string; items: Generation[] }[] = []
    for (const g of shown) {
      const day = dayParts(new Date(g.created_at)).iso
      const last = out[out.length - 1]
      if (last?.day === day) last.items.push(g)
      else out.push({ day, label: dayLabel(day, today), items: [g] })
    }
    return out
  }, [shown])
  // 流光只给一条：列表里最新的那条正在生成的任务
  const liveId = shown.find((g) => g.status === 'running')?.id

  // 有任务结束了（做完、失败、取消）：额度和今天的视频段数可能变了，刷新一下选项和侧栏的余额
  const activeCount = items.filter(genActive).length
  const prevActive = useRef(activeCount)
  useEffect(() => {
    if (activeCount < prevActive.current) {
      void qc.invalidateQueries({ queryKey: genKeys.options })
      void qc.invalidateQueries({ queryKey: ['workspace'] })
    }
    prevActive.current = activeCount
  }, [activeCount, qc])

  // 滚到底自动接上后面的页
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = pages
  useEffect(() => {
    const el = sentinel.current
    if (!el || !hasNextPage || typeof IntersectionObserver === 'undefined') return
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting) && !isFetchingNextPage) void fetchNextPage()
      },
      { rootMargin: '240px' },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [hasNextPage, isFetchingNextPage, fetchNextPage, shown.length])

  const total = pages.data?.pages[0]?.total ?? 0
  const nothingYet = !pages.isLoading && !pages.error && filter === 'all' && !savedOnly && total === 0

  if (nothingYet) {
    return (
      <div ref={topRef}>
        <Welcome examples={examples} shop={shop} onPick={onExample} />
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div ref={topRef} />
      <div className="flex min-w-0 items-center gap-2 rounded-2xl bg-white py-2 pl-3.5 pr-2 shadow-card">
        <span className="flex shrink-0 items-center gap-1.5 text-[13px] leading-5 text-navy-2">
          <Lightbulb className="h-4 w-4 text-brand" aria-hidden />
          <span className="hidden sm:inline">不知道写什么，点个例子：</span>
          <span className="sm:hidden">例子</span>
        </span>
        <div className="scrollbar-none flex min-w-0 flex-1 gap-1.5 overflow-x-auto">
          {examples.map((e) => (
            <ExampleChip key={e.title} example={e} onPick={onExample} />
          ))}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <FilterChips<KindFilter>
          value={filter}
          onChange={setFilter}
          options={[
            { value: 'all', label: '全部' },
            { value: 'image', label: '图片' },
            { value: 'video', label: '视频' },
          ]}
        />
        <span className="h-4 w-px bg-mist-2" aria-hidden />
        <button
          type="button"
          aria-pressed={savedOnly}
          onClick={() => setSavedOnly((v) => !v)}
          className={cn(
            'hit flex h-8 items-center gap-1.5 rounded-full px-3.5 text-[13px] transition-colors cursor-pointer',
            savedOnly ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy hover:ring-mist-3',
          )}
        >
          <BookmarkCheck className="h-3.5 w-3.5" aria-hidden />
          只看存过的
        </button>
      </div>

      {pages.isLoading ? (
        <FeedSkeleton />
      ) : pages.error && !items.length ? (
        <div className="card">
          {isNotOpen(pages.error) ? (
            <p className="p-5 text-[14px] leading-[22px] text-navy-2">{NOT_OPEN_TEXT}。开放之后，生成的图片和视频会列在这里。</p>
          ) : (
            <ErrorState error={pages.error} onRetry={() => void pages.refetch()} />
          )}
        </div>
      ) : shown.length === 0 ? (
        <div className="card p-6 text-center">
          <p className="text-[16px] font-bold leading-6 text-navy">{savedOnly ? '还没有存进素材库的结果' : `还没有生成过${filter === 'all' ? '图片或视频' : GEN_KIND_NAMES[filter]}`}</p>
          <p className="mx-auto mt-1 max-w-[30em] text-[13px] leading-5 text-navy-2">
            {savedOnly ? '在结果上点「存进素材库」，之后做内容时就能选到它。' : `在左边切到「${filter === 'all' ? '图片' : GEN_KIND_NAMES[filter]}」，写一句描述就能开始。`}
          </p>
          {(savedOnly || filter !== 'all') && (
            <Button
              className="mt-4"
              size="sm"
              variant="outline"
              onClick={() => {
                setSavedOnly(false)
                setFilter('all')
              }}
            >
              看全部
            </Button>
          )}
        </div>
      ) : (
        groups.map((group) => (
          <section key={group.day} aria-label={`${group.label}的生成记录`} className="space-y-3">
            <h2 className="inline-flex h-7 items-center gap-2 rounded-full bg-white px-3 text-[13px] font-semibold leading-none text-navy shadow-card">
              {group.label}
              <span className="tech-mono">{group.items.length} 条</span>
            </h2>
            {group.items.map((g) => (
              <GenerationCard key={g.id} generationId={g.id} generation={g} variant="full" live={g.id === liveId} {...handlers} />
            ))}
          </section>
        ))
      )}

      <div ref={sentinel} aria-hidden />
      {isFetchingNextPage && <FeedSkeleton />}
      {pages.isFetchNextPageError && (
        <div className="flex justify-center">
          <Button variant="outline" size="sm" onClick={() => void fetchNextPage()}>
            后面的没加载出来，再试一次
          </Button>
        </div>
      )}
    </div>
  )
}
