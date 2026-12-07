/** 工作台里到处复用的小零件：统计数字、岗位状态、内容缩略、制作进度、勾选标记。 */

import { Check, Film, ImageIcon, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { mediaUrl } from '@/lib/api'
import { whenLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import {
  FORMAT_NAMES,
  ROLE_STATE_NAMES,
  STAGE_NAMES,
  type Content,
  type ContentProgress,
  type ContentStage,
  type Role,
  type RoleState,
} from '@/lib/studio'

import { RoleAvatar } from './RoleAvatar'

/**
 * 直接显示真实数值。新规范里数字不做滚动计数，所以这里没有过渡；
 * 名字留着是因为别处按这个名字引用。
 */
export function DampedNumber({ value }: { value: number }) {
  return <>{value}</>
}

/** `work` = 团队干出来的数（蓝），`turn` = 等你处理的数（橙），其余都是正文色。 */
type FigureTone = 'plain' | 'work' | 'turn' | (string & {})

/** 一个带说明的统计数字：战报、计数都用它。数字来自真实数据。 */
export function Figure({
  value,
  label,
  unit,
  tone = 'plain',
  size = 'md',
  className,
}: {
  value: ReactNode
  label: string
  unit?: string
  tone?: FigureTone
  size?: 'sm' | 'md' | 'lg'
  className?: string
}) {
  const color = tone === 'work' ? 'text-brand' : tone === 'turn' ? 'text-sun-deep' : 'text-navy'
  const numSize = size === 'lg' ? 'text-[32px]' : size === 'sm' ? 'text-[24px]' : 'text-[28px]'
  return (
    <div className={cn('min-w-0', className)}>
      <div className={cn('sky-num leading-none', numSize, color)}>
        {value}
        {unit && <span className="ml-1 font-sans text-[13px] font-normal tracking-normal text-navy-2">{unit}</span>}
      </div>
      <div className="mt-1.5 truncate text-[13px] leading-5 text-navy-2">{label}</div>
    </div>
  )
}

/** 岗位状态的小圆点：蓝 = 在干活；绿 = 今天的活干完了；橙 = 轮到你；灰圈 = 没开启。 */
export function RoleDot({ state, className }: { state: RoleState; className?: string }) {
  const base = 'block h-2.5 w-2.5 shrink-0 rounded-full'
  if (state === 'working') return <span aria-hidden className={cn(base, 'animate-caret-blink bg-brand', className)} />
  if (state === 'idle') return <span aria-hidden className={cn(base, 'bg-ok', className)} />
  if (state === 'waiting') return <span aria-hidden className={cn(base, 'bg-sun', className)} />
  if (state === 'blocked') return <span aria-hidden className={cn(base, 'ring-2 ring-inset ring-sun', className)} />
  return <span aria-hidden className={cn(base, 'ring-2 ring-inset ring-mist-3', className)} />
}

const ROLE_STATE_TONE: Record<RoleState, string> = {
  working: 'pill pill-accent',
  idle: 'pill pill-positive',
  waiting: 'pill pill-warning',
  blocked: 'pill pill-warning',
  off: 'pill',
}

/** 岗位状态标签：颜色的意思和全站一致（蓝在干活、绿做完了、橙轮到你、灰没开启）。 */
export function RoleStatePill({ state, className }: { state: RoleState; className?: string }) {
  return (
    <span className={cn(ROLE_STATE_TONE[state], className)}>
      {state === 'working' && <span className="h-1.5 w-1.5 animate-caret-blink rounded-full bg-brand" aria-hidden />}
      {ROLE_STATE_NAMES[state]}
    </span>
  )
}

/** 一个岗位一行：头像、名字、此刻在做什么。等你或缺条件时给出去处理的入口。 */
export function RoleRow({ role, dense }: { role: Role; dense?: boolean }) {
  const needsYou = role.state === 'waiting' || role.state === 'blocked'
  return (
    <div className={cn('flex items-start gap-3', dense ? 'py-3' : 'py-3.5')}>
      <RoleAvatar role={role.key} size={dense ? 36 : 40} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-[14px] font-semibold leading-[22px] text-navy">{role.name}</span>
          <RoleStatePill state={role.state} />
        </div>
        <p className={cn('mt-0.5 text-[13px] leading-5', needsYou ? 'text-sun-deep' : 'text-navy-2')}>{role.blocker?.text || role.status_line}</p>
        {role.blocker && (
          <Link to={role.blocker.cta_path} className="mt-1 inline-block text-[13px] font-medium text-brand hover:text-brand-deep">
            {role.blocker.cta_label}
          </Link>
        )}
      </div>
    </div>
  )
}

const STAGE_TONE: Record<ContentStage, string> = {
  producing: 'pill pill-accent',
  review: 'pill pill-warning',
  scheduled: 'pill pill-accent',
  published: 'pill pill-positive',
  problem: 'pill pill-negative',
}

export function StagePill({ stage }: { stage: ContentStage }) {
  return <span className={STAGE_TONE[stage]}>{STAGE_NAMES[stage]}</span>
}

/** 制作进度：每一步是一小段，做完填蓝，正在做的闪动，失败的标红。数据是制作过程一步步写回来的真实进度。 */
export function ProgressSteps({ progress, className }: { progress: ContentProgress[]; className?: string }) {
  if (!progress?.length) return null
  const current = progress.find((p) => p.state === 'running') || progress.find((p) => p.state === 'failed')
  const doneCount = progress.filter((p) => p.state === 'done' || p.state === 'skipped').length
  return (
    <div className={className}>
      <div className="flex gap-1" role="img" aria-label={`共 ${progress.length} 步，已完成 ${doneCount} 步`}>
        {progress.map((p) => (
          <span
            key={p.key}
            title={p.label}
            className={cn(
              'h-1.5 flex-1 rounded-full',
              p.state === 'done' && 'bg-brand',
              p.state === 'skipped' && 'bg-mist-2',
              p.state === 'running' && 'animate-caret-blink bg-brand',
              p.state === 'failed' && 'bg-danger',
              p.state === 'pending' && 'bg-ground-2',
            )}
          />
        ))}
      </div>
      <div className="mt-1.5 text-[12px] leading-5 text-navy-2">
        {current ? (
          <span className={cn(current.state === 'failed' && 'text-danger-deep')}>
            {current.state === 'failed' ? `${current.label}没完成` : `正在${current.label}`}
          </span>
        ) : doneCount === progress.length ? (
          <span>做好了</span>
        ) : (
          <span>排队中</span>
        )}
      </div>
    </div>
  )
}

/** 内容封面：图文用第一张图，视频用封面帧。还没有图时显示形式图标，不放假图。 */
export function ContentCover({ content, className }: { content: Content; className?: string }) {
  const src = content.cover?.thumb_url || content.cover?.url || content.images[0]?.thumb_url || content.images[0]?.url
  const isVideo = content.format !== 'image_text'
  return (
    <div className={cn('relative aspect-[3/4] overflow-hidden rounded-xl bg-ground-2', className)}>
      {src ? (
        <img src={mediaUrl(src)} alt="" loading="lazy" className="h-full w-full object-cover" />
      ) : (
        <div className="flex h-full w-full items-center justify-center text-navy-3">
          {isVideo ? <Film className="h-5 w-5" aria-hidden /> : <ImageIcon className="h-5 w-5" aria-hidden />}
        </div>
      )}
      {isVideo && src && (
        <span className="absolute bottom-1.5 left-1.5 rounded-full bg-navy/75 px-2 text-[11px] font-medium leading-5 text-white">
          {FORMAT_NAMES[content.format]}
        </span>
      )}
    </div>
  )
}

/** 一条内容的紧凑预览：封面、标题、状态、下一步。点进去看详情。 */
export function ContentTile({ content, to }: { content: Content; to?: string }) {
  const next = content.publications.find((p) => p.state === 'scheduled' || p.state === 'queued' || p.state === 'publishing')
  const body = (
    <>
      <ContentCover content={content} />
      <div className="mt-2.5 min-w-0">
        <div className="line-clamp-2 min-h-[44px] text-[14px] font-semibold leading-[22px] text-navy">
          {content.title || (content.status === 'generating' ? '正在写' : '未命名')}
        </div>
        {content.status === 'generating' ? (
          <ProgressSteps progress={content.progress} className="mt-2" />
        ) : (
          <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1">
            <StagePill stage={content.stage} />
            {next?.scheduled_at && <span className="text-[12px] leading-5 text-navy-3">{whenLabel(next.scheduled_at)}</span>}
          </div>
        )}
        {content.status === 'failed' && content.error && (
          <p className="mt-1.5 line-clamp-2 text-[12px] leading-5 text-danger-deep">{content.error}</p>
        )}
      </div>
    </>
  )
  if (to) {
    return (
      <Link to={to} className="group block min-w-0 rounded-2xl p-1.5 hover:bg-ground">
        {body}
      </Link>
    )
  }
  return <div className="min-w-0">{body}</div>
}

/** 清单里的勾：做完是绿勾，没做是一个空圈。 */
export function TickBox({ done, className }: { done: boolean; className?: string }) {
  return done ? (
    <span className={cn('flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-ok-tint text-ok-deep', className)}>
      <Check className="h-3.5 w-3.5" strokeWidth={3} aria-hidden />
    </span>
  ) : (
    <span className={cn('block h-5 w-5 shrink-0 rounded-full ring-[1.5px] ring-inset ring-mist-3', className)} aria-hidden />
  )
}

export function FailMark({ className }: { className?: string }) {
  return (
    <span className={cn('flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-danger text-white', className)}>
      <X className="h-3.5 w-3.5" strokeWidth={3} aria-hidden />
    </span>
  )
}
