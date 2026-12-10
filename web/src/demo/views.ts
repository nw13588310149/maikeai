/** 把内存库里的记录拼成接口返回的形状（docs/契约.md 第 4、15、22 节）。 */

import type {
  Asset,
  AssetRef,
  AssistantState,
  Checklist,
  ChecklistStep,
  Content,
  ContentStage,
  Profile,
  Publication,
  Role,
  Team,
  Workflow,
} from '../lib/studio'
import type { Account, AccountDetail, AccountLoginJob, Campaign, Lead, LoginStage, OutreachAction, PlatformInfo, Runner, Workspace } from '../lib/types'
import { bjDay, dayOf, planWindow, weekdayName, whenText } from './clock'
import type { AccountRec, ActionRec, AssetRec, CampaignRec, ContentRec, DemoDB, LeadRec, LoginRec, PubRec, RunnerRec, SessionRec } from './model'
import { demoCurrentJob } from './live'
import { db } from './store'
import { flowsOut, getStage, staffOut } from './workflow'
import { profileFromSlots } from './writer'

/**
 * 平台能力和后端 api/mk/consts.py 的 PLATFORM_CAPABILITIES 一致：小红书不支持私信，抖音支持。
 * 后四项（浏览、点赞、收藏、关注）是契约第 28.4 节新增的。
 */
export const PLATFORMS: PlatformInfo[] = [
  {
    code: 'xhs',
    name: '小红书',
    enabled: true,
    capabilities: ['search', 'comments', 'reply', 'comment', 'publish', 'browse', 'like', 'favorite', 'follow'],
    defaults: { daily_reply: 30, daily_comment: 10, daily_dm: 0, daily_publish: 3, min_gap_s: 180, max_gap_s: 600 },
    max: { daily_reply: 80, daily_comment: 30, daily_dm: 0, daily_publish: 10, min_gap_s: 60, max_gap_s: 3600 },
    note: null,
  },
  {
    code: 'douyin',
    name: '抖音',
    enabled: true,
    capabilities: ['search', 'comments', 'reply', 'comment', 'dm', 'publish', 'browse', 'like', 'favorite', 'follow'],
    defaults: { daily_reply: 30, daily_comment: 10, daily_dm: 10, daily_publish: 3, min_gap_s: 180, max_gap_s: 600 },
    max: { daily_reply: 80, daily_comment: 30, daily_dm: 30, daily_publish: 10, min_gap_s: 60, max_gap_s: 3600 },
    note: null,
  },
  {
    code: 'kuaishou',
    name: '快手',
    enabled: false,
    capabilities: ['search', 'comments', 'reply'],
    defaults: { daily_reply: 20, daily_comment: 10, daily_dm: 0, min_gap_s: 240, max_gap_s: 600 },
    max: { daily_reply: 60, daily_comment: 20, daily_dm: 0, min_gap_s: 60, max_gap_s: 3600 },
    note: '即将支持',
  },
]

export const platformName = (code: string) => PLATFORMS.find((p) => p.code === code)?.name ?? code

// ───────── 素材 ─────────

export const assetFileUrl = (id: number, thumb = false) => `/api/v1/assets/${id}/file${thumb ? '?thumb=1' : ''}`

export function assetRef(a: AssetRec): AssetRef {
  return {
    id: a.id,
    kind: a.kind,
    source: a.source,
    url: assetFileUrl(a.id),
    thumb_url: assetFileUrl(a.id, true),
    width: a.width,
    height: a.height,
    duration_ms: a.duration_ms,
  }
}

export function assetOut(a: AssetRec, d: DemoDB = db()): Asset {
  const used = d.contents.filter((c) => c.status !== 'archived' && (c.image_ids.includes(a.id) || c.cover_id === a.id || c.video_id === a.id || c.asset_ids.includes(a.id))).length
  return {
    id: a.id,
    kind: a.kind,
    source: a.source,
    name: a.name,
    mime: a.mime,
    size: a.size,
    width: a.width,
    height: a.height,
    duration_ms: a.duration_ms,
    tags: a.tags,
    description: a.description,
    status: a.status,
    url: assetFileUrl(a.id),
    thumb_url: assetFileUrl(a.id, true),
    used,
    draft: !!a.draft,
    created_at: a.created_at,
  }
}

/**
 * 素材列表按草稿过滤（契约第 27 节）：`GET /assets` 默认不返回生成工作台的草稿结果，带 `draft=1` 时只返回草稿。
 * 用法：`d.assets.filter(assetDraftFilter(query.get('draft')))`。
 */
