/** 调整岗位干法的弹窗（普通模式）：五个岗位各一套表单。保存后关掉弹窗，提示改了什么，卡片上的干法跟着变。 */

import { Workflow as WorkflowIcon } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'

import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/controls'
import { Field, Input, NativeSelect } from '@/components/ui/form'
import { Sheet } from '@/components/ui/overlay'
import { DEFAULT_ENGAGE_ORDER, ENGAGE_ORDER_OPTIONS, isEngageOrder, type EngageOrder } from '@/lib/engageOrder'
import { ctaLink, ctaLinkRisk } from '@/lib/ownLink'
import { cleanDateInput, ENGAGE_TIME_OPTIONS, isTimeRangePreset, type TimeRangePreset } from '@/lib/timeRange'
import {
  stageOf,
  type ContentFormat,
  type CreateStage,
  type EngageStage,
  type NurtureAction,
  type Op,
  type PlanStage,
  type PublishStage,
  type ReviewStage,
  type RoleKey,
  type UseAssets,
  type Workflow,
} from '@/lib/studio'
import type { Account, PlatformInfo } from '@/lib/types'

import { AccountsControl, badBenchmarks, BenchmarksControl, cleanBenchmarks, cleanSlots, EnumControl, IntControl, LimitControl, MultiControl, TagsControl, TimesControl } from './fields'
import { ReplyImageControl } from './ReplyImageControl'
import { publishAccounts, USE_ASSETS_NAMES, useApplyOps } from './shared'

const REPLY_CTA_MAX = 30

function same(a: unknown, b: unknown) {
  return JSON.stringify(a) === JSON.stringify(b)
}

function EditorSheet({
  role,
  title,
  description,
  busy,
  canSave,
  onSave,
  onClose,
  onAdvanced,
  children,
}: {
  role: RoleKey
  title: string
  description: string
  busy: boolean
  canSave: boolean
  onSave: () => void
  onClose: () => void
  /** 去这个岗位的高级模式；不传就不显示入口 */
  onAdvanced?: () => void
  children: ReactNode
}) {
  return (
    <Sheet
      open
      onOpenChange={(v) => {
        // 保存到一半不让关，免得不知道改没改成
        if (!v && !busy) onClose()
      }}
      title={
        <span className="flex items-center gap-3">
          <RoleAvatar role={role} size={36} />
          <span className="min-w-0">{title}</span>
        </span>
      }
      description={description}
      className="sm:w-[520px]"
      footer={
        <div className="flex items-center gap-2">
          {onAdvanced && (
            <Button variant="ghost" size="sm" className="-ml-2" icon={<WorkflowIcon className="h-4 w-4" />} onClick={onAdvanced} disabled={busy}>
              高级模式
            </Button>
          )}
          <Button variant="outline" className="ml-auto" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button onClick={onSave} loading={busy} disabled={!canSave}>
            保存
          </Button>
        </div>
      }
    >
      <div className="space-y-5">{children}</div>
    </Sheet>
  )
}

interface EditorProps {
  onClose: () => void
  onAdvanced?: () => void
}

function PlanEditor({ stage, onClose, onAdvanced }: EditorProps & { stage: PlanStage }) {
  const { apply, busy } = useApplyOps()
  const [perWeek, setPerWeek] = useState(stage.topics_per_week)
  const [pillars, setPillars] = useState(stage.pillars)

  const ops: Op[] = []
  if (perWeek !== stage.topics_per_week) ops.push({ op: 'set', path: 'plan.topics_per_week', value: perWeek })
  if (!same(pillars, stage.pillars)) ops.push({ op: 'set', path: 'plan.pillars', value: pillars })
  const valid = pillars.length > 0

  return (
    <EditorSheet
      role="planner"
      title="调整策划的干法"
      description="每周出几个选题，往哪几个方向出。"
      busy={busy}
      canSave={ops.length > 0 && valid}
      onSave={async () => (await apply(ops)) && onClose()}
      onClose={onClose}
      onAdvanced={onAdvanced}
    >
      <IntControl label="每周出几个选题" hint="1 到 14 个。出多少，创作就照着做多少。" value={perWeek} onChange={setPerWeek} min={1} max={14} unit="个" ariaLabel="每周选题数" />
      <TagsControl
        label="内容方向"
        hint="1 到 6 个，选题在这几个方向里轮着出。"
        error={valid ? null : '至少留一个内容方向。'}
        values={pillars}
        onChange={setPillars}
        maxItems={6}
        maxLength={20}
        placeholder="输入后按回车，比如：探店日常"
      />
    </EditorSheet>
  )
}

