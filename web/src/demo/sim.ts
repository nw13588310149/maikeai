/**
 * 演示模式的「后台」：内容制作、排期、发布、素材识别、执行端上线、扫码登录、回复发送。
 * 每条记录带着开始时间，每次请求先 tick() 按当前时间往前推，刷新页面也能接着走。
 */

import type { ContentFormat, ContentProgress, Script, Topic } from '../lib/studio'
import { addDays, bjAt, bjDay, iso, rand } from './clock'
import type { AccountRec, AssetRec, ContentRec, DemoDB, PubRec } from './model'
import { db, nextId, save } from './store'
import { platformName, usableAccounts } from './views'
import { applyFlowNotes, getStage } from './workflow'
import { checkPost, topicIdeas, writePost } from './writer'

// ───────── 素材 ─────────

export function addAsset(d: DemoDB, init: Partial<AssetRec> & { name: string; label: string }): AssetRec {
  const rec: AssetRec = {
    id: nextId('asset'),
    kind: 'image',
    source: 'ai',
    mime: 'image/png',
    size: rand(380_000, 1_400_000),
    width: 1104,
    height: 1472,
    duration_ms: null,
    tags: [],
    description: '',
    status: 'ready',
    created_at: iso(),
    ready_at: null,
    pending: null,
    deleted: false,
    tone: rand(0, 7),
    ...init,
  }
  d.assets.push(rec)
  return rec
}

// ───────── 制作计划 ─────────

const STEP_LABELS: Record<string, string> = {
  write: '写文案',
  script: '写脚本',
  images: '配图',
  clips: '生成画面',
  voice: '配音',
  compose: '剪辑合成',
  cover: '做封面',
}

function planSteps(format: ContentFormat, part: string): string[] {
  if (format === 'image_text') {
    if (part === 'text') return ['write']
    if (part === 'images') return ['images', 'cover']
    return ['write', 'images', 'cover']
  }
  const video = format === 'mix_cut' ? ['compose', 'cover'] : ['clips', 'voice', 'compose', 'cover']
  if (part === 'text') return ['script']
  if (part === 'video') return video
  if (part === 'recut') return ['compose', 'cover']
  return ['script', ...video]
}

const STEP_MS: Record<string, [number, number]> = {
  write: [2200, 3200],
  script: [2200, 3200],
  images: [2800, 4200],
  clips: [4000, 6000],
  voice: [1500, 2500],
  compose: [3000, 4500],
  cover: [1000, 1600],
}

export function startGen(c: ContentRec, part: string): void {
  const keys = planSteps(c.format, part)
  c.status = 'generating'
  c.error = null
  c.gen = { start: Date.now(), steps: keys.map((key) => ({ key, label: STEP_LABELS[key], ms: rand(STEP_MS[key][0], STEP_MS[key][1]) })) }
  c.progress = keys.map((key, i) => ({ key, label: STEP_LABELS[key], state: i === 0 ? 'running' : 'pending' }))
  c.updated_at = iso()
}

export interface NewContent {
  format: ContentFormat
  topic: string
  angle?: string
  pillar?: string
  topic_id?: number | null
  origin: ContentRec['origin']
  instruction?: string
  asset_ids?: number[]
  platforms?: string[]
}

export function createContent(d: DemoDB, init: NewContent): ContentRec {
  const c: ContentRec = {
    id: nextId('content'),
    format: init.format,
    origin: init.origin,
    status: 'generating',
    title: init.topic.slice(0, 20),
    body: '',
    hashtags: [],
    cover_id: null,
    image_ids: [],
    video_id: null,
    script: null,
    progress: [],
    check: null,
    declare_ai: false,
    error: null,
    topic_id: init.topic_id ?? null,
    topic: init.topic,
    angle: init.angle ?? '',
    pillar: init.pillar ?? '',
    instruction: init.instruction ?? '',
    asset_ids: init.asset_ids ?? [],
    platforms: init.platforms ?? [],
    gen: null,
    approved_at: null,
    produced_at: null,
    created_at: iso(),
    updated_at: iso(),
  }
  if (c.topic_id) {
    const t = d.topics.find((x) => x.id === c.topic_id)
    if (t) {
      t.status = 'used'
      t.content_id = c.id
    }
  }
  d.contents.push(c)
  startGen(c, 'all')
  return c
}