export function assetDraftFilter(draft: string | null | undefined): (a: AssetRec) => boolean {
  const only = draft === '1' || draft === 'true'
  return (a) => !!a.draft === only
}

// ───────── 发布与内容 ─────────

export function pubOut(p: PubRec, d: DemoDB = db()): Publication {
  const acc = d.accounts.find((a) => a.id === p.account_id)
  const c = d.contents.find((x) => x.id === p.content_id)
  return {
    id: p.id,
    content_id: p.content_id,
    account: { id: p.account_id, nickname: acc?.nickname ?? acc?.label ?? null, platform: p.platform },
    platform: p.platform,
    state: p.state,
    scheduled_at: p.scheduled_at,
    published_at: p.published_at,
    url: p.url,
    error_code: p.error_code,
    error: p.error,
    artifact_id: p.artifact_id,
    content: {
      id: p.content_id,
      title: c?.title ?? '',
      format: c?.format ?? 'image_text',
      cover_thumb_url: c?.cover_id ? assetFileUrl(c.cover_id, true) : null,
    },
  }
}

export function stageOf(c: ContentRec, pubs: PubRec[]): ContentStage {
  if (c.status === 'generating') return 'producing'
  if (c.status === 'failed' || pubs.some((p) => p.state === 'failed' || p.state === 'uncertain')) return 'problem'
  if (c.status === 'draft') return 'review'
  if (pubs.some((p) => p.state === 'published')) return 'published'
  return 'scheduled'
}

/** 这条内容属于哪些平台：做的时候选的，加上排过、发过的（取消的不算）。和后端 platforms_of 一样 */
export function platformsOf(c: ContentRec, pubs: PubRec[]): string[] {
  const out = [...(c.platforms ?? [])]
  for (const p of pubs) if (p.state !== 'cancelled' && !out.includes(p.platform)) out.push(p.platform)
  return out
}

export function contentOut(c: ContentRec, d: DemoDB = db()): Content {
  const pubs = d.publications.filter((p) => p.content_id === c.id)
  const find = (id: number | null) => (id ? d.assets.find((a) => a.id === id) : undefined)
  const cover = find(c.cover_id)
  const video = find(c.video_id)
  // 开始制作时记下的、当时生效的要求（workflow.ts 的 applyFlowNotes 写进 extra 的）。没有就不带这个字段
  const rawNotes: unknown = c.extra?.flow_notes
  const notes = Array.isArray(rawNotes) ? (rawNotes as { owner?: unknown; name?: unknown; instruction?: unknown; text?: unknown }[]) : []
  const flowNotes = notes
    .map((n) => ({
      role: String(n.owner ?? ''),
      name: String(n.name ?? ''),
      // 旧的演示数据只存了带前缀的 text，把前缀去掉当原文
      instruction: typeof n.instruction === 'string' ? n.instruction : String(n.text ?? '').replace(/^按你的要求(检查)?：/, ''),
    }))
    .filter((n) => n.role && n.name)
  return {
    id: c.id,
    format: c.format,
    origin: c.origin,
    status: c.status,
    stage: stageOf(c, pubs),
    title: c.title,
    body: c.body,
    hashtags: c.hashtags,
    cover: cover ? assetRef(cover) : null,
    images: c.image_ids.map((id) => find(id)).filter((a): a is AssetRec => !!a).map(assetRef),
    video: video ? assetRef(video) : null,
    script: c.script,
    progress: c.progress,
    check: c.check,
    declare_ai: c.declare_ai,
    error: c.error,
    topic_id: c.topic_id,
    platforms: platformsOf(c, pubs),
    publications: pubs.map((p) => pubOut(p, d)),
    ...(flowNotes.length ? { flow_notes: flowNotes } : {}),
    created_at: c.created_at,
    updated_at: c.updated_at,
  }
}

// ───────── 账号与执行端 ─────────

export function runnerOut(r: RunnerRec, d: DemoDB = db()): Runner {
  return {
    id: r.id,
    kind: 'local',
    name: r.name,
    os: r.os,
    version: r.version,
    hostname: r.hostname,
    online: r.online,
    last_seen_at: r.online ? new Date().toISOString() : r.last_seen_at,
    accounts: d.accounts.filter((a) => a.runner_id === r.id && a.state !== 'removed').length,
  }
}

