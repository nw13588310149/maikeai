/**
 * 一条生成任务的卡片：描述、参数、真实的状态和进度、结果，以及能对结果做的事。
 *
 * 两种形态：
 * - `compact`（默认）：助手对话里的 generation 卡片。一行描述、状态、最多 4 个缩略图，
 *   操作只留「存进素材库」「用它做一条内容」「去工作台看」。宽度跟着容器走，不会撑破对话。
 * - `full`：生成工作台结果区里的大号形态。
 *
 * 别的文件按 `GenerationCard({ generationId })` 引用，这个签名不变；其余参数都是可选的。
 *
 * 状态的分法（排队、生成中、完成、失败各一种画法）和结果上的悬停操作参考
 * open-generative-studio（MIT，Copyright (c) 2026 PoYo AI）的 src/components/GenerationCard.tsx；
 * 动画库和它的 store 没有搬，换成了本项目的组件、全局类和 react-query。
 */

import * as Popover from '@radix-ui/react-popover'
import { BookmarkCheck, BookmarkPlus, CircleAlert, Clapperboard, Download, FilePlus2, ImagePlus, Maximize2, RotateCcw, SlidersHorizontal, Trash2, Wand2 } from 'lucide-react'
import { lazy, Suspense, useState, type CSSProperties, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button, IconButton } from '@/components/ui/button'
import { toast } from '@/components/ui/feedback'
import { useConfirm } from '@/components/ui/overlay'
import { isNotOpen, mediaUrl, NOT_OPEN_TEXT } from '@/lib/api'
import { beijingTime } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import {
  GEN_KIND_NAMES,
  GEN_MODE_NAMES,
  GEN_STATUS_NAMES,
  genActive,
  genErrorText,
  ratioNumber,
  studioPath,
  useGenActions,
  useGeneration,
  useGenOptions,
  type Generation,
  type GenResult,
  type GenStatus,
} from '@/lib/gen'
import type { Content } from '@/lib/studio'

import { AssetVideo, DemoBadge, downloadAsset } from './GenMedia'

// 做内容的弹窗只在点了「用它做一条内容」之后才加载
const ContentStudioSheet = lazy(() => import('@/components/content/ContentStudioSheet'))

const STATUS_PILL: Record<GenStatus, string> = {
  queued: 'pill pill-accent',
  running: 'pill pill-accent',
  done: 'pill pill-positive',
  failed: 'pill pill-negative',
  cancelled: 'pill',
}

export interface GenCardHandlers {
  /** 放大看第 index 个结果 */
  onZoom?: (g: Generation, index: number) => void
  /** 用同样的设置再来一次：把参数填回左边 */
  onReuse?: (g: Generation) => void
  /** 用这张图接着生成：当参考图再出一张，或者做成视频 */
  onContinue?: (g: Generation, result: GenResult, as: 'ref' | 'video') => void
  /** 用这些结果做一条内容 */
  onMakeContent?: (g: Generation, results: GenResult[]) => void
}

/** 这条任务现在到哪一步了：只说接口给的状态、百分比、排位和预计时间，接口没给的不说 */
export function genProgressText(g: Pick<Generation, 'status' | 'progress' | 'queue_pos' | 'eta_s'>): string {
  if (g.status === 'queued') return g.queue_pos ? `排队中，排在第 ${g.queue_pos} 位` : '排队中'
  if (g.status === 'running') {
    const eta = g.eta_s == null ? '' : g.eta_s >= 60 ? `，大约还要 ${Math.ceil(g.eta_s / 60)} 分钟` : `，大约还要 ${g.eta_s} 秒`
    return `生成中 ${Math.round(g.progress)}%${eta}`
  }
  return GEN_STATUS_NAMES[g.status]
}

function useModelName(id: string): string {
  const { data } = useGenOptions()
  return data?.models.find((m) => m.id === id)?.name ?? id
}

