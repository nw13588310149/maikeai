/**
 * 等你拍板：最多 3 条待确认的内容，可以直接预览和通过；后面跟别的要商家动手的事，各一行。
 * 整块是「轮到你」的橙色语义，橙色只落在数字角标和小标签上，按钮不用橙色、也不用主按钮
 * （这一屏的主按钮在最上面的「今天这一件事」里）。
 */

import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowRight, Check } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import PublishSheet from '@/components/content/PublishSheet'
import { ContentCover } from '@/components/studio/bits'
import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button, LinkButton } from '@/components/ui/button'
import { toast } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { whenLabel } from '@/lib/calendar'
import { platformName } from '@/lib/labels'
import { showApiError, usePendingReviewCount } from '@/lib/queries'
import { FORMAT_NAMES, type Content, type RoleKey } from '@/lib/studio'
import { studioKeys, useChecklist, useContentCounts, useContents, useTeam } from '@/lib/studioQueries'

import { BlockError, CardHead, TEXT_LINK } from './parts'

interface ExtraRow {
  key: string
  avatar?: RoleKey
  title: string
  note: string
  to: string
  label: string
}

/** 通过一条之后，哪些查询要跟着刷新：列表、各处的数字、团队状态、清单、战报 */
const AFTER_APPROVE = ['contents', 'content-counts', 'publications', 'team', 'checklist', 'report', 'topics']

