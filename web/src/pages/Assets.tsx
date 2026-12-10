import { AudioLines, BookmarkPlus, Check, CheckSquare, FileImage, FilePlus2, FileVideo, Loader2, Play, RotateCcw, Search, Sparkles, Trash2, Upload, Wand2, X } from 'lucide-react'
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button, LinkButton } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { Empty, ErrorState, Notice, ProgressBar, Skeleton, toast } from '@/components/ui/feedback'
import { Field, Input, TagInput } from '@/components/ui/form'
import { useImageViewer } from '@/components/ui/ImageViewer'
import { Drawer, useConfirm } from '@/components/ui/overlay'
import { api, ApiError, mediaUrl } from '@/lib/api'
import {
  ASSET_ACCEPT,
  ASSET_KIND_NAMES,
  durationLabel,
  formatBytes,
  isAbortError,
  matchesAssetFilters,
  mergeAssets,
  parseAssetFilters,
  pickUploadsToStart,
  splitAssetFiles,
  topTags,
  uploadErrorMessage,
  writeAssetFilters,
  type AssetFilters,
  type AssetKindFilter,
  type AssetSourceFilter,
  type UploadState,
} from '@/lib/assets'
import { useAssetPages } from '@/lib/assetsQuery'
import { cn } from '@/lib/cn'
import { dateTime, formatCount } from '@/lib/format'
import { findGenerationOfAsset, genErrorText, studioPath, useGenActions } from '@/lib/gen'
import type { Asset } from '@/lib/studio'
import { studioKeys, useAssets, useAssetUsage } from '@/lib/studioQueries'
import { AssetVideo } from '@/pages/studio/GenMedia'
import type { ContentPreset } from '@/components/content/ContentStudioSheet'

// 做内容的弹窗和内容详情都是点了才用得上的，按需加载
const ContentStudioSheet = lazy(() => import('@/components/content/ContentStudioSheet'))
const ContentDrawer = lazy(() => import('@/components/studio/ContentDrawer').then((m) => ({ default: m.ContentDrawer })))

/** 用一份素材做内容时预填的主题：取 AI 描述的第一句，没有就空着让商家写 */
function presetTopic(asset: Asset): string {
  const first = (asset.description || '').split(/[。！？!?\n]/)[0]?.trim() ?? ''
  return first.slice(0, 60)
}

/** 这份素材能不能直接拿去做内容：图片和视频可以；AI 还在处理的先等等 */
function canMakeContent(asset: Asset): boolean {
  return (asset.kind === 'image' || asset.kind === 'video') && asset.status !== 'processing'
}

/**
 * 把一张 AI 草稿存进素材库（契约第 27 节）。存的接口是按生成任务走的，所以先找出它是哪条任务出的。
 * 成功返回 true；失败时已经给过提示。
 */
function usePromoteDraft() {
  const actions = useGenActions()
  const [busyId, setBusyId] = useState<number | null>(null)
  const promote = async (asset: Asset): Promise<boolean> => {
    setBusyId(asset.id)
    try {
      const g = await findGenerationOfAsset(asset.id)
      if (!g) {
        toast.error('没找到这份草稿是哪次生成的。去生成工作台，在那条结果上点「存进素材库」。')
        return false
      }
      await actions.save(g.id, [asset.id])
      toast.success('存进素材库了')
      return true
    } catch (e) {
      toast.error(genErrorText(e).text)
      return false
    } finally {
      setBusyId(null)
    }
  }
  return { promote, busyId }
}

interface UploadItem {
  id: string
  file: File
  progress: number
  state: UploadState
  error?: string
}

const KIND_OPTIONS: { value: AssetKindFilter; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'image', label: '图片' },
  { value: 'video', label: '视频' },
  { value: 'audio', label: '音频' },
]

const SOURCE_OPTIONS: { value: AssetSourceFilter; label: string }[] = [
  { value: 'upload', label: '我上传的' },
  { value: 'ai', label: 'AI 生成的' },
  { value: 'render', label: '成片' },
  { value: '', label: '全部' },
]

const SOURCE_NAMES: Record<Asset['source'], string> = {
  upload: '我上传的',
  ai: 'AI 生成的',
  cover: 'AI 做的封面',
  render: '剪好的成片',
  voice: 'AI 配音',
}

let uploadSeq = 0
function newUploadId(): string {
  uploadSeq += 1
  return `up-${Date.now()}-${uploadSeq}`
}

function KindIcon({ kind, className }: { kind: Asset['kind']; className?: string }) {
  if (kind === 'video') return <FileVideo className={className} aria-hidden />
  if (kind === 'audio') return <AudioLines className={className} aria-hidden />
  return <FileImage className={className} aria-hidden />
}

/** 网格里的缩略图：图片显示图，视频显示封面帧，音频显示图标。 */
function AssetThumb({ asset }: { asset: Asset }) {
  const thumb = mediaUrl(asset.thumb_url || (asset.kind === 'image' ? asset.url : ''))
  if (thumb) return <img src={thumb} alt="" loading="lazy" className="h-full w-full object-cover" />
  if (asset.kind === 'video' && asset.url) {
    return <video src={mediaUrl(asset.url)} preload="metadata" muted playsInline className="h-full w-full object-cover" aria-hidden />
  }
  return (
    <div className="flex h-full w-full items-center justify-center bg-ground text-navy-2">
      <KindIcon kind={asset.kind} className="h-7 w-7" />
    </div>
  )
}