/** 参数小字：图片 · 文字生成 · 通用图片 · 3:4 · 1K · 2 张 */
export function genMetaParts(g: Generation, modelName: string): string[] {
  return [
    GEN_KIND_NAMES[g.kind],
    GEN_MODE_NAMES[g.mode],
    modelName,
    g.ratio,
    g.resolution || '',
    g.kind === 'image' ? `${g.count} 张` : g.seconds ? `${g.seconds} 秒` : '',
  ].filter(Boolean)
}

/** 结果的名字：描述的开头，多张时带上序号（下载的文件名、做内容时的主题都从这里来） */
export function resultName(g: Pick<Generation, 'prompt' | 'results'>, index: number): string {
  const base = g.prompt.replace(/\s+/g, '').split(/[，,。；;]/)[0].slice(0, 20) || '生成结果'
  return g.results.length > 1 ? `${base}-${index + 1}` : base
}

/**
 * 卡片上的操作：存、取消、重试、删除、下载。出错时按契约的错误码说人话。
 * `busy` 是正在进行的那个操作的名字，按钮据此转圈。
 */
export function useGenCardActions(g: Generation | undefined) {
  const actions = useGenActions()
  const confirm = useConfirm()
  const [busy, setBusy] = useState<string | null>(null)

  const run = async <T,>(key: string, fn: () => Promise<T>, done?: string): Promise<T | null> => {
    setBusy(key)
    try {
      const res = await fn()
      if (done) toast.success(done)
      return res
    } catch (e) {
      toast.error(e instanceof Error && !('code' in e) ? e.message : genErrorText(e).text)
      return null
    } finally {
      setBusy(null)
    }
  }

  return {
    busy,
    confirmNode: confirm.node,
    refresh: actions.refresh,
    /** 不给 result 就是把这条任务的全部结果存进素材库 */
    save: (result?: GenResult) => (g ? run(result ? `save-${result.id}` : 'save', () => actions.save(g.id, result ? [result.id] : undefined), '存进素材库了') : Promise.resolve(null)),
    cancel: () => (g ? run('cancel', () => actions.cancel(g.id), '已取消，预扣的额度退回了') : Promise.resolve(null)),
    retry: () => (g ? run('retry', () => actions.retry(g.id), '重新提交了') : Promise.resolve(null)),
    download: (result: GenResult, index: number) => (g ? run(`download-${result.id}`, () => downloadAsset(result, resultName(g, index))) : Promise.resolve(null)),
    remove: async (): Promise<boolean> => {
      if (!g) return false
      const active = genActive(g)
      const unsaved = g.results.filter((r) => !r.saved).length
      const ok = await confirm.ask({
        title: '删除这条生成记录？',
        body: active
          ? '它还没做完，删掉就停下来了，预扣的额度会退回。'
          : !g.results.length
            ? '这条没有做出结果，删掉只是把这条记录清掉。'
            : unsaved
              ? `没存进素材库的 ${unsaved} 个结果会一起删掉，删了找不回来。${unsaved < g.results.length ? '已经存进素材库的不受影响。' : ''}`
              : '结果已经在素材库里，不受影响；这里只删掉这条记录。',
        danger: true,
        confirmText: '删除',
      })
      if (!ok) return false
      return (await run('remove', () => actions.remove(g.id).then(() => true), '已删除')) === true
    },
  }
}

// ───────── 结果和占位块的尺寸 ─────────

/** 宽屏上一个结果块多大：单个结果大一些；多个时按比例定高，四张竖图正好排一行 */
function tileSize(ratio: string, count: number): { w: number; h: number } {
  const r = ratioNumber(ratio)
  const h = count <= 1 ? (r < 0.9 ? 300 : r < 1.1 ? 260 : 220) : r < 0.65 ? 248 : r < 0.9 ? 220 : r < 1.1 ? 165 : r < 1.5 ? 200 : 180
  return { w: Math.round(h * r), h }
}

