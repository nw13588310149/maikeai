/**
 * 「发出去长什么样」：把商家自己的一条内容放进官网那台手机样机里。
 * 样子照 pages/sky/ui 的 NoteScreen / VideoScreen，但放的是真实内容，所以不带「示例」标签，
 * 图文可以翻页，视频点一下就播。
 */

import { ChevronLeft, ChevronRight, Film, Heart, ImageIcon, MessageCircle, Pause, Play, Send, Star } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { mediaUrl } from '@/lib/api'
import { cn } from '@/lib/cn'
import { FORMAT_NAMES, type Content, type ContentFormat } from '@/lib/studio'
import { Phone } from '@/pages/sky/ui'

import { clockLabel } from './ContentBits'

/** 手机里要放的东西。文字可以直接传正在编辑的草稿，这样改一个字预览就跟着变。 */
export interface PhonePost {
  format: ContentFormat
  shop: string
  title: string
  body: string
  tags: string[]
  /** 图文的每一张图（已经带上访问令牌的地址） */
  images: string[]
  /** 视频的封面 */
  poster: string
  video: string
  durationMs: number | null
}

export function postFromContent(content: Content, shop: string, draft?: { title: string; body: string; tags: string[] }): PhonePost {
  const images = content.cover && !content.images.some((i) => i.id === content.cover?.id) ? [content.cover, ...content.images] : content.images
  return {
    format: content.format,
    shop,
    title: draft?.title ?? content.title,
    body: draft?.body ?? content.body,
    tags: draft?.tags ?? content.hashtags,
    images: images.map((i) => mediaUrl(i.url)),
    poster: mediaUrl(content.cover?.url || content.cover?.thumb_url),
    video: mediaUrl(content.video?.url),
    durationMs: content.video?.duration_ms ?? null,
  }
}

/**
 * 按比例缩小的手机。样机本身固定 272 宽，里面的字按这个宽度排，所以整体缩放，不改里面的排版。
 * 比例用 CSS 变量 `--phone-scale` 给，方便按断点换：`className="[--phone-scale:0.8] lg:[--phone-scale:0.9]"`。
 */
export function PhoneFit({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn('h-[calc(574px*var(--phone-scale,1))] w-[calc(272px*var(--phone-scale,1))] shrink-0', className)}>
      <div className="w-[272px] origin-top-left [transform:scale(var(--phone-scale,1))]">{children}</div>
    </div>
  )
}

function Tags({ tags, className }: { tags: string[]; className?: string }) {
  if (!tags.length) return null
  return (
    <p className={cn('truncate text-[12px] leading-[18px]', className)}>
      {tags.map((t) => (
        <span key={t} className="mr-1.5">
          #{t}
        </span>
      ))}
    </p>
  )
}

/** 图文笔记的样子：上面是账号，中间是图（多张可以翻），下面是标题、正文开头和话题。 */
function NotePreview({ post }: { post: PhonePost }) {
  const [index, setIndex] = useState(0)
  const count = post.images.length
  const at = Math.min(index, Math.max(0, count - 1))
  const src = post.images[at]

  return (
    <div className="flex h-full flex-col bg-white text-navy">
      <div className="flex items-center gap-2 px-3 pb-2 pt-10">
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-tint text-[12px] font-bold text-brand-ink">{post.shop.slice(0, 1)}</span>
        <span className="min-w-0 flex-1 truncate text-[12px] font-semibold leading-5">{post.shop}</span>
        <span className="rounded-full px-2.5 text-[12px] font-semibold leading-[22px] text-brand ring-1 ring-inset ring-brand" aria-hidden>
          关注
        </span>
      </div>
      <div className="relative">
        {src ? (
          <img src={src} alt="" className="aspect-[4/5] w-full object-cover" draggable={false} />
        ) : (
          <div className="flex aspect-[4/5] w-full flex-col items-center justify-center gap-2 bg-ground-2 text-navy-3">
            <ImageIcon className="h-7 w-7" aria-hidden />
            <span className="text-[12px] leading-5">图还没配好</span>
          </div>
        )}
        {count > 1 && (
          <>
            <span className="sky-num absolute right-2.5 top-2.5 inline-flex h-5 items-center rounded-full bg-navy/75 px-2 text-[12px] font-medium leading-none text-white">
              {at + 1}/{count}
            </span>
            <button
              type="button"
              aria-label="上一张图"
              disabled={at === 0}
              onClick={() => setIndex(at - 1)}
              className="hit absolute left-2 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-navy shadow-float-sm disabled:hidden cursor-pointer"
            >
              <ChevronLeft className="h-4 w-4" aria-hidden />
            </button>
            <button
              type="button"
              aria-label="下一张图"
              disabled={at === count - 1}
              onClick={() => setIndex(at + 1)}
              className="hit absolute right-2 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-navy shadow-float-sm disabled:hidden cursor-pointer"
            >
              <ChevronRight className="h-4 w-4" aria-hidden />
            </button>
            <span className="absolute inset-x-0 bottom-2 flex justify-center gap-1" aria-hidden>
              {post.images.map((_, i) => (
                <span key={i} className={cn('h-1.5 rounded-full', i === at ? 'w-3 bg-white' : 'w-1.5 bg-white/60')} />
              ))}
            </span>
          </>
        )}
      </div>
      <div className="min-h-0 flex-1 px-3 pt-2.5">
        <div className="line-clamp-2 text-[14px] font-bold leading-5">{post.title || '还没有标题'}</div>
        {post.body && <p className="mt-1.5 line-clamp-2 text-[12px] leading-[18px] text-navy-2">{post.body}</p>}
        <Tags tags={post.tags} className="mt-1 text-brand" />
      </div>
      <div className="flex h-11 items-center gap-3 border-t border-mist px-3 text-navy-3" aria-hidden>
        <span className="h-7 flex-1 rounded-full bg-brand-wash px-3 text-[12px] leading-7">说点什么</span>
        <Heart className="h-[18px] w-[18px]" />
        <Star className="h-[18px] w-[18px]" />
        <MessageCircle className="h-[18px] w-[18px]" />
      </div>
    </div>
  )
}