function AssetCard({
  asset,
  onOpen,
  selecting = false,
  checked = false,
  onToggle,
}: {
  asset: Asset
  onOpen: () => void
  /** 多选模式：点卡片是勾选，不是打开详情 */
  selecting?: boolean
  checked?: boolean
  onToggle?: () => void
}) {
  const duration = durationLabel(asset.duration_ms)
  const selectable = canMakeContent(asset)
  return (
    <button
      type="button"
      onClick={selecting ? onToggle : onOpen}
      disabled={selecting && !selectable}
      aria-pressed={selecting ? checked : undefined}
      title={selecting && !selectable ? '音频和还在识别的素材不能直接做成内容' : undefined}
      className={cn('group min-w-0 cursor-pointer text-left disabled:cursor-not-allowed disabled:opacity-50')}
    >
      <div
        className={cn(
          'relative aspect-square overflow-hidden rounded-2xl border bg-ground transition-colors',
          checked ? 'border-brand ring-2 ring-brand' : 'border-mist group-hover:border-mist-3',
        )}
      >
        <AssetThumb asset={asset} />
        {selecting && selectable && (
          <span
            className={cn(
              'absolute right-2 top-2 flex h-6 w-6 items-center justify-center rounded-full border-2 text-[12px] font-bold',
              checked ? 'border-brand bg-brand text-white' : 'border-white bg-navy/30 text-transparent',
            )}
            aria-hidden
          >
            <Check className="h-3.5 w-3.5" />
          </span>
        )}
        {asset.kind === 'video' && (
          <span className="pointer-events-none absolute left-1/2 top-1/2 flex h-9 w-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-navy/70 text-white">
            <Play className="h-4 w-4" aria-hidden />
          </span>
        )}
        {asset.status === 'processing' && (
          <span className="absolute left-2 top-2 inline-flex items-center gap-1 rounded-md bg-navy/80 px-1.5 py-0.5 text-[12px] text-white">
            <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
            正在识别
          </span>
        )}
        {asset.status === 'failed' && (
          <span className="absolute left-2 top-2 rounded-md bg-navy/80 px-1.5 py-0.5 text-[12px] text-white">没识别出来</span>
        )}
        {duration && (
          <span className="absolute bottom-2 right-2 rounded-md bg-navy/80 px-1.5 py-0.5 text-[12px] text-white num">{duration}</span>
        )}
      </div>
      <div className="mt-2 truncate text-[14px] font-medium text-navy" title={asset.name}>{asset.name}</div>
      {asset.tags.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1 overflow-hidden" style={{ maxHeight: 48 }}>
          {asset.tags.slice(0, 3).map((tag) => (
            <span key={tag} className="pill max-w-full truncate">{tag}</span>
          ))}
        </div>
      )}
      {asset.used > 0 && <div className="mt-1 text-[12px] text-navy-2">用过 {formatCount(asset.used)} 次</div>}
    </button>
  )
}

function UploadRow({ item, onCancel, onRetry }: { item: UploadItem; onCancel: () => void; onRetry: () => void }) {
  const percent = Math.round(item.progress * 100)
  return (
    <li className="flex items-start gap-3 py-2.5">
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2 text-[14px]">
          <span className="min-w-0 flex-1 truncate text-navy" title={item.file.name}>{item.file.name}</span>
          <span className="shrink-0 text-[12px] text-navy-2 num">{formatBytes(item.file.size)}</span>
        </div>
        {item.state === 'uploading' && (
          <div className="mt-1.5 flex items-center gap-2">
            <ProgressBar value={item.progress} label={`${item.file.name} 的上传进度`} className="flex-1" />
            <span className="w-10 shrink-0 text-right text-[12px] text-navy-2 num">{percent}%</span>
          </div>
        )}
        {item.state === 'queued' && <p className="mt-1 text-[12px] text-navy-2">排队中，前面的传完就轮到它</p>}
        {item.state === 'done' && <p className="mt-1 text-[12px] text-brand-deep">传好了，AI 正在识别里面拍了什么</p>}
        {item.state === 'cancelled' && <p className="mt-1 text-[12px] text-navy-2">已取消</p>}
        {(item.state === 'failed' || item.state === 'rejected') && (
          <p className="mt-1 text-[13px] leading-5 text-danger-deep">{item.error}</p>
        )}
      </div>
      {(item.state === 'uploading' || item.state === 'queued') && (
        <button
          type="button"
          onClick={onCancel}
          aria-label={`取消上传 ${item.file.name}`}
          className="hit flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-navy-2 hover:bg-ground hover:text-navy cursor-pointer"
        >
          <X className="h-4 w-4" aria-hidden />
        </button>
      )}
      {item.state === 'failed' && (
        <Button size="sm" variant="ghost" icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={onRetry}>
          重试
        </Button>
      )}
    </li>
  )
}