/**
 * 账号输出里的 grants、routine、grant_caps（契约第 28.1 节）由 handlers/automation.ts 的 accountAutomationOut 提供。
 * 这里不能直接 import 那个文件：views.ts 被 router.ts、sim.ts 引用，处理文件又引用它们，绕成一圈之后
 * 处理文件顶层的 on() 会在路由表准备好之前执行。所以反过来，由 handlers/automation.ts 在加载时把函数注册进来。
 * 规矩：views.ts、sim.ts、router.ts、workflow.ts 都不 import handlers/ 下的文件。
 */
export type AccountExtras = (acc: AccountRec) => Pick<Account, 'grants' | 'routine' | 'grant_caps'>
let accountExtras: AccountExtras | null = null

export function registerAccountExtras(fn: AccountExtras): void {
  accountExtras = fn
}

function limitsOf(a: AccountRec) {
  const p = PLATFORMS.find((x) => x.code === a.platform) ?? PLATFORMS[0]
  return { ...p.defaults, ...(a.limits_custom ?? {}) }
}

export function accountOut(a: AccountRec, d: DemoDB = db()): Account {
  const runner = d.runners.find((r) => r.id === a.runner_id && !r.revoked)
  const limits = limitsOf(a)
  const today = bjDay()
  const sent = d.actions.filter((x) => x.account_id === a.id && x.state === 'sent' && dayOf(x.sent_at) === today)
  const published = d.publications.filter((p) => p.account_id === a.id && p.state === 'published' && dayOf(p.published_at) === today).length
  return {
    id: a.id,
    platform: a.platform,
    runtime: 'local',
    runner_id: runner ? a.runner_id : null,
    runner_name: runner?.name ?? null,
    runner_online: !!runner?.online,
    label: a.label,
    purpose: a.purpose ?? 'both',
    // 契约第 30.1 节：运营号登创作者中心，获客号和养号登普通用户页，都做两面都登
    surfaces: a.purpose === 'publish' ? ['creator'] : a.purpose === 'acquire' || a.purpose === 'nurture' ? ['web'] : ['creator', 'web'],
    current_job: demoCurrentJob(a, d),
    show_window: !!a.show_window,
    mute_audio: !!a.mute_audio,
    platform_uid: a.platform_uid,
    nickname: a.nickname,
    avatar_url: null,
    state: a.state,
    status_note: a.status_note,
    risk_code: a.risk_code,
    mode: a.mode,
    limits,
    limits_custom: a.limits_custom,
    caps_today: { reply: limits.daily_reply, comment: limits.daily_comment, dm: limits.daily_dm },
    used_today: {
      reply: sent.filter((x) => x.kind === 'reply').length,
      comment: sent.filter((x) => x.kind === 'comment').length,
      dm: sent.filter((x) => x.kind === 'dm').length,
      publish: published,
    },
    next_action_at: null,
    last_action_at: a.last_action_at,
    created_at: a.created_at,
    // 第 28.1 节：grants、routine、grant_caps
    ...(accountExtras ? accountExtras(a) : {}),
  }
}

/** 登录任务没记阶段时（旧数据），按任务状态推一个，保证输出里总有 stage */
function loginStage(login: LoginRec): LoginStage {
  if (login.stage) return login.stage
  if (login.status === 'done') return 'done'
  if (login.status === 'queued') return 'opening'
  if (login.status === 'leased') return 'qr'
  return 'failed'
}

export function loginOut(login: LoginRec): AccountLoginJob {
  return {
    job_id: login.job_id,
    status: login.status,
    error_code: login.error_code,
    error: login.error,
    remote_session_id: null,
    stage: loginStage(login),
    qr: login.qr ?? null,
  }
}

export function accountDetail(a: AccountRec, d: DemoDB = db()): AccountDetail {
  return {
    ...accountOut(a, d),
    login: a.login ? loginOut(a.login) : null,
  }
}

/** 第 22.1 节：发布账号为空 = 所有可用账号；非空时只用列出的里面仍然可用的 */
export function usableAccounts(d: DemoDB = db()): AccountRec[] {
  const canPublish = (a: AccountRec) =>
    a.state === 'active' && a.purpose !== 'acquire' && a.purpose !== 'nurture' && !!PLATFORMS.find((p) => p.code === a.platform)?.capabilities.includes('publish')
  const all = d.accounts.filter(canPublish)
  const ids = d.workflow ? getStage(d.workflow.definition, 'publish').account_ids.filter((id) => d.accounts.some((a) => a.id === id && a.state !== 'removed')) : []
  return ids.length ? all.filter((a) => ids.includes(a.id)) : all
}

