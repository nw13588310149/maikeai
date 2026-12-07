/**
 * 演示视频：在浏览器里现录一小段，让演示里的视频真的能播放。
 *
 * 做法：把首帧图片画到 canvas 上，慢慢推近、平移（首尾帧的任务在后半段叠化到结尾的画面），
 * 用 canvas.captureStream() 加 MediaRecorder 录成 webm，得到一个 blob 地址。
 *
 * 限制（界面要照着处理）：
 * - blob 地址刷新页面就失效，所以素材记录里存的是「怎么画」的参数（extra.gen），用到时再录，录好的只缓存在内存里。
 * - 录制要花和成片一样长的真实时间，所以演示片段统一是 3 秒左右、循环播放；界面上标的时长仍然是商家选的时长，
 *   并且标「演示」。片段左上角也画了「演示」两个字，下载下来的文件一样看得出来。
 * - 浏览器不支持 MediaRecorder 或 canvas.captureStream 时返回 null，界面退化成只显示封面加一句说明。
 * - vitest 里没有 canvas 和 MediaRecorder：这个文件只在界面真正要播放时才被动态引入，接口应答不依赖它。
 */

import { assetImage } from './handlers/content'
import type { GenPaint } from './handlers/generations'
import { db, getFile, putBlob } from './store'

/** 演示片段的长度和帧率 */
const CLIP_MS = 3000
const FPS = 24
const MAX_SIDE = 480

const pending = new Map<number, Promise<string | null>>()

export function demoVideoSupported(): boolean {
  return (
    typeof document !== 'undefined' &&
    typeof MediaRecorder !== 'undefined' &&
    typeof HTMLCanvasElement !== 'undefined' &&
    typeof HTMLCanvasElement.prototype.captureStream === 'function'
  )
}

/** 已经有可以直接播放的地址（录好的，或商家自己上传的视频）就返回它，否则返回 null */
export function demoVideoReady(assetId: number): string | null {
  return getFile(assetId)
}

/**
 * 拿到这段视频可以播放的地址：录过的直接返回，没录过的现在录（约 3 秒）。
 * 不支持录制、素材不存在、录制出错时返回 null。同一段视频同时只录一次。
 */
export function demoVideoUrl(assetId: number): Promise<string | null> {
  const ready = getFile(assetId)
  if (ready) return Promise.resolve(ready)
  let job = pending.get(assetId)
  if (!job) {
    job = record(assetId)
      .catch((e) => {
        console.warn('[演示] 演示视频没录出来', e)
        return null
      })
      .finally(() => pending.delete(assetId))
    pending.set(assetId, job)
  }
  return job
}

function loadImage(src: string | null): Promise<HTMLImageElement | null> {
  if (!src) return Promise.resolve(null)
  return new Promise((resolve) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => resolve(null)
    img.src = src
  })
}

function pickMime(): string | undefined {
  for (const type of ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']) {
    if (MediaRecorder.isTypeSupported(type)) return type
  }
  return undefined
}

/** 把图片铺满画布（等比裁切），以画面中心放大 zoom 倍，再平移 dx、dy */
function cover(ctx: CanvasRenderingContext2D, img: HTMLImageElement, W: number, H: number, zoom: number, dx: number, dy: number): void {
  const iw = img.naturalWidth || img.width
  const ih = img.naturalHeight || img.height
  if (!iw || !ih) return
  const scale = Math.max(W / iw, H / ih) * zoom
  const w = iw * scale
  const h = ih * scale
  ctx.drawImage(img, (W - w) / 2 + dx, (H - h) / 2 + dy, w, h)
}

const ease = (t: number) => t * t * (3 - 2 * t)

