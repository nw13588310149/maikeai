import * as Popover from '@radix-ui/react-popover'
import {
  ArrowDownUp,
  Ban,
  Check,
  CheckCircle2,
  ChevronDown,
  CircleHelp,
  Clock,
  ExternalLink,
  EyeOff,
  PenLine,
  RotateCcw,
  Search,
  Users,
  X,
  XCircle,
} from 'lucide-react'
import { useEffect, useState, type ComponentType, type ReactElement, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button, LinkButton } from '@/components/ui/button'
import { Avatar, Pill } from '@/components/ui/data'
import { ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { Checkbox, Input, NativeSelect } from '@/components/ui/form'
import { Drawer, useConfirm } from '@/components/ui/overlay'
import { api, mediaUrl } from '@/lib/api'
import { cn } from '@/lib/cn'
import { formatCount, relative } from '@/lib/format'
import { platformName } from '@/lib/labels'
import { PROVINCE_FILTERS } from '@/lib/province'
import { keys, useCampaigns, useLeadDetail, useLeadPipeline, useLeads, useMutateAction } from '@/lib/queries'
import type { ActionState, BatchResult, Lead, LeadDetail, LeadPipeline, OutreachAction } from '@/lib/types'

import {
  BarButton,
  BatchBar,
  DRAFTS_PATH,
  EmptyBlock,
  ENGAGER_PATH,
  FilterChips,
  IntentMeter,
  IntentPill,
  MISSING_RECORD,
  NURTURE_FILTERS,
  displayDate,
  humanHint,
  humanInterventionMeta,
  kindNoun,
  leadSourceText,
  leadStatus,
  nurtureMeta,
  sendState,
} from './bits'
import { panelParams } from './tab'
import { cleanDateInput, isTimeRangePreset, resolveDateRange, TIME_RANGE_OPTIONS, type TimeRangePreset } from '@/lib/timeRange'

const STATUS_FILTERS: { value: string; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'qualified', label: '新发现' },
  { value: 'drafted', label: '等你确认' },
  { value: 'queued', label: '等着发' },
  { value: 'contacted', label: '已回复' },
  { value: 'replied', label: '对方回话了' },
  { value: 'won', label: '已成交' },
  { value: 'unqualified', label: '意向不高' },
  { value: 'ignored', label: '已忽略' },
  { value: 'lost', label: '没戏了' },
]

type LeadOp = 'ignore' | 'restore' | 'draft' | 'blacklist' | 'won' | 'lost'

const OP_NAME: Record<LeadOp, string> = { draft: '起草回复', ignore: '忽略', restore: '恢复', won: '标成成交', lost: '标成没戏', blacklist: '拉黑' }

const OP_DONE: Record<LeadOp, (n: number) => string> = {
  draft: (n) => `给 ${n} 位起草了回复，在「等你确认」里看`,
  ignore: (n) => `已忽略 ${n} 位`,
  restore: (n) => `已恢复 ${n} 位`,
  won: (n) => `已把 ${n} 位标成成交`,
  lost: (n) => `已把 ${n} 位标成没戏`,
  blacklist: (n) => `已拉黑 ${n} 位，以后找客户会跳过`,
}

interface MenuItem {
  key: string
  label: string
  icon: ComponentType<{ className?: string }>
  onSelect: () => void
  danger?: boolean
}

/** 小菜单：批量条的「更多」、抽屉里的「标记」 */
function Menu({ trigger, items, label, align = 'start' }: { trigger: ReactElement; items: MenuItem[]; label: string; align?: 'start' | 'end' }) {
  const [open, setOpen] = useState(false)
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>{trigger}</Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          side="top"
          align={align}
          sideOffset={8}
          collisionPadding={8}
          role="menu"
          aria-label={label}
          className="z-modal w-[176px] animate-fade-in rounded-2xl bg-white p-1.5 shadow-pop"
        >
          {items.map((it) => (
            <button
              key={it.key}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false)
                it.onSelect()
              }}
              className={cn(
                'flex h-10 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[14px] hover:bg-ground cursor-pointer',
                it.danger ? 'text-danger-deep' : 'text-navy',
              )}
            >
              <it.icon className={cn('h-4 w-4 shrink-0', it.danger ? 'text-danger' : 'text-navy-3')} aria-hidden />
              <span>{it.label}</span>
            </button>
          ))}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

function ListSkeleton() {
  return (
    <ul className="divide-y divide-mist px-4 lg:px-6" aria-hidden>
      {Array.from({ length: 5 }).map((_, i) => (
        <li key={i} className="flex items-center gap-3 py-4">
          <Skeleton className="h-9 w-9 shrink-0 rounded-full" />
          <div className="min-w-0 flex-1 space-y-2">
            <Skeleton className="h-3.5 w-28" />
            <Skeleton className="h-3.5 w-full max-w-[520px]" />
          </div>
          <Skeleton className="hidden h-6 w-20 rounded-full sm:block" />
        </li>
      ))}
    </ul>
  )
}

/** 这位客人是在哪条内容下面出现的 */
function sourceLine(lead: Lead): string {
  return leadSourceText(lead.source, lead.item?.title)
}

/** 评论里命中的筛选词，写成一句；没有就是空 */
function matchedLine(lead: Lead): string {
  return lead.matched && lead.matched.length ? `提到：${lead.matched.slice(0, 4).join('、')}` : ''
}

/**
 * 找客户到互动这一圈的几个数（契约第 30.2 节）：获客号留下的评论 → 筛出的潜在客户 → 养号互动到哪一步。
 * 后四格能点，点了就按那一步筛下面的名单，再点一次取消。
 */