// ───────── 获客 ─────────

export function leadOut(l: LeadRec, d: DemoDB = db()): Lead {
  const camp = d.campaigns.find((c) => c.id === l.campaign_id)
  const act = d.actions.filter((a) => a.lead_id === l.id).sort((a, b) => b.id - a.id)[0]
  return { ...l, campaign_name: camp?.name ?? '', action: act ? { id: act.id, kind: act.kind, state: act.state, text: act.text } : null }
}

export function actionOut(a: ActionRec, d: DemoDB = db()): OutreachAction {
  const acc = d.accounts.find((x) => x.id === a.account_id)
  const lead = a.lead_id ? d.leads.find((l) => l.id === a.lead_id) : undefined
  const imageIds = a.kind === 'dm' ? [] : (a.image_ids ?? [])
  const images = imageIds
    .map((id) => d.assets.find((x) => x.id === id && x.kind === 'image' && !x.deleted))
    .filter((x): x is AssetRec => !!x)
    .map(assetRef)
  return {
    id: a.id,
    kind: a.kind,
    origin: a.origin,
    platform: a.platform,
    state: a.state,
    text: a.text,
    image_ids: imageIds,
    images,
    check: a.check,
    edited: a.edited,
    account: { id: a.account_id, nickname: acc?.nickname ?? null, platform: a.platform },
    lead: lead ? { id: lead.id, nickname: lead.nickname, content: lead.content, score: lead.score, item_title: lead.item?.title ?? null, item_url: lead.item?.url ?? null } : null,
    target_name: a.target_name,
    ...(a.target ? { target: a.target } : {}),
    error_code: a.error_code,
    error: a.error,
    artifact_id: a.artifact_id,
    approved_at: a.approved_at,
    sent_at: a.sent_at,
    created_at: a.created_at,
  }
}

export function campaignOut(c: CampaignRec, d: DemoDB = db()): Campaign {
  const leads = d.leads.filter((l) => l.campaign_id === c.id)
  const product = d.products.find((p) => p.id === c.product_id)
  return {
    ...c,
    product_name: product?.name ?? '',
    stats: {
      items: new Set(leads.map((l) => l.item?.id)).size,
      leads: leads.length,
      qualified: leads.filter((l) => (l.score ?? 0) >= c.min_score).length,
      contacted: leads.filter((l) => ['contacted', 'replied', 'won'].includes(l.status)).length,
      replied: leads.filter((l) => l.status === 'replied' || l.status === 'won').length,
    },
  }
}

// ───────── 工作区与订阅 ─────────

export function subscriptionActive(d: DemoDB = db()): boolean {
  return !!d.subscription && Date.parse(d.subscription.expire_at) > Date.now()
}

export function workspaceOut(d: DemoDB = db()): Workspace {
  const s = d.subscription
  return {
    id: d.workspace.id,
    name: d.profile?.brand_name || d.workspace.name,
    industry: d.profile?.industry || d.workspace.industry,
    settings: d.workspace.settings,
    risk_acked: d.workspace.risk_acked,
    subscription: s
      ? {
          plan_code: s.plan_code,
          plan_name: s.plan_name,
          tier: s.tier,
          expire_at: s.expire_at,
          active: subscriptionActive(d),
          local_seats: s.local_seats,
          cloud_seats: s.cloud_seats,
          ai_units: s.ai_units,
          ai_used: s.ai_used,
          seats_used: { local: d.accounts.filter((a) => a.state !== 'removed').length, cloud: 0 },
        }
      : null,
    onboarding: {
      runner: d.runners.some((r) => !r.revoked),
      account: d.accounts.some((a) => a.state === 'active'),
      product: d.products.some((p) => !p.archived),
      campaign: d.campaigns.some((c) => c.status !== 'archived'),
    },
    assistant_phase: d.main?.phase ?? 'interview',
  }
}

// ───────── 启动清单（第 22.2、22.3 节） ─────────