const FORMAT_OPTIONS: { value: ContentFormat; label: string; desc: string }[] = [
  { value: 'image_text', label: '图文', desc: '标题、正文、配图' },
  { value: 'mix_cut', label: '混剪视频', desc: '用你上传的片段剪，带配音和字幕' },
  { value: 'ai_video', label: 'AI 视频', desc: '画面由 AI 生成，用的额度多' },
]

function CreateEditor({ stage, onClose, onAdvanced }: EditorProps & { stage: CreateStage }) {
  const { apply, busy } = useApplyOps()
  const [formats, setFormats] = useState<ContentFormat[]>(stage.formats)
  const [useAssets, setUseAssets] = useState<UseAssets>(stage.use_assets)
  const [images, setImages] = useState(stage.images_per_post)
  const [seconds, setSeconds] = useState(stage.video_seconds)
  const [aiPerWeek, setAiPerWeek] = useState(stage.ai_video_per_week)

  const ordered = FORMAT_OPTIONS.map((o) => o.value).filter((f) => formats.includes(f))
  const hasVideo = formats.includes('mix_cut') || formats.includes('ai_video')

  const ops: Op[] = []
  if (!same(ordered, stage.formats)) ops.push({ op: 'set', path: 'create.formats', value: ordered })
  if (useAssets !== stage.use_assets) ops.push({ op: 'set', path: 'create.use_assets', value: useAssets })
  if (images !== stage.images_per_post) ops.push({ op: 'set', path: 'create.images_per_post', value: images })
  if (seconds !== stage.video_seconds) ops.push({ op: 'set', path: 'create.video_seconds', value: seconds })
  if (aiPerWeek !== stage.ai_video_per_week) ops.push({ op: 'set', path: 'create.ai_video_per_week', value: aiPerWeek })
  const valid = ordered.length > 0

  return (
    <EditorSheet
      role="creator"
      title="调整创作的干法"
      description="做哪几种内容，画面从哪来。"
      busy={busy}
      canSave={ops.length > 0 && valid}
      onSave={async () => (await apply(ops)) && onClose()}
      onClose={onClose}
      onAdvanced={onAdvanced}
    >
      <MultiControl label="做哪几种内容" error={valid ? null : '至少选一种。'} values={formats} onChange={setFormats} options={FORMAT_OPTIONS} />

      <EnumControl<UseAssets>
        label="画面从哪来"
        hint={useAssets === 'ai_only' ? '不用素材库里的照片和视频，画面都由 AI 生成。' : '你上传的在「素材」里，真实照片比 AI 画的更像你的店。'}
        value={useAssets}
        onChange={setUseAssets}
        options={(Object.keys(USE_ASSETS_NAMES) as UseAssets[]).map((k) => ({ value: k, label: USE_ASSETS_NAMES[k] }))}
      />

      {(formats.includes('image_text') || hasVideo) && (
        <div className="grid gap-5 sm:grid-cols-2">
          {formats.includes('image_text') && (
            <IntControl label="每条图文配几张图" hint="1 到 9 张。" value={images} onChange={setImages} min={1} max={9} unit="张" ariaLabel="每条图文的图片数" />
          )}
          {hasVideo && <IntControl label="视频多长" hint="10 到 60 秒。" value={seconds} onChange={setSeconds} min={10} max={60} step={5} unit="秒" ariaLabel="视频时长" />}
        </div>
      )}

      {formats.includes('ai_video') && (
        <IntControl
          label="每周做几条 AI 视频"
          hint="AI 画面每段用 300 额度，一条视频最多 3 段。"
          value={aiPerWeek}
          onChange={setAiPerWeek}
          min={0}
          max={7}
          unit="条"
          ariaLabel="每周 AI 视频条数"
        />
      )}
    </EditorSheet>
  )
}

