/**
 * 放大查看：大图或视频播放，左右切换同一任务的其他结果，旁边是完整的描述和参数，下面是能做的事。
 * 只在点了放大之后才加载这个文件。
 *
 * 版式（左边大图、右边描述和参数、底下一排缩略图、左右键切换）参考
 * open-generative-studio（MIT，Copyright (c) 2026 PoYo AI）的 src/components/Lightbox.tsx；
 * 它的缩放手势、代码片段、花费折算没有搬，弹层用的是本项目的 Sheet。
 */

import { BookmarkCheck, BookmarkPlus, ChevronLeft, ChevronRight, Clapperboard, Copy, Download, FilePlus2, ImagePlus, Maximize2 } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { toast } from '@/components/ui/feedback'
import { ImageViewer } from '@/components/ui/ImageViewer'
import { Sheet } from '@/components/ui/overlay'
import { mediaUrl } from '@/lib/api'
import { whenLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import { GEN_KIND_NAMES, GEN_MODE_NAMES, useGeneration, useGenOptions, type Generation } from '@/lib/gen'

import { type GenCardHandlers, useGenCardActions } from './GenerationCard'
import { AssetVideo, DemoBadge } from './GenMedia'

const NAV = 'pressable hit absolute top-1/2 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full bg-white text-navy shadow-float-sm hover:text-brand disabled:pointer-events-none disabled:opacity-40 cursor-pointer'

export default function Lightbox({
  generation,
  index,
  onIndex,
  onClose,
  handlers,
}: {
  /** 点开时的那条任务；打开后按 id 读最新的（存进素材库之后「已存」要跟着变） */
  generation: Generation
  index: number
  onIndex: (i: number) => void
  onClose: () => void
  handlers: GenCardHandlers
}) {
  const { data } = useGeneration(generation.id)
  const g = data ?? generation
  const { data: options } = useGenOptions()
  const actions = useGenCardActions(g)
  const total = g.results.length
  const at = Math.min(Math.max(0, index), Math.max(0, total - 1))
  const result = g.results[at]
  const isVideo = result?.kind === 'video'
  const modelName = options?.models.find((m) => m.id === g.model)?.name ?? g.model
  // 全屏看图：和这里共用同一个「第几张」，在全屏里切换，关掉后停在同一张
  const [fullscreen, setFullscreen] = useState(false)

  // 左右方向键切换；焦点在输入框或视频上时不抢它们的按键
  useEffect(() => {
    if (total < 2) return
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null
      if (t?.closest('input, textarea, video, [role="radiogroup"]')) return
      if (e.key === 'ArrowLeft' && at > 0) onIndex(at - 1)
      else if (e.key === 'ArrowRight' && at < total - 1) onIndex(at + 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [at, total, onIndex])

  const params: [string, string][] = [
    ['方式', GEN_MODE_NAMES[g.mode]],
    ['模型', modelName],
    ['比例', g.ratio],
    ...(g.resolution ? ([['清晰度', g.resolution]] as [string, string][]) : []),
    g.kind === 'image' ? ['张数', `${g.count} 张`] : ['时长', `${g.seconds ?? 0} 秒`],
    ['用了额度', `${g.units} 点`],
    ['时间', whenLabel(g.created_at)],
  ]
  const refs = [...g.refs.map((r, i) => ({ ref: r, label: g.mode === 'i2i' ? `参考图 ${i + 1}` : '开头的画面' })), ...(g.last_frame ? [{ ref: g.last_frame, label: '结尾的画面' }] : [])]

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(g.prompt)
      toast.success('描述复制好了')
    } catch {
      toast.error('没复制上，可以手动选中描述再复制。')
    }
  }

  return (
    <Sheet
      open
      onOpenChange={(v) => !v && onClose()}
      title={`生成的${GEN_KIND_NAMES[g.kind]}`}
      description={
        total > 1 ? (
          <>
            第 {at + 1} 张，共 {total} 张。<span className="hidden md:inline">按键盘的左右方向键可以切换。</span>
          </>
        ) : isVideo && g.demo ? (
          `标的时长是 ${g.seconds ?? 0} 秒；演示里播放的是一段约 3 秒的示意片段。`
        ) : undefined
      }
      className="sm:w-[min(1080px,calc(100vw-48px))]"
    >
      {result ? (
        <div className="grid gap-5 md:grid-cols-[minmax(0,1fr)_300px]">
          <div className="min-w-0">
            <div className="relative flex h-[46dvh] items-center justify-center overflow-hidden rounded-2xl bg-ground md:h-[min(60dvh,600px)]">
              {isVideo ? (
                <AssetVideo key={result.id} asset={result} autoStart fit="contain" />
              ) : (
                <button type="button" onClick={() => setFullscreen(true)} aria-label="全屏看这张" className="flex h-full w-full cursor-zoom-in items-center justify-center">
                  <img key={result.id} src={mediaUrl(result.url)} alt={`${g.prompt.slice(0, 40)}，第 ${at + 1} 张`} className="max-h-full max-w-full object-contain" />
                </button>
              )}
              {!isVideo && (
                <button
                  type="button"
                  onClick={() => setFullscreen(true)}
                  aria-label="全屏看图"
                  title="全屏看图"
                  className="pressable hit absolute right-3 top-3 flex h-10 w-10 items-center justify-center rounded-full bg-white text-navy shadow-float-sm hover:text-brand cursor-pointer"
                >
                  <Maximize2 className="h-4 w-4" aria-hidden />
                </button>
              )}
              {/* 演示片段的画面里自带「演示」两个字，视频就不再叠一个角标 */}
              {g.demo && !isVideo && <DemoBadge className="left-3 top-3" />}
              {total > 1 && (
                <>
                  <button type="button" aria-label="上一张" title="上一张" disabled={at <= 0} onClick={() => onIndex(at - 1)} className={cn(NAV, 'left-3')}>
                    <ChevronLeft className="h-5 w-5" aria-hidden />
                  </button>
                  <button type="button" aria-label="下一张" title="下一张" disabled={at >= total - 1} onClick={() => onIndex(at + 1)} className={cn(NAV, 'right-3')}>
                    <ChevronRight className="h-5 w-5" aria-hidden />
                  </button>
                </>
              )}
            </div>
            {total > 1 && (
              <ul className="mt-3 flex flex-wrap justify-center gap-2" aria-label="这条任务的其他结果">
                {g.results.map((r, i) => (
                  <li key={r.id}>
                    <button
                      type="button"
                      aria-label={`看第 ${i + 1} 张`}
                      aria-current={i === at || undefined}
                      onClick={() => onIndex(i)}
                      className={cn('block h-14 w-14 overflow-hidden rounded-lg bg-ground-2 cursor-pointer', i === at ? 'ring-2 ring-brand ring-offset-2' : 'opacity-70 hover:opacity-100')}
                    >
                      <img src={mediaUrl(r.thumb_url ?? r.url)} alt="" className="h-full w-full object-cover" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <aside className="min-w-0 space-y-4">
            <section>
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[14px] font-semibold leading-6 text-navy">描述</h3>
                <Button size="sm" variant="ghost" icon={<Copy className="h-3.5 w-3.5" />} onClick={() => void copy()}>
                  复制
                </Button>
              </div>
              <p className="mt-1 max-h-[168px] overflow-y-auto whitespace-pre-wrap text-[14px] leading-[22px] text-navy [overflow-wrap:anywhere]">{g.prompt}</p>
            </section>

            <dl className="divide-y divide-mist border-y border-mist">
              {params.map(([k, v]) => (
                <div key={k} className="flex items-baseline justify-between gap-4 py-2">
                  <dt className="shrink-0 text-[13px] leading-5 text-navy-2">{k}</dt>
                  <dd className="tech-mono min-w-0 text-right">{v}</dd>
                </div>
              ))}
            </dl>

            {refs.length > 0 && (
              <ul className="flex flex-wrap gap-2">
                {refs.map(({ ref, label }) => (
                  <li key={`${label}-${ref.id}`} className="w-[68px]">
                    <img src={mediaUrl(ref.thumb_url ?? ref.url)} alt="" className="h-[68px] w-[68px] rounded-lg object-cover" />
                    <span className="mt-1 block truncate text-center text-[12px] leading-[18px] text-navy-3">{label}</span>
                  </li>
                ))}
              </ul>
            )}

            <div className="space-y-2">
              {handlers.onMakeContent && (
                <Button block icon={<FilePlus2 className="h-4 w-4" />} onClick={() => handlers.onMakeContent?.(g, [result])}>
                  用它做一条内容
                </Button>
              )}
              <Button
                block
                variant="secondary"
                disabled={result.saved}
                loading={actions.busy === `save-${result.id}`}
                icon={result.saved ? <BookmarkCheck className="h-4 w-4" /> : <BookmarkPlus className="h-4 w-4" />}
                onClick={() => void actions.save(result)}
              >
                {result.saved ? '已经存进素材库' : '存进素材库'}
              </Button>
              {!isVideo && handlers.onContinue && (
                <div className="grid grid-cols-2 gap-2">
                  <Button block variant="outline" icon={<ImagePlus className="h-4 w-4" />} onClick={() => handlers.onContinue?.(g, result, 'ref')}>
                    当参考图
                  </Button>
                  <Button block variant="outline" icon={<Clapperboard className="h-4 w-4" />} onClick={() => handlers.onContinue?.(g, result, 'video')}>
                    做成视频
                  </Button>
                </div>
              )}
              <Button block variant="outline" loading={actions.busy === `download-${result.id}`} icon={<Download className="h-4 w-4" />} onClick={() => void actions.download(result, at)}>
                下载
              </Button>
            </div>
            {!result.saved && <p className="text-[12px] leading-[18px] text-navy-3">没存进素材库的结果先留在这里，30 天后会清理。想留着就存一下。</p>}
          </aside>
        </div>
      ) : (
        <p className="py-8 text-center text-[14px] leading-[22px] text-navy-2">这个结果已经删掉了。</p>
      )}
      {actions.confirmNode}
      {!isVideo && (
        <ImageViewer
          images={g.results.map((r, i) => ({ src: mediaUrl(r.url), alt: `${g.prompt.slice(0, 40)}，第 ${i + 1} 张` }))}
          index={fullscreen ? at : null}
          onIndex={onIndex}
          onClose={() => setFullscreen(false)}
        />
      )}
    </Sheet>
  )
}
