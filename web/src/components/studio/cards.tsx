/**
 * 对话里出现的卡片：定位卡、团队、见面礼、修改记录、内容、启动清单、战报。
 * 这些卡片默认是独立的白卡片（直接放在页面底色上）；放进对话或别的卡片里时传 `flat`，
 * 换成细线描边、不带投影，免得卡片套卡片。
 */

import { useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Check, ChevronDown, Undo2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button, LinkButton } from '@/components/ui/button'
import { toast } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { dayFromIso, dayParts, minutesLabel } from '@/lib/calendar'
import { assistantKey } from '@/lib/chat'
import { cn } from '@/lib/cn'
import { platformName } from '@/lib/labels'
import { showApiError } from '@/lib/queries'
import type { BrandCard, ChatCard, Checklist, Content, Profile, Report, Role } from '@/lib/studio'
import { useChecklist, useContent, useReport, useTeam } from '@/lib/studioQueries'
import { GenerationCard } from '@/pages/studio/GenerationCard'

import { ContentTile, Figure, RoleRow, TickBox } from './bits'

const shell = (flat?: boolean) => (flat ? 'card-flat' : 'card')

const TEXT_LINK = 'inline-flex items-center gap-1 text-[13px] font-medium text-brand hover:text-brand-deep'

/** 定位卡里的一行：宽的时候名目在左，窄的时候（对话栏、手机）自动换到上面。 */
function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-0.5 border-b border-mist py-3.5 last:border-b-0">
      <dt className="w-[72px] shrink-0 text-[13px] font-semibold leading-6 text-navy-3">{label}</dt>
      <dd className="min-w-[200px] flex-1 text-[14px] leading-6 text-navy">{children}</dd>
    </div>
  )
}

/**
 * 品牌定位卡：蓝色卡头写着品牌名和一句话定位，下面按「定位、卖给谁、内容方向、语气、开场钩子」排开。
 * 这是用户拿到的第一件属于自己的东西，所以用他自己的品牌名做标题。
 * - `rise`：刚生成出来的那一下升起来（一页只用一处）
 * - `collapsible`：出现在对话记录里时先收着，只露卡头，点开再看全文
 */