/** 做完一步之后真的把结果写进内容 */
function doStep(d: DemoDB, c: ContentRec, key: string): void {
  const create = d.workflow ? getStage(d.workflow.definition, 'create') : null
  if (key === 'write' || key === 'script') {
    const draft = writePost(d.profile, c.topic, c.pillar, c.instruction)
    c.title = draft.title
    c.body = draft.body
    c.hashtags = draft.hashtags
    c.check = checkPost(c.title, c.body)
    if (key === 'script') c.script = makeScript(d, c, create?.video_seconds ?? 30, create?.voice ?? '')
  } else if (key === 'images') {
    const n = create?.images_per_post ?? 3
    const uploads = d.assets.filter((a) => !a.deleted && a.status === 'ready' && a.source === 'upload' && a.kind === 'image')
    const picked = c.asset_ids.length ? c.asset_ids.filter((id) => uploads.some((a) => a.id === id)) : create?.use_assets === 'ai_only' ? [] : uploads.slice((c.id * 2) % Math.max(1, uploads.length)).concat(uploads).slice(0, n).map((a) => a.id)
    const ids = picked.slice(0, n)
    let ai = 0
    while (ids.length < n && create?.use_assets !== 'upload_only') {
      const a = addAsset(d, { name: `${c.title}-配图${ids.length + 1}.png`, label: c.title, tone: (c.id + ids.length) % 8, tags: ['AI 配图', c.pillar].filter(Boolean), description: `为《${c.title}》生成的配图` })
      ids.push(a.id)
      ai++
    }
    c.image_ids = ids
    c.declare_ai = ai > 0
  } else if (key === 'clips') {
    c.declare_ai = true
  } else if (key === 'compose') {
    const secs = create?.video_seconds ?? 30
    const v = addAsset(d, { source: 'render', kind: 'video', mime: 'video/mp4', name: `${c.title}.mp4`, label: c.title, width: 1080, height: 1920, duration_ms: secs * 1000, size: rand(6_000_000, 18_000_000), tags: ['成片'], description: `《${c.title}》的成片` })
    c.video_id = v.id
  } else if (key === 'cover') {
    const cover = addAsset(d, { source: 'cover', name: `${c.title}-封面.png`, label: c.title.slice(0, 14), tone: c.id % 8, tags: ['封面'], description: `《${c.title}》的封面` })
    c.cover_id = cover.id
  }
}

function makeScript(d: DemoDB, c: ContentRec, seconds: number, voice: string): Script {
  const uploads = d.assets.filter((a) => !a.deleted && a.source === 'upload' && a.status === 'ready')
  const n = Math.max(3, Math.round(seconds / 5))
  const each = Math.round((seconds * 1000) / n)
  const lines = c.body.split(/[。！？\n]+/).map((s) => s.trim()).filter((s) => s.length >= 4)
  return {
    voice: voice || '温和女声',
    shots: Array.from({ length: n }, (_, i) => {
      const asset = c.format === 'mix_cut' && uploads.length ? uploads[(i + c.id) % uploads.length] : null
      const line = lines[i % Math.max(1, lines.length)] ?? c.title
      return {
        source: asset ? ('asset' as const) : ('ai' as const),
        asset_id: asset?.id ?? null,
        prompt: asset ? '' : `暖色调的店内画面，${c.topic}，镜头 ${i + 1}`,
        start_ms: 0,
        duration_ms: each,
        caption: line.slice(0, 18),
        narration: line.slice(0, Math.round(each / 250)),
      }
    }),
  }
}

function advanceContent(d: DemoDB, c: ContentRec, now: number): void {
  if (c.status !== 'generating' || !c.gen) return
  let t = c.gen.start
  const progress: ContentProgress[] = []
  let finished = true
  for (const s of c.gen.steps) {
    const end = t + s.ms
    const prev = c.progress.find((p) => p.key === s.key)
    if (now >= end) {
      if (prev?.state !== 'done') doStep(d, c, s.key)
      progress.push({ key: s.key, label: s.label, state: 'done' })
    } else {
      progress.push({ key: s.key, label: s.label, state: now >= t ? 'running' : 'pending' })
      finished = false
    }
    t = end
  }
  c.progress = progress
  if (finished) {
    c.gen = null
    c.status = 'draft'
    c.produced_at = iso(now)
    c.updated_at = iso(now)
    if (d.workflow && getStage(d.workflow.definition, 'review').mode === 'auto' && c.check?.ok !== false) approveContent(d, c)
  }
}

