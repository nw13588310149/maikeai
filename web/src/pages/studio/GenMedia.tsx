/**
 * 生成结果的媒体零件：能在演示里播放的视频、「演示」角标、下载。
 * 做内容的抽屉和素材页也用这里的 AssetVideo，演示里的视频在哪儿都能播。
 */

import { Loader2, Play, RotateCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { mediaUrl } from '@/lib/api'
import { cn } from '@/lib/cn'
import type { AssetRef } from '@/lib/studio'

/**
 * 演示模式（VITE_DEMO=1）下视频没有真实文件，要播放时由 src/demo/video.ts 在浏览器里现录一小段。
 * 这个判断在构建时就定了：正式环境里下面的动态引入不会被打进包。
 */
const IS_DEMO = import.meta.env.VITE_DEMO === '1'
const loadDemoVideo = import.meta.env.VITE_DEMO === '1' ? () => import('@/demo/video') : null

export function DemoBadge({ className }: { className?: string }) {
  return (
    <span className={cn('pointer-events-none absolute left-1.5 top-1.5 rounded-full bg-navy/70 px-2 text-[12px] font-medium leading-5 text-white', className)}>演示</span>
  )
}

type VideoState = 'idle' | 'preparing' | 'ready' | 'unsupported'

/**
 * 一段视频素材的播放器。
 * - 正式环境：就是一个带封面的 <video>。
 * - 演示模式：先显示封面和播放按钮；点了之后现录一段约 3 秒的演示片段（要等 3 秒左右），录好循环播放；
 *   浏览器录不了时停在封面上，说明演示环境不能播放。
 * `autoStart` 用在放大查看里：打开就开始准备。`fit` 是视频在框里怎么放。
 */
export function AssetVideo({
  asset,
  className,
  autoStart,
  fit = 'cover',
  label = '播放这段视频',
}: {
  asset: Pick<AssetRef, 'id' | 'url' | 'thumb_url'>
  className?: string
  autoStart?: boolean
  fit?: 'cover' | 'contain'
  label?: string
}) {
  const [state, setState] = useState<VideoState>('idle')
  const [src, setSrc] = useState('')
  const [buffering, setBuffering] = useState(false)
  const [failed, setFailed] = useState(false)
  const [retrySeq, setRetrySeq] = useState(0)
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const alive = useRef(true)
  const poster = mediaUrl(asset.thumb_url)
  const fitClass = fit === 'contain' ? 'object-contain' : 'object-cover'

  useEffect(() => {
    setBuffering(false)
    setFailed(false)
    setRetrySeq(0)
  }, [asset.id])

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const start = useCallback(async () => {
    if (!loadDemoVideo) return
    setState('preparing')
    try {
      const demo = await loadDemoVideo()
      const url = demo.demoVideoSupported() || demo.demoVideoReady(asset.id) ? await demo.demoVideoUrl(asset.id) : null
      if (!alive.current) return
      if (url) {
        setSrc(url)
        setState('ready')
      } else setState('unsupported')
    } catch {
      if (alive.current) setState('unsupported')
    }
  }, [asset.id])

  // 换了一段视频：回到封面；要求自动开始的（放大查看）直接开始准备
  useEffect(() => {
    if (!IS_DEMO) return
    setState('idle')
    setSrc('')
    if (autoStart) void start()
  }, [asset.id, autoStart, start])

  if (!IS_DEMO) {
    const rawSrc = mediaUrl(asset.url)
    const baseSrc = `${rawSrc}${rawSrc.includes('?') ? '&' : '?'}preview=1`
    const videoSrc = retrySeq > 0 ? `${baseSrc}&r=${retrySeq}` : baseSrc
    return (
      <div className={cn('relative h-full w-full bg-navy', className)}>
        <video
          ref={videoRef}
          key={`${asset.id}-${retrySeq}`}
          src={videoSrc}
          poster={poster || undefined}
          controls
          autoPlay={Boolean(autoStart)}
          preload={autoStart ? 'auto' : 'metadata'}
          playsInline
          onWaiting={() => setBuffering(true)}
          onStalled={() => {
            if (videoRef.current && !videoRef.current.paused) setBuffering(true)
          }}
          onCanPlay={() => {
            setBuffering(false)
            setFailed(false)
          }}
          onPlaying={() => {
            setBuffering(false)
            setFailed(false)
          }}
          onPause={() => setBuffering(false)}
          onEnded={() => setBuffering(false)}
          onError={() => {
            setBuffering(false)
            setFailed(true)
          }}
          className={cn('h-full w-full bg-navy', fitClass)}
        />
        {buffering && !failed && (
          <div role="status" className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <span className="inline-flex items-center gap-2 rounded-full bg-navy/75 px-3.5 py-1.5 text-[13px] font-medium text-white">
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
              正在加载视频…
            </span>
          </div>
        )}
        {failed && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2.5 bg-navy/70 px-4 text-center text-white">
            <span className="text-[13px] leading-5">视频加载中断</span>
            <button
              type="button"
              onClick={() => {
                setFailed(false)
                setBuffering(true)
                setRetrySeq((n) => n + 1)
              }}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-white/15 px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-white/25"
            >
              <RotateCw className="h-3.5 w-3.5" aria-hidden />
              重新加载
            </button>
          </div>
        )}
      </div>
    )
  }

  if (state === 'ready' && src) {
    return <video key={src} src={src} autoPlay loop muted controls playsInline className={cn('h-full w-full bg-navy', fitClass, className)} />
  }

  return (
    <div className={cn('relative h-full w-full bg-ground-2', className)}>
      {poster && <img src={poster} alt="" className={cn('h-full w-full', fitClass)} />}
      {state === 'idle' && (
        <button
          type="button"
          aria-label={label}
          title={label}
          onClick={() => void start()}
          className="absolute inset-0 flex items-center justify-center outline-none cursor-pointer focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand"
        >
          <span className="pressable flex h-12 w-12 items-center justify-center rounded-full bg-navy/65 text-white">
            <Play className="ml-0.5 h-5 w-5 fill-current" aria-hidden />
          </span>
        </button>
      )}
      {state === 'preparing' && (
        <div role="status" className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-navy/45 px-3 text-center text-[13px] leading-5 text-white">
          <Loader2 className="h-5 w-5 animate-spin" aria-hidden />
          正在准备演示片段，大约 3 秒
        </div>
      )}
      {state === 'unsupported' && (
        <p className="absolute inset-x-0 bottom-0 bg-navy/75 px-3 py-2 text-center text-[13px] leading-5 text-white">演示环境不能播放这段视频，这里只显示封面。</p>
      )}
    </div>
  )
}