async function record(assetId: number): Promise<string | null> {
  const a = db().assets.find((x) => x.id === assetId && !x.deleted)
  if (!a || a.kind !== 'video' || !demoVideoSupported()) return null
  const p = (a.extra?.gen ?? null) as GenPaint | null
  // 图片生成、首尾帧：开头就是商家选的那张图；文字生成：用按描述画的封面
  const fromRef = p && p.ref_id && (p.mode === 'i2v' || p.mode === 'frames') ? assetImage(p.ref_id) : null
  const first = await loadImage(fromRef ?? assetImage(assetId))
  if (!first) return null
  const last = p && p.mode === 'frames' && p.last_id ? await loadImage(assetImage(p.last_id)) : null

  const aw = a.width && a.width > 0 ? a.width : 1080
  const ah = a.height && a.height > 0 ? a.height : 1920
  const k = MAX_SIDE / Math.max(aw, ah)
  const W = Math.round((aw * k) / 2) * 2
  const H = Math.round((ah * k) / 2) * 2
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')
  if (!ctx) return null

  const caption = (p?.prompt ?? a.label ?? '').replace(/\s+/g, '').slice(0, 16)
  const font = "'PingFang SC','Microsoft YaHei','Noto Sans SC',sans-serif"
  // 往哪边平移由任务的种子定，几段视频不至于动得一模一样
  const dir = p && p.seed % 2 ? -1 : 1
  const draw = (t: number) => {
    const e = ease(t)
    ctx.fillStyle = '#0e1a33'
    ctx.fillRect(0, 0, W, H)
    ctx.globalAlpha = 1
    cover(ctx, first, W, H, 1.05 + 0.12 * e, dir * (e - 0.5) * W * 0.06, -(e - 0.5) * H * 0.03)
    if (last) {
      const mix = Math.min(1, Math.max(0, (t - 0.5) / 0.35))
      if (mix > 0) {
        ctx.globalAlpha = ease(mix)
        cover(ctx, last, W, H, 1.17 - 0.12 * e, -dir * (e - 0.5) * W * 0.06, 0)
        ctx.globalAlpha = 1
      }
    }
    const size = Math.round(Math.min(W, H) * 0.05)
    // 左上角的「演示」
    ctx.font = `600 ${Math.round(size * 0.8)}px ${font}`
    ctx.fillStyle = 'rgba(14,26,51,0.62)'
    const tagW = ctx.measureText('演示').width + size * 0.9
    ctx.fillRect(size * 0.6, size * 0.6, tagW, size * 1.5)
    ctx.fillStyle = '#ffffff'
    ctx.textBaseline = 'middle'
    ctx.fillText('演示', size * 1.05, size * 1.38)
    // 底部一行描述的开头，慢慢浮出来
    if (caption) {
      const show = Math.min(1, Math.max(0, (t - 0.08) / 0.2))
      ctx.globalAlpha = show
      ctx.fillStyle = 'rgba(14,26,51,0.5)'
      ctx.fillRect(0, H - size * 2.6, W, size * 2.6)
      ctx.fillStyle = '#ffffff'
      ctx.font = `600 ${size}px ${font}`
      ctx.fillText(caption, size, H - size * 1.3, W - size * 2)
      ctx.globalAlpha = 1
    }
  }

  draw(0)
  const stream = canvas.captureStream(FPS)
  const mimeType = pickMime()
  const recorder = new MediaRecorder(stream, mimeType ? { mimeType, videoBitsPerSecond: 1_500_000 } : undefined)
  const chunks: Blob[] = []
  recorder.ondataavailable = (ev) => {
    if (ev.data && ev.data.size > 0) chunks.push(ev.data)
  }
  const stopped = new Promise<void>((resolve) => {
    recorder.onstop = () => resolve()
    recorder.onerror = () => resolve()
  })
  recorder.start()
  const startedAt = performance.now()
  await new Promise<void>((resolve) => {
    // 用定时器而不是 requestAnimationFrame：页面被切到后台时动画帧会停，录出来就是一张不动的图
    const timer = window.setInterval(() => {
      const t = Math.min(1, (performance.now() - startedAt) / CLIP_MS)
      draw(t)
      if (t >= 1) {
        window.clearInterval(timer)
        resolve()
      }
    }, 1000 / FPS)
  })
  if (recorder.state !== 'inactive') recorder.stop()
  await Promise.race([stopped, new Promise<void>((resolve) => window.setTimeout(resolve, 3000))])
  stream.getTracks().forEach((track) => track.stop())
  if (!chunks.length) return null
  const url = URL.createObjectURL(new Blob(chunks, { type: mimeType?.split(';')[0] ?? 'video/webm' }))
  putBlob(assetId, url)
  return url
}
