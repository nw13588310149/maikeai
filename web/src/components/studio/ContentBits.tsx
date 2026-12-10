/** 内容页和内容抽屉共用的小零件：状态标签、封面、平台叫法、通过之后怎么说。 */

import { Film, ImageIcon, Play } from 'lucide-react'

import { mediaUrl } from '@/lib/api'
import { whenLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import { platformName } from '@/lib/labels'
import { usePlatforms } from '@/lib/queries'
import {
  FORMAT_NAMES,
  PUBLICATION_STATE_NAMES,
  STAGE_NAMES,
  type Content,
  type ContentStage,
  type Publication,
  type PublicationState,
} from '@/lib/studio'

import { RoleAvatar } from './RoleAvatar'

/** 内容进度的颜色：等你拍板橙、团队在做或排着蓝、发出去绿、出问题红。 */
const STAGE_PILL: Record<ContentStage, string> = {
  review: 'pill pill-warning',
  producing: 'pill pill-accent',
  scheduled: 'pill pill-accent',
  published: 'pill pill-positive',
  problem: 'pill pill-negative',
}

export function ContentStagePill({ stage, className }: { stage: ContentStage; className?: string }) {
  return <span className={cn(STAGE_PILL[stage], className)}>{STAGE_NAMES[stage]}</span>
}

/** 一次发布的颜色：「要你核对」是轮到你，所以是橙色；真没发出去才是红色。 */
const PUBLICATION_PILL: Record<PublicationState, string> = {
  scheduled: 'pill pill-accent',
  queued: 'pill pill-accent',
  publishing: 'pill pill-accent',
  published: 'pill pill-positive',
  failed: 'pill pill-negative',
  uncertain: 'pill pill-warning',
  cancelled: 'pill',
}

export function PublicationPill({ state, className }: { state: PublicationState; className?: string }) {
  return <span className={cn(PUBLICATION_PILL[state], className)}>{PUBLICATION_STATE_NAMES[state]}</span>
}

/** 平台代号换成中文名：优先用接口给的名字，接口还没回来时用本地的对照表。 */
export function usePlatformLabel(): (code: string) => string {
  const { data } = usePlatforms()
  return (code) => data?.find((p) => p.code === code)?.name || platformName(code)
}

/** 发布账号怎么称呼：有昵称用昵称，没有就说是哪个平台的账号。 */
export function accountLabel(pub: Pick<Publication, 'account' | 'platform'>, platformLabel: (code: string) => string): string {
  return pub.account.nickname || `${platformLabel(pub.platform)}账号`
}

/** 毫秒数写成 0:30 这样的时长。 */
export function clockLabel(ms: number | null | undefined): string {
  if (!ms || ms <= 0) return ''
  const total = Math.round(ms / 1000)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

export function coverSrc(content: Content): string {
  return mediaUrl(content.cover?.thumb_url || content.cover?.url || content.images[0]?.thumb_url || content.images[0]?.url)
}

/**
 * 内容封面：统一 3:4 竖图。视频压一个播放标记和时长；还没出图时不放假图，
 * 正在做的显示创作的头像，其余显示形式图标。
 */
export function ContentCoverBox({ content, className }: { content: Content; className?: string }) {
  const src = coverSrc(content)
  const isVideo = content.format !== 'image_text'
  const length = clockLabel(content.video?.duration_ms)
  return (
    <div className={cn('relative aspect-[3/4] overflow-hidden rounded-xl bg-ground-2', className)}>
      {src ? (
        <img src={src} alt="" loading="lazy" className="h-full w-full object-cover" />
      ) : content.status === 'generating' ? (
        <div className="flex h-full w-full flex-col items-center justify-center gap-2.5 bg-brand-wash px-3 text-center">
          <RoleAvatar role="creator" size={44} />
          <span className="text-[13px] font-medium leading-5 text-brand-deep">创作正在做</span>
        </div>
      ) : (
        <div className="flex h-full w-full items-center justify-center text-navy-3">
          {isVideo ? <Film className="h-7 w-7" aria-hidden /> : <ImageIcon className="h-7 w-7" aria-hidden />}
        </div>
      )}
      {isVideo && src && (
        <>
          <span className="absolute left-1/2 top-1/2 flex h-11 w-11 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-navy/60 text-white" aria-hidden>
            <Play className="ml-0.5 h-5 w-5 fill-current" />
          </span>
          <span className="absolute bottom-2 left-2 inline-flex h-5 items-center rounded-full bg-navy/75 px-2 text-[12px] font-medium leading-none text-white">
            {FORMAT_NAMES[content.format]}
            {length && <span className="sky-num ml-1.5 font-normal">{length}</span>}
          </span>
        </>
      )}
    </div>
  )
}

/** 点了「通过」之后的那句话：说清楚哪天几点发；还没接账号就说明会等接上再排。 */
export function approvedMessage(content: Content): string {
  const next = content.publications
    .filter((p) => p.state === 'scheduled' && p.scheduled_at)
    .sort((a, b) => ((a.scheduled_at || '') < (b.scheduled_at || '') ? -1 : 1))[0]
  return next ? `通过了，${whenLabel(next.scheduled_at)} 发布` : '通过了。还没有能发布的账号，接上之后会自动排期'
}

/** 点了「通过，现在发」之后的那句话。没有能发布的账号或当前需等待冷却/排队时，要如实说清楚。 */
export function approvedNowMessage(content: Content): string {
  const active = content.publications.filter((p) => p.state === 'scheduled' || p.state === 'queued' || p.state === 'publishing')
  if (!active.length) return '通过了。还没有能发布的账号，接上之后会自动排期'
  const waiting = active.filter((p) => p.state === 'scheduled' && p.wait_reason)
  if (waiting.length === active.length) {
    const first = waiting[0]
    const label = waiting.length > 1 ? `${platformName(first.platform)}：` : ''
    return `已通过，${label}${first.wait_reason}`
  }
  if (waiting.length > 0) {
    const first = waiting[0]
    return `通过了，部分账号马上发；${platformName(first.platform)}：${first.wait_reason}`
  }
  return '通过了，马上开始发布，一两分钟内能看到结果'
}