function UploadPanel({
  items,
  onCancel,
  onRetry,
  onClear,
}: {
  items: UploadItem[]
  onCancel: (id: string) => void
  onRetry: (id: string) => void
  onClear: () => void
}) {
  if (!items.length) return null
  const active = items.filter((item) => item.state === 'uploading').length
  const queued = items.filter((item) => item.state === 'queued').length
  const done = items.filter((item) => item.state === 'done').length
  const finished = items.length - active - queued
  let summary = `传好了 ${done} 个`
  if (active || queued) summary = queued ? `正在传 ${active} 个，还有 ${queued} 个在排队` : `正在传 ${active} 个`
  return (
    <section aria-label="上传进度" className="mb-5 rounded-2xl border border-mist bg-brand-wash px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[14px] font-semibold text-navy" aria-live="polite">{summary}</h2>
        {finished > 0 && (
          <Button size="sm" variant="ghost" onClick={onClear}>收起已结束的</Button>
        )}
      </div>
      <ul className="mt-1 divide-y divide-mist">
        {items.map((item) => (
          <UploadRow key={item.id} item={item} onCancel={() => onCancel(item.id)} onRetry={() => onRetry(item.id)} />
        ))}
      </ul>
    </section>
  )
}

function UsageLine() {
  const usageQ = useAssetUsage()
  if (usageQ.isLoading) return <Skeleton className="mb-5 h-9 w-full max-w-[420px]" />
  if (usageQ.isError || !usageQ.data) {
    return (
      <div className="mb-5 flex items-center gap-2 text-[13px] text-navy-2">
        <span>容量没取到。</span>
        <Button size="sm" variant="ghost" icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={() => void usageQ.refetch()}>重试</Button>
      </div>
    )
  }
  const { used_bytes: used, quota_bytes: quota } = usageQ.data
  const nearlyFull = quota > 0 && used / quota >= 0.9
  return (
    <div className="mb-5 max-w-[420px]">
      <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-x-3 text-[13px]">
        <span className="text-navy-2">
          已用 <span className="font-medium text-navy num">{formatBytes(used)}</span>，共 <span className="num">{quota > 0 ? formatBytes(quota) : '–'}</span>
        </span>
        {nearlyFull && <span className="text-sun-deep">快满了，删掉不用的素材能腾出空间</span>}
      </div>
      <ProgressBar value={used} max={quota} label="素材库容量" tone={nearlyFull ? 'alert' : 'work'} />
    </div>
  )
}

function MetaRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-2.5 text-[14px]">
      <dt className="shrink-0 text-navy-2">{label}</dt>
      <dd className="min-w-0 text-right text-navy num">{children}</dd>
    </div>
  )
}

function AssetPreview({ asset }: { asset: Asset }) {
  if (asset.kind === 'video') {
    // 演示模式下 AssetVideo 会在点播放时现录一段示意片段；正式环境就是普通的播放器
    return (
      <div className="mx-auto max-h-[60vh] bg-navy" style={{ aspectRatio: asset.width && asset.height ? `${asset.width} / ${asset.height}` : '9 / 16' }}>
        <AssetVideo key={asset.id} asset={asset} fit="contain" />
      </div>
    )
  }
  if (asset.kind === 'audio') {
    return (
      <div className="flex flex-col items-center gap-3 bg-ground px-4 py-8">
        <AudioLines className="h-8 w-8 text-navy-2" aria-hidden />
        <audio key={asset.id} src={mediaUrl(asset.url)} controls preload="metadata" className="w-full max-w-[420px]" />
      </div>
    )
  }
  return <ImagePreview src={mediaUrl(asset.url)} alt={asset.description || asset.name} />
}

/** 素材详情里的图片：点一下全屏看原图（叠在抽屉上面，关掉回到抽屉）。 */
function ImagePreview({ src, alt }: { src: string; alt: string }) {
  const viewer = useImageViewer()
  return (
    <>
      <button
        type="button"
        onClick={() => viewer.open([{ src, alt }])}
        className="block w-full cursor-zoom-in bg-ground focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand"
        aria-label="全屏看原图"
        title="点开全屏看"
      >
        <img src={src} alt={alt} className="mx-auto block max-h-[60vh] w-auto max-w-full object-contain" />
      </button>
      {viewer.node}
    </>
  )
}