function ReviewEditor({ stage, onClose, onAdvanced }: EditorProps & { stage: ReviewStage }) {
  const { apply, busy } = useApplyOps()
  const [mode, setMode] = useState(stage.mode)
  const ops: Op[] = mode !== stage.mode ? [{ op: 'set', path: 'review.mode', value: mode }] : []

  return (
    <EditorSheet
      role="reviewer"
      title="调整拍板的方式"
      description="内容做好之后，是先给你看，还是直接发。"
      busy={busy}
      canSave={ops.length > 0}
      onSave={async () => (await apply(ops)) && onClose()}
      onClose={onClose}
      onAdvanced={onAdvanced}
    >
      <EnumControl
        label="内容做好之后"
        value={mode}
        onChange={setMode}
        options={[
          { value: 'manual', label: '每条先给我看' },
          { value: 'auto', label: '检查通过就直接发' },
        ]}
      />
      <div className="rounded-xl bg-ground p-4 text-[14px] leading-[22px] text-navy-2">
        {mode === 'manual' ? (
          <p>每条内容都等你点头才会排期发布。刚开始用，建议保持这样。</p>
        ) : (
          <>
            <p className="font-semibold text-navy">发出去之后撤不回来，想清楚再开。</p>
            <p className="mt-1">文案检查没有问题的内容会直接排期发出去，不再等你确认。</p>
          </>
        )}
      </div>
    </EditorSheet>
  )
}

function PublishEditor({
  stage,
  accounts,
  platforms,
  onClose,
  onAdvanced,
}: EditorProps & {
  stage: PublishStage
  accounts: Account[] | undefined
  platforms: PlatformInfo[] | undefined
}) {
  const { apply, busy } = useApplyOps()
  const usable = publishAccounts(accounts, platforms)
  const allIds = usable.map((a) => a.id)
  // 没指定账号 = 发到所有账号，所以打开时全部是勾上的
  const initial = stage.account_ids.length ? stage.account_ids : allIds
  const [picked, setPicked] = useState<number[] | null>(null)
  const [slots, setSlots] = useState<string[]>(stage.slots)
  const [perDay, setPerDay] = useState(stage.per_day)

  const checked = picked ?? initial
  const slotList = cleanSlots(slots)
  const accountsChanged = picked !== null && !same([...picked].sort(), [...initial].sort())
  // 全部勾上时不写死名单，以后新连接的账号也会一起发
  const nextIds = allIds.every((id) => checked.includes(id)) ? [] : checked

  const ops: Op[] = []
  if (accountsChanged) ops.push({ op: 'set', path: 'publish.account_ids', value: nextIds })
  if (!same(slotList, stage.slots)) ops.push({ op: 'set', path: 'publish.slots', value: slotList })
  if (perDay !== stage.per_day) ops.push({ op: 'set', path: 'publish.per_day', value: perDay })
  const noAccount = usable.length > 0 && checked.length === 0
  const valid = slotList.length > 0 && !noAccount

  return (
    <EditorSheet
      role="publisher"
      title="调整发布的干法"
      description="发到哪些账号，每天发几条，几点发。"
      busy={busy}
      canSave={ops.length > 0 && valid}
      onSave={async () => (await apply(ops)) && onClose()}
      onClose={onClose}
      onAdvanced={onAdvanced}
    >
      <AccountsControl
        label="发到哪些账号"
        hint={usable.length > 1 ? '全部勾上时，以后新连接的账号也会一起发。' : undefined}
        error={noAccount ? '至少选一个账号。' : null}
        accounts={usable}
        platforms={platforms}
        checked={checked}
        onChange={setPicked}
      />
      <IntControl label="每天发几条" hint="1 到 5 条。" value={perDay} onChange={setPerDay} min={1} max={5} unit="条" ariaLabel="每天发布条数" />
      <TimesControl label="几点发" hint="最多 6 个时段。时段比每天的条数少时，会自动补上常用的时段。" values={slots} onChange={setSlots} />
    </EditorSheet>
  )
}