function PipelineStrip({ data, value, onPick }: { data: LeadPipeline; value: string; onPick: (v: string) => void }) {
  const cells: { key: string; label: string; count: number; filter?: string }[] = [
    { key: 'found', label: '留下的评论', count: data.found },
    { key: 'prospects', label: '潜在客户', count: data.prospects },
    { key: 'waiting', label: '还没互动', count: data.waiting, filter: 'waiting' },
    { key: 'doing', label: '正在互动', count: data.visiting + data.engaging, filter: 'visiting,engaging' },
    { key: 'done', label: '互动过了', count: data.done, filter: 'done' },
    { key: 'skipped', label: '没去成', count: data.skipped, filter: 'skipped' },
  ]
  return (
    <div className="card mb-5 p-4 lg:px-6 lg:py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 className="text-[15px] font-bold leading-6 text-navy">从找到人到互动</h2>
        <LinkButton to={ENGAGER_PATH} variant="ghost" size="sm" className="-mr-2">
          调整干法
        </LinkButton>
      </div>
      <p className="mt-0.5 text-[13px] leading-5 text-navy-2">获客号先看对标账号，看完再按对你生意的了解到全网搜，从评论里挑出潜在客户。养号再去他们的主页点赞、评论。</p>
      <dl className="mt-3 grid grid-cols-3 gap-2 lg:grid-cols-6">
        {cells.map((c) => {
          const active = !!c.filter && value === c.filter
          const body = (
            <>
              <dt className={cn('text-[12px] leading-[18px]', active ? 'font-semibold text-brand-deep' : 'text-navy-3')}>{c.label}</dt>
              <dd className={cn('sky-num mt-1 text-[20px] leading-none', active ? 'text-brand-deep' : 'text-navy')}>{formatCount(c.count)}</dd>
            </>
          )
          return c.filter ? (
            <button
              key={c.key}
              type="button"
              aria-pressed={active}
              title={active ? '再点一次取消筛选' : `只看「${c.label}」的`}
              onClick={() => onPick(active ? '' : c.filter!)}
              className={cn('pressable rounded-xl px-3 py-2.5 text-left cursor-pointer', active ? 'bg-brand-tint' : 'bg-ground hover:bg-ground-2')}
            >
              {body}
            </button>
          ) : (
            <div key={c.key} className="rounded-xl bg-ground px-3 py-2.5">
              {body}
            </div>
          )
        })}
      </dl>
    </div>
  )
}

function latestActionState(lead: LeadDetail): OutreachAction['state'] | null {
  return lead.actions.length > 0 ? lead.actions[lead.actions.length - 1].state : lead.action?.state ?? null
}