export function checklistOut(d: DemoDB = db()): Checklist {
  const first = d.publications
    .filter((p) => p.state === 'published' && p.published_at)
    .sort((a, b) => Date.parse(a.published_at!) - Date.parse(b.published_at!))[0]
  const firstContent = first ? d.contents.find((c) => c.id === first.content_id) : undefined
  const firstAcc = first ? d.accounts.find((a) => a.id === first.account_id) : undefined
  const steps: ChecklistStep[] = [
    { key: 'profile', label: '明确定位', done: !!d.profile, cta_label: '看定位', cta_path: '/team' },
    { key: 'team', label: '搭建团队', done: !!d.workflow, cta_label: '看团队', cta_path: '/team' },
    { key: 'account', label: '连接发布账号', done: usableAccounts(d).length > 0, cta_label: '去连接', cta_path: '/accounts?connect=1' },
    { key: 'approve', label: '确认第一条内容', done: d.contents.some((c) => !!c.approved_at), cta_label: '去看看', cta_path: '/content?stage=review' },
    { key: 'publish', label: '发出第一条内容', done: !!first, cta_label: '看排期', cta_path: '/content?view=calendar' },
  ]
  return {
    steps,
    done: steps.filter((s) => s.done).length,
    total: steps.length,
    first_published: first
      ? {
          publication_id: first.id,
          content_id: first.content_id,
          title: firstContent?.title ?? '',
          platform: first.platform,
          account_nickname: firstAcc?.nickname ?? null,
          published_at: first.published_at,
          url: first.url,
          artifact_id: first.artifact_id,
        }
      : null,
  }
}

// ───────── 团队面板 ─────────

export function workflowOut(d: DemoDB = db()): Workflow | null {
  if (!d.workflow) return null
  const { gift_state: _gift, ...wf } = d.workflow
  return wf
}