/** 不等计时，直接把一条内容做完（搭建见面礼、生成演示数据时用） */
export function finishNow(d: DemoDB, c: ContentRec): void {
  if (!c.gen) return
  for (const s of c.gen.steps) doStep(d, c, s.key)
  c.progress = c.gen.steps.map((s) => ({ key: s.key, label: s.label, state: 'done' }))
  c.gen = null
  c.status = 'draft'
  c.produced_at = iso()
  c.updated_at = iso()
}

// ───────── 排期与发布 ─────────

const LIVE: PubRec['state'][] = ['scheduled', 'queued', 'publishing', 'published', 'uncertain']

/** 按工作流的时段和每天条数，给这个账号找最近的空档 */
export function nextSlot(d: DemoDB, accountId: number, after = Date.now() + 60_000): number {
  const publish = d.workflow ? getStage(d.workflow.definition, 'publish') : { slots: ['12:00', '20:00'], per_day: 1 }
  const taken = d.publications.filter((p) => p.account_id === accountId && LIVE.includes(p.state) && p.scheduled_at)
  const today = bjDay()
  for (let i = 0; i < 60; i++) {
    const day = addDays(today, i)
    const onDay = taken.filter((p) => bjDay(Date.parse(p.scheduled_at!)) === day)
    if (onDay.length >= publish.per_day) continue
    for (const slot of [...publish.slots].sort()) {
      const t = bjAt(day, slot)
      if (t < after) continue
      if (onDay.some((p) => Date.parse(p.scheduled_at!) === t)) continue
      return t
    }
  }
  return after + 86400_000
}

export function addPublication(d: DemoDB, c: ContentRec, acc: AccountRec, at: number): PubRec {
  const p: PubRec = {
    id: nextId('publication'),
    content_id: c.id,
    account_id: acc.id,
    platform: acc.platform,
    state: 'scheduled',
    scheduled_at: iso(at),
    queued_at: null,
    published_at: null,
    url: null,
    error_code: null,
    error: null,
    artifact_id: null,
    counted: false,
    created_at: iso(),
    updated_at: iso(),
  }
  d.publications.push(p)
  return p
}

export function approveContent(d: DemoDB, c: ContentRec, accountIds?: number[], scheduledAt?: string): void {
  c.status = 'approved'
  c.approved_at = iso()
  c.updated_at = iso()
  const usable = usableAccounts(d)
  const accs = accountIds?.length ? usable.filter((a) => accountIds.includes(a.id)) : usable
  for (const acc of accs) {
    if (d.publications.some((p) => p.content_id === c.id && p.account_id === acc.id && LIVE.includes(p.state))) continue
    const at = scheduledAt ? Date.parse(scheduledAt) : nextSlot(d, acc.id)
    addPublication(d, c, acc, at)
  }
}

/** 接上账号之后，把已经确认、还没排期的内容补排上 */
function scheduleMissing(d: DemoDB): void {
  const usable = usableAccounts(d)
  if (!usable.length) return
  for (const c of d.contents) {
    if (c.status !== 'approved') continue
    if (d.publications.some((p) => p.content_id === c.id && LIVE.includes(p.state))) continue
    if (d.publications.some((p) => p.content_id === c.id && p.state === 'failed')) continue
    approveContent(d, c)
  }
}

function hex(n: number): string {
  return Array.from({ length: n }, () => '0123456789abcdef'[rand(0, 15)]).join('')
}

