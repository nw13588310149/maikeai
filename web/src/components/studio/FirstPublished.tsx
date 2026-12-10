/**
 * 「第一条发出去了」：启动清单里的 first_published 不为空、本机没看过时弹一次。
 * 先让用户看见发布当天，再显露执行端回传的真实截图和发布信息。
 */
import * as D from '@radix-ui/react-dialog'
import { ArrowRight, ExternalLink, X } from 'lucide-react'
import { useEffect, useState } from 'react'

import { buttonClass, LinkButton } from '@/components/ui/button'
import { useImageViewer } from '@/components/ui/ImageViewer'
import { artifactUrl } from '@/lib/api'
import { beijingTime, dayParts } from '@/lib/calendar'
import { platformName } from '@/lib/labels'
import { usePlatforms, useWorkspace } from '@/lib/queries'
import type { FirstPublished } from '@/lib/studio'
import { useChecklist } from '@/lib/studioQueries'

export function firstPublishedSeenKey(workspaceId: number): string {
  return `mk_first_pub_seen:${workspaceId}`
}

function readSeen(workspaceId: number): boolean {
  try {
    return !!localStorage.getItem(firstPublishedSeenKey(workspaceId))
  } catch {
    return false
  }
}

function markSeen(workspaceId: number, publicationId: number) {
  try {
    localStorage.setItem(firstPublishedSeenKey(workspaceId), String(publicationId))
  } catch {
    /* 隐私模式下记不住，下次还会出现一次 */
  }
}

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

export function FirstPublishedMoment() {
  const { data: ws } = useWorkspace()
  const { data: checklist } = useChecklist()
  const firstPublished = checklist?.first_published ?? null
  const workspaceId = ws?.id
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (firstPublished && workspaceId !== undefined && !readSeen(workspaceId)) setOpen(true)
  }, [firstPublished, workspaceId])

  if (!firstPublished || workspaceId === undefined) return null

  const close = () => {
    markSeen(workspaceId, firstPublished.publication_id)
    setOpen(false)
  }

  return <FirstPublishedSheet fp={firstPublished} open={open} onClose={close} />
}

function FirstPublishedSheet({ fp, open, onClose }: { fp: FirstPublished; open: boolean; onClose: () => void }) {
  const { data: platforms } = usePlatforms()
  const [revealed, setRevealed] = useState(prefersReducedMotion)
  const [shotFailed, setShotFailed] = useState(false)
  const at = fp.published_at ? new Date(fp.published_at) : null
  const day = dayParts(at && !Number.isNaN(at.getTime()) ? at : new Date())
  const time = beijingTime(fp.published_at)
  const where = platforms?.find((p) => p.code === fp.platform)?.name || platformName(fp.platform)
  const shot = fp.artifact_id ? artifactUrl(fp.artifact_id) : ''
  const viewer = useImageViewer()

  useEffect(() => {
    if (!open || revealed) return
    const timer = window.setTimeout(() => setRevealed(true), 650)
    return () => window.clearTimeout(timer)
  }, [open, revealed])

  return (
    <D.Root open={open} onOpenChange={(next) => { if (!next) onClose() }}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-modal bg-navy/60 animate-fade-in" />
        <D.Content className="fixed inset-x-0 bottom-0 top-0 z-modal flex flex-col overflow-y-auto px-3 py-6 sm:items-center sm:justify-center sm:px-6">
          <div className="relative mx-auto w-full max-w-[560px]">
            <div className="grid">
              <article className="col-start-1 row-start-1 min-w-0 border border-mist bg-white shadow-pop">
                <div className="px-5 pb-6 pt-4 sm:px-8 sm:pb-8">
                  <div className="flex items-start justify-between gap-4">
                    <div className="text-[13px] leading-5 text-navy-2">{day.year}年{day.month}月{day.day}日 · {day.weekdayName}</div>
                    <D.Close aria-label="关闭" className="hit -mr-2 -mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-navy-2 hover:bg-ground hover:text-navy cursor-pointer">
                      <X className="h-4 w-4" />
                    </D.Close>
                  </div>

                  <div className="mt-3 flex items-end gap-4">
                    <span className="sky-num text-[88px] text-brand sm:text-[112px]" aria-hidden>{day.day}</span>
                    <D.Title className="sky-display pb-1 text-[28px] leading-[1.15] text-navy sm:text-[34px]">第一条发出去了</D.Title>
                  </div>

                  <D.Description asChild>
                    <div className="mt-5 border-t border-navy pt-4">
                      <p className="text-[17px] font-semibold leading-7 text-navy">《{fp.title || '未命名内容'}》</p>
                      <p className="mt-1 text-[15px] leading-6 text-navy-2">
                        {time ? `${time} ` : ''}发到了{where}{fp.account_nickname ? ` · ${fp.account_nickname}` : ''}
                      </p>
                    </div>
                  </D.Description>

                  {shot && !shotFailed ? (
                    <figure className="mt-5">
                      <button
                        type="button"
                        onClick={() => viewer.open([{ src: shot, alt: `发布后在${where}上的页面截图` }])}
                        aria-label="全屏看截图"
                        className="block w-full cursor-zoom-in border border-mist bg-brand-wash focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
                      >
                        <img src={shot} alt={`发布后在${where}上的页面截图`} className="mx-auto block max-h-[46vh] w-auto max-w-full object-contain" onError={() => setShotFailed(true)} />
                      </button>
                      <figcaption className="mt-2 text-[13px] leading-5 text-navy-2">脉客助手发完时截的图，点开看大图。</figcaption>
                    </figure>
                  ) : (
                    <p className="mt-5 border border-dashed border-mist-3 px-4 py-3 text-[14px] leading-6 text-navy-2">
                      {shotFailed ? '截图没能打开。' : '脉客助手这次没有传回截图。'}{fp.url ? '可以去平台上看看实际的样子。' : ''}
                    </p>
                  )}

                  <div className="mt-6 flex flex-wrap items-center justify-end gap-2">
                    {fp.url && <a href={fp.url} target="_blank" rel="noreferrer" className={buttonClass('outline', 'lg')}>去平台上看看<ExternalLink className="h-4 w-4" aria-hidden /></a>}
                    <LinkButton to="/content?view=calendar" size="lg" onClick={onClose} className="flex-row-reverse" icon={<ArrowRight className="h-4 w-4" />}>看看接下来排了什么</LinkButton>
                  </div>
                </div>
              </article>

              {!revealed && (
                <button
                  type="button"
                  aria-label="查看发布结果"
                  onClick={() => setRevealed(true)}
                  className="relative z-[1] col-start-1 row-start-1 flex min-w-0 cursor-pointer flex-col border border-mist bg-white text-left transition-opacity duration-200 hover:bg-ground"
                >
                  <span className="flex flex-1 flex-col items-center justify-center px-6 py-10 text-center">
                    <span className="text-[15px] leading-6 text-navy-2">{day.year}年{day.month}月 · {day.weekdayName}</span>
                    <span className="sky-num mt-4 text-[168px] text-brand sm:text-[220px]">{day.day}</span>
                    <span className="mt-6 text-[15px] leading-6 text-navy-2">这一天，团队替你发出了第一条</span>
                  </span>
                </button>
              )}
            </div>
          </div>
          {viewer.node}
        </D.Content>
      </D.Portal>
    </D.Root>
  )
}