/** 手机和平板上按容器宽度的份额排，宽屏上用 tileSize 算出来的固定宽度；高度都由比例撑出来 */
function tileBox(ratio: string, count: number): { className: string; style: CSSProperties; aspect: CSSProperties } {
  const r = ratioNumber(ratio)
  const { w } = tileSize(ratio, count)
  const share = count > 1 ? 'w-[calc(50%-4px)] sm:w-[calc(33.333%-6px)]' : r < 0.9 ? 'w-[62%] sm:w-[40%]' : r < 1.1 ? 'w-[78%] sm:w-[46%]' : 'w-full sm:w-[62%]'
  return {
    className: cn('min-w-0 shrink-0 lg:w-[var(--tile-w)]', share),
    style: { '--tile-w': `${w}px` } as CSSProperties,
    aspect: { aspectRatio: String(r) },
  }
}

function Tiles({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('flex flex-wrap items-start gap-2', className)}>{children}</div>
}

/** 进行中的占位块：按比例的方块加扫光，第一块里写真实的状态。`live` 时第一块外沿有流光（一屏只给一条任务） */
function PendingTiles({ g, live }: { g: Generation; live?: boolean }) {
  const count = g.kind === 'image' ? Math.max(1, g.count) : 1
  const box = tileBox(g.ratio, count)
  return (
    <Tiles>
      {Array.from({ length: count }).map((_, i) => (
        // 流光和扫光都画在 ::after 上，不能加在同一个元素上，所以流光套在外面一层
        <div key={i} className={cn(box.className, 'rounded-xl', i === 0 && live && g.status === 'running' && 'tech-beam is-live')} style={box.style}>
          <div className="tech-scan flex w-full flex-col items-center justify-center rounded-xl text-center" style={box.aspect}>
            {i === 0 && (
              <>
                {g.status === 'running' ? (
                  <span className="sky-num text-[28px] leading-none text-brand-deep">
                    {Math.round(g.progress)}
                    <span className="text-[16px]">%</span>
                  </span>
                ) : (
                  <span className="text-[14px] font-semibold leading-5 text-brand-deep">排队中</span>
                )}
                <span className="tech-mono mt-1.5 px-2">
                  {g.status === 'running' ? (g.eta_s != null ? `约 ${g.eta_s >= 60 ? `${Math.ceil(g.eta_s / 60)} 分钟` : `${g.eta_s} 秒`}` : '生成中') : g.queue_pos ? `第 ${g.queue_pos} 位` : '等前面的做完'}
                </span>
              </>
            )}
          </div>
        </div>
      ))}
    </Tiles>
  )
}

const TILE_ACTION =
  'pressable hit flex h-7 w-7 shrink-0 items-center justify-center rounded-full cursor-pointer disabled:pointer-events-none disabled:opacity-60 bg-ground-2 text-navy-2 hover:bg-mist hover:text-navy'
/** 压在图片上的那一排（宽屏悬停时出现）换成深色底白字 */
const TILE_ACTION_OVER = 'lg:bg-navy/70 lg:text-white lg:hover:bg-navy lg:hover:text-white'

function TileAction({ label, onClick, disabled, over, children }: { label: string; onClick?: () => void; disabled?: boolean; over?: boolean; children: ReactNode }) {
  return (
    <button type="button" aria-label={label} title={label} disabled={disabled} onClick={onClick} className={cn(TILE_ACTION, over && TILE_ACTION_OVER)}>
      {children}
    </button>
  )
}