function AssetDrawer({
  asset,
  onClose,
  onDeleted,
  onMakeContent,
}: {
  asset: Asset | null
  onClose: () => void
  onDeleted: (id: number) => void
  /** 用这份素材马上做一条内容 */
  onMakeContent: (asset: Asset) => void
}) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  // 没动过时跟着最新数据走（识别完成后标签会自己出现）；动过之后保留商家的修改
  const [draft, setDraft] = useState<{ name: string; tags: string[] } | null>(null)
  const [busy, setBusy] = useState<'save' | 'delete' | null>(null)
  const [error, setError] = useState('')
  const drafts = usePromoteDraft()

  useEffect(() => {
    setDraft(null)
    setError('')
  }, [asset?.id])

  const name = draft?.name ?? asset?.name ?? ''
  const tags = draft?.tags ?? asset?.tags ?? []

  const save = async () => {
    if (!asset || !draft) return
    setBusy('save')
    setError('')
    try {
      await api.put<Asset>(`/assets/${asset.id}`, { name: name.trim(), tags })
      await qc.invalidateQueries({ queryKey: studioKeys.assets })
      setDraft(null)
      toast.success('改好了')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '没保存上，请稍后再试。')
    } finally {
      setBusy(null)
    }
  }

  const remove = async () => {
    if (!asset) return
    const ok = await confirm.ask({
      title: `删掉「${asset.name}」？`,
      body: asset.draft ? '这是一份还没存进素材库的 AI 草稿。删掉后找不回来，生成时用掉的额度也不会退。' : '已经做好的内容不受影响，之后生成新内容时不会再用它。删掉后找不回来。',
      danger: true,
      confirmText: '删掉',
    })
    if (!ok) return
    setBusy('delete')
    setError('')
    try {
      await api.del(`/assets/${asset.id}`)
      onDeleted(asset.id)
      await Promise.all([
        qc.invalidateQueries({ queryKey: studioKeys.assets }),
        qc.invalidateQueries({ queryKey: studioKeys.assetUsage }),
      ])
      toast.success('已删掉')
      onClose()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '没删掉，请稍后再试。')
    } finally {
      setBusy(null)
    }
  }

  const duration = asset ? durationLabel(asset.duration_ms) : ''

  return (
    <>
      <Drawer
        open={!!asset}
        onOpenChange={(open) => !open && onClose()}
        title={asset?.name || '素材'}
        description={asset ? `${ASSET_KIND_NAMES[asset.kind]} · ${asset.draft ? 'AI 草稿，还没存进素材库' : (SOURCE_NAMES[asset.source] ?? '素材')}` : undefined}
        widthClass="sm:w-[560px]"
        footer={
          asset && (
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
              <Button variant="ghost" icon={<Trash2 className="h-4 w-4" />} loading={busy === 'delete'} disabled={!!busy} onClick={() => void remove()}>
                删掉
              </Button>
              <div className="flex flex-wrap items-center gap-2">
                {(asset.kind === 'image' || asset.kind === 'video') && (
                  <Button
                    variant="secondary"
                    icon={<FilePlus2 className="h-4 w-4" />}
                    disabled={!canMakeContent(asset) || !!busy}
                    title={canMakeContent(asset) ? (asset.kind === 'video' ? '用这段视频马上做一条内容' : '用这张图马上做一条图文') : 'AI 还在看这份素材，过一会儿再来'}
                    onClick={() => onMakeContent(asset)}
                  >
                    用它做内容
                  </Button>
                )}
                {asset.kind === 'image' && asset.status !== 'failed' && (
                  <LinkButton to={studioPath({ kind: 'image', ref: asset.id })} variant="outline" icon={<Wand2 className="h-4 w-4" />} title="去生成工作台，把这张图当参考图">
                    用它生成
                  </LinkButton>
                )}
                <Button loading={busy === 'save'} disabled={!draft || !name.trim() || !!busy} onClick={() => void save()}>
                  保存修改
                </Button>
              </div>
            </div>
          )
        }
      >
        {asset && (
          <div className="space-y-5">
            <div className="overflow-hidden rounded-2xl border border-mist">
              <AssetPreview asset={asset} />
            </div>

            {error && <Notice kind="error">{error}</Notice>}
            {asset.draft && (
              <Notice
                kind="info"
                action={
                  <Button size="sm" variant="secondary" icon={<BookmarkPlus className="h-3.5 w-3.5" />} loading={drafts.busyId === asset.id} onClick={() => void drafts.promote(asset).then((ok) => ok && onClose())}>
                    存进素材库
                  </Button>
                }
              >
                这是生成工作台出的草稿，还没存进素材库，30 天后会清理。想留着就存一下，存了之后做内容时能选到它。
              </Notice>
            )}
            {asset.status === 'processing' && (
              <Notice kind="info">AI 正在看这份素材，标签和描述过一会儿就出来，不用等在这里。</Notice>
            )}
            {asset.status === 'failed' && (
              <Notice kind="info">AI 没认出这份素材拍的是什么。名称和标签可以自己填，生成内容时照样能用。</Notice>
            )}

            <Field label="名称">
              {(id) => (
                <Input
                  id={id}
                  value={name}
                  maxLength={120}
                  onChange={(e) => setDraft({ name: e.target.value, tags })}
                />
              )}
            </Field>

            <Field label="标签" hint="输入后按回车添加，最多 8 个。">
              {(id) => (
                <TagInput id={id} values={tags} onChange={(next) => setDraft({ name, tags: next })} maxItems={8} maxLength={24} placeholder="比如：门头、招牌菜" />
              )}
            </Field>

            <div>
              <h3 className="text-[14px] font-medium text-navy">AI 看到的</h3>
              <p className="mt-1.5 text-[14px] leading-6 text-navy-2">
                {asset.description || (asset.status === 'processing' ? '还在识别。' : '没有描述。')}
              </p>
            </div>

            <div>
              <h3 className="text-[14px] font-medium text-navy">用在哪儿</h3>
              <p className="mt-1.5 text-[14px] leading-6 text-navy-2">
                {asset.used > 0 ? `生成内容时用过 ${formatCount(asset.used)} 次。` : '还没被用过。生成内容时会优先挑你传的真实素材。'}
              </p>
            </div>

            <dl className="divide-y divide-mist border-y border-mist">
              <MetaRow label="尺寸">{asset.width && asset.height ? `${asset.width} × ${asset.height}` : '–'}</MetaRow>
              {asset.kind !== 'image' && <MetaRow label="时长">{duration || '–'}</MetaRow>}
              <MetaRow label="大小">{formatBytes(asset.size)}</MetaRow>
              <MetaRow label={asset.source === 'upload' ? '上传时间' : '生成时间'}>{dateTime(asset.created_at, true)}</MetaRow>
            </dl>
          </div>
        )}
      </Drawer>
      {confirm.node}
    </>
  )
}