const ACTION_OPTIONS: { value: 'reply' | 'dm'; label: string; desc: string }[] = [
  { value: 'reply', label: '回复评论', desc: '在对方的评论下面回一句' },
  { value: 'dm', label: '发私信', desc: '被平台限制的风险比回复评论高' },
]

const NURTURE_OPTIONS: { value: NurtureAction; label: string; desc: string }[] = [
  { value: 'like', label: '点赞', desc: '给他最近的一条作品点个赞' },
  { value: 'comment', label: '评论', desc: '在那条作品下面留一句，AI 起草' },
  { value: 'follow', label: '关注', desc: '关注他。比点赞、评论更容易被平台留意' },
]

/** 一行开关：左边是名字和一句「开着 / 关着会怎样」，右边是开关 */
function ToggleRow({ label, on, off, checked, onChange }: { label: string; on: string; off: string; checked: boolean; onChange: (v: boolean) => void }) {
  const id = useId()
  return (
    <div className="flex items-center gap-4 rounded-xl bg-ground p-4">
      <div className="min-w-0 flex-1">
        <label htmlFor={id} className="text-[14px] font-semibold leading-[22px] text-navy">
          {label}
        </label>
        <p className="text-[13px] leading-5 text-navy-2">{checked ? on : off}</p>
      </div>
      <Switch id={id} checked={checked} onChange={onChange} label={label} />
    </div>
  )
}

function StepTitle({ index, title, note }: { index: number; title: string; note: string }) {
  return (
    <div className="flex items-start gap-3 border-t border-mist pt-5">
      <span className="sky-num flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-tint text-[13px] leading-none text-brand-deep" aria-hidden>
        {index}
      </span>
      <div className="min-w-0">
        <h3 className="text-[15px] font-bold leading-6 text-navy">{title}</h3>
        <p className="text-[13px] leading-5 text-navy-2">{note}</p>
      </div>
    </div>
  )
}