/** 「用它接着生成」：当参考图再出一张，或者做成视频 */
function ContinueMenu({ over, onPick }: { over?: boolean; onPick: (as: 'ref' | 'video') => void }) {
  const [open, setOpen] = useState(false)
  const item = 'pressable flex min-h-[40px] w-full items-center gap-2.5 rounded-xl px-3 text-left text-[14px] leading-5 text-navy hover:bg-ground cursor-pointer'
  const pick = (as: 'ref' | 'video') => {
    setOpen(false)
    onPick(as)
  }
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger aria-label="用它接着生成" title="用它接着生成" className={cn(TILE_ACTION, over && TILE_ACTION_OVER)}>
        <Wand2 className="h-3.5 w-3.5" aria-hidden />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content side="top" align="center" sideOffset={6} collisionPadding={8} className="z-modal w-[208px] rounded-2xl bg-white p-1.5 shadow-pop animate-fade-in">
          <button type="button" className={item} onClick={() => pick('ref')}>
            <ImagePlus className="h-4 w-4 text-navy-3" aria-hidden />
            当参考图，再生成一张
          </button>
          <button type="button" className={item} onClick={() => pick('video')}>
            <Clapperboard className="h-4 w-4 text-navy-3" aria-hidden />
            做成视频
          </button>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

/** 一个做好的结果：图片点了放大；视频点了播放。操作在宽屏上悬停出现（视频的放在下面，免得挡住播放条），手机上常显在下方 */
function ResultTile({
  g,
  result,
  index,
  actions,
  handlers,
}: {
  g: Generation
  result: GenResult
  index: number
  actions: ReturnType<typeof useGenCardActions>
  handlers: GenCardHandlers
}) {
  const box = tileBox(g.ratio, g.results.length)
  const isVideo = result.kind === 'video'
  const over = !isVideo
  const no = g.results.length > 1 ? `第 ${index + 1} 张` : isVideo ? '这段视频' : '这张图'
  return (
    <div className={cn('group relative', box.className)} style={box.style}>
      <div className="relative overflow-hidden rounded-xl bg-ground-2" style={box.aspect}>
        {isVideo ? (
          <AssetVideo asset={result} label={`播放${no}`} />
        ) : (
          <button
            type="button"
            aria-label={`放大看${no}`}
            onClick={() => handlers.onZoom?.(g, index)}
            className="block h-full w-full outline-none cursor-zoom-in focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand"
          >
            <img src={mediaUrl(result.thumb_url ?? result.url)} alt={`${g.prompt.slice(0, 30)}，${no}`} loading="lazy" className="h-full w-full object-cover" />
          </button>
        )}
        <div className="pointer-events-none absolute left-1.5 top-1.5 flex flex-wrap gap-1">
          {g.demo && <DemoBadge className="static" />}
          {isVideo && g.seconds ? <span className="sky-num rounded-full bg-navy/70 px-2 text-[12px] leading-5 text-white">{g.seconds} 秒</span> : null}
          {result.saved && <span className="rounded-full bg-ok-tint px-2 text-[12px] font-medium leading-5 text-ok-deep">已存</span>}
        </div>
        {isVideo && handlers.onZoom && (
          <button
            type="button"
            aria-label={`放大看${no}`}
            title="放大看"
            onClick={() => handlers.onZoom?.(g, index)}
            className="pressable hit absolute right-1.5 top-1.5 flex h-7 w-7 items-center justify-center rounded-full bg-navy/70 text-white hover:bg-navy cursor-pointer"
          >
            <Maximize2 className="h-3.5 w-3.5" aria-hidden />
          </button>
        )}
      </div>
      <div
        className={cn(
          'mt-1.5 flex items-center gap-0.5',
          over &&
            'lg:pointer-events-none lg:absolute lg:inset-x-1.5 lg:bottom-1.5 lg:mt-0 lg:opacity-0 lg:transition-opacity lg:duration-150 lg:group-focus-within:pointer-events-auto lg:group-focus-within:opacity-100 lg:group-hover:pointer-events-auto lg:group-hover:opacity-100',
        )}
      >
        <TileAction over={over} label={result.saved ? '已经存进素材库' : '存进素材库'} disabled={result.saved || actions.busy === `save-${result.id}`} onClick={() => void actions.save(result)}>
          {result.saved ? <BookmarkCheck className="h-3.5 w-3.5" aria-hidden /> : <BookmarkPlus className="h-3.5 w-3.5" aria-hidden />}
        </TileAction>
        {handlers.onMakeContent && (
          <TileAction over={over} label="用它做一条内容" onClick={() => handlers.onMakeContent?.(g, [result])}>
            <FilePlus2 className="h-3.5 w-3.5" aria-hidden />
          </TileAction>
        )}
        {!isVideo && handlers.onContinue && <ContinueMenu over={over} onPick={(as) => handlers.onContinue?.(g, result, as)} />}
        <TileAction over={over} label="下载" disabled={actions.busy === `download-${result.id}`} onClick={() => void actions.download(result, index)}>
          <Download className="h-3.5 w-3.5" aria-hidden />
        </TileAction>
      </div>
    </div>
  )
}

/** 失败和取消：说清原因，说明额度没扣，给「再试一次」 */
function EndedNote({ g, actions }: { g: Generation; actions: ReturnType<typeof useGenCardActions> }) {
  const failed = g.status === 'failed'
  return (
    <div className={cn('flex flex-wrap items-start gap-x-3 gap-y-2.5 rounded-xl p-3.5', failed ? 'bg-danger-wash' : 'bg-ground')} role={failed ? 'alert' : undefined}>
      {failed && <CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden />}
      <div className="min-w-0 flex-1 basis-[220px] text-[13px] leading-5">
        <p className={failed ? 'text-danger-deep' : 'text-navy-2'}>{failed ? g.error || '这次没生成出来。' : '这条已经取消了。'}</p>
        <p className="mt-0.5 text-navy-2">
          没做出来不扣额度，预扣的 <span className="sky-num">{g.units}</span> 点已经退回。
        </p>
      </div>
      <Button size="sm" variant="secondary" icon={<RotateCcw className="h-3.5 w-3.5" />} loading={actions.busy === 'retry'} onClick={() => void actions.retry()}>
        再试一次
      </Button>
    </div>
  )
}

function RefRow({ g }: { g: Generation }) {
  const items = [
    ...g.refs.map((r, i) => ({ ref: r, label: g.mode === 'i2i' ? `参考图${g.refs.length > 1 ? ` ${i + 1}` : ''}` : '开头的画面' })),
    ...(g.last_frame ? [{ ref: g.last_frame, label: '结尾的画面' }] : []),
  ]
  if (!items.length) return null
  return (
    <ul className="mt-2.5 flex flex-wrap items-center gap-2">
      {items.map(({ ref, label }) => (
        <li key={`${label}-${ref.id}`} className="flex items-center gap-1.5 rounded-lg bg-ground py-1 pl-1 pr-2.5">
          <img src={mediaUrl(ref.thumb_url ?? ref.url)} alt="" loading="lazy" className="h-8 w-8 rounded-md object-cover" />
          <span className="text-[12px] leading-[18px] text-navy-2">{label}</span>
        </li>
      ))}
    </ul>
  )
}

function FullCard({ g, live, className, handlers }: { g: Generation; live?: boolean; className?: string; handlers: GenCardHandlers }) {
  const actions = useGenCardActions(g)
  const modelName = useModelName(g.model)
  const [open, setOpen] = useState(false)
  const active = genActive(g)
  return (
    <article className={cn('card p-4 lg:p-5', className)} aria-label={`${GEN_KIND_NAMES[g.kind]}：${g.prompt.slice(0, 30)}`}>
      <header className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <button type="button" aria-expanded={open} title={open ? '收起' : '展开全部描述'} onClick={() => setOpen((v) => !v)} className="block w-full text-left cursor-pointer">
            <span className={cn('block text-[14px] leading-[22px] text-navy [overflow-wrap:anywhere]', !open && 'line-clamp-2')}>{g.prompt}</span>
          </button>
          {/* 分隔点跟在前一项后面：换行时新的一行不会以点开头 */}
          <p className="tech-mono mt-1 flex flex-wrap gap-x-1.5">
            {genMetaParts(g, modelName).map((part, i) => (
              <span key={i} className="whitespace-nowrap">
                {part}
                <span aria-hidden> ·</span>
              </span>
            ))}
            <span className="whitespace-nowrap">{beijingTime(g.created_at)}</span>
          </p>
        </div>
        {g.status !== 'done' && (
          <span className={cn(STATUS_PILL[g.status], 'mt-0.5')}>
            {active && <span className="tech-pulse" style={{ width: 6, height: 6 }} aria-hidden />}
            {GEN_STATUS_NAMES[g.status]}
          </span>
        )}
        <div className="-mr-1.5 -mt-1.5 flex shrink-0">
          {handlers.onReuse && (
            <IconButton label="用同样的设置再来一次" onClick={() => handlers.onReuse?.(g)}>
              <SlidersHorizontal className="h-4 w-4" aria-hidden />
            </IconButton>
          )}
          <IconButton label="删除这条" disabled={actions.busy === 'remove'} onClick={() => void actions.remove()}>
            <Trash2 className="h-4 w-4" aria-hidden />
          </IconButton>
        </div>
      </header>

      <RefRow g={g} />

      <div className="mt-3">
        {active ? (
          <>
            <PendingTiles g={g} live={live} />
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <p className="text-[13px] leading-5 text-navy-2" role="status">
                {genProgressText(g)}。做好会出现在这里，不用守着。
              </p>
              <Button size="sm" variant="ghost" loading={actions.busy === 'cancel'} onClick={() => void actions.cancel()}>
                取消
              </Button>
            </div>
          </>
        ) : g.status === 'done' ? (
          g.results.length ? (
            <Tiles>
              {g.results.map((r, i) => (
                <ResultTile key={r.id} g={g} result={r} index={i} actions={actions} handlers={handlers} />
              ))}
            </Tiles>
          ) : (
            <p className="rounded-xl bg-ground p-3.5 text-[13px] leading-5 text-navy-2">这条任务的结果已经删掉了。</p>
          )
        ) : (
          <EndedNote g={g} actions={actions} />
        )}
      </div>
      {actions.confirmNode}
    </article>
  )
}

function CompactCard({ g, className }: { g: Generation; className?: string }) {
  const actions = useGenCardActions(g)
  const [making, setMaking] = useState(false)
  const [made, setMade] = useState<Content | null>(null)
  const active = genActive(g)
  const shown = g.results.slice(0, 4)
  const slots = g.kind === 'image' ? Math.min(4, Math.max(1, g.count)) : 1
  const allSaved = g.results.length > 0 && g.results.every((r) => r.saved)
  const images = g.results.filter((r) => r.kind === 'image')
  const video = g.results.find((r) => r.kind === 'video') ?? null
  return (
    <div className={cn('card-flat w-full min-w-0 max-w-[420px] p-4', className)}>
      <div className="flex items-start gap-3">
        <p className="line-clamp-1 min-w-0 flex-1 text-[14px] leading-[22px] text-navy [overflow-wrap:anywhere]" title={g.prompt}>
          {g.prompt}
        </p>
        <span className={STATUS_PILL[g.status]}>
          {GEN_STATUS_NAMES[g.status]}
          {g.status === 'running' && <span className="sky-num">{Math.round(g.progress)}%</span>}
        </span>
      </div>
      <p className="tech-mono mt-1">
        {g.kind === 'image' ? `图片 · ${g.ratio} · ${g.count} 张` : `视频 · ${g.ratio} · ${g.seconds ?? 0} 秒`} · {g.units} 点额度
      </p>

      {active && (
        <>
          <div className="mt-3 flex gap-2" aria-hidden>
            {Array.from({ length: slots }).map((_, i) => (
              <div key={i} className="tech-scan h-[72px] w-[72px] max-w-[22%] rounded-lg" />
            ))}
          </div>
          <p className="mt-2 text-[13px] leading-5 text-navy-2" role="status">
            {genProgressText(g)}
          </p>
        </>
      )}
      {shown.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-2">
          {shown.map((r) => (
            <li key={r.id} className="relative h-[72px] w-[72px] max-w-[22%] overflow-hidden rounded-lg bg-ground-2">
              <img src={mediaUrl(r.thumb_url ?? r.url)} alt="" className="h-full w-full object-cover" loading="lazy" />
              {g.demo && <span className="absolute left-1 top-1 rounded-full bg-navy/70 px-1.5 text-[11px] leading-4 text-white">演示</span>}
            </li>
          ))}
        </ul>
      )}
      {g.status === 'failed' && <p className="mt-2 text-[13px] leading-5 text-danger-deep">{g.error || '这次没生成出来。'}没做出来不扣额度。</p>}
      {g.status === 'cancelled' && <p className="mt-2 text-[13px] leading-5 text-navy-2">这条已经取消了，额度退回了。</p>}

      <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-2">
        {g.status === 'done' && g.results.length > 0 && (
          <>
            <Button size="sm" variant="secondary" disabled={allSaved} loading={actions.busy === 'save'} onClick={() => void actions.save()}>
              {allSaved ? '已存进素材库' : '存进素材库'}
            </Button>
            <Button size="sm" variant="outline" onClick={() => setMaking(true)}>
              用它做一条内容
            </Button>
          </>
        )}
        <Link to={studioPath({ kind: g.kind })} className="hit px-1 text-[13px] font-medium leading-8 text-brand hover:text-brand-deep">
          去工作台看
        </Link>
      </div>
      {made && (
        <p className="mt-2 text-[13px] leading-5 text-navy-2">
          开始做了，
          <Link to={`/content?id=${made.id}`} className="font-medium text-brand hover:text-brand-deep">
            去看这条内容
          </Link>
          。
        </p>
      )}
      {making && (
        <Suspense fallback={null}>
          <ContentStudioSheet
            open
            onOpenChange={(v) => !v && setMaking(false)}
            preset={{ topic: resultName(g, 0).replace(/-\d+$/, ''), images, video }}
            onCreated={(c) => {
              setMade(c)
              actions.refresh()
            }}
          />
        </Suspense>
      )}
      {actions.confirmNode}
    </div>
  )
}