export function BrandCardView({
  profile,
  card,
  footer,
  className,
  flat,
  rise,
  collapsible,
}: {
  profile: Pick<Profile, 'brand_name' | 'industry' | 'platforms' | 'region'>
  card: BrandCard
  footer?: ReactNode
  className?: string
  flat?: boolean
  rise?: boolean
  collapsible?: boolean
}) {
  const [open, setOpen] = useState(!collapsible)
  const today = dayParts()
  const title = profile.brand_name || profile.industry || '我的品牌'
  return (
    <section
      aria-label="品牌定位卡"
      className={cn('overflow-hidden rounded-2xl bg-white', flat ? 'ring-1 ring-mist' : 'shadow-float', rise && 'animate-sky-rise', className)}
    >
      <div className="bg-brand px-5 pb-5 pt-6 text-white sm:px-6">
        <h3 className="sky-display break-words text-[26px] leading-[1.2] sm:text-[30px]">{title}</h3>
        {card.tagline && <p className="mt-1.5 text-[15px] font-medium leading-6">{card.tagline}</p>}
        <p className="mt-3.5 flex items-center gap-2 text-[13px] leading-5">
          <span className="rounded-full bg-white px-2.5 font-semibold leading-[22px] text-brand-ink">品牌定位卡</span>
          <span className="sky-num font-medium">
            {today.year}.{String(today.month).padStart(2, '0')}.{String(today.day).padStart(2, '0')}
          </span>
        </p>
      </div>

      {collapsible && (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className={cn(
            'flex min-h-11 w-full items-center justify-between gap-3 px-5 text-left text-[13px] font-medium text-brand hover:bg-brand-wash sm:px-6 cursor-pointer',
            open && 'border-b border-mist',
          )}
        >
          {open ? '收起定位' : '展开看完整定位'}
          <ChevronDown className={cn('h-4 w-4 transition-transform duration-200', open && 'rotate-180')} aria-hidden />
        </button>
      )}

      {open && (
        <dl className="px-5 py-1 sm:px-6">
          {card.positioning && <Row label="定位">{card.positioning}</Row>}
          {!!card.audience_portrait?.length && (
            <Row label="卖给谁">
              <ul className="space-y-1">
                {card.audience_portrait.map((line, i) => (
                  <li key={i} className="flex gap-2.5">
                    <span className="mt-[9px] h-1.5 w-1.5 shrink-0 rounded-full bg-brand" aria-hidden />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            </Row>
          )}
          {!!card.pillars?.length && (
            <Row label="内容方向">
              <ul className="space-y-2.5">
                {card.pillars.map((p) => (
                  <li key={p.name}>
                    <div className="font-semibold">{p.name}</div>
                    {p.why && <div className="text-navy-2">{p.why}</div>}
                    {!!p.examples?.length && <div className="text-[13px] leading-[22px] text-navy-2">比如：{p.examples.join('；')}</div>}
                  </li>
                ))}
              </ul>
            </Row>
          )}
          {!!card.tone_words?.length && (
            <Row label="语气">
              <span className="flex flex-wrap gap-1.5">
                {card.tone_words.map((w) => (
                  <span key={w} className="rounded-full bg-brand-wash px-3 text-[13px] font-medium leading-7 text-brand-ink">
                    {w}
                  </span>
                ))}
              </span>
            </Row>
          )}
          {!!card.hooks?.length && (
            <Row label="开场钩子">
              <ul className="space-y-1">
                {card.hooks.map((h, i) => (
                  <li key={i}>「{h}」</li>
                ))}
              </ul>
            </Row>
          )}
          {!!profile.platforms?.length && (
            <Row label="主阵地">
              {profile.platforms.map((p) => platformName(p)).join('、')}
              {profile.region ? ` · ${profile.region}` : ''}
            </Row>
          )}
        </dl>
      )}
      {footer && <div className="bg-brand-wash px-5 py-4 sm:px-6">{footer}</div>}
    </section>
  )
}

/** 团队卡：五个岗位此刻的状态。 */
export function TeamView({ roles, className, flat }: { roles: Role[]; className?: string; flat?: boolean }) {
  return (
    <section aria-label="团队" className={cn(shell(flat), 'px-4 py-1 sm:px-5', className)}>
      <div className="divide-y divide-mist">
        {roles.map((r) => (
          <RoleRow key={r.key} role={r} dense />
        ))}
      </div>
    </section>
  )
}

function TeamCard() {
  const { data } = useTeam()
  if (!data?.roles?.length) return null
  return (
    <div className="max-w-[560px]">
      <TeamView roles={data.roles} flat />
      <Link to="/team" className={cn(TEXT_LINK, 'mt-2.5')}>
        看看每个岗位怎么干活
        <ArrowRight className="h-3.5 w-3.5" aria-hidden />
      </Link>
    </div>
  )
}

function GiftItem({ id, arrival }: { id: number; arrival?: Content }) {
  const { data } = useContent(id)
  const content = data || arrival
  if (!content) return <div className="skeleton aspect-[3/4] rounded-xl" aria-hidden />
  return <ContentTile content={content} to={`/content?id=${content.id}`} />
}

/** 见面礼：三条成品图文和一周选题。内容还在配图时显示真实的制作进度。 */
function GiftCard({ ids, topicCount, arrivals }: { ids: number[]; topicCount: number; arrivals: Content[] }) {
  if (!ids.length) return null
  return (
    <section aria-label="见面礼" className="card-flat max-w-[640px] p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h3 className="text-[15px] font-bold leading-6 text-navy">见面礼：{ids.length} 条可以直接发的图文</h3>
        {topicCount > 0 && (
          <Link to="/content?view=plan" className={TEXT_LINK}>
            另有本周 {topicCount} 个选题
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        )}
      </div>
      <div className="-mx-1.5 mt-2 grid grid-cols-3 gap-1 sm:gap-2">
        {ids.map((id) => (
          <GiftItem key={id} id={id} arrival={arrivals.find((c) => c.id === id)} />
        ))}
      </div>
      <p className="mt-3 text-[13px] leading-5 text-navy-2">每一条都可以点进去改一句话、换图，改到满意再发。</p>
    </section>
  )
}

/**
 * 修改记录：对话改了团队的配置。写清改了什么，旁边就是撤销。
 * 撤销只能撤最近的一次修改，所以只有「这张卡片就是最新一版」时才给按钮；
 * 之后又改过的，按钮换成去修改记录的入口，免得点了撤掉的是别的改动。
 */
function ChangeCard({ card }: { card: Extract<ChatCard, { type: 'change' }> }) {
  const qc = useQueryClient()
  const { data: team } = useTeam()
  const [busy, setBusy] = useState(false)
  const [undone, setUndone] = useState(false)
  const superseded = card.revision !== null && team != null && team.revision > card.revision

  const undo = async () => {
    setBusy(true)
    try {
      await api.post('/workflow/undo')
      setUndone(true)
      toast.success('已撤销，团队按原来的方式干活')
      for (const key of ['team', 'workflow', 'checklist', 'topics']) void qc.invalidateQueries({ queryKey: [key] })
      void qc.invalidateQueries({ queryKey: assistantKey })
    } catch (e) {
      showApiError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="修改记录" className="card-flat max-w-[560px]">
      {card.revision !== null && card.summary && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
          <div className="min-w-[160px] flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="tech-mono">第 {card.revision} 版</span>
              {undone && <span className="pill">已撤销</span>}
            </div>
            <p className={cn('mt-0.5 text-[14px] font-semibold leading-[22px] text-navy', undone && 'font-normal text-navy-3 line-through')}>{card.summary}</p>
          </div>
          {undone ? null : superseded ? (
            <Link to="/team?view=history" className={TEXT_LINK} title="之后又有新的改动，撤销只能撤最近的一次">
              之后又改过，看修改记录
              <ArrowRight className="h-3.5 w-3.5" aria-hidden />
            </Link>
          ) : (
            <Button variant="outline" size="sm" loading={busy} icon={<Undo2 className="h-3.5 w-3.5" />} onClick={() => void undo()}>
              撤销
            </Button>
          )}
        </div>
      )}
      {!!card.rejected?.length && (
        <div className={cn('px-4 py-3 text-[13px] leading-5 text-navy-2', card.revision !== null && 'mx-px border-t border-mist')}>
          <div className="font-medium text-navy">没改成的</div>
          <ul className="mt-0.5">
            {card.rejected.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

function ContentCard({ id }: { id: number }) {
  const { data } = useContent(id)
  if (!data) return null
  return (
    <div className="w-[168px]">
      <ContentTile content={data} to={`/content?id=${data.id}`} />
    </div>
  )
}

/**
 * 启动清单：五步里前两步（定位、搭团队）在搭建完成时就已经打勾，从「已完成两步」开始。
 * 只有当前这一步有按钮。`quiet`：这一屏的主按钮已经在别处时，这里的按钮降成浅蓝的次要样式。
 */
export function ChecklistView({
  checklist,
  className,
  flat,
  quiet,
}: {
  checklist: Checklist
  className?: string
  flat?: boolean
  quiet?: boolean
}) {
  const nextIndex = checklist.steps.findIndex((s) => !s.done)
  return (
    <section aria-label="启动清单" className={cn(shell(flat), 'p-4 sm:p-5', className)}>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h3 className="text-[16px] font-bold leading-6 text-navy">发出第一条内容</h3>
        <span className="text-[13px] leading-5 text-navy-2">
          已完成 <span className="sky-num text-[15px] text-navy">{checklist.done}</span> / {checklist.total}
        </span>
      </div>
      <ol className="-mx-2 mt-3 space-y-0.5">
        {checklist.steps.map((step, i) => {
          const isNext = i === nextIndex
          return (
            <li key={step.key} className={cn('flex min-h-11 items-center gap-3 rounded-xl px-2 py-2', isNext && 'bg-brand-wash')}>
              {step.done ? (
                <TickBox done className="h-6 w-6" />
              ) : (
                <span
                  aria-hidden
                  className={cn(
                    'sky-num flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[12px] leading-none',
                    isNext ? 'bg-brand text-white' : 'bg-ground-2 text-navy-3',
                  )}
                >
                  {i + 1}
                </span>
              )}
              <span className={cn('min-w-0 flex-1 text-[14px] leading-[22px]', isNext ? 'font-semibold text-navy' : 'text-navy-2')}>
                {step.label}
                {step.done && <span className="sr-only">，已完成</span>}
              </span>
              {isNext && step.cta_path && (
                <LinkButton to={step.cta_path} size="sm" variant={quiet ? 'secondary' : 'primary'}>
                  {step.cta_label || '去完成'}
                </LinkButton>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}

function ChecklistCard() {
  const { data } = useChecklist()
  if (!data || data.done >= data.total) return null
  return <ChecklistView checklist={data} flat quiet className="max-w-[560px]" />
}

/** 战报：一天的真实数字，折算工时的口径可以点开看。 */
export function ReportView({ report, className, flat }: { report: Report; className?: string; flat?: boolean }) {
  const day = dayFromIso(report.day)
  const empty = !report.produced && !report.published && !report.replies && !report.leads
  return (
    <section aria-label={`${report.day} 战报`} className={cn(shell(flat), 'p-4 sm:p-5', className)}>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-[16px] font-bold leading-6 text-navy">
          {day.month}月{day.day}日战报
        </h3>
        <span className="text-[13px] leading-5 text-navy-3">{day.weekdayName}</span>
      </div>
      {empty ? (
        <p className="mt-3 rounded-xl bg-ground px-4 py-3.5 text-[14px] leading-[22px] text-navy-2">这一天团队还没有产出。</p>
      ) : (
        <>
          <div className="mt-3 grid grid-cols-4 gap-2 rounded-xl bg-brand-wash px-3 py-4 sm:gap-3 sm:px-4">
            <Figure value={report.produced} label="做好内容" size="sm" />
            <Figure value={report.published} label="发出去" size="sm" />
            <Figure value={report.replies} label="回复评论" size="sm" />
            <Figure value={report.qualified} label="意向客户" size="sm" />
          </div>
          {!!report.highlights?.length && (
            <ul className="mt-4 space-y-2">
              {report.highlights.map((h, i) => (
                <li key={i} className="flex gap-2.5 text-[14px] leading-[22px] text-navy">
                  <span className="mt-[3px] flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-brand-tint text-brand" aria-hidden>
                    <Check className="h-2.5 w-2.5" strokeWidth={3.5} />
                  </span>
                  <span className="min-w-0">{h}</span>
                </li>
              ))}
            </ul>
          )}
          <details className="group mt-4 rounded-xl bg-ground px-4 py-3 text-[14px] leading-[22px]">
            <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-lg text-navy [&::-webkit-details-marker]:hidden">
              <span>
                这些事自己做，大约要 <span className="font-semibold">{minutesLabel(report.saved_minutes)}</span>
              </span>
              <span className="inline-flex items-center gap-0.5 text-[13px] font-medium text-brand">
                怎么算的
                <ChevronDown className="h-4 w-4 transition-transform duration-200 group-open:rotate-180" aria-hidden />
              </span>
            </summary>
            <table className="mt-3 w-full text-[13px] leading-5 text-navy-2">
              <tbody>
                {report.basis
                  .filter((b) => b.count > 0)
                  .map((b) => (
                    <tr key={b.key}>
                      <td className="py-1">{b.label}</td>
                      <td className="py-1 text-right num">
                        {b.count} × {b.minutes_each} 分钟
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
            <p className="mt-2 text-[12px] leading-5 text-navy-3">每项的分钟数是按人工操作估的，只用来换算，不代表实际效果。</p>
          </details>
        </>
      )}
    </section>
  )
}

function ReportCard({ day }: { day: string }) {
  const { data } = useReport(day)
  if (!data) return null
  return <ReportView report={data} flat className="max-w-[560px]" />
}

/**
 * 把消息里的卡片渲染出来。定位卡的数据在会话状态里，其余的各自去取。
 * 对话里的卡片都用描边样式。`brandCollapsible`：定位卡只露卡头，点开再看全文（用在对话记录里）。
 */
export function renderChatCard(
  card: ChatCard,
  ctx: {
    profile: Profile | null
    arrivals: Content[]
    brandFooter?: ReactNode
    isLastBrandCard?: boolean
    brandCollapsible?: boolean
  },
): ReactNode {
  switch (card.type) {
    case 'brand_card':
      if (!ctx.profile?.card) return null
      return (
        <BrandCardView
          profile={ctx.profile}
          card={ctx.profile.card}
          footer={ctx.isLastBrandCard ? ctx.brandFooter : undefined}
          collapsible={ctx.brandCollapsible}
          flat
          className="max-w-[640px]"
        />
      )
    case 'team':
      return <TeamCard />
    case 'gift':
      return <GiftCard ids={card.content_ids} topicCount={card.topic_count} arrivals={ctx.arrivals} />
    case 'change':
      return <ChangeCard card={card} />
    case 'content':
      return <ContentCard id={card.content_id} />
    case 'checklist':
      return <ChecklistCard />
    case 'report':
      return <ReportCard day={card.day} />
    case 'generation':
      return <GenerationCard generationId={card.generation_id} />
    default:
      return null
  }
}