function EngageEditor({ stage, onClose, onAdvanced }: EditorProps & { stage: EngageStage }) {
  const { apply, busy } = useApplyOps()
  // 旧后端没有的几项按后端的默认值算
  const base = {
    commentKeywords: stage.comment_keywords ?? [],
    maxComments: stage.max_comments ?? 100,
    maxItems: stage.max_items ?? 30,
    maxAgeDays: stage.comment_max_age_days ?? 30,
    aiFilter: stage.ai_filter ?? true,
    scoutReply: stage.scout_reply ?? false,
    replyCta: stage.reply_cta ?? '',
    replyImageId: stage.reply_image_id ?? null,
    nurtureEnabled: stage.nurture_enabled ?? false,
    nurtureActions: stage.nurture_actions ?? (['like', 'comment'] as NurtureAction[]),
    engageTimeRange: (isTimeRangePreset(stage.engage_time_range) ? stage.engage_time_range : '') as TimeRangePreset,
    engageDateFrom: cleanDateInput(stage.engage_date_from),
    engageDateTo: cleanDateInput(stage.engage_date_to),
    engageOrder: isEngageOrder(stage.engage_order) ? stage.engage_order : DEFAULT_ENGAGE_ORDER,
  }
  const [enabled, setEnabled] = useState(stage.enabled)
  const [keywords, setKeywords] = useState(stage.keywords)
  const saved = cleanBenchmarks(stage.benchmarks ?? [])
  const [benchmarks, setBenchmarks] = useState(saved)
  const [actions, setActions] = useState(stage.actions)
  const [minScore, setMinScore] = useState(stage.min_score)
  const [commentKeywords, setCommentKeywords] = useState(base.commentKeywords)
  const [maxComments, setMaxComments] = useState(base.maxComments)
  const [maxItems, setMaxItems] = useState(base.maxItems)
  const [maxAgeDays, setMaxAgeDays] = useState(base.maxAgeDays)
  const [aiFilter, setAiFilter] = useState(base.aiFilter)
  const [scoutReply, setScoutReply] = useState(base.scoutReply)
  const [replyCta, setReplyCta] = useState(base.replyCta)
  const [replyImageId, setReplyImageId] = useState<number | null>(base.replyImageId)
  const [nurtureEnabled, setNurtureEnabled] = useState(base.nurtureEnabled)
  const [nurtureActions, setNurtureActions] = useState<NurtureAction[]>(base.nurtureActions)
  const [engageTimeRange, setEngageTimeRange] = useState<TimeRangePreset>(base.engageTimeRange)
  const [engageDateFrom, setEngageDateFrom] = useState(base.engageDateFrom)
  const [engageDateTo, setEngageDateTo] = useState(base.engageDateTo)
  const [engageOrder, setEngageOrder] = useState<EngageOrder>(base.engageOrder)

  const ordered = ACTION_OPTIONS.map((o) => o.value).filter((a) => actions.includes(a))
  const nurtureOrdered = NURTURE_OPTIONS.map((o) => o.value).filter((a) => nurtureActions.includes(a))
  const cleaned = cleanBenchmarks(benchmarks)

  const ops: Op[] = []
  if (enabled !== stage.enabled) ops.push({ op: 'set', path: 'engage.enabled', value: enabled })
  if (!same(keywords, stage.keywords)) ops.push({ op: 'set', path: 'engage.keywords', value: keywords })
  if (!same(cleaned, saved)) ops.push({ op: 'set', path: 'engage.benchmarks', value: cleaned })
  if (!same(commentKeywords, base.commentKeywords)) ops.push({ op: 'set', path: 'engage.comment_keywords', value: commentKeywords })
  if (maxItems !== base.maxItems) ops.push({ op: 'set', path: 'engage.max_items', value: maxItems })
  if (maxComments !== base.maxComments) ops.push({ op: 'set', path: 'engage.max_comments', value: maxComments })
  if (maxAgeDays !== base.maxAgeDays) ops.push({ op: 'set', path: 'engage.comment_max_age_days', value: maxAgeDays })
  if (aiFilter !== base.aiFilter) ops.push({ op: 'set', path: 'engage.ai_filter', value: aiFilter })
  if (minScore !== stage.min_score) ops.push({ op: 'set', path: 'engage.min_score', value: minScore })
  if (scoutReply !== base.scoutReply) ops.push({ op: 'set', path: 'engage.scout_reply', value: scoutReply })
  if (!same(ordered, stage.actions)) ops.push({ op: 'set', path: 'engage.actions', value: ordered })
  if (replyCta.trim() !== base.replyCta) ops.push({ op: 'set', path: 'engage.reply_cta', value: replyCta.trim() })
  if (replyImageId !== base.replyImageId) ops.push({ op: 'set', path: 'engage.reply_image_id', value: replyImageId })
  if (nurtureEnabled !== base.nurtureEnabled) ops.push({ op: 'set', path: 'engage.nurture_enabled', value: nurtureEnabled })
  if (!same(nurtureOrdered, base.nurtureActions)) ops.push({ op: 'set', path: 'engage.nurture_actions', value: nurtureOrdered })
  const nextDateFrom = engageTimeRange === 'custom' ? cleanDateInput(engageDateFrom) : ''
  const nextDateTo = engageTimeRange === 'custom' ? cleanDateInput(engageDateTo) : ''
  if (engageTimeRange !== base.engageTimeRange) ops.push({ op: 'set', path: 'engage.engage_time_range', value: engageTimeRange })
  if (nextDateFrom !== base.engageDateFrom) ops.push({ op: 'set', path: 'engage.engage_date_from', value: nextDateFrom })
  if (nextDateTo !== base.engageDateTo) ops.push({ op: 'set', path: 'engage.engage_date_to', value: nextDateTo })
  if (engageOrder !== base.engageOrder) ops.push({ op: 'set', path: 'engage.engage_order', value: engageOrder })
  const customDateBad = engageTimeRange === 'custom' && ((!nextDateFrom && !nextDateTo) || (!!nextDateFrom && !!nextDateTo && nextDateFrom > nextDateTo))
  const ctaTooLong = replyCta.trim().length > REPLY_CTA_MAX
  // 引导话里写了网址：检查会放行，但平台管得严，当场把风险说清楚
  const replyLink = ctaLink(replyCta)
  const valid = ordered.length > 0 && nurtureOrdered.length > 0 && badBenchmarks(benchmarks).length === 0 && !ctaTooLong && !customDateBad

  return (
    <EditorSheet
      role="engager"
      title="调整获客的干法"
      description="获客号把潜在客户找出来，养号去和他们互动。"
      busy={busy}
      canSave={ops.length > 0 && valid}
      onSave={async () => (await apply(ops)) && onClose()}
      onClose={onClose}
      onAdvanced={onAdvanced}
    >
      <ToggleRow
        label="去评论区找客户"
        on="开着：按下面的词搜相关内容、看对标账号最近的作品，在评论区把有需要的人找出来。"
        off="关着：不搜、不读评论，也不去互动。下面的设置会留着。"
        checked={enabled}
        onChange={setEnabled}
      />

      <StepTitle index={1} title="获客号：去哪找" note="用的是账号页里「获客号」「都做」的号，登录的是普通用户页。" />
      <TagsControl
        label="搜哪些词"
        hint="最多 20 个。写客人会搜的说法，比如「附近面包店推荐」。"
        values={keywords}
        onChange={setKeywords}
        maxItems={20}
        maxLength={30}
        placeholder="输入后按回车添加"
      />
      <BenchmarksControl
        label="对标账号"
        hint="贴同行或同类账号的主页链接（小红书、抖音都行），会去看他们最近的作品，读下面的评论。"
        values={benchmarks}
        onChange={setBenchmarks}
      />
      <IntControl
        label="每个词每轮看几条内容"
        hint="1 到 1000 条，每个搜索词、每个对标账号都按这个数取。每条内容都要单独读一次评论，数越大一轮跑得越久，仍受每小时读取次数的限制。"
        value={maxItems}
        onChange={setMaxItems}
        min={1}
        max={1000}
        step={10}
        unit="条"
        ariaLabel="每个词每轮看的内容数"
      />

      <StepTitle index={2} title="筛出潜在客户" note="先按词筛，再决定要不要让 AI 筛一遍。筛出来的人放进「客户」里。" />
      <TagsControl
        label="评论里出现这些词才留下"
        hint="最多 30 个，出现任何一个就留下，比如「怎么买」「多少钱」「在哪」。空着就不按词筛，读到的评论都留下。"
        values={commentKeywords}
        onChange={setCommentKeywords}
        maxItems={30}
        maxLength={20}
        placeholder="输入后按回车添加"
      />
      <LimitControl
        label="每条作品最多读多少条评论"
        hint={
          maxComments === 0
            ? '一页页翻到底，把评论读完。评论多的作品一条要读好几分钟，按读的时长算每小时读取次数；碰到验证码会立刻停下。'
            : '20 到 1000 条。读得越多越慢，也越容易被平台留意。'
        }
        value={maxComments}
        onChange={setMaxComments}
        min={20}
        max={1000}
        step={10}
        unit="条"
        zeroLabel="读完全部"
        fallback={100}
        ariaLabel="每条作品最多读的评论数"
      />
      <LimitControl
        label="只读最近几天的评论"
        hint={maxAgeDays === 0 ? '不管评论是什么时候发的，读到的都留下。' : '1 到 365 天。更早的评论直接跳过。'}
        value={maxAgeDays}
        onChange={setMaxAgeDays}
        min={1}
        max={365}
        step={30}
        unit="天"
        zeroLabel="不限"
        fallback={30}
        ariaLabel="只读最近几天的评论"
      />
      <ToggleRow
        label="AI 再筛一遍"
        on="开着：AI 给留下的每条评论打一个意向分，到分数线才算潜在客户。会用 AI 额度。"
        off="关着：评论里有上面的词就直接算潜在客户，不用 AI 额度。"
        checked={aiFilter}
        onChange={setAiFilter}
      />
      {aiFilter && (
        <IntControl
          label="意向分到多少才算潜在客户"
          hint="每条评论打 0 到 100 分。分数线越高越挑，留下的人越少。"
          value={minScore}
          onChange={setMinScore}
          min={0}
          max={100}
          step={5}
          unit="分"
          slider
          ariaLabel="意向分数线"
        />
      )}
      <ToggleRow
        label="获客号顺手回复评论"
        on="开着：获客号给潜在客户的评论起草回复，按那个账号的授权先给你看或直接发。"
        off="关着：获客号只负责找人，不回复。你仍然可以在「客户」里手动点「起草回复」。"
        checked={scoutReply}
        onChange={setScoutReply}
      />
      {scoutReply && (
        <>
          <MultiControl label="获客号怎么回" error={ordered.length > 0 ? null : '至少选一种。'} values={actions} onChange={setActions} options={ACTION_OPTIONS} />
          <Field label="回复结尾引导话" hint={`每条回复最后都会接上这句，正文加它一共不超过 60 字。不填就用「欢迎把你的情况发来，一起看看是否合适」。`} error={ctaTooLong ? `最多 ${REPLY_CTA_MAX} 个字。` : null}>
            {(id) => <Input id={id} value={replyCta} onChange={(e) => setReplyCta(e.target.value)} placeholder="比如：注册送1天，扫图里的码就能试" maxLength={REPLY_CTA_MAX} invalid={ctaTooLong} />}
          </Field>
          {replyLink && (
            <p className="-mt-1 rounded-xl bg-sun-wash px-3 py-2.5 text-[13px] leading-5 text-sun-deep" role="status">
              {ctaLinkRisk(replyLink)}
            </p>
          )}
          <ReplyImageControl
            label="回复默认附图"
            hint="从素材库选 1 张图（比如邀请码图），起草的每条回复都自动带上；账号是「检查通过就直接发」时也带着图直接发。"
            value={replyImageId}
            onChange={setReplyImageId}
          />
        </>
      )}

      <StepTitle index={3} title="养号：去和潜在客户互动" note="用的是账号页里「养号」「都做」的号。每位潜在客户只安排一个养号去一次。" />
      <ToggleRow
        label="交给养号去互动"
        on="开着：养号进潜在客户的主页，给他最近的一条作品做下面选的事。只在你设的活跃时段里做。"
        off="关着：潜在客户只放进名单，不去互动。"
        checked={nurtureEnabled}
        onChange={setNurtureEnabled}
      />
      {nurtureEnabled && (
        <>
          <MultiControl label="养号做什么" error={nurtureOrdered.length > 0 ? null : '至少选一种。'} values={nurtureActions} onChange={setNurtureActions} options={NURTURE_OPTIONS} />
          <p className="rounded-xl bg-ground px-4 py-3 text-[13px] leading-5 text-navy-2">
            选了的动作，还要在养号的「授权设置」里打开才会做：没开点赞就不点赞，评论是先给你看还是直接发，也按那里的设置来。
          </p>
        </>
      )}

      <Field
        label="先回哪些评论"
        hint="获客号起草和发送回复时按这个顺序挑。潜在客户多、每天能回的条数有限时，由它决定谁先收到回复。已经批准、还没发出去的回复也按新顺序排。"
      >
        {(id) => (
          <NativeSelect
            id={id}
            aria-label="先回哪些评论"
            value={engageOrder}
            onChange={(v) => setEngageOrder(isEngageOrder(v) ? v : DEFAULT_ENGAGE_ORDER)}
            options={ENGAGE_ORDER_OPTIONS}
          />
        )}
      </Field>

      <Field
        label="互动时间范围"
        hint="同时控制「获客号回复评论」和「养号点赞/评论/关注」：只互动指定时间内的评论与作品，超出时间的不自动互动。已经批准、还没发出去的回复也按这个来，时间外的先留着不发。"
        error={customDateBad ? '请至少填一个开始或结束日期，且开始日期不能晚于结束日期。' : null}
      >
        {(id) => (
          <div className="space-y-2.5">
            <NativeSelect
              id={id}
              aria-label="互动时间范围"
              value={engageTimeRange}
              onChange={(v) => {
                const next = isTimeRangePreset(v) ? v : ''
                setEngageTimeRange(next)
                if (next !== 'custom') {
                  setEngageDateFrom('')
                  setEngageDateTo('')
                }
              }}
              options={ENGAGE_TIME_OPTIONS}
            />
            {engageTimeRange === 'custom' && (
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="date"
                  aria-label="互动开始日期"
                  value={engageDateFrom}
                  max={engageDateTo || undefined}
                  onChange={(e) => setEngageDateFrom(e.target.value)}
                  className="h-9 flex-1 rounded-xl border border-mist bg-white px-2.5 text-[13px] text-navy outline-none focus:border-brand"
                />
                <span className="text-[13px] text-navy-3">至</span>
                <input
                  type="date"
                  aria-label="互动结束日期"
                  value={engageDateTo}
                  min={engageDateFrom || undefined}
                  onChange={(e) => setEngageDateTo(e.target.value)}
                  className="h-9 flex-1 rounded-xl border border-mist bg-white px-2.5 text-[13px] text-navy outline-none focus:border-brand"
                />
              </div>
            )}
          </div>
        )}
      </Field>
    </EditorSheet>
  )
}

/** 按岗位打开对应的表单。干法还没取到、或者没有这一段时不显示。 */
export function RoleEditor({
  roleKey,
  wf,
  accounts,
  platforms,
  onClose,
  onAdvanced,
}: {
  roleKey: RoleKey
  wf: Workflow
  accounts: Account[] | undefined
  platforms: PlatformInfo[] | undefined
  onClose: () => void
  onAdvanced?: () => void
}) {
  const plan = stageOf(wf, 'plan')
  const create = stageOf(wf, 'create')
  const review = stageOf(wf, 'review')
  const publish = stageOf(wf, 'publish')
  const engage = stageOf(wf, 'engage')
  const common = { onClose, onAdvanced }
  if (roleKey === 'planner' && plan) return <PlanEditor stage={plan} {...common} />
  if (roleKey === 'creator' && create) return <CreateEditor stage={create} {...common} />
  if (roleKey === 'reviewer' && review) return <ReviewEditor stage={review} {...common} />
  if (roleKey === 'publisher' && publish) return <PublishEditor stage={publish} accounts={accounts} platforms={platforms} {...common} />
  if (roleKey === 'engager' && engage) return <EngageEditor stage={engage} {...common} />
  return null
}