export function markPublished(d: DemoDB, p: PubRec, at = Date.now()): void {
  const c = d.contents.find((x) => x.id === p.content_id)
  const acc = d.accounts.find((a) => a.id === p.account_id)
  p.state = 'published'
  p.published_at = iso(at)
  p.queued_at = p.queued_at ?? iso(at)
  p.updated_at = iso(at)
  p.url = p.platform === 'douyin' ? `https://www.douyin.com/note/7${String(rand(1e9, 9e9))}${String(rand(1e8, 9e8))}` : `https://www.xiaohongshu.com/explore/${hex(24)}`
  const art = { id: nextId('artifact'), title: c?.title ?? '', platform: p.platform, nickname: acc?.nickname ?? '', created_at: iso(at) }
  d.artifacts.push(art)
  p.artifact_id = art.id
  p.counted = true
  if (acc) acc.last_action_at = iso(at)
  if (!d.firstPublishNotified) {
    d.firstPublishNotified = true
    d.messages.unshift({
      id: nextId('message'),
      kind: 'publish',
      title: '第一条内容已经发出去了',
      body: `《${c?.title ?? ''}》已经发到${platformName(p.platform)}${acc?.nickname ? `「${acc.nickname}」` : ''}。之后团队会按排期接着发，你只要确认内容就行。`,
      link: `/content?id=${p.content_id}`,
      read: false,
      created_at: iso(at),
    })
  }
}

/**
 * 这个账号现在能不能替商家做这件事（契约第 28.4 节）：这一项授权被关掉时不能；
 * 点了「全部暂停」时，发布以外的互动都不能（发布停不停由暂停团队管，契约第 28.1 节）。
 * 账号上还没有授权记录的旧数据按「没关」算。任务不取消，只是先不下发，授权打开后接着做。
 */
export function grantAllows(d: DemoDB, accountId: number | null | undefined, action: 'publish' | 'reply' | 'comment' | 'dm'): boolean {
  if (d.automation?.paused && action !== 'publish') return false
  const acc = d.accounts.find((a) => a.id === accountId)
  return acc?.grants?.[action]?.enabled !== false
}

function advancePub(d: DemoDB, p: PubRec, now: number): void {
  if (p.state === 'scheduled') {
    if (!p.scheduled_at || Date.parse(p.scheduled_at) > now) return
    if (d.workflow?.status === 'paused') return
    const acc = d.accounts.find((a) => a.id === p.account_id)
    const runner = acc ? d.runners.find((r) => r.id === acc.runner_id && !r.revoked) : undefined
    if (acc?.state !== 'active' || !runner?.online) return
    if (!grantAllows(d, p.account_id, 'publish')) return
    p.state = 'queued'
    p.queued_at = iso(now)
    p.updated_at = iso(now)
  }
  if (p.state === 'queued' && p.queued_at && now - Date.parse(p.queued_at) >= 1500) {
    p.state = 'publishing'
    p.updated_at = iso(now)
  }
  if (p.state === 'publishing' && p.queued_at && now - Date.parse(p.queued_at) >= 5500) markPublished(d, p, now)
}

// ───────── 选题 ─────────

/** 补齐从 from 起 7 天的选题，数量按 plan.topics_per_week */
export function planTopics(d: DemoDB, origin: Topic['origin'], from = bjDay()): Topic[] {
  if (!d.workflow) return []
  const plan = getStage(d.workflow.definition, 'plan')
  const create = getStage(d.workflow.definition, 'create')
  const to = addDays(from, 6)
  const inRange = d.topics.filter((t) => t.planned_date >= from && t.planned_date <= to && t.status !== 'skipped')
  const need = plan.topics_per_week - inRange.length
  if (need <= 0) return []
  const ideas = topicIdeas(d.profile, plan.pillars, need, d.topics.map((t) => t.title))
  const out: Topic[] = []
  ideas.forEach((idea, i) => {
    const t: Topic = {
      id: nextId('topic'),
      pillar: idea.pillar,
      title: idea.title,
      angle: idea.angle,
      format: create.formats[i % create.formats.length],
      planned_date: addDays(from, Math.floor((i * 7) / Math.max(need, 1))),
      status: 'planned',
      content_id: null,
      origin,
    }
    d.topics.push(t)
    out.push(t)
  })
  return out
}

// ───────── 执行端、账号、回复 ─────────

