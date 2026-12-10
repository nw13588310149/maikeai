/**
 * 一条 AI 操作记录、一次浏览会话的样子，以及留证截图的查看。
 * 活动页的列表和授权面板底部「最近的 AI 操作」共用。
 */
import { ChevronDown, Eye, ImageIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { Pill } from '@/components/ui/data'
import { Skeleton } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/overlay'
import { artifactUrl } from '@/lib/api'
import { ACTIVITY_STATE_NAMES, dayKeyOf, useActivities, type Activity, type ActivityState, type BrowseSession } from '@/lib/automation'
import { cn } from '@/lib/cn'
import { timeShort } from '@/lib/format'
import { friendlyError, type PillTone } from '@/lib/labels'

import { ACTION_ICONS, IS_DEMO } from './shared'

const STATE_TONE: Record<ActivityState, PillTone> = {
  done: 'positive',
  failed: 'negative',
  uncertain: 'warning',
  skipped: 'neutral',
  pending_review: 'warning',
}

/** 这条记录一句话说的是什么：点赞了、想评论、没浏览…… 对象的标题单独渲染（可能带链接） */
function verbOf(a: Activity): string {
  const want = a.state === 'pending_review'
  const not = a.state === 'skipped' || a.state === 'failed'
  switch (a.action) {
    case 'publish':
      return not ? '没发出去' : '发布了'
    case 'like':
      return not ? '没点赞' : '点赞了'
    case 'favorite':
      return not ? '没收藏' : '收藏了'
    case 'follow':
      return not ? '没关注' : '关注了'
    case 'comment':
      return want ? '想评论' : not ? '没评论' : '评论了'
    case 'reply':
      return want ? '想回复' : not ? '没回复' : '回复了'
    case 'dm':
      return want ? '想私信回复' : not ? '没发私信给' : '私信回复了'
    default:
      return not ? '没有浏览' : '浏览了'
  }
}

function TargetText({ a }: { a: Activity }) {
  const t = a.target
  if (!t) return null
  const isUser = t.kind === 'user' || a.action === 'follow' || a.action === 'dm'
  const label = isUser ? t.author || t.title : t.kind === 'comment' ? `${t.author} 的评论` : `《${t.title}》`
  const body = t.url ? (
    <a href={t.url} target="_blank" rel="noreferrer" className="text-brand hover:text-brand-deep hover:underline">
      {label}
    </a>
  ) : (
    label
  )
  return (
    <>
      {body}
      {t.kind === 'comment' && t.title && <span className="font-normal text-navy-2">（在《{t.title}》下面）</span>}
      {t.kind === 'post' && t.author && a.action !== 'publish' && <span className="font-normal text-navy-2"> · {t.author}</span>}
    </>
  )
}

/** 一条操作记录。`accountName` 不传就不显示是哪个账号（授权面板里本来就只有一个账号）。 */
export function ActivityRow({ activity: a, accountName, onShot }: { activity: Activity; accountName?: string; onShot: (a: Activity) => void }) {
  const Icon = ACTION_ICONS[a.action]
  const quiet = a.state === 'skipped' || a.state === 'failed'
  return (
    <li className="flex gap-3 py-3.5">
      <span className={cn('mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl', quiet ? 'bg-ground-2 text-navy-3' : 'bg-brand-tint text-brand')} aria-hidden>
        <Icon className="h-[18px] w-[18px]" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
          <p className="min-w-0 flex-1 basis-[12em] text-[14px] font-medium leading-[22px] text-navy [overflow-wrap:anywhere]">
            {verbOf(a)} <TargetText a={a} />
          </p>
          <Pill tone={STATE_TONE[a.state]}>{ACTIVITY_STATE_NAMES[a.state]}</Pill>
        </div>
        <p className="num mt-0.5 text-[13px] leading-5 text-navy-3">
          {timeShort(a.created_at)}
          {accountName ? ` · ${accountName}` : ''}
        </p>
        {a.reason && (
          <p className="mt-1 text-[13px] leading-5 text-navy-2">
            <span className="text-navy-3">为什么：</span>
            {a.reason}
          </p>
        )}
        {a.text && <p className="mt-2 whitespace-pre-wrap rounded-xl bg-ground px-3 py-2 text-[14px] leading-[22px] text-navy [overflow-wrap:anywhere]">{a.text}</p>}
        {a.error && <p className={cn('mt-1 text-[13px] leading-5', a.state === 'failed' ? 'text-danger-deep' : a.state === 'uncertain' ? 'text-sun-deep' : 'text-navy-2')}>{friendlyError(null, a.error)}</p>}
        {(a.artifact_id || a.state === 'pending_review') && (
          <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1">
            {a.artifact_id && (
              <button type="button" onClick={() => onShot(a)} className="hit inline-flex cursor-pointer items-center gap-1 text-[13px] font-medium text-brand hover:text-brand-deep">
                <ImageIcon className="h-3.5 w-3.5" aria-hidden />
                看留证截图
              </button>
            )}
            {a.state === 'pending_review' && (
              <Link to="/leads?tab=drafts" className="hit inline-flex items-center text-[13px] font-medium text-brand hover:text-brand-deep">
                去确认
              </Link>
            )}
          </div>
        )}
      </div>
    </li>
  )
}

/**
 * 一次浏览：默认收起，只有一行小结；展开看这次看了多少条、点了几个赞、收藏了什么、停了多久。
 * 展开时才去取这次浏览里做过的动作（同一个账号同一天的活动里挑 session_id 对得上的）。
 */
export function SessionRow({ session: s, accountName, onShot }: { session: BrowseSession; accountName?: string; onShot: (a: Activity) => void }) {
  const [open, setOpen] = useState(false)
  const live = !s.ended_at
  const actsQ = useActivities({ account_id: s.account_id, day: dayKeyOf(s.started_at), size: 100 }, open, live ? 5_000 : 60_000)
  const acts = (actsQ.data?.items ?? []).filter((a) => a.session_id === s.id)
  const did = [s.liked && `点赞 ${s.liked} 个`, s.favorited && `收藏 ${s.favorited} 条`, s.followed && `关注 ${s.followed} 个`, s.commented && `评论 ${s.commented} 条`].filter(Boolean)
  const stats: [string, string][] = [
    ['停了多久', live ? `${s.minutes} 分钟，还在看` : `${s.minutes} 分钟`],
    ['看了', `${s.viewed} 条`],
    ['点赞', `${s.liked} 个`],
    ['收藏', `${s.favorited} 条`],
    ['关注', `${s.followed} 个`],
    ['评论', `${s.commented} 条`],
  ]
  return (
    <li className="py-1.5">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="-mx-2 flex w-[calc(100%+16px)] cursor-pointer items-start gap-3 rounded-xl px-2 py-2 text-left hover:bg-ground"
      >
        <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-ground-2 text-navy-2" aria-hidden>
          <Eye className="h-[18px] w-[18px]" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[14px] font-medium leading-[22px] text-navy">
            {live ? '正在浏览' : `浏览了 ${s.minutes} 分钟`}
            {live && <Pill tone="accent">进行中</Pill>}
          </span>
          <span className="num mt-0.5 block text-[13px] leading-5 text-navy-3">
            {timeShort(s.started_at)}
            {s.ended_at ? `–${timeShort(s.ended_at)}` : ''}
            {accountName ? ` · ${accountName}` : ''} · 看了 {s.viewed} 条{did.length ? `，${did.join('，')}` : '，只看没动'}
          </span>
        </span>
        <ChevronDown className={cn('mt-2 h-4 w-4 shrink-0 text-navy-3 transition-transform', open && 'rotate-180')} aria-hidden />
      </button>
      {open && (
        <div className="mb-2 mt-1 rounded-xl bg-ground p-4 sm:ml-12">
          <dl className="grid grid-cols-3 gap-x-4 gap-y-3 sm:grid-cols-6">
            {stats.map(([k, v]) => (
              <div key={k} className="min-w-0">
                <dt className="text-[12px] leading-[18px] text-navy-3">{k}</dt>
                <dd className="num mt-0.5 text-[14px] font-medium leading-[22px] text-navy">{v}</dd>
              </div>
            ))}
          </dl>
          {s.summary && <p className="mt-3 text-[13px] leading-5 text-navy-2">{s.summary}。</p>}
          {actsQ.isLoading ? (
            <Skeleton className="mt-3 h-10 w-full rounded-xl" />
          ) : acts.length > 0 ? (
            <>
              <p className="mt-3 text-[13px] font-medium leading-5 text-navy">这次做过的</p>
              <ul className="divide-y divide-mist">
                {acts.map((a) => (
                  <ActivityRow key={a.id} activity={a} onShot={onShot} />
                ))}
              </ul>
            </>
          ) : (
            <p className="mt-3 text-[13px] leading-5 text-navy-3">这次只是看了看，没有点赞、收藏、关注或评论。</p>
          )}
        </div>
      )}
    </li>
  )
}

/**
 * 留证截图。用 fetch 取成图片再显示，不直接把接口地址塞给 <img>：
 * 演示模式里这类图由演示接口现画，只有走 fetch 才能被接到；真实环境两种方式都行。
 */
export function ShotSheet({ activity, onClose }: { activity: Activity | null; onClose: () => void }) {
  const id = activity?.artifact_id ?? null
  const [src, setSrc] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    setSrc(null)
    setFailed(false)
    if (!id) return
    let alive = true
    let url = ''
    fetch(artifactUrl(id))
      .then((res) => {
        if (!res.ok) throw new Error(String(res.status))
        return res.blob()
      })
      .then((blob) => {
        if (!alive) return
        url = URL.createObjectURL(blob)
        setSrc(url)
      })
      .catch(() => {
        if (alive) setFailed(true)
      })
    return () => {
      alive = false
      if (url) URL.revokeObjectURL(url)
    }
  }, [id])
  return (
    <Sheet
      open={activity !== null}
      onOpenChange={(v) => {
        if (!v) onClose()
      }}
      title="留证截图"
      description={IS_DEMO ? '演示模式下是一张示意图，不是真实截图，也没有真的在你的账号上操作。' : '脉客助手做完这一步时截的图。'}
    >
      <div className="flex min-h-[240px] items-center justify-center rounded-xl bg-ground p-3">
        {failed ? (
          <p className="text-[14px] leading-[22px] text-navy-2">截图没取到，可能已经过了保存期限。</p>
        ) : src ? (
          <figure>
            <img src={src} alt={IS_DEMO ? '演示示意图' : '留证截图'} className="block max-h-[58dvh] w-auto max-w-full rounded-lg" />
            {IS_DEMO && (
              <figcaption className="mt-2 flex justify-center">
                <Pill>演示</Pill>
              </figcaption>
            )}
          </figure>
        ) : (
          <Skeleton className="h-[320px] w-[220px] rounded-lg" />
        )}
      </div>
    </Sheet>
  )
}