export function PendingCard({ onPreview, className }: { onPreview: (id: number) => void; className?: string }) {
  const qc = useQueryClient()
  const { data, isLoading, error, refetch } = useContents({ stage: 'review', size: 3 })
  const { data: counts } = useContentCounts()
  const { data: replies = 0 } = usePendingReviewCount()
  const { data: team } = useTeam()
  const { data: checklist } = useChecklist()
  const [busyId, setBusyId] = useState<number | null>(null)
  // 打开发布面板的那一条：自己选账号，现在发或者定个时间
  const [publishing, setPublishing] = useState<Content | null>(null)

  const drafts = data?.items ?? []
  const reviewTotal = counts?.review ?? data?.total ?? 0
  const problem = counts?.problem ?? 0
  const total = reviewTotal + problem + replies
  // 没有可用的发布账号时，通过了也只是先放着，在列表上面说一句（不在每一行重复）
  const canPublish = checklist?.steps.find((s) => s.key === 'account')?.done ?? !team?.roles.some((r) => r.key === 'publisher' && r.state === 'blocked')
  // 启动清单当前那一步已经给了入口的去处，这里不重复列
  const nextStep = checklist && checklist.done < checklist.total ? checklist.steps.find((s) => !s.done) : undefined

  const extras: ExtraRow[] = []
  if (problem > 0) extras.push({ key: 'problem', title: `${problem} 条内容没发出去`, note: '没做成或没发成，要你看一下原因', to: '/content?stage=problem', label: '去处理' })
  if (replies > 0) extras.push({ key: 'replies', avatar: 'engager', title: `获客起草了 ${replies} 条回复`, note: '发不发由你定', to: '/leads?tab=drafts', label: '去确认' })
  const seen = new Set<string>(nextStep?.cta_path ? [nextStep.cta_path] : [])
  for (const r of team?.roles ?? []) {
    if (r.state !== 'blocked' || !r.blocker || seen.has(r.blocker.cta_path)) continue
    seen.add(r.blocker.cta_path)
    extras.push({ key: `blocker-${r.key}`, avatar: r.key, title: r.blocker.text, note: `${r.name}在等这个条件`, to: r.blocker.cta_path, label: r.blocker.cta_label })
  }

  /** 通过，排到最近的发布时段；没有能用的账号时先放着 */
  const approve = async (c: Content) => {
    setBusyId(c.id)
    try {
      const res = await api.post<Content>(`/contents/${c.id}/approve`, {})
      qc.setQueryData(studioKeys.content(c.id), res)
      for (const key of AFTER_APPROVE) void qc.invalidateQueries({ queryKey: [key] })
      const next = res.publications.find((p) => p.state === 'scheduled' || p.state === 'queued' || p.state === 'publishing')
      if (!next) toast.success('通过了。接上发布账号后会自动排期')
      else toast.success(next.scheduled_at ? `通过了，${whenLabel(next.scheduled_at)} 发到${platformName(next.platform)}` : '通过了')
    } catch (e) {
      showApiError(e)
    } finally {
      setBusyId(null)
    }
  }

  const nothing = !isLoading && !error && !drafts.length && !extras.length

  return (
    <section aria-label="等你拍板" className={`card flex flex-col p-5 lg:p-6 ${className ?? ''}`}>
      <CardHead
        title="等你拍板"
        extra={
          total > 0 && (
            <span
              className="sky-num inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-sun-strong px-1.5 text-[12px] leading-none text-white"
              aria-label={`${total} 件事等你处理`}
            >
              {total > 99 ? '99+' : total}
            </span>
          )
        }
        link={{ to: '/content?stage=review', label: '全部内容' }}
      />

      {!canPublish && drafts.length > 0 && (
        <p className="mt-3 rounded-xl bg-sun-wash px-3.5 py-2.5 text-[13px] leading-5 text-sun-deep">现在没有能用的发布账号。通过的内容会先放着，账号能用了才会发。</p>
      )}

      {nothing ? (
        <p className="mt-3 flex items-center gap-2.5 text-[14px] leading-[22px] text-navy-2">
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-ok-tint text-ok-deep" aria-hidden>
            <Check className="h-3.5 w-3.5" strokeWidth={3} />
          </span>
          没有等你处理的事。团队做好新内容，会先放到这里。
        </p>
      ) : (
        <ul className="mt-1.5 divide-y divide-mist">
          {isLoading &&
            [0, 1].map((i) => (
              <li key={`sk-${i}`} className="flex gap-3 py-3.5" aria-hidden>
                <div className="skeleton h-[72px] w-[54px] shrink-0" />
                <div className="flex-1 space-y-2 pt-1">
                  <div className="skeleton h-4 w-3/4" />
                  <div className="skeleton h-3.5 w-1/2" />
                  <div className="skeleton h-7 w-28 rounded-full" />
                </div>
              </li>
            ))}

          {!!error && !data && (
            <li className="py-3.5">
              <BlockError what="等你拍板的内容" error={error} onRetry={() => void refetch()} />
            </li>
          )}

          {drafts.map((c) => {
            const mustFix = c.check?.hits.some((h) => h.level === 'block') ?? false
            const title = c.title || '未命名'
            const meta = [FORMAT_NAMES[c.format], c.origin === 'gift' ? '见面礼' : '', whenLabel(c.updated_at)].filter(Boolean).join(' · ')
            return (
              <li key={c.id} className="flex gap-3 py-3.5">
                <ContentCover content={c} className="h-[72px] w-[54px] shrink-0 rounded-lg" />
                <div className="min-w-0 flex-1 sm:flex sm:items-center sm:gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[14px] font-semibold leading-[22px] text-navy">{title}</div>
                    <div className="truncate text-[13px] leading-5 text-navy-3">{meta}</div>
                    {mustFix && <span className="pill pill-negative mt-1.5">有必须改的词，先预览再改</span>}
                  </div>
                  <div className="mt-2 flex shrink-0 items-center gap-2 sm:mt-0">
                    <Button size="sm" variant="outline" onClick={() => onPreview(c.id)} aria-label={`预览《${title}》`}>
                      预览
                    </Button>
                    {!mustFix && (
                      <Button
                        size="sm"
                        variant="secondary"
                        loading={busyId === c.id}
                        disabled={busyId !== null && busyId !== c.id}
                        onClick={() => void approve(c)}
                        aria-label={canPublish ? `通过《${title}》，按排期发布` : `先通过《${title}》，接上账号后自动排期`}
                      >
                        {canPublish ? '按排期发' : '先通过'}
                      </Button>
                    )}
                    {/* 没有能用的账号时不给「选账号发」，免得点进去什么都选不了 */}
                    {!mustFix && canPublish && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busyId !== null}
                        onClick={() => setPublishing(c)}
                        aria-label={`通过《${title}》，自己选账号和时间发`}
                        title="自己选发到哪个账号，现在发或者定个时间"
                      >
                        选账号发
                      </Button>
                    )}
                  </div>
                </div>
              </li>
            )
          })}

          {reviewTotal > drafts.length && drafts.length > 0 && (
            <li className="py-3">
              <Link to="/content?stage=review" className={TEXT_LINK}>
                还有 {reviewTotal - drafts.length} 条，去内容页看
                <ArrowRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            </li>
          )}

          {extras.map((row) => (
            <li key={row.key} className="flex items-center gap-3 py-3.5">
              <span className="flex w-[54px] shrink-0 justify-center">
                {row.avatar ? (
                  <RoleAvatar role={row.avatar} size={40} />
                ) : (
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-danger-tint text-danger" aria-hidden>
                    <AlertTriangle className="h-5 w-5" />
                  </span>
                )}
              </span>
              <div className="min-w-0 flex-1">
                <div className="text-[14px] font-semibold leading-[22px] text-navy">{row.title}</div>
                <div className="text-[13px] leading-5 text-navy-3">{row.note}</div>
              </div>
              <LinkButton to={row.to} size="sm" variant="outline">
                {row.label}
              </LinkButton>
            </li>
          ))}
        </ul>
      )}
      {publishing && (
        <PublishSheet
          content={publishing}
          open
          onOpenChange={(v) => !v && setPublishing(null)}
          onDone={(res) => {
            qc.setQueryData(studioKeys.content(res.id), res)
            for (const key of AFTER_APPROVE) void qc.invalidateQueries({ queryKey: [key] })
          }}
        />
      )}
    </section>
  )
}