/**
 * `generationId` 必填。工作台的列表已经拿到了整条任务，直接从 `generation` 传进来就不用再单独请求；
 * 没传时按 id 读取，排队和生成中每 2 秒刷新一次。
 */
export function GenerationCard({
  generationId,
  className,
  variant = 'compact',
  generation,
  live,
  ...handlers
}: {
  generationId: number
  className?: string
  variant?: 'compact' | 'full'
  generation?: Generation
  /** 这一条是不是结果区里「此刻正在生成」的那条（占位块上有流光，一屏只给一条） */
  live?: boolean
} & GenCardHandlers) {
  const { data, error, isLoading } = useGeneration(generation ? null : generationId)
  const g = generation ?? data

  if (!g && isLoading) return <div className={cn('skeleton h-[104px] w-full max-w-[420px] rounded-xl', className)} aria-label="正在加载生成任务" />
  if (!g) {
    return (
      <div className={cn('card-flat max-w-[420px] px-4 py-3 text-[13px] leading-5 text-navy-2', className)}>
        {isNotOpen(error) ? `${NOT_OPEN_TEXT}，或者这条生成任务已经删除。` : '这条生成任务没加载出来，稍后再看。'}
      </div>
    )
  }
  return variant === 'full' ? <FullCard g={g} live={live} className={className} handlers={handlers} /> : <CompactCard g={g} className={className} />
}