const EXT_BY_TYPE: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/webp': 'webp',
  'image/svg+xml': 'svg',
  'video/mp4': 'mp4',
  'video/webm': 'webm',
  'video/quicktime': 'mov',
}

/**
 * 把一个结果下载到本地。文件名用描述的开头。
 * 演示模式下视频要先现录（没录过的话），浏览器录不了就抛出一句说得清原因的错误。
 */
export async function downloadAsset(asset: Pick<AssetRef, 'id' | 'kind' | 'url'>, baseName: string): Promise<void> {
  let href = mediaUrl(asset.url)
  if (loadDemoVideo && asset.kind === 'video') {
    const demo = await loadDemoVideo()
    const url = await demo.demoVideoUrl(asset.id)
    if (!url) throw new Error('演示环境里这段视频录不出来，没法下载。')
    href = url
  }
  const res = await fetch(href)
  if (!res.ok) throw new Error('文件没取到，稍后再试一次。')
  const blob = await res.blob()
  const type = blob.type.split(';')[0].trim()
  const ext = EXT_BY_TYPE[type] ?? (asset.kind === 'video' ? 'mp4' : 'png')
  const name = baseName.replace(/[\\/:*?"<>|\s]+/g, '').slice(0, 24) || '生成结果'
  const link = document.createElement('a')
  const objectUrl = URL.createObjectURL(blob)
  link.href = objectUrl
  link.download = `${name}.${ext}`
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 10_000)
}