/** 短视频的样子：整屏画面，底部压一层暗色放账号、标题和话题。点画面播放或暂停。 */
function VideoPreview({ post }: { post: PhonePost }) {
  const ref = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  const [broken, setBroken] = useState(false)
  const length = clockLabel(post.durationMs)

  // 换了一条视频（重剪、重做）之后从头来
  useEffect(() => {
    setPlaying(false)
    setBroken(false)
  }, [post.video])

  const toggle = () => {
    const el = ref.current
    if (!el) return
    if (el.paused) el.play().catch(() => setBroken(true))
    else el.pause()
  }

  const canPlay = !!post.video && !broken

  return (
    <div className="relative h-full bg-navy text-white">
      {post.video && !broken ? (
        <video
          ref={ref}
          src={post.video}
          poster={post.poster || undefined}
          preload="metadata"
          playsInline
          loop
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onError={() => setBroken(true)}
          className="absolute inset-0 h-full w-full object-cover"
        />
      ) : post.poster ? (
        <img src={post.poster} alt="" className="absolute inset-0 h-full w-full object-cover" draggable={false} />
      ) : (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 text-white/70">
          <Film className="h-8 w-8" aria-hidden />
          <span className="text-[12px] leading-5">视频还没剪好</span>
        </div>
      )}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-[58%] bg-gradient-to-t from-[rgba(8,14,30,0.88)] via-[rgba(8,14,30,0.42)] to-transparent" />
      <span className="absolute left-3 top-11 inline-flex h-5 items-center rounded-full bg-navy/75 px-2 text-[12px] font-medium leading-none text-white">
        {broken ? '视频暂时放不出来' : FORMAT_NAMES[post.format]}
        {!broken && length && <span className="sky-num ml-1.5 font-normal">{length}</span>}
      </span>
      {canPlay && (
        <button
          type="button"
          aria-label={playing ? '暂停' : '播放'}
          onClick={toggle}
          className={cn(
            'absolute inset-0 flex items-center justify-center cursor-pointer',
            playing && 'opacity-0 transition-opacity duration-200 hover:opacity-100 focus-visible:opacity-100',
          )}
        >
          <span className="flex h-14 w-14 items-center justify-center rounded-full bg-white/90 text-navy shadow-float">
            {playing ? <Pause className="h-6 w-6 fill-current" aria-hidden /> : <Play className="ml-0.5 h-6 w-6 fill-current" aria-hidden />}
          </span>
        </button>
      )}
      <div className="pointer-events-none absolute bottom-16 right-2.5 flex flex-col items-center gap-4" aria-hidden>
        <Heart className="h-6 w-6" />
        <MessageCircle className="h-6 w-6" />
        <Star className="h-6 w-6" />
        <Send className="h-6 w-6" />
      </div>
      <div className="pointer-events-none absolute inset-x-0 bottom-0 px-3 pb-4 pr-12">
        <div className="text-[13px] font-bold leading-5">@{post.shop}</div>
        <p className="mt-1 line-clamp-3 text-[13px] leading-5">{post.title || '还没有标题'}</p>
        <Tags tags={post.tags} className="mt-1" />
      </div>
    </div>
  )
}

/** 一台装着这条内容的手机。图文是笔记的样子，视频是短视频的样子。 */
export function ContentPhone({ post, className }: { post: PhonePost; className?: string }) {
  return <Phone className={cn('shadow-float', className)}>{post.format === 'image_text' ? <NotePreview post={post} /> : <VideoPreview post={post} />}</Phone>
}

/** 一台装着截图的手机：脉客助手发完时截的图是竖图时用它。 */
export function ShotPhone({ src, alt, className, onError }: { src: string; alt: string; className?: string; onError?: () => void }) {
  return (
    <Phone className={cn('shadow-float', className)}>
      {/* 顶上让开听筒那一块，截图从它下面开始 */}
      <div className="h-full bg-white pt-9">
        <img src={src} alt={alt} className="h-full w-full bg-ground object-cover object-top" draggable={false} onError={onError} />
      </div>
    </Phone>
  )
}