function advanceRunnersAndAccounts(d: DemoDB, now: number): void {
  for (const code of d.pairCodes) {
    if (code.used || now - code.created_at < 4500 || Date.parse(code.expires_at) < now) continue
    code.used = true
    const n = d.runners.filter((r) => !r.revoked).length
    d.runners.push({
      id: nextId('runner'),
      name: n ? `店里的电脑 ${n + 1}` : '店里的电脑',
      os: 'Windows 11',
      version: '0.3.1',
      hostname: n ? `MAITIAN-PC${n + 1}` : 'MAITIAN-PC',
      online: true,
      last_seen_at: iso(now),
      created_at: iso(now),
      revoked: false,
    })
  }
  for (const a of d.accounts) {
    if (!a.login || a.state !== 'login_pending') continue
    // 已经失败、过期、取消的登录任务不再往下走（扫码各阶段由 handlers/devices.ts 自己推进，它可以把任务标成这几种状态）
    if (a.login.status !== 'queued' && a.login.status !== 'leased') continue
    const runner = d.runners.find((r) => r.id === a.runner_id && !r.revoked)
    if (!runner?.online) continue
    if (a.login.status === 'queued' && now >= a.login.done_at - 3000) a.login.status = 'leased'
    if (now >= a.login.done_at) {
      a.login.status = 'done'
      a.login.stage = 'done'
      a.login.qr = null
      a.state = 'active'
      a.status_note = null
      a.risk_code = null
      if (!a.nickname) {
        const brand = d.profile?.brand_name || '我的小店'
        a.nickname = a.platform === 'douyin' ? `${brand}·日常` : brand
        a.platform_uid = String(rand(1e8, 9e8))
      }
    }
  }
}

function advanceActions(d: DemoDB, now: number): void {
  for (const a of d.actions) {
    // 授权关着或全部暂停时先不发，排着队等（契约第 28.4 节）
    if (a.state === 'queued' && !grantAllows(d, a.account_id, a.kind)) continue
    if (a.state === 'queued' && a.send_at && now >= a.send_at - 2000) a.state = 'sending'
    if (a.state === 'sending' && a.send_at && now >= a.send_at) {
      a.state = 'sent'
      a.sent_at = iso(now)
      const lead = d.leads.find((l) => l.id === a.lead_id)
      if (lead && ['drafted', 'queued', 'qualified'].includes(lead.status)) lead.status = 'contacted'
      const acc = d.accounts.find((x) => x.id === a.account_id)
      if (acc) acc.last_action_at = iso(now)
    }
  }
}

function advanceAssets(d: DemoDB, now: number): void {
  for (const a of d.assets) {
    if (a.status !== 'processing' || !a.ready_at || now < a.ready_at) continue
    a.status = 'ready'
    if (a.pending) {
      a.tags = a.pending.tags
      a.description = a.pending.description
      a.pending = null
    }
  }
}

// ───────── 各模块自己注册的推进函数 ─────────

export type TickFn = (d: DemoDB, now: number) => void

const extraTicks: TickFn[] = []

/**
 * 注册一个推进函数：每次请求进来、处理之前，`tick()` 在自带的推进逻辑之后按注册顺序调用它，
 * 传入内存库和当前时间（毫秒）。函数里直接改 `d` 就行，`tick()` 结束时统一保存。
 * 要求：按真实时间推算（记录上存开始时间，不要存「上次推进到哪」之外的计数器），这样刷新页面能接着走；
 * 同一个函数重复注册只算一次；抛出的错误会被接住并打到控制台，不影响别的模块。
 * 在 handlers/ 下的文件顶层调用（它们引用 sim.ts；sim.ts、views.ts、router.ts 不引用处理文件，否则会循环引用）。
 */
export function registerTick(fn: TickFn): void {
  if (!extraTicks.includes(fn)) extraTicks.push(fn)
}

/** 按当前时间推进所有「后台」工作 */
export function tick(d: DemoDB = db()): void {
  const now = Date.now()
  advanceRunnersAndAccounts(d, now)
  advanceAssets(d, now)
  // 先把此刻生效的「自己加的要求」记进刚开始做的内容，再往前推进度：
  // 排在后面的话，两次请求之间就做完的内容（比如页面在后台、十几秒没有请求）一条要求都记不上。
  applyFlowNotes(d, now)
  for (const c of d.contents) advanceContent(d, c, now)
  scheduleMissing(d)
  for (const p of d.publications) advancePub(d, p, now)
  advanceActions(d, now)
  for (const fn of extraTicks) {
    try {
      fn(d, now)
    } catch (e) {
      console.error('[演示] 推进函数出错', e)
    }
  }
  save()
}