/**
 * AI 草稿：生成工作台出的、还没正式存进素材库的结果（`GET /assets?draft=1`，契约第 27 节）。
 * 可以存进素材库（转正），也可以删掉；不处理的 30 天后清理。
 */
function DraftsView({ items, loading, error, onRetry, onOpen }: { items: Asset[]; loading: boolean; error: unknown; onRetry: () => void; onOpen: (id: number) => void }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const drafts = usePromoteDraft()
  const [removing, setRemoving] = useState<number | null>(null)

  const remove = async (asset: Asset) => {
    const ok = await confirm.ask({
      title: '删掉这份草稿？',
      body: '删掉后找不回来，生成时用掉的额度也不会退。',
      danger: true,
      confirmText: '删掉',
    })
    if (!ok) return
    setRemoving(asset.id)
    try {
      await api.del(`/assets/${asset.id}`)
      await qc.invalidateQueries({ queryKey: studioKeys.assets })
      void qc.invalidateQueries({ queryKey: ['generations'] })
      toast.success('已删掉')
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : '没删掉，请稍后再试。')
    } finally {
      setRemoving(null)
    }
  }

  return (
    <>
      <Notice kind="info" className="mb-5">
        这些是生成工作台出的结果，还没存进素材库，做内容时选不到。想留着就点「存进素材库」；不处理的草稿 30 天后会清理。
      </Notice>
      {loading ? (
        <div className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 lg:grid-cols-4" aria-label="正在加载草稿">
          {Array.from({ length: 4 }).map((_, index) => (
            <div key={index}>
              <Skeleton className="aspect-square w-full" />
              <Skeleton className="mt-2 h-4 w-2/3" />
            </div>
          ))}
        </div>
      ) : error ? (
        <ErrorState error={error} onRetry={onRetry} />
      ) : !items.length ? (
        <Empty
          icon={<Sparkles />}
          title="没有 AI 草稿"
          desc="在生成工作台出的图和视频，没存进素材库之前会先放在这里。"
          action={
            <LinkButton to={studioPath()} variant="secondary" icon={<Sparkles className="h-4 w-4" />}>
              去生成一张
            </LinkButton>
          }
        />
      ) : (
        <ul className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((asset) => (
            <li key={asset.id} className="min-w-0">
              <button type="button" onClick={() => onOpen(asset.id)} className="group block w-full cursor-pointer text-left" aria-label={`看草稿：${asset.name}`}>
                <span className="relative block aspect-square overflow-hidden rounded-2xl border border-mist bg-ground transition-colors group-hover:border-mist-3">
                  <AssetThumb asset={asset} />
                  <span className="absolute left-2 top-2 rounded-full bg-navy/75 px-2 text-[12px] leading-5 text-white">{asset.kind === 'video' ? '视频草稿' : '草稿'}</span>
                </span>
                <span className="mt-2 block truncate text-[14px] font-medium text-navy" title={asset.description || asset.name}>
                  {asset.description || asset.name}
                </span>
                <span className="num block text-[12px] leading-[18px] text-navy-3">{dateTime(asset.created_at)} 生成</span>
              </button>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <Button size="sm" variant="secondary" loading={drafts.busyId === asset.id} disabled={removing === asset.id} onClick={() => void drafts.promote(asset)}>
                  存进素材库
                </Button>
                <Button size="sm" variant="ghost" loading={removing === asset.id} disabled={drafts.busyId === asset.id} aria-label={`删掉草稿：${asset.name}`} onClick={() => void remove(asset)}>
                  删掉
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {confirm.node}
    </>
  )
}

function FirstUpload({ onPick }: { onPick: () => void }) {
  return (
    <div className="flex flex-col items-center rounded-2xl border border-dashed border-mist-3 px-6 py-12 text-center">
      <Upload className="h-6 w-6 text-navy-2" aria-hidden />
      <p className="mt-3 text-[16px] font-medium text-navy">这里放店里拍的照片、视频和录音</p>
      <p className="mt-1.5 max-w-[46ch] text-[14px] leading-6 text-navy-2">
        生成内容时会优先用你的真实素材，比 AI 凭空画的更像你的店。先传 3–5 张店里的照片，做图文时就会用上。
      </p>
      <Button variant="outline" className="mt-5" icon={<Upload className="h-4 w-4" />} onClick={onPick}>
        选择文件
      </Button>
      <p className="mt-3 text-[12px] text-navy-2">也可以直接把文件拖到这个页面上</p>
    </div>
  )
}

export default function Assets() {
  const [params, setParams] = useSearchParams()
  const filters = useMemo(() => parseAssetFilters(params), [params])
  const [search, setSearch] = useState(filters.q)
  const [dragging, setDragging] = useState(false)
  const [uploads, setUploads] = useState<UploadItem[]>([])
  const [fresh, setFresh] = useState<Asset[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  // 用素材做内容：先开做内容的弹窗（素材预先选好），提交后打开新内容的详情看制作进度
  const [making, setMaking] = useState<ContentPreset | null>(null)
  const [madeId, setMadeId] = useState<number | null>(null)
  /** 多选做内容：勾了哪些素材（按勾选顺序） */
  const [selecting, setSelecting] = useState(false)
  const [checked, setChecked] = useState<Asset[]>([])
  const toggleChecked = (asset: Asset) =>
    setChecked((cur) => {
      if (cur.some((a) => a.id === asset.id)) return cur.filter((a) => a.id !== asset.id)
      if (cur.length >= 9) {
        toast('一条内容最多用 9 个素材')
        return cur
      }
      return [...cur, asset]
    })
  const stopSelecting = () => {
    setSelecting(false)
    setChecked([])
  }
  /** 勾选的素材做成什么：只有一段视频就直接用它；全是图片做图文；有图有视频做混剪 */
  const makeFromChecked = (platforms?: string[]) => {
    if (!checked.length) return
    const videos = checked.filter((a) => a.kind === 'video')
    const topic = presetTopic(checked[0])
    if (videos.length === 1 && checked.length === 1) setMaking({ topic, video: videos[0], platforms })
    else if (!videos.length) setMaking({ topic, images: checked, platforms })
    else setMaking({ topic, mix: checked, platforms })
    stopSelecting()
  }
  const inputRef = useRef<HTMLInputElement>(null)
  const controllers = useRef(new Map<string, AbortController>())
  const started = useRef(new Set<string>())
  const qc = useQueryClient()
  const pagesQ = useAssetPages(filters)
  // AI 草稿单独一个视图（地址里 draft=1）。旧后端不认识这个参数会把普通素材也返回来，所以这里再按 draft 字段筛一遍
  const draftMode = params.get('draft') === '1'
  const draftsQ = useAssets({ draft: 1, size: 100 })
  const draftItems = useMemo(() => (draftsQ.data?.items ?? []).filter((a) => a.draft === true), [draftsQ.data])
  const setDraftMode = (on: boolean) => {
    setParams(
      (prev) => {
        const q = new URLSearchParams(prev)
        if (on) q.set('draft', '1')
        else q.delete('draft')
        return q
      },
      { replace: true },
    )
  }

  const updateFilters = useCallback(
    (patch: Partial<AssetFilters>) => {
      setParams((prev) => writeAssetFilters(prev, { ...parseAssetFilters(prev), ...patch }), { replace: true })
    },
    [setParams],
  )

  useEffect(() => {
    setSearch(filters.q)
  }, [filters.q])

  // 输入停顿 300 毫秒再查
  useEffect(() => {
    if (search.trim() === filters.q) return
    const timer = window.setTimeout(() => updateFilters({ q: search }), 300)
    return () => window.clearTimeout(timer)
  }, [search, filters.q, updateFilters])

  const patchUpload = useCallback((id: string, patch: Partial<UploadItem>) => {
    setUploads((items) => items.map((item) => (item.id === id ? { ...item, ...patch } : item)))
  }, [])

  const startUpload = useCallback(
    (item: UploadItem) => {
      const controller = new AbortController()
      controllers.current.set(item.id, controller)
      api
        .upload<Asset>('/assets', item.file, (ratio) => patchUpload(item.id, { progress: ratio }), controller.signal)
        .then((asset) => {
          patchUpload(item.id, { state: 'done', progress: 1 })
          setFresh((list) => [asset, ...list.filter((a) => a.id !== asset.id)])
          void qc.invalidateQueries({ queryKey: studioKeys.assets })
          void qc.invalidateQueries({ queryKey: studioKeys.assetUsage })
        })
        .catch((error: unknown) => {
          if (isAbortError(error)) patchUpload(item.id, { state: 'cancelled' })
          else patchUpload(item.id, { state: 'failed', error: uploadErrorMessage(error) })
        })
        .finally(() => controllers.current.delete(item.id))
    },
    [patchUpload, qc],
  )

  // 排队：同时最多传 3 个，前面的结束一个就补上一个
  useEffect(() => {
    const ids = pickUploadsToStart(uploads).filter((id) => !started.current.has(id))
    if (!ids.length) return
    ids.forEach((id) => started.current.add(id))
    setUploads((items) => items.map((item) => (ids.includes(item.id) ? { ...item, state: 'uploading' } : item)))
    uploads.filter((item) => ids.includes(item.id)).forEach(startUpload)
  }, [uploads, startUpload])

  const addFiles = useCallback((files: File[]) => {
    if (!files.length) return
    const { accepted, rejected } = splitAssetFiles(files)
    const next: UploadItem[] = [
      ...rejected.map(({ file, reason }) => ({ id: newUploadId(), file, progress: 0, state: 'rejected' as const, error: reason })),
      ...accepted.map((file) => ({ id: newUploadId(), file, progress: 0, state: 'queued' as const })),
    ]
    setUploads((items) => [...items, ...next])
  }, [])

  const addFilesRef = useRef(addFiles)
  addFilesRef.current = addFiles

  // 拖到页面任何地方都能传：拖入时整页出现放置区
  useEffect(() => {
    let depth = 0
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes('Files')
    const onEnter = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      depth += 1
      setDragging(true)
    }
    const onOver = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'
    }
    const onLeave = (e: DragEvent) => {
      if (!hasFiles(e)) return
      depth = Math.max(0, depth - 1)
      if (depth === 0) setDragging(false)
    }
    const onDrop = (e: DragEvent) => {
      if (!hasFiles(e)) return
      e.preventDefault()
      depth = 0
      setDragging(false)
      addFilesRef.current(Array.from(e.dataTransfer?.files ?? []))
    }
    window.addEventListener('dragenter', onEnter)
    window.addEventListener('dragover', onOver)
    window.addEventListener('dragleave', onLeave)
    window.addEventListener('drop', onDrop)
    return () => {
      window.removeEventListener('dragenter', onEnter)
      window.removeEventListener('dragover', onOver)
      window.removeEventListener('dragleave', onLeave)
      window.removeEventListener('drop', onDrop)
    }
  }, [])

  const cancelUpload = (id: string) => {
    const controller = controllers.current.get(id)
    if (controller) controller.abort()
    else patchUpload(id, { state: 'cancelled' })
  }

  const retryUpload = (id: string) => {
    setUploads((items) =>
      items.map((item) => (item.id === id ? { ...item, id: newUploadId(), state: 'queued', progress: 0, error: undefined } : item)),
    )
  }

  const clearFinished = () => {
    setUploads((items) => items.filter((item) => item.state === 'uploading' || item.state === 'queued'))
  }

  const pick = () => inputRef.current?.click()

  const serverItems = useMemo(() => pagesQ.data?.pages.flatMap((page) => page.items) ?? [], [pagesQ.data])
  const items = useMemo(
    () => mergeAssets(fresh.filter((asset) => matchesAssetFilters(asset, filters)), serverItems),
    [fresh, filters, serverItems],
  )
  const total = Math.max(pagesQ.data?.pages[0]?.total ?? 0, items.length)
  const tags = useMemo(() => topTags(items), [items])
  const selected = items.find((asset) => asset.id === selectedId) ?? draftItems.find((asset) => asset.id === selectedId) ?? null
  const isDefaultView = !filters.kind && filters.source === 'upload' && !filters.q

  let body: ReactNode
  if (pagesQ.isLoading) {
    body = (
      <div className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 lg:grid-cols-4" aria-label="正在加载素材">
        {Array.from({ length: 8 }).map((_, index) => (
          <div key={index}>
            <Skeleton className="aspect-square w-full" />
            <Skeleton className="mt-2 h-4 w-2/3" />
          </div>
        ))}
      </div>
    )
  } else if (pagesQ.isError && !items.length) {
    body = <ErrorState error={pagesQ.error} onRetry={() => void pagesQ.refetch()} />
  } else if (!items.length && isDefaultView) {
    body = <FirstUpload onPick={pick} />
  } else if (!items.length) {
    body = (
      <Empty
        icon={<Search className="h-5 w-5" />}
        title="没有符合条件的素材"
        desc={filters.q ? `名称、标签和描述里都没有「${filters.q}」。` : '换个种类或来源看看。'}
        action={
          <Button variant="outline" size="sm" onClick={() => { setSearch(''); updateFilters({ kind: '', source: 'upload', q: '' }) }}>
            清除筛选
          </Button>
        }
      />
    )
  } else {
    body = (
      <>
        <div className="grid grid-cols-2 gap-x-3 gap-y-5 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((asset) => (
            <AssetCard
              key={asset.id}
              asset={asset}
              onOpen={() => setSelectedId(asset.id)}
              selecting={selecting}
              checked={checked.some((a) => a.id === asset.id)}
              onToggle={() => toggleChecked(asset)}
            />
          ))}
        </div>
        {pagesQ.hasNextPage && (
          <div className="mt-8 flex flex-col items-center gap-2">
            {pagesQ.isFetchNextPageError && <p className="text-[13px] text-danger-deep">后面的没加载出来，再试一次。</p>}
            <Button variant="outline" loading={pagesQ.isFetchingNextPage} onClick={() => void pagesQ.fetchNextPage()}>
              加载更多
            </Button>
          </div>
        )}
      </>
    )
  }

  return (
    <div>
      <PageHeader
        title="素材"
        subtitle="把店里拍的照片和视频放进来。勾几张，马上就能做成一条小红书或抖音。"
        actions={
          <>
            <LinkButton to={studioPath()} variant="outline" icon={<Sparkles className="h-4 w-4" />}>
              AI 生成
            </LinkButton>
            {!draftMode && items.length > 0 && (
              <Button
                variant={selecting ? 'outline' : 'secondary'}
                icon={<CheckSquare className="h-4 w-4" />}
                aria-pressed={selecting}
                onClick={() => (selecting ? stopSelecting() : setSelecting(true))}
              >
                {selecting ? '取消选择' : '选素材做内容'}
              </Button>
            )}
            <Button icon={<Upload className="h-4 w-4" />} onClick={pick}>
              上传
            </Button>
          </>
        }
      />
      <input
        ref={inputRef}
        type="file"
        className="sr-only"
        tabIndex={-1}
        aria-hidden
        multiple
        accept={ASSET_ACCEPT}
        onChange={(event) => {
          addFiles(Array.from(event.target.files ?? []))
          event.currentTarget.value = ''
        }}
      />

      {dragging && (
        <div className="pointer-events-none fixed inset-0 z-modal flex items-center justify-center bg-white/85 p-6">
          <div className="flex h-full max-h-[420px] w-full max-w-[720px] flex-col items-center justify-center rounded-2xl border-2 border-dashed border-brand bg-brand-wash text-center">
            <Upload className="h-7 w-7 text-brand-deep" aria-hidden />
            <p className="mt-3 text-[18px] font-semibold text-brand-deep">松手就开始上传</p>
            <p className="mt-1 text-[14px] text-brand-deep">图片、视频、音频都可以，一次可以放好几个</p>
          </div>
        </div>
      )}

      <UploadPanel items={uploads} onCancel={cancelUpload} onRetry={retryUpload} onClear={clearFinished} />
      <UsageLine />

      <div className="flex flex-col gap-3 border-b border-mist pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {!draftMode && (
            <>
              <div className="scrollbar-none max-w-full overflow-x-auto">
                <Segmented value={filters.kind} onChange={(kind) => updateFilters({ kind })} options={KIND_OPTIONS} />
              </div>
              <div className="scrollbar-none max-w-full overflow-x-auto">
                <Segmented value={filters.source} onChange={(source) => updateFilters({ source })} options={SOURCE_OPTIONS} />
              </div>
            </>
          )}
          <button
            type="button"
            aria-pressed={draftMode}
            title="生成工作台出的、还没存进素材库的结果"
            onClick={() => setDraftMode(!draftMode)}
            className={cn(
              'hit flex h-8 items-center gap-1.5 rounded-full px-3.5 text-[13px] transition-colors cursor-pointer',
              draftMode ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy hover:ring-mist-3',
            )}
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden />
            AI 草稿
            {draftItems.length > 0 && <span className="sky-num text-[12px]">{draftItems.length}</span>}
          </button>
          {draftMode && (
            <Button size="sm" variant="ghost" onClick={() => setDraftMode(false)}>
              回到素材库
            </Button>
          )}
        </div>
        {!draftMode && (
          <div className="w-full lg:w-[280px]">
            <Input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              aria-label="搜素材"
              placeholder="搜名称、标签或描述"
              icon={<Search className="h-4 w-4" />}
              maxLength={60}
            />
          </div>
        )}
      </div>

      {!draftMode && (tags.length > 0 || items.length > 0) && (
        <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-2">
          {items.length > 0 && <span className="mr-1 text-[13px] text-navy-2 num">共 {formatCount(total)} 个</span>}
          {tags.map((tag) => {
            const active = filters.q === tag
            return (
              <button
                key={tag}
                type="button"
                aria-pressed={active}
                onClick={() => { setSearch(active ? '' : tag); updateFilters({ q: active ? '' : tag }) }}
                className={cn(
                  'hit pill cursor-pointer transition-colors',
                  active ? 'bg-navy text-white' : 'hover:bg-mist',
                )}
              >
                {tag}
              </button>
            )
          })}
        </div>
      )}

      <div className="mt-5">
        {draftMode ? <DraftsView items={draftItems} loading={draftsQ.isLoading} error={draftsQ.error} onRetry={() => void draftsQ.refetch()} onOpen={setSelectedId} /> : body}
      </div>

      {selecting && (
        <div className="sticky bottom-4 z-sticky mt-6 flex flex-wrap items-center gap-3 rounded-2xl bg-navy px-4 py-3 text-white shadow-float-sm" role="region" aria-label="选好的素材">
          <p className="min-w-0 flex-1 basis-[200px] text-[14px] leading-[22px]">
            {checked.length
              ? `已选 ${checked.length} 个${checked.some((a) => a.kind === 'video') && checked.some((a) => a.kind === 'image') ? '，会剪成一段视频' : checked.every((a) => a.kind === 'video') ? (checked.length === 1 ? '，直接用这段视频' : '，会剪成一段视频') : '，会做成图文'}`
              : '点素材勾选，最多 9 个'}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" disabled={!checked.length} onClick={() => makeFromChecked(['xhs'])}>
              做成小红书
            </Button>
            <Button size="sm" variant="secondary" disabled={!checked.length} onClick={() => makeFromChecked(['douyin'])}>
              做成抖音
            </Button>
            <Button size="sm" variant="ghost" className="text-white hover:bg-white/10" onClick={stopSelecting}>
              取消
            </Button>
          </div>
        </div>
      )}

      <AssetDrawer
        asset={selected}
        onClose={() => setSelectedId(null)}
        onDeleted={(id) => setFresh((list) => list.filter((asset) => asset.id !== id))}
        onMakeContent={(asset) => {
          setSelectedId(null)
          setMaking(asset.kind === 'video' ? { topic: presetTopic(asset), video: asset } : { topic: presetTopic(asset), images: [asset] })
        }}
      />
      {making && (
        <Suspense fallback={null}>
          <ContentStudioSheet
            open
            preset={making}
            onOpenChange={(v) => !v && setMaking(null)}
            onCreated={(c) => {
              // 做内容会用到这份素材（草稿会被存进素材库），「用过几次」和草稿列表要跟着变
              void qc.invalidateQueries({ queryKey: studioKeys.assets })
              void qc.invalidateQueries({ queryKey: studioKeys.assetUsage })
              void qc.invalidateQueries({ queryKey: ['workspace'] })
              setMadeId(c.id)
            }}
          />
        </Suspense>
      )}
      {madeId !== null && (
        <Suspense fallback={null}>
          <ContentDrawer id={madeId} onClose={() => setMadeId(null)} />
        </Suspense>
      )}
    </div>
  )
}