/** 意向客户：团队在评论区找到的人，按意向分排。 */
export default function LeadsPanel() {
  const [params, setParams] = useSearchParams()
  const [campaignId, setCampaignId] = useState<number | ''>(() => {
    const v = Number(params.get('campaign_id'))
    return Number.isFinite(v) && v > 0 ? v : ''
  })
  const [platform, setPlatform] = useState(() => params.get('platform') || '')
  const [status, setStatus] = useState(() => params.get('status') || '')
  const [minScore, setMinScore] = useState<number | ''>(() => {
    const v = Number(params.get('min_score'))
    return Number.isFinite(v) && v > 0 ? v : ''
  })
  const [searchInput, setSearchInput] = useState(() => params.get('q') || '')
  const [q, setQ] = useState(() => params.get('q') || '')
  const [sort, setSort] = useState<'score' | 'time'>(() => (params.get('sort') === 'time' ? 'time' : 'score'))
  const [nurture, setNurture] = useState(() => {
    const v = params.get('nurture') || ''
    return NURTURE_FILTERS.some((f) => f.value === v) ? v : ''
  })
  const [province, setProvince] = useState(() => {
    const v = params.get('province') || ''
    return PROVINCE_FILTERS.some((f) => f.value === v) ? v : ''
  })
  // 省份、平台、意向分、互动进度收在「更多筛选」里；进页面时已经选了其中某项就默认展开
  const moreCount = [province, platform, minScore === '' ? '' : String(minScore), nurture].filter(Boolean).length
  const [showMore, setShowMore] = useState(moreCount > 0)
  const [timeRange, setTimeRange] = useState<TimeRangePreset>(() => {
    const v = params.get('time') || ''
    if (isTimeRangePreset(v)) return v
    if (cleanDateInput(params.get('from')) || cleanDateInput(params.get('to'))) return 'custom'
    return ''
  })
  const [dateFrom, setDateFrom] = useState(() => cleanDateInput(params.get('from')))
  const [dateTo, setDateTo] = useState(() => cleanDateInput(params.get('to')))
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<number[]>([])
  const [activeLeadId, setActiveLeadId] = useState<number | null>(null)
  const confirm = useConfirm()

  const size = 20
  const campaignsQ = useCampaigns()
  const campaigns = campaignsQ.data ?? []
  const pipelineQ = useLeadPipeline()
  const resolvedDates = resolveDateRange(timeRange, dateFrom, dateTo)
  const leadsQ = useLeads({
    nurture_state: nurture || undefined,
    campaign_id: campaignId,
    platform: platform || undefined,
    status: status || undefined,
    min_score: minScore,
    q: q || undefined,
    province: province || undefined,
    time_range: timeRange || undefined,
    date_from: resolvedDates.date_from,
    date_to: resolvedDates.date_to,
    sort,
    page,
    size,
  })

  useEffect(() => {
    setParams(
      (prev) =>
        panelParams(prev, {
          campaign_id: campaignId || null,
          platform,
          status,
          min_score: minScore || null,
          q,
          sort: sort !== 'score' ? sort : null,
          nurture: nurture || null,
          province: province || null,
          time: timeRange || null,
          from: timeRange === 'custom' && dateFrom ? dateFrom : null,
          to: timeRange === 'custom' && dateTo ? dateTo : null,
        }),
      { replace: true },
    )
  }, [campaignId, platform, status, minScore, q, sort, nurture, province, timeRange, dateFrom, dateTo, setParams])

  const items = leadsQ.data?.items ?? []
  const total = leadsQ.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / size))
  const filtered = Boolean(campaignId || platform || status || minScore || q || nurture || province || timeRange)

  const invalidateAll = [keys.leads, keys.actions, keys.reviewCount, keys.overview, keys.blacklist]

  const batchMut = useMutateAction<BatchResult, { ids: number[]; op: LeadOp }>(
    (payload) => api.post<BatchResult>('/leads/batch', payload),
    { invalidate: invalidateAll },
  )

  const draftOneMut = useMutateAction(
    (leadId: number) => api.post(`/leads/${leadId}/draft`, {}),
    { invalidate: invalidateAll, success: '回复起草好了，在「等你确认」里看' },
  )

  const renurtureMut = useMutateAction(
    (leadId: number) => api.post(`/leads/${leadId}/nurture`, {}),
    { invalidate: [keys.leads], success: '放回去了，下一轮会换个养号再去一次' },
  )

  /** 返回有没有做成（至少成了一位） */
  const runBatch = async (ids: number[], op: LeadOp): Promise<boolean> => {
    if (!ids.length) return false
    try {
      const res = await batchMut.mutateAsync({ ids, op })
      setSelected((prev) => prev.filter((x) => !ids.includes(x)))
      if (res.failed.length > 0) {
        const why = res.failed[0]?.message
        toast(`${OP_NAME[op]}：${res.ok} 位成了，${res.failed.length} 位没成${why ? `。${why}` : ''}`, res.ok > 0 ? 'info' : 'error')
      } else {
        toast.success(OP_DONE[op](res.ok))
      }
      return res.ok > 0
    } catch {
      // 出错的提示由 useMutateAction 统一给
      return false
    }
  }

  /** 拉黑先问一句，说清楚后果 */
  const askBlacklist = async (ids: number[], name?: string): Promise<boolean> => {
    if (!ids.length) return false
    const yes = await confirm.ask({
      title: name ? `把「${name}」拉进黑名单？` : `把这 ${ids.length} 位拉进黑名单？`,
      body: '拉黑以后，这里会标成「已忽略」，团队以后找客户时直接跳过，不再起草回复。想恢复，到黑名单里把这条规则删掉就行。',
      danger: true,
      confirmText: '拉黑',
    })
    if (!yes) return false
    return runBatch(ids, 'blacklist')
  }

  const clearFilters = () => {
    setCampaignId('')
    setPlatform('')
    setStatus('')
    setMinScore('')
    setSearchInput('')
    setQ('')
    setNurture('')
    setProvince('')
    setTimeRange('')
    setDateFrom('')
    setDateTo('')
    setPage(1)
  }

  const allChecked = items.length > 0 && items.every((it) => selected.includes(it.id))
  const toggleAll = () => {
    if (allChecked) setSelected([])
    else setSelected(items.map((it) => it.id))
  }
  const toggleOne = (id: number) => {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }
  const draftingId = draftOneMut.isPending ? draftOneMut.variables : null

  /** 一行右边的快捷操作：没起草过的可以起草或忽略；草稿等确认的直接带过去 */
  const rowActions = (lead: Lead) =>
    lead.action ? (
      lead.action.state === 'draft' && (
        <Link to={DRAFTS_PATH} className="hit text-[13px] font-medium text-brand hover:text-brand-deep">
          去确认回复
        </Link>
      )
    ) : (
      <>
        <Button
          size="sm"
          variant="outline"
          icon={<PenLine className="h-3.5 w-3.5" />}
          loading={draftingId === lead.id}
          onClick={() => draftOneMut.mutate(lead.id)}
        >
          起草回复
        </Button>
        {lead.status === 'ignored' ? (
          <Button size="sm" variant="ghost" onClick={() => void runBatch([lead.id], 'restore')}>
            恢复
          </Button>
        ) : (
          <Button size="sm" variant="ghost" onClick={() => void runBatch([lead.id], 'ignore')}>
            忽略
          </Button>
        )}
      </>
    )

  const drawer = (
    <LeadDetailDrawer
      leadId={activeLeadId}
      onClose={() => setActiveLeadId(null)}
      drafting={draftingId !== null && draftingId === activeLeadId}
      onDraft={(id) => draftOneMut.mutate(id)}
      onOp={(id, op) => void runBatch([id], op)}
      onBlacklist={async (id, name) => {
        if (await askBlacklist([id], name)) setActiveLeadId(null)
      }}
      renurturing={renurtureMut.isPending}
      onRenurture={(id) => renurtureMut.mutate(id)}
    />
  )

  // 一位客人都还没找到：不摆筛选，直接说下一步
  if (!filtered && !leadsQ.isLoading && !leadsQ.isError && total === 0) {
    return (
      <EmptyBlock
        className="card"
        icon={<Users className="h-6 w-6" />}
        title="还没找到想买的人"
        desc="获客会先看对标账号，看完再按对你生意的了解到全网搜。找到的人放在这里。想让它找得更准，可以改对标账号和关键词。"
        action={<LinkButton to={ENGAGER_PATH}>调整找客户的方式</LinkButton>}
      />
    )
  }

  return (
    <div className={cn(selected.length > 0 && 'pb-14')}>
      {pipelineQ.data && (
        <PipelineStrip
          data={pipelineQ.data}
          value={nurture}
          onPick={(v) => {
            setNurture(v)
            setPage(1)
          }}
        />
      )}
      <section className="card overflow-hidden">
        {/* 搜索和筛选 */}
        <div className="space-y-3.5 p-4 lg:px-6 lg:pt-5">
          <div className="flex flex-wrap items-center gap-2">
            <form
              className="flex min-w-0 basis-full items-center gap-1.5 sm:w-[280px] sm:basis-auto"
              onSubmit={(e) => {
                e.preventDefault()
                setPage(1)
                setQ(searchInput.trim())
              }}
            >
              <Input
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                icon={<Search className="h-4 w-4" />}
                wrapperClassName="min-w-0 flex-1"
                placeholder="搜昵称或评论，回车"
                aria-label="搜客人"
                enterKeyHint="search"
              />
              {q && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setSearchInput('')
                    setQ('')
                    setPage(1)
                  }}
                >
                  清空
                </Button>
              )}
            </form>

            {/* 只有一条获客任务时不需要按任务筛选 */}
            {campaigns.length > 1 && (
              <div className="basis-full sm:w-[168px] sm:basis-auto">
                <NativeSelect
                  aria-label="按任务筛选"
                  value={campaignId}
                  onChange={(v) => {
                    setCampaignId(v ? Number(v) : '')
                    setPage(1)
                  }}
                  options={[{ value: '', label: '全部任务' }, ...campaigns.map((c) => ({ value: c.id, label: c.name }))]}
                />
              </div>
            )}

            <div className="min-w-0 flex-1 sm:w-[144px] sm:flex-none">
              <NativeSelect
                aria-label="按时间筛选"
                value={timeRange}
                onChange={(v) => {
                  const next = isTimeRangePreset(v) ? v : ''
                  setTimeRange(next)
                  if (next !== 'custom') {
                    setDateFrom('')
                    setDateTo('')
                  }
                  setPage(1)
                }}
                options={TIME_RANGE_OPTIONS}
              />
            </div>

            {timeRange === 'custom' && (
              <div className="flex basis-full flex-wrap items-center gap-1.5 sm:basis-auto">
                <input
                  type="date"
                  aria-label="开始日期"
                  value={dateFrom}
                  max={dateTo || undefined}
                  onChange={(e) => {
                    setDateFrom(e.target.value)
                    setPage(1)
                  }}
                  className="h-9 rounded-xl border border-mist bg-white px-2.5 text-[13px] text-navy outline-none focus:border-brand"
                />
                <span className="text-[13px] text-navy-3">至</span>
                <input
                  type="date"
                  aria-label="结束日期"
                  value={dateTo}
                  min={dateFrom || undefined}
                  onChange={(e) => {
                    setDateTo(e.target.value)
                    setPage(1)
                  }}
                  className="h-9 rounded-xl border border-mist bg-white px-2.5 text-[13px] text-navy outline-none focus:border-brand"
                />
              </div>
            )}

            {/* 不常用的四个筛选收在「更多筛选」里：选了其中某项时默认展开，按钮上标出选了几项 */}
            <Button
              size="sm"
              variant={moreCount > 0 ? 'outline' : 'ghost'}
              aria-expanded={showMore}
              onClick={() => setShowMore((v) => !v)}
            >
              {showMore ? '收起筛选' : moreCount > 0 ? `更多筛选（已选 ${moreCount} 项）` : '更多筛选'}
            </Button>

            {showMore && (
              <>
            <div className="min-w-0 flex-1 sm:w-[132px] sm:flex-none">
              <NativeSelect
                aria-label="按省份筛选"
                value={province}
                onChange={(v) => {
                  setProvince(v)
                  setPage(1)
                }}
                options={PROVINCE_FILTERS}
              />
            </div>

            <div className="min-w-0 flex-1 sm:w-[132px] sm:flex-none">
              <NativeSelect
                aria-label="按平台筛选"
                value={platform}
                onChange={(v) => {
                  setPlatform(v)
                  setPage(1)
                }}
                options={[
                  { value: '', label: '全部平台' },
                  { value: 'xhs', label: '小红书' },
                  { value: 'douyin', label: '抖音' },
                ]}
              />
            </div>

            <div className="min-w-0 flex-1 sm:w-[140px] sm:flex-none">
              <NativeSelect
                aria-label="最低意向分"
                value={minScore}
                onChange={(v) => {
                  setMinScore(v ? Number(v) : '')
                  setPage(1)
                }}
                options={[
                  { value: '', label: '不限意向分' },
                  { value: 80, label: '80 分以上' },
                  { value: 60, label: '60 分以上' },
                  { value: 40, label: '40 分以上' },
                ]}
              />
            </div>

            {pipelineQ.data && (
              <div className="min-w-0 flex-1 sm:w-[148px] sm:flex-none">
                <NativeSelect
                  aria-label="按养号互动进度筛选"
                  value={nurture}
                  onChange={(v) => {
                    setNurture(v)
                    setPage(1)
                  }}
                  options={NURTURE_FILTERS}
                />
              </div>
            )}
              </>
            )}

            <Button
              size="sm"
              variant="ghost"
              className="sm:ml-auto"
              icon={<ArrowDownUp className="h-3.5 w-3.5" />}
              aria-label={`现在${sort === 'score' ? '意向高的在前' : '新找到的在前'}，点一下换排序`}
              title="点一下换排序"
              onClick={() => {
                setSort((s) => (s === 'score' ? 'time' : 'score'))
                setPage(1)
              }}
            >
              <span className="hidden sm:inline">{sort === 'score' ? '意向高的在前' : '新找到的在前'}</span>
            </Button>
          </div>

          <FilterChips
            label="按状态筛选"
            value={status}
            onChange={(v) => {
              setStatus(v)
              setPage(1)
            }}
            options={STATUS_FILTERS}
          />
        </div>

        <div className="border-t border-mist">
          {leadsQ.isLoading ? (
            <ListSkeleton />
          ) : leadsQ.isError ? (
            <div className="p-5">
              <ErrorState error={leadsQ.error} onRetry={() => leadsQ.refetch()} />
            </div>
          ) : items.length === 0 ? (
            <EmptyBlock
              compact
              icon={<Search className="h-6 w-6" />}
              title="这个条件下没有客人"
              desc="换个状态，或者把搜索词改短一点再试试。"
              action={
                <Button variant="outline" size="sm" onClick={clearFilters}>
                  清除筛选
                </Button>
              }
            />
          ) : (
            <>
              {/* 宽屏：表格 */}
              <div className="hidden overflow-x-auto px-3 xl:block">
                <table className="mk-table table-fixed">
                  <thead>
                    <tr>
                      <th className="w-11">
                        <Checkbox checked={allChecked} onChange={toggleAll}>
                          <span className="sr-only">全选这一页</span>
                        </Checkbox>
                      </th>
                      <th className="w-[196px]">客人</th>
                      <th>他说了什么</th>
                      <th className="w-[132px]">意向分</th>
                      <th className="w-[124px]">状态</th>
                      <th className="w-[176px]">
                        <span className="sr-only">操作</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((lead) => {
                      const st = leadStatus(lead.status)
                      const human = humanInterventionMeta(lead.status, lead.action?.state)
                      const checked = selected.includes(lead.id)
                      const nur = nurtureMeta(lead.nurture)
                      return (
                        <tr
                          key={lead.id}
                          onClick={() => setActiveLeadId(lead.id)}
                          className={cn('cursor-pointer', checked ? 'bg-brand-wash' : 'hover:bg-ground')}
                        >
                          <td onClick={(e) => e.stopPropagation()}>
                            <Checkbox checked={checked} onChange={() => toggleOne(lead.id)}>
                              <span className="sr-only">选择 {lead.nickname}</span>
                            </Checkbox>
                          </td>
                          <td>
                            <div className="flex items-center gap-2.5 pt-1">
                              <Avatar name={lead.nickname} src={lead.avatar_url} size={36} />
                              <div className="min-w-0">
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation()
                                    setActiveLeadId(lead.id)
                                  }}
                                  className="block max-w-full truncate text-left text-[14px] font-semibold leading-5 text-navy hover:text-brand cursor-pointer"
                                >
                                  {lead.nickname}
                                </button>
                                <div className="truncate text-[12px] leading-[18px] text-navy-3">
                                  {platformName(lead.platform)}
                                  {lead.ip_location ? ` · ${lead.ip_location}` : ''}
                                </div>
                              </div>
                            </div>
                          </td>
                          <td>
                            <p className="line-clamp-2 break-words text-[14px] leading-[22px] text-navy">{lead.content || MISSING_RECORD}</p>
                            <p className="mt-1 line-clamp-1 text-[13px] leading-5 text-navy-2">
                              {lead.score == null && matchedLine(lead) ? matchedLine(lead) : `AI 判断：${lead.reason || MISSING_RECORD}`}
                            </p>
                            <div className="mt-1 flex min-w-0 items-center gap-2 text-[12px] leading-[18px] text-navy-3">
                              <span className="min-w-0 truncate">{sourceLine(lead)}</span>
                              {lead.item?.url && (
                                <a
                                  href={lead.item.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  onClick={(e) => e.stopPropagation()}
                                  className="inline-flex shrink-0 items-center gap-0.5 font-medium text-brand hover:text-brand-deep"
                                >
                                  看原帖
                                  <ExternalLink className="h-3 w-3" aria-hidden />
                                </a>
                              )}
                            </div>
                          </td>
                          <td>
                            <IntentMeter score={lead.score} intent={lead.intent} className="pt-1" />
                          </td>
                          <td>
                            <div className="pt-1">
                              <Pill tone={st.tone}>{st.label}</Pill>
                              <div className="mt-1.5 text-[12px] leading-[18px] text-navy-3 num">{lead.created_at ? relative(lead.created_at) : MISSING_RECORD}</div>
                              {humanHint(human, st.label) && (
                                <div className="mt-0.5 text-[12px] leading-[18px] text-sun-deep">{humanHint(human, st.label)}</div>
                              )}
                              {nur && <div className={cn('mt-0.5 text-[12px] leading-[18px]', nur.tone === 'positive' ? 'text-ok-deep' : nur.tone === 'accent' ? 'text-brand-deep' : 'text-navy-3')}>{nur.label}</div>}
                            </div>
                          </td>
                          <td onClick={(e) => e.stopPropagation()}>
                            <div className="flex flex-wrap items-center justify-end gap-1.5 pt-1">{rowActions(lead)}</div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {/* 窄屏：一行一块 */}
              <ul className="divide-y divide-mist xl:hidden">
                {items.map((lead) => {
                  const st = leadStatus(lead.status)
                  const human = humanInterventionMeta(lead.status, lead.action?.state)
                  const checked = selected.includes(lead.id)
                  const nur = nurtureMeta(lead.nurture)
                  return (
                    <li key={lead.id} className={cn('flex gap-1 px-4 py-4 lg:px-6', checked && 'bg-brand-wash')}>
                      <div className="-mt-1 shrink-0">
                        <Checkbox checked={checked} onChange={() => toggleOne(lead.id)}>
                          <span className="sr-only">选择 {lead.nickname}</span>
                        </Checkbox>
                      </div>
                      <div
                        role="button"
                        tabIndex={0}
                        onClick={() => setActiveLeadId(lead.id)}
                        onKeyDown={(e) => {
                          if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
                            e.preventDefault()
                            setActiveLeadId(lead.id)
                          }
                        }}
                        className="min-w-0 flex-1 cursor-pointer space-y-2.5 rounded-lg"
                      >
                        <div className="flex items-center gap-2.5">
                          <Avatar name={lead.nickname} src={lead.avatar_url} size={36} />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[14px] font-semibold leading-5 text-navy">{lead.nickname}</div>
                            <div className="truncate text-[12px] leading-[18px] text-navy-3 num">
                              {platformName(lead.platform)} · {lead.created_at ? relative(lead.created_at) : MISSING_RECORD}
                            </div>
                            <div className="truncate text-[12px] leading-[18px] text-navy-3">
                              来源：{sourceLine(lead)}
                            </div>
                          </div>
                          <IntentPill score={lead.score} intent={lead.intent} />
                        </div>
                        <p className="line-clamp-3 break-words text-[14px] leading-[22px] text-navy">{lead.content || MISSING_RECORD}</p>
                        <div className="flex min-h-8 flex-wrap items-center justify-between gap-2">
                          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                            <Pill tone={st.tone}>{st.label}</Pill>
                            {humanHint(human, st.label) && (
                              <span className="text-[12px] leading-[18px] text-sun-deep">{humanHint(human, st.label)}</span>
                            )}
                            {nur && <Pill tone={nur.tone}>{nur.label}</Pill>}
                          </div>
                          <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
                            {rowActions(lead)}
                          </div>
                        </div>
                      </div>
                    </li>
                  )
                })}
              </ul>

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-mist px-4 py-3 text-[13px] text-navy-3 lg:px-6">
                <span className="num">
                  {totalPages > 1 ? `第 ${(page - 1) * size + 1}–${Math.min(page * size, total)} 位，` : ''}共 {formatCount(total)} 位
                </span>
                {totalPages > 1 && (
                  <div className="flex items-center gap-2">
                    <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                      上一页
                    </Button>
                    <span className="px-1 num">
                      {page} / {totalPages}
                    </span>
                    <Button size="sm" variant="outline" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>
                      下一页
                    </Button>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </section>

      {selected.length > 0 && (
        <BatchBar count={selected.length} unit="位" onClear={() => setSelected([])}>
          <Button size="sm" variant="accent" loading={batchMut.isPending} onClick={() => void runBatch(selected, 'draft')}>
            起草回复
          </Button>
          <BarButton disabled={batchMut.isPending} onClick={() => void runBatch(selected, 'ignore')}>
            忽略
          </BarButton>
          <Menu
            label="更多批量操作"
            align="end"
            trigger={
              <BarButton disabled={batchMut.isPending}>
                更多
                <ChevronDown className="h-3.5 w-3.5" aria-hidden />
              </BarButton>
            }
            items={[
              { key: 'won', label: '标成成交', icon: CheckCircle2, onSelect: () => void runBatch(selected, 'won') },
              { key: 'lost', label: '标成没戏', icon: XCircle, onSelect: () => void runBatch(selected, 'lost') },
              { key: 'restore', label: '恢复已忽略的', icon: RotateCcw, onSelect: () => void runBatch(selected, 'restore') },
              { key: 'blacklist', label: '拉黑', icon: Ban, danger: true, onSelect: () => void askBlacklist(selected) },
            ]}
          />
        </BatchBar>
      )}

      {drawer}
      {confirm.node}
    </div>
  )
}

/** 往来记录里一条回复的图标：等你确认是橙，发出去了是绿，没发出去是红，其余是蓝或灰 */
function stepIcon(state: ActionState): { icon: ComponentType<{ className?: string }>; cls: string } {
  if (state === 'draft') return { icon: PenLine, cls: 'bg-sun-tint text-sun' }
  if (state === 'sent') return { icon: Check, cls: 'bg-ok-tint text-ok' }
  if (state === 'failed') return { icon: X, cls: 'bg-danger-tint text-danger' }
  if (state === 'approved' || state === 'queued' || state === 'sending') return { icon: Clock, cls: 'bg-brand-tint text-brand' }
  if (state === 'uncertain') return { icon: CircleHelp, cls: 'bg-ground-2 text-navy-3' }
  return { icon: X, cls: 'bg-ground-2 text-navy-3' }
}

function Step({
  icon: Icon,
  iconClass,
  title,
  tag,
  time,
  last,
  children,
}: {
  icon: ComponentType<{ className?: string }>
  iconClass: string
  title: string
  tag?: ReactNode
  time: string
  last?: boolean
  children?: ReactNode
}) {
  return (
    <li className={cn('relative flex gap-3', !last && 'pb-5')}>
      {!last && <span className="absolute bottom-0 left-[13px] top-8 w-px bg-mist" aria-hidden />}
      <span className={cn('flex h-7 w-7 shrink-0 items-center justify-center rounded-full', iconClass)}>
        <Icon className="h-3.5 w-3.5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex min-h-7 flex-wrap items-center gap-x-2 gap-y-0.5">
          <span className="text-[14px] font-medium leading-[22px] text-navy">{title}</span>
          {tag}
          <span className="ml-auto text-[12px] leading-[18px] text-navy-3 num">{time}</span>
        </div>
        {children}
      </div>
    </li>
  )
}

function LeadDetailDrawer({
  leadId,
  onClose,
  drafting,
  onDraft,
  onOp,
  onBlacklist,
  renurturing,
  onRenurture,
}: {
  leadId: number | null
  onClose: () => void
  drafting: boolean
  onDraft: (id: number) => void
  onOp: (id: number, op: 'ignore' | 'restore' | 'won' | 'lost') => void
  onBlacklist: (id: number, name: string) => void
  renurturing: boolean
  /** 养号没去成的，放回去再安排一次 */
  onRenurture: (id: number) => void
}) {
  const detailQ = useLeadDetail(leadId)
  const lead = detailQ.data
  const actions: OutreachAction[] = lead?.actions ? [...lead.actions].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at)) : []
  const hasDraft = actions.some((a) => a.state === 'draft')
  const st = lead ? leadStatus(lead.status) : null
  const human = lead ? humanInterventionMeta(lead.status, latestActionState(lead)) : null
  const hasAiRecord = Boolean(lead && (lead.score != null || lead.intent || lead.reason || lead.tags?.length))
  const nur = lead ? nurtureMeta(lead.nurture) : null

  return (
    <Drawer
      open={leadId !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title={lead ? lead.nickname : '客人详情'}
      description={lead ? [platformName(lead.platform), lead.ip_location ? `IP 属地 ${lead.ip_location}` : `IP 属地 ${MISSING_RECORD}`].join(' · ') : undefined}
      footer={
        lead && (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <Button variant="ghost" icon={<Ban className="h-4 w-4" />} onClick={() => onBlacklist(lead.id, lead.nickname)}>
                拉黑
              </Button>
              <Menu
                label="给这位客人做个标记"
                trigger={
                  <Button variant="outline">
                    标记
                    <ChevronDown className="h-4 w-4" aria-hidden />
                  </Button>
                }
                items={[
                  { key: 'won', label: '成交了', icon: CheckCircle2, onSelect: () => onOp(lead.id, 'won') },
                  { key: 'lost', label: '没戏了', icon: XCircle, onSelect: () => onOp(lead.id, 'lost') },
                  lead.status === 'ignored'
                    ? { key: 'restore', label: '恢复', icon: RotateCcw, onSelect: () => onOp(lead.id, 'restore') }
                    : { key: 'ignore', label: '先忽略', icon: EyeOff, onSelect: () => onOp(lead.id, 'ignore') },
                ]}
              />
            </div>
            {hasDraft ? (
              <LinkButton to={DRAFTS_PATH}>去确认回复</LinkButton>
            ) : (
              <Button icon={<PenLine className="h-4 w-4" />} loading={drafting} onClick={() => onDraft(lead.id)}>
                {actions.length ? '再起草一条' : '起草回复'}
              </Button>
            )}
          </div>
        )
      }
    >
      {detailQ.isLoading ? (
        <div className="space-y-5" aria-hidden>
          <div className="flex gap-2">
            <Skeleton className="h-6 w-24 rounded-full" />
            <Skeleton className="h-6 w-16 rounded-full" />
          </div>
          <Skeleton className="h-24 w-full rounded-xl" />
          <Skeleton className="h-16 w-full rounded-xl" />
          <Skeleton className="h-4 w-1/2" />
          <Skeleton className="h-4 w-2/3" />
        </div>
      ) : detailQ.isError || !lead || !st ? (
        <ErrorState error={detailQ.error} onRetry={() => detailQ.refetch()} />
      ) : (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center gap-1.5">
            {lead.score != null || lead.intent ? <IntentPill score={lead.score} intent={lead.intent} /> : <span className="pill">意向记录：暂无记录</span>}
            <Pill tone={st.tone}>{st.label}</Pill>
            {lead.tags?.map((tag) => (
              <span key={tag} className="pill">
                {tag}
              </span>
            ))}
          </div>

          <section>
            <h3 className="text-[14px] font-bold leading-6 text-navy">{lead.source === 'post' ? '他发的帖子' : '他说了什么'}</h3>
            <blockquote className="mt-2 rounded-xl bg-ground p-4">
              <p className="whitespace-pre-wrap break-words text-[14px] leading-[22px] text-navy">{lead.content || MISSING_RECORD}</p>
            </blockquote>
            <dl className="mt-3 grid gap-x-4 gap-y-2 rounded-xl bg-ground p-3.5 text-[13px] leading-5 sm:grid-cols-2">
              <div className="min-w-0">
                <dt className="text-navy-3">来源</dt>
                <dd className="mt-0.5 break-words text-navy">{sourceLine(lead)}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-navy-3">内容时间</dt>
                <dd className="mt-0.5 text-navy num">{displayDate(lead.content_at, true)}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-navy-3">发现时间</dt>
                <dd className="mt-0.5 text-navy num">{displayDate(lead.created_at, true)}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-navy-3">作者</dt>
                <dd className="mt-0.5 break-words text-navy">{lead.item?.author_name || MISSING_RECORD}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-navy-3">IP 属地</dt>
                <dd className="mt-0.5 break-words text-navy">{lead.ip_location || MISSING_RECORD}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-navy-3">点赞</dt>
                <dd className="mt-0.5 text-navy num">{typeof lead.like_count === 'number' ? `${formatCount(lead.like_count)} 个赞` : MISSING_RECORD}</dd>
              </div>
              <div className="min-w-0 sm:col-span-2">
                <dt className="text-navy-3">原帖链接</dt>
                <dd className="mt-0.5">
                  {lead.item?.url ? (
                    <a
                      href={lead.item.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-medium text-brand hover:text-brand-deep"
                    >
                      打开原帖
                      <ExternalLink className="h-3.5 w-3.5" aria-hidden />
                    </a>
                  ) : (
                    <span className="text-navy">{MISSING_RECORD}</span>
                  )}
                </dd>
              </div>
            </dl>
          </section>

          <section className="flex items-start gap-3 rounded-xl bg-brand-wash p-4">
            <RoleAvatar role="engager" size={32} />
            <div className="min-w-0 flex-1">
              <h3 className="text-[13px] font-semibold leading-5 text-navy">AI 记录</h3>
              {hasAiRecord ? (
                <>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    {lead.score != null || lead.intent ? <IntentPill score={lead.score} intent={lead.intent} /> : <span className="text-[13px] text-navy-2">意向分：{MISSING_RECORD}</span>}
                    {lead.tags && lead.tags.length > 0 ? (
                      lead.tags.map((tag) => (
                        <span key={tag} className="pill">
                          {tag}
                        </span>
                      ))
                    ) : (
                      <span className="text-[13px] text-navy-2">标签：{MISSING_RECORD}</span>
                    )}
                  </div>
                  <p className="mt-2 break-words text-[14px] leading-[22px] text-navy">判断：{lead.reason || MISSING_RECORD}</p>
                </>
              ) : (
                <p className="mt-1.5 text-[14px] leading-[22px] text-navy-2">{MISSING_RECORD}</p>
              )}
            </div>
          </section>

          {lead.matched && lead.matched.length > 0 && (
            <section>
              <h3 className="text-[14px] font-bold leading-6 text-navy">评论里提到的词</h3>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {lead.matched.map((word) => (
                  <span key={word} className="pill">
                    {word}
                  </span>
                ))}
              </div>
            </section>
          )}

          {lead.nurture && nur && (
            <section className="rounded-xl bg-ground p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[14px] font-bold leading-6 text-navy">养号互动</h3>
                <Pill tone={nur.tone}>{nur.label}</Pill>
              </div>
              <p className="mt-1.5 break-words text-[14px] leading-[22px] text-navy">
                {lead.nurture.note || (lead.nurture.state === 'visiting' ? '养号正在去他的主页，看最近的作品。' : MISSING_RECORD)}
              </p>
              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[12px] leading-[18px] text-navy-3">
                <span>
                  {lead.nurture.account ? `用账号「${lead.nurture.account.nickname || MISSING_RECORD}」` : '还没定用哪个账号'}
                  {lead.nurture.at ? ` · ${displayDate(lead.nurture.at)}` : ''}
                </span>
                {lead.nurture.state === 'skipped' && (
                  <Button size="sm" variant="outline" icon={<RotateCcw className="h-3.5 w-3.5" />} loading={renurturing} onClick={() => onRenurture(lead.id)}>
                    再安排一次
                  </Button>
                )}
              </div>
            </section>
          )}

          {human && st && humanHint(human, st.label) && (
            <section className="rounded-xl bg-sun-wash p-4">
              <h3 className="text-[13px] font-semibold leading-5 text-navy">{humanHint(human, st.label)}</h3>
              <p className="mt-1.5 text-[14px] leading-[22px] text-navy">{human.detail}</p>
            </section>
          )}

          <section>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-[14px] font-bold leading-6 text-navy">沟通记录</h3>
              <span className="text-[12px] leading-[18px] text-navy-3 num">{actions.length > 0 ? `${actions.length} 轮` : MISSING_RECORD}</span>
            </div>
            <ol className="mt-3">
              <Step icon={Search} iconClass="bg-brand-tint text-brand" title="团队找到了这位客人" time={displayDate(lead.created_at)} last={actions.length === 0}>
                <p className="text-[12px] leading-[18px] text-navy-3">来自「{lead.campaign_name || MISSING_RECORD}」</p>
              </Step>
              {actions.map((act, i) => {
                const meta = sendState(act.state)
                const icon = stepIcon(act.state)
                return (
                  <Step
                    key={act.id}
                    icon={icon.icon}
                    iconClass={icon.cls}
                    title={`第 ${i + 1} 轮：团队起草的${kindNoun(act.kind)}`}
                    tag={<Pill tone={meta.tone}>{meta.label}</Pill>}
                    time={act.sent_at ? `${displayDate(act.sent_at)} 发出` : displayDate(act.created_at)}
                    last={i === actions.length - 1}
                  >
                    <div className="mt-1.5 rounded-xl bg-brand-wash px-3.5 py-2.5">
                      {act.text ? (
                        <p className="whitespace-pre-wrap break-words text-[14px] leading-[22px] text-navy">{act.text}</p>
                      ) : !act.images?.length ? (
                        <p className="text-[14px] leading-[22px] text-navy-2">{MISSING_RECORD}</p>
                      ) : null}
                      {!!act.images?.length && (
                        <ul className={cn('flex flex-wrap gap-2', act.text && 'mt-2')}>
                          {act.images.map((img) => (
                            <li key={img.id} className="h-14 w-14 overflow-hidden rounded-lg bg-white/70">
                              {(img.thumb_url || img.url) && (
                                <img src={mediaUrl(img.thumb_url || img.url)} alt="" className="h-full w-full object-cover" loading="lazy" />
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[12px] leading-[18px] text-navy-3">
                      <span>用账号「{act.account.nickname || MISSING_RECORD}」发</span>
                      {act.state === 'draft' && (
                        <Link to={DRAFTS_PATH} className="hit text-[13px] font-medium text-brand hover:text-brand-deep">
                          去确认
                        </Link>
                      )}
                    </div>
                  </Step>
                )
              })}
            </ol>
            {actions.length === 0 && (
              <p className="mt-3 rounded-xl bg-ground px-4 py-3 text-[13px] leading-5 text-navy-2">
                沟通记录：{MISSING_RECORD}。点下面的「起草回复」，团队先写一条给你看，你点头了才发。
              </p>
            )}
          </section>
        </div>
      )}
    </Drawer>
  )
}