export function teamOut(d: DemoDB = db()): Team {
  const wf = d.workflow
  const today = bjDay()
  const paused = wf?.status === 'paused'
  if (!wf) {
    return {
      workflow_status: 'none',
      revision: 0,
      roles: (['planner', 'creator', 'reviewer', 'publisher', 'engager'] as const).map((key) => ({
        key,
        name: ROLE_NAMES[key],
        state: 'off',
        status_line: '团队还没搭建，先在助手里聊几句',
        today: [],
        next: null,
        blocker: { text: '还没搭建团队', cta_label: '去和助手聊聊', cta_path: '/' },
        config: {},
      })),
      flows: flowsOut(d),
      staff: staffOut(d),
    }
  }
  const def = wf.definition
  const plan = getStage(def, 'plan')
  const create = getStage(def, 'create')
  const review = getStage(def, 'review')
  const publish = getStage(def, 'publish')
  const engage = getStage(def, 'engage')
  const [ws, we] = planWindow(today)
  const weekTopics = d.topics.filter((t) => t.planned_date >= ws && t.planned_date <= we && t.status !== 'skipped')
  const nextTopic = d.topics.filter((t) => t.status === 'planned' && t.planned_date >= today).sort((a, b) => a.planned_date.localeCompare(b.planned_date))[0]
  const live = d.contents.filter((c) => c.status !== 'archived')
  const producing = live.filter((c) => c.status === 'generating')
  const producedToday = live.filter((c) => dayOf(c.produced_at) === today)
  const drafts = live.filter((c) => c.status === 'draft')
  const approvedToday = live.filter((c) => dayOf(c.approved_at) === today)
  const pubs = d.publications
  const scheduled = pubs.filter((p) => p.state === 'scheduled' || p.state === 'queued' || p.state === 'publishing').sort((a, b) => Date.parse(a.scheduled_at ?? '') - Date.parse(b.scheduled_at ?? ''))
  const publishedToday = pubs.filter((p) => p.state === 'published' && dayOf(p.published_at) === today)
  const usable = usableAccounts(d)
  const leadsToday = d.leads.filter((l) => dayOf(l.created_at) === today)
  const draftsReplies = d.actions.filter((a) => a.state === 'draft')
  const pausedLine = '团队已暂停，恢复后接着干'

  // 能整个关掉的岗位只有获客（engage.enabled）；审核关掉 = 改成自动发布（review.mode）
  const engagerOn = engage.enabled

  const planner: Role = {
    key: 'planner',
    name: ROLE_NAMES.planner,
    state: paused ? 'off' : 'idle',
    status_line: paused ? pausedLine : nextTopic ? `本周排了 ${weekTopics.length} 个选题，下一个是${weekdayName(nextTopic.planned_date)}的《${nextTopic.title}》` : `本周排了 ${weekTopics.length} 个选题，后面的还没排`,
    today: [
      { label: '本周选题', value: weekTopics.length },
      { label: '已做成内容', value: weekTopics.filter((t) => t.status === 'used').length },
    ],
    next: nextTopic ? { label: `《${nextTopic.title}》`, at: `${nextTopic.planned_date}T01:00:00Z` } : null,
    blocker: null,
    config: { ...plan },
  }
  const creator: Role = {
    key: 'creator',
    name: ROLE_NAMES.creator,
    state: paused ? 'off' : producing.length ? 'working' : 'idle',
    status_line: paused ? pausedLine : producing.length ? `正在做 ${producing.length} 条内容` : producedToday.length ? `今天做好了 ${producedToday.length} 条，等下一个选题` : '手上的内容都做完了',
    today: [
      { label: '今天做好', value: producedToday.length },
      { label: '制作中', value: producing.length },
    ],
    next: null,
    blocker: null,
    config: { ...create },
  }
  const reviewer: Role = {
    key: 'reviewer',
    name: ROLE_NAMES.reviewer,
    state: review.mode === 'auto' ? 'off' : drafts.length ? 'waiting' : 'idle',
    status_line: review.mode === 'auto' ? '已改成自动发布，做好的内容不用你确认' : drafts.length ? `有 ${drafts.length} 条内容等你拍板` : '没有要你确认的内容',
    today: [
      { label: '等你确认', value: drafts.length },
      { label: '今天确认', value: approvedToday.length },
    ],
    next: null,
    blocker: null,
    config: { ...review },
  }
  const nextPub = scheduled[0]
  const nextPubAcc = nextPub ? d.accounts.find((a) => a.id === nextPub.account_id) : undefined
  const publisher: Role = {
    key: 'publisher',
    name: ROLE_NAMES.publisher,
    state: paused ? 'off' : !usable.length ? 'blocked' : scheduled.some((p) => p.state === 'publishing') ? 'working' : 'idle',
    status_line: paused
      ? pausedLine
      : !usable.length
        ? '还没有能发内容的账号，接上一个就能开始发'
        : nextPub
          ? `下一条${whenText(Date.parse(nextPub.scheduled_at ?? ''))}发到${platformName(nextPub.platform)}${nextPubAcc?.nickname ? `「${nextPubAcc.nickname}」` : ''}`
          : `已接 ${usable.length} 个账号，确认过的内容会按 ${publish.slots.join('、')} 排期`,
    today: [
      { label: '今天已发', value: publishedToday.length },
      { label: '已排期', value: scheduled.length },
    ],
    next: nextPub ? { label: d.contents.find((c) => c.id === nextPub.content_id)?.title ?? '', at: nextPub.scheduled_at } : null,
    blocker: usable.length === 0 ? { text: '还没有连接发布账号', cta_label: '去连接', cta_path: '/accounts?connect=1' } : null,
    config: { ...publish },
  }
  const engager: Role = {
    key: 'engager',
    name: ROLE_NAMES.engager,
    state: !engagerOn ? 'off' : paused ? 'off' : draftsReplies.length ? 'waiting' : 'working',
    status_line: !engagerOn
      ? '还没打开。打开后会在相关笔记的评论区找有需要的人'
      : paused
        ? pausedLine
        : draftsReplies.length
          ? `今天找到 ${leadsToday.length} 位可能的客人，有 ${draftsReplies.length} 条回复等你确认`
          : `今天找到 ${leadsToday.length} 位可能的客人`,
    today: [
      { label: '今天新客人', value: leadsToday.length },
      { label: '待确认回复', value: draftsReplies.length },
    ],
    next: null,
    blocker: engagerOn && !usable.length ? { text: '获客需要一个已连接的账号', cta_label: '去连接', cta_path: '/accounts?connect=1' } : null,
    config: { ...engage },
  }
  return { workflow_status: wf.status, revision: wf.revision, roles: [planner, creator, reviewer, publisher, engager], flows: flowsOut(d), staff: staffOut(d) }
}

const ROLE_NAMES = { planner: '策划', creator: '创作', reviewer: '你来拍板', publisher: '发布', engager: '获客' } as const

// ───────── 助手状态 ─────────

export function sessionProfile(s: SessionRec, d: DemoDB = db()): Profile | null {
  if (s.kind === 'main' && d.profile) return d.profile
  if (!s.card) return null
  return profileFromSlots(s.slots, s.card, null)
}

export function stateOut(s: SessionRec, d: DemoDB = db()): AssistantState {
  const isMain = s.kind === 'main'
  return {
    session_id: s.id,
    phase: s.phase,
    messages: s.messages.slice(-50),
    profile: sessionProfile(s, d),
    workflow: isMain ? workflowOut(d) : null,
    checklist: isMain && d.workflow ? checklistOut(d) : null,
    gift: isMain ? d.gift : null,
  }
}
