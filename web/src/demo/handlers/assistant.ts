/**
 * 未注册访谈 /guest/* 和登录后的助手 /assistant/*（契约第 15.1–15.3、25.2 节）。
 *
 * 日常对话（团队搭好之后）没有模型，回复全靠规则：先看这句话是不是在问问题，再认修改指令和动作，
 * 最后才是兜底。规则只读写这条对话自己的上下文（上一次改了哪一项），所以「再多一条」「改回去」这类话接得上。
 * 界面上会标明这是内置规则，不冒充真实的 AI。
 *
 * 给 handlers/threads.ts 用的口子：prepareTurn（按请求体整理消息）、replyStream（流式回答一轮）、replyNow（不等待，生成演示数据用）。
 */

import { GUEST_OPENING } from '../../lib/chat'
import { customNodesOf, paramValue } from '../../lib/flowNodes'
import { ROLE_NAMES, ROLE_ORDER, type ChatCard, type ChatMessage, type Op, type RoleKey, type StaffDef, type StreamStep } from '../../lib/studio'
import { addDays, bjDay, iso, weekdayName } from '../clock'
import { DemoError, fail, json, notFound, num, paged, str, stream, type Result, type Streamer } from '../http'
import { emptySlots, type AssetRec, type ContentRec, type DemoDB, type SessionRec } from '../model'
import { on } from '../router'
import { createContent, finishNow, planTopics } from '../sim'
import { db, nextId, save } from '../store'
import { assetRef, checklistOut, contentOut, platformName, stateOut, subscriptionActive, teamOut, usableAccounts, workflowOut } from '../views'
import { defaultDefinition, getStage } from '../workflow'
import { buildCard, cnNumber, faqAnswer, interviewTurn, looksLikeQuestion, NUM, parseTimes, profileFromSlots, suggestKeywords } from '../writer'
import { createGeneration } from './generations'
import { commitOps, firstRevision, reportFor, undo } from './studio'

const GUEST_MAX_MESSAGES = 12
/** 一条消息最多带几张图（契约第 25.2 节） */
export const MAX_ATTACHMENTS = 4
/** 界面上那个按钮的名字。回复里提到它时要和按钮一字不差 */
const BUILD_BUTTON = '搭建我的团队'

/** 一条对话：主对话（SessionRec）和另开的对话（ThreadRec）都符合 */
export type Convo = Pick<SessionRec, 'messages'> & { extra?: Record<string, unknown> }

export function newSession(kind: SessionRec['kind'], token: string | null): SessionRec {
  return {
    id: nextId('session'),
    kind,
    token,
    phase: 'interview',
    slots: emptySlots(),
    asked: 'industry',
    turns: 0,
    messages: [{ id: nextId('chat'), role: 'assistant', text: GUEST_OPENING, cards: [], created_at: iso() }],
    card: null,
    created_at: iso(),
  }
}

/** 往一条对话里加一条消息。`more` 放这一轮新加的字段（attachments、steps、suggestions、stopped）。 */
export function addMessage(s: Pick<SessionRec, 'messages'>, role: ChatMessage['role'], text: string, cards: ChatCard[] = [], more: Partial<ChatMessage> = {}): ChatMessage {
  const m: ChatMessage = { id: nextId('chat'), role, text, cards, created_at: iso(), ...more }
  s.messages.push(m)
  return m
}

export function ensureMain(d: DemoDB): SessionRec {
  if (!d.main) d.main = newSession('main', null)
  return d.main
}

export function textOf(body: Record<string, unknown>): string {
  const text = str(body.text).trim()
  if (!text) fail(400, 'invalid', '说点什么吧', { text: '说点什么吧' })
  if (text.length > 500) fail(400, 'invalid', '一次最多 500 字', { text: '一次最多 500 字' })
  return text
}

/**
 * 把一段话按打字的节奏推出去，返回实际推出去了多少个字。
 * 不用 Streamer.type：中途被断开时要知道已经写出了多少，好把那一部分落库（stopped=true）。
 */
async function typeOut(out: Streamer, text: string): Promise<number> {
  let i = 0
  while (i < text.length && !out.signal?.aborted) {
    const n = 3 + Math.floor(Math.random() * 5)
    out.send('delta', { text: text.slice(i, i + n) })
    i = Math.min(text.length, i + n)
    await out.wait(25, 50)
  }
  return i
}

/** 访谈的一轮：先打字回复，问完了就在同一个流里出定位卡 */
async function interviewStream(s: SessionRec, text: string, out: Streamer): Promise<void> {
  s.turns += 1
  const r = interviewTurn(s.slots, s.asked, s.turns - 1, text)
  s.slots = r.slots
  s.asked = r.asked
  await out.wait(300, 700)
  const tail = s.kind === 'main' ? `没问题的话，点「${BUILD_BUTTON}」。` : '没问题的话，注册一个账号，我把这次聊的带过去，接着帮你搭团队。'
  const reply = r.step.ready ? `${r.step.reply}${tail}` : r.step.reply
  await out.type(reply)
  const cards: ChatCard[] = []
  if (r.step.ready) {
    await out.step('card', '整理品牌定位卡', () => {
      s.card = buildCard(s.slots)
      s.phase = 'card'
    }, [700, 1200])
    cards.push({ type: 'brand_card' })
    out.send('state', { phase: s.phase, profile: profileFromSlots(s.slots, s.card, null) })
  }
  const m = addMessage(s, 'assistant', reply, cards)
  save()
  out.send('message', { message: m })
}

// ───────── 未注册访谈 ─────────

on('POST', '/guest/sessions', () => {
  const d = db()
  const token = `g_${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`
  const s = newSession('guest', token)
  d.guests[token] = s
  return json({ token, state: stateOut(s, d) })
}, { public: true })

function guestOf(token: string): SessionRec {
  const s = db().guests[token]
  if (!s) fail(404, 'guest_not_found', '这次对话已经过期了，从头聊吧')
  return s!
}

on('GET', '/guest/sessions/:token', ({ params }) => json(stateOut(guestOf(params.token))), { public: true })

on('POST', '/guest/sessions/:token/messages', ({ params, body }) => {
  const d = db()
  const s = guestOf(params.token)
  const text = textOf(body)
  const used = s.messages.filter((m) => m.role === 'user').length
  if (d.flags.guestLimit || used >= GUEST_MAX_MESSAGES) fail(403, 'guest_limit', '注册后可以继续对话')
  return stream(async (out) => {
    addMessage(s, 'user', text)
    if (s.phase !== 'interview') {
      await out.wait(300, 600)
      const reply = '定位卡已经出好了。注册一个账号，我把这次聊的内容带过去，接着帮你把团队搭起来。'
      await out.type(reply)
      out.send('message', { message: addMessage(s, 'assistant', reply) })
      return
    }
    await interviewStream(s, text, out)
  })
}, { public: true })

// ───────── 助手：主对话 ─────────

on('GET', '/assistant', () => {
  const d = db()
  return json(stateOut(ensureMain(d), d))
})

on('GET', '/assistant/messages', ({ query }) => {
  const s = ensureMain(db())
  return json(paged([...s.messages].reverse(), query))
})

on('POST', '/assistant/claim', ({ body }) => {
  const d = db()
  const token = str(body.guest_token)
  const guest = d.guests[token]
  if (!guest) notFound('访谈记录')
  const main = ensureMain(d)
  delete d.guests[token]
  const busy = main.phase !== 'interview' || main.messages.some((m) => m.role === 'user')
  if (busy) return json({ claimed: false, state: stateOut(main, d) })
  main.phase = guest.phase
  main.slots = guest.slots
  main.asked = guest.asked
  main.turns = guest.turns
  main.card = guest.card
  main.messages = guest.messages.map((m) => ({ ...m, id: nextId('chat') }))
  return json({ claimed: true, state: stateOut(main, d) })
}, { always: true })

export const BUILD_STEPS = [
  { key: 'profile', label: '保存品牌定位' },
  { key: 'workflow', label: '搭建团队' },
  { key: 'topics', label: '策划本周选题' },
  { key: 'write', label: '写 3 条成品图文' },
  { key: 'images', label: '安排配图' },
] as const

function putStep(m: ChatMessage, step: StreamStep): void {
  const list = (m.steps ??= [])
  const i = list.findIndex((x) => x.key === step.key)
  if (i < 0) list.push(step)
  else list[i] = step
}

/**
 * 搭建的进度记在主对话的一条助手消息上（契约第 25.2 节：步骤落在那条消息的 steps 上）。
 * 中途断开后刷新页面能看到做到了哪一步；接着搭时沿用同一条，做完再补上正文和卡片。
 */
function buildMessage(s: SessionRec): ChatMessage {
  const id = s.extra?.build_message as number | undefined
  let m = id ? s.messages.find((x) => x.id === id) : undefined
  if (!m) {
    m = addMessage(s, 'assistant', '', [], { steps: [] })
    s.extra = { ...(s.extra ?? {}), build_message: m.id }
  }
  m.steps ??= []
  return m
}

/**
 * 搭建团队。out 为空时同步做完（生成演示数据用）。
 * 中途断开后再调用，从没做完的步骤接着做：已经做完的步骤不重做，也不再发事件。
 */
export async function runBuild(d: DemoDB, out: Streamer | null): Promise<void> {
  const s = ensureMain(d)
  if (!s.card) s.card = buildCard(s.slots)
  s.phase = 'building'
  d.gift = d.gift ?? { state: 'running', content_ids: [], topic_count: 0 }
  d.gift.state = 'running'
  const progress = buildMessage(s)
  const step = async (i: number, work: () => void | Promise<void>, ms?: [number, number]) => {
    const { key, label } = BUILD_STEPS[i]
    if (progress.steps?.find((x) => x.key === key)?.state === 'done') return
    putStep(progress, { key, label, state: 'running' })
    save()
    if (out) await out.step(key, label, work, ms)
    else await work()
    putStep(progress, { key, label, state: 'done' })
    save()
  }

  await step(0, () => {
    if (!d.profile) d.profile = profileFromSlots(s.slots, s.card, iso())
    d.workspace.name = d.profile.brand_name || d.workspace.name
    d.workspace.industry = d.profile.industry || d.workspace.industry
  }, [500, 800])

  await step(1, () => {
    if (d.workflow) return
    const pillars = (d.profile?.card?.pillars ?? []).map((p) => p.name)
    d.workflow = { id: 1, status: 'active', revision: 0, definition: defaultDefinition(pillars.length ? pillars : ['产品种草', '客户案例', '行业知识'], suggestKeywords(d.profile)), updated_at: iso(), gift_state: 'running' }
    firstRevision(d)
  }, [700, 1100])

  await step(2, () => {
    if (!d.topics.some((t) => t.origin === 'gift')) planTopics(d, 'gift')
    d.gift!.topic_count = d.topics.filter((t) => t.origin === 'gift').length
  }, [800, 1200])

  await step(3, async () => {
    const giftTopics = d.topics.filter((t) => t.origin === 'gift').sort((a, b) => a.planned_date.localeCompare(b.planned_date) || a.id - b.id)
    for (const t of giftTopics) {
      if (d.gift!.content_ids.length >= 3) break
      if (t.status === 'used') continue
      const c = createContent(d, { format: 'image_text', topic: t.title, angle: t.angle, pillar: t.pillar, topic_id: t.id, origin: 'gift' })
      finishNow(d, c)
      d.gift!.content_ids.push(c.id)
      save()
      if (out) {
        await out.wait(700, 1100)
        out.send('content', { content: contentOut(c, d) })
      }
    }
  }, [400, 600])

  await step(4, () => {
    d.gift!.state = 'done'
    d.workflow!.gift_state = 'done'
  }, [500, 900])

  s.phase = 'ready'
  const n = d.gift.topic_count
  const reply = `团队搭好了。策划排了本周 ${n} 个选题，创作先写好了 3 条图文，都放在「等你拍板」里，看一眼就能定。下一步把发布账号接上，确认过的内容就会按时发出去。`
  if (out) await out.type(reply)
  progress.text = reply
  progress.cards = [
    { type: 'team', revision: d.workflow!.revision },
    { type: 'gift', content_ids: d.gift.content_ids, topic_count: n },
    { type: 'checklist' },
  ]
  progress.suggestions = ['团队现在怎么设置的', '怎么接账号']
  progress.created_at = iso()
  if (s.extra) delete s.extra.build_message
  save()
  if (out) {
    out.send('state', { phase: 'ready', profile: d.profile, workflow: workflowOut(d), checklist: checklistOut(d), gift: d.gift })
    out.send('message', { message: progress })
  }
}

on('POST', '/assistant/start', () => {
  const d = db()
  const s = ensureMain(d)
  if (s.phase === 'interview') fail(400, 'not_ready', '先聊几句，出了定位卡再搭建')
  return stream(async (out) => {
    if (s.phase === 'ready') {
      out.send('state', stateOut(s, d))
      return
    }
    await runBuild(d, out)
  })
})

// ───────── 日常对话：一轮回复由若干件事组成 ─────────

/** 这一轮回复的草稿：每做完一件事，往里加一段话、一张卡片 */
interface Draft {
  lines: string[]
  cards: ChatCard[]
  steps: StreamStep[]
  suggestions: string[]
  /** 团队配置或定位变了，要把最新的推给界面 */
  workflowTouched: boolean
  /** 这一轮新建的内容，要推给界面 */
  contents: ContentRec[]
}

/** 一件事。带 step 的是真实执行的步骤（会发 step 事件、落在消息上）；run 返回 false 表示这一步没做成 */
interface Task {
  step?: { key: string; label: string }
  run: (r: Draft) => void | boolean
}

const say = (text: string, suggestions: string[] = []): Task => ({
  run: (r) => {
    r.lines.push(text)
    r.suggestions.push(...suggestions)
  },
})

/** 这条对话里上一次改的是哪一项（白名单 path）。「再多一条」「不对，是晚上」靠它接上文 */
const lastPath = (c: Convo): string | null => (typeof c.extra?.last_path === 'string' ? c.extra.last_path : null)
function remember(c: Convo, path: string | null): void {
  c.extra = { ...(c.extra ?? {}), last_path: path }
}

/** 能「再多一条」的数量类字段 */
const COUNTERS: Record<string, { name: string; unit: string }> = {
  'publish.per_day': { name: '每天发布', unit: '条' },
  'plan.topics_per_week': { name: '每周选题', unit: '个' },
  'create.images_per_post': { name: '每条配图', unit: '张' },
  'create.ai_video_per_week': { name: '每周的 AI 视频', unit: '条' },
}

const ROLE_WORDS: [RegExp, RoleKey][] = [
  [/策划/, 'planner'],
  [/创作/, 'creator'],
  [/拍板|审核|确认/, 'reviewer'],
  [/发布/, 'publisher'],
  [/获客|找客/, 'engager'],
]
const roleOf = (word: string): RoleKey | null => ROLE_WORDS.find(([re]) => re.test(word))?.[1] ?? null

/** 自定义要求默认接在各岗位的哪一步后面（要是那个岗位里真有的节点，契约第 26.2 节） */
const CUSTOM_AFTER: Record<RoleKey, string> = { planner: 'topics', creator: 'copy', reviewer: 'check', publisher: 'schedule', engager: 'draft' }

const splitList = (s: string) => s.split(/[、,，；;\s]|和|以及/).map((x) => x.trim().replace(/^[「“"']|[」”"'。.！!]$/g, '')).filter(Boolean)
const trimEnd = (s: string) => s.trim().replace(/[。.！!？?~～，,；;：:]+$/g, '').trim()
const staffOf = (d: DemoDB): StaffDef[] => d.workflow?.definition.staff ?? []

/** 从一句话里认出对团队配置的修改（契约第 14.2、26.2、26.3 节的白名单） */
function parseOps(d: DemoDB, text: string): Op[] {
  const ops: Op[] = []
  const def = d.workflow!.definition
  const cur = (path: string) => paramValue(path, def, d.profile)
  const set = (path: string, value: unknown) => ops.push({ op: 'set', path, value })
  const n = (re: RegExp) => {
    const m = text.match(re)
    const v = m ? cnNumber(m[1]) : NaN
    return Number.isFinite(v) ? v : null
  }

  // 每天发几条
  if (/每天多发\s*(?:一|1)\s*(?:条|篇)/.test(text)) set('publish.per_day', Number(cur('publish.per_day') ?? 1) + 1)
  else if (/每天少发\s*(?:一|1)\s*(?:条|篇)/.test(text)) set('publish.per_day', Number(cur('publish.per_day') ?? 1) - 1)
  else {
    const v = n(new RegExp(`(?:每天|一天|每日)(?:只|就|都|改成|改为|改到|最多)?(?:发|发布|更新|推)?\\s*${NUM}\\s*(?:条|篇)`))
    if (v !== null) set('publish.per_day', v)
  }

  // 每周选题数
  if (/每周多(?:排|出|做)\s*(?:一|1)\s*个?(?:选题|题目|题)/.test(text)) set('plan.topics_per_week', Number(cur('plan.topics_per_week') ?? 5) + 1)
  else {
    const v = n(new RegExp(`(?:每周|一周|每星期)(?:排|出|做|策划|安排|改成|改为)?\\s*${NUM}\\s*个?(?:选题|题目|题)`)) ?? n(new RegExp(`选题(?:数|数量)?(?:改成|改为|改到|调到)\\s*${NUM}`))
    if (v !== null) set('plan.topics_per_week', v)
  }

  // 内容方向：加一个、去掉一个
  const addPillar = text.match(/(?:加(?:一个|上|个)?|增加|添加|新增)(?:一个)?内容方向[:：，,「“" ]*(.+)/)
  const dropPillar = text.match(/(?:去掉|删掉|删除|不要|不做)(?:一个)?内容方向[:：，,「“" ]*(.+)/) ?? text.match(/(?:去掉|删掉|删除|不要|不做)[「“" ]*(.+?)[」”" ]*(?:这个|这一个|那个)?(?:内容)?方向/)
  if (addPillar) for (const p of splitList(addPillar[1]).slice(0, 3)) ops.push({ op: 'add', path: 'plan.pillars', value: p.slice(0, 20) })
  else if (dropPillar) {
    const want = trimEnd(dropPillar[1]).replace(/[「」“”"]/g, '')
    const hit = getStage(def, 'plan').pillars.find((p) => p === want || p.includes(want) || want.includes(p))
    ops.push({ op: 'remove', path: 'plan.pillars', value: hit ?? want })
  }

  // 配图张数、视频时长、每周 AI 视频
  const images = n(new RegExp(`(?:配|放|用)\\s*${NUM}\\s*张(?:图|配图)`)) ?? n(new RegExp(`配图(?:数量|张数)?(?:改成|改为|改到)?\\s*${NUM}\\s*张`))
  if (images !== null) set('create.images_per_post', images)
  const seconds = n(new RegExp(`视频(?:时长|长度)?(?:改成|改为|做成|控制在|剪到|改到|做)?\\s*${NUM}\\s*秒`)) ?? n(new RegExp(`${NUM}\\s*秒的?视频`))
  if (seconds !== null) set('create.video_seconds', seconds)
  const aiVideos = n(new RegExp(`每周(?:做|出|来)?\\s*${NUM}\\s*条\\s*AI\\s*视频`, 'i'))
  if (aiVideos !== null) set('create.ai_video_per_week', aiVideos)

  // 做哪几种内容、画面从哪来
  if (/只做图文|不做视频|去掉视频/.test(text)) set('create.formats', ['image_text'])
  else if (/(?:也做|加上|开始做|增加)\s*AI\s*视频/i.test(text)) ops.push({ op: 'add', path: 'create.formats', value: 'ai_video' })
  else if (/(?:也做|加上|开始做|增加)(?:混剪)?视频/.test(text)) ops.push({ op: 'add', path: 'create.formats', value: 'mix_cut' })
  if (/只用我(?:自己)?(?:上传|拍|传)的/.test(text)) set('create.use_assets', 'upload_only')
  else if (/(?:全部|都|全)用\s*AI\s*(?:生成|画|配图|出图|的图)/i.test(text)) set('create.use_assets', 'ai_only')
  else if (/优先用我(?:自己)?(?:上传|拍|传)的/.test(text)) set('create.use_assets', 'prefer_upload')

  // 语气
  const tone = text.match(/语气(?:再|更)?(?:改得|变得|换成|改成)?([\u4e00-\u9fa5]{1,4}?)(?:一点|一些|点)/) ?? text.match(/(活泼|正式|亲切|专业|温柔|幽默|接地气|轻松|口语)(?:一点|一些|点)/)
  if (tone) set('profile.tone', tone[1])

  // 先确认还是自动发
  if (/先(?:给我|让我)?确认|先(?:给我|让我)看|我(?:来|要)确认|要我确认|发之前(?:先)?(?:给我|让我)看|改回先确认/.test(text)) set('review.mode', 'manual')
  else if (/自动发布|自动发|不用(?:我|给我)?确认|做好(?:了)?(?:就)?直接发|不用给我看/.test(text)) set('review.mode', 'auto')

  // 发布时间：只有在说发布时间的语境里才找时间点
  const aboutTime = /发布时间|发布时段|时段|几点|点.{0,2}发|[:：]\d{2}.{0,2}发|(?:早上|早晨|上午|中午|下午|傍晚|晚上)(?:再)?(?:发|推)|(?:改到|换成|换到|放到|挪到|改成|改为)\s*.{0,4}?(?:早上|早晨|上午|中午|下午|傍晚|晚上|\d{1,2}\s*[点:：])/
  if (aboutTime.test(text)) {
    const times = parseTimes(text)
    if (times.length) set('publish.slots', times)
  }

  // 获客：开关、关键词、分数线、动作
  if (/(?:打开|开启|开始|启用|恢复)获客|帮我找(?:客人|客户)|开始找客/.test(text)) set('engage.enabled', true)
  else if (/(?:关掉|关闭|停掉|停止|暂停|停用)获客|不(?:用|要)(?:再)?找客/.test(text)) set('engage.enabled', false)
  const keywords = text.match(/(?:关键词|搜索词)(?:改成|换成|设为|设成|改为|用|是)[:：]?\s*(.*)/)
  const addKeyword = text.match(/(?:加(?:一个|上|个)?|增加|添加|新增)(?:一个)?(?:关键词|搜索词)[:：，, ]*(.+)/)
  const dropKeyword = text.match(/(?:去掉|删掉|删除|不要)(?:一个)?(?:关键词|搜索词)[:：，, ]*(.+)/)
  if (addKeyword) for (const k of splitList(addKeyword[1]).slice(0, 5)) ops.push({ op: 'add', path: 'engage.keywords', value: k.slice(0, 30) })
  else if (dropKeyword) for (const k of splitList(dropKeyword[1]).slice(0, 5)) ops.push({ op: 'remove', path: 'engage.keywords', value: k })
  else if (keywords) {
    const list = splitList(keywords[1]).slice(0, 20)
    if (list.length) set('engage.keywords', list)
  }
  const score = text.match(/(?:意向分|分数线|门槛)(?:改到|改成|设为|调到|调整到|提到|降到)?\s*(\d{1,3})/)
  if (score) set('engage.min_score', Number(score[1]))
  if (/只发私信/.test(text)) set('engage.actions', ['dm'])
  else if (/只(?:回复|回)评论|不(?:要|用|发)私信|关掉私信|去掉私信/.test(text)) set('engage.actions', ['reply'])
  else if (/(?:也|再|加上|打开|开启|可以|同时)发?私信/.test(text)) ops.push({ op: 'add', path: 'engage.actions', value: 'dm' })
  else if (/(?:也|再|加上|打开|开启)回复评论/.test(text)) ops.push({ op: 'add', path: 'engage.actions', value: 'reply' })

  return ops
}

/** 自己加的员工（契约第 26.3 节）。返回要做的事；这句话和员工无关时返回 null */
function staffTasks(d: DemoDB, convo: Convo, text: string): Task[] | null {
  const staff = staffOf(d)
  // 撤掉、停用、启用
  const act = text.match(/(?:把|将)?[「“"]?(.+?)[」”"]?(?:这个|那个|这位|那位)?员工(?:给)?(撤掉|撤了|去掉|删掉|删了|辞掉|辞了|停掉|停用|停了|关掉|启用|恢复|打开)/) ?? text.match(/(撤掉|去掉|删掉|辞掉|停掉|停用|关掉|启用|恢复)[「“"]?(.+?)[」”"]?(?:这个|那个)?员工/)
  if (act) {
    const [who, verb] = /^(?:撤|去|删|辞|停|关|启|恢)/.test(act[1]) && act[2] ? [act[2], act[1]] : [act[1], act[2]]
    const want = who.replace(/^(?:把|将|那个|这个)/, '').trim()
    const hit = staff.find((s) => s.name === want || s.name.includes(want) || want.includes(s.name))
    if (!hit) {
      const have = staff.length ? `现在有：${staff.map((s) => `「${s.name}」`).join('、')}。` : '现在还没有自己加的员工。'
      return [say(`没找到叫「${want}」的员工。${have}`, staff.length ? [] : ['加一个员工，负责检查错别字'])]
    }
    if (/撤|去掉|删|辞/.test(verb)) return [opsTask(d, convo, [{ op: 'remove', path: 'staff', value: hit.id }])]
    return [opsTask(d, convo, [{ op: 'set', path: `staff.${hit.id}.enabled`, value: /启用|恢复|打开/.test(verb) }])]
  }
  // 加一个
  if (!/(?:加|招|添|请|雇|安排)(?:一个|个|一位|位|一名|名)?(?:新的?)?(?:负责|专门|管|叫|名叫)?.{0,40}?员工|(?:加|招|添)(?:一个|个|一位)?(?:新的?)?员工/.test(text)) return null
  const named = text.match(/(?:叫|名字叫|名叫|名字是|起名)[「“"']?([^」”"'，。,；;\s]{1,12})/)
  const duty = trimEnd((text.match(/负责(.+?)的员工/) ?? text.match(/员工[，,：:\s]*(?:叫[^，,。；;\s]+)?[，,：:\s]*(?:负责|专门|用来|来|去|管)?(.*)$/))?.[1] ?? '')
    .replace(/^(?:叫[^，,。；;\s]+[，,：:\s]*)/, '')
    .replace(/[，,]?(?:接在|放在|排在|跟在).*$/, '')
    .trim()
  const name = (named?.[1] ?? duty).slice(0, 12)
  if (!name) return [say('这个员工叫什么、负责什么？一句话告诉我就行，比如「加一个员工，负责检查错别字」。', ['加一个员工，负责检查错别字', '加一个员工，负责在正文最后写上门店地址'])]
  const where = text.match(/(?:接在|放在|排在|跟在)(.{1,6}?)(?:岗位)?(?:的)?(?:后面|之后|后边|后)/)
  const afterStaff = where ? staff.find((s) => where[1].includes(s.name)) : undefined
  const after = afterStaff?.id ?? (where ? roleOf(where[1]) : null) ?? 'creator'
  return [opsTask(d, convo, [{ op: 'add', path: 'staff', value: { name, duty: duty.slice(0, 100), after } }])]
}

/**
 * 给某个岗位加一条要求（自定义节点，契约第 26.2 节）。
 * `explicit`：只认「给创作加一条要求：……」这种点了名的说法；否则认「以后……」这种没点名的，岗位按内容猜。
 */
function customRuleOps(text: string, explicit: boolean): Op[] {
  const m = explicit ? text.match(/给(.{2,6}?)(?:岗位|那边)?(?:再)?加(?:一条|一个|条|个)?(?:要求|规矩|规定|规则)[:：，,\s]+(.+)/) : text.match(/^(?:以后|今后|从现在起|往后)[，,\s]*(.{2,})/)
  if (!m) return []
  const instruction = trimEnd(m[m.length - 1])
  if (!instruction) return []
  const role = explicit ? roleOf(m[1]) : /回复|评论|私信|客人|客户/.test(instruction) ? 'engager' : /选题|题目/.test(instruction) ? 'planner' : 'creator'
  if (!role) return []
  return [{ op: 'add', path: `flow.${role}.custom`, value: { name: instruction.slice(0, 20), instruction: instruction.slice(0, 300), after: CUSTOM_AFTER[role] } }]
}

/** 应用一组修改指令：成了带一张修改记录卡片（可以撤销），没成把原因说出来 */
function opsTask(d: DemoDB, convo: Convo, ops: Op[]): Task {
  return {
    step: { key: 'apply', label: '调整团队' },
    run: (r) => {
      const res = commitOps(d, ops, 'ai')
      const rejected = res.rejected.map((x) => x.reason)
      if (!res.revision) {
        r.lines.push(`这个改不了：${rejected.join('；') || '没有可以改的地方'}。`)
        r.cards.push({ type: 'change', revision: null, summary: '', rejected })
        r.suggestions.push('团队现在怎么设置的')
        return false
      }
      const applied = res.revision.ops
      remember(convo, applied[applied.length - 1]?.path ?? null)
      const timing = applied.some((op) => /^(?:publish|plan|create)\./.test(op.path)) ? '从下一次排期开始生效，' : ''
      r.lines.push(`好，${res.summary}。${timing}不合适随时可以撤销。`)
      r.cards.push({ type: 'change', revision: res.revision.revision, summary: res.summary, rejected })
      r.workflowTouched = true
      const path = applied[applied.length - 1]?.path ?? ''
      if (COUNTERS[path]) r.suggestions.push('再多一条')
      r.suggestions.push('改回去', '团队现在怎么设置的')
    },
  }
}

const undoTask = (d: DemoDB, convo: Convo): Task => ({
  step: { key: 'undo', label: '撤销上一次修改' },
  run: (r) => {
    const rec = undo(d)
    remember(convo, null)
    r.lines.push(`改回去了：${rec.summary}。团队按之前的安排干活。`)
    r.workflowTouched = true
    r.suggestions.push('团队现在怎么设置的')
  },
})

/** 上一句带的图：这句话没带图、但说了「这张图」时用 */
function recentAttachments(d: DemoDB, convo: Convo): AssetRec[] {
  for (let i = convo.messages.length - 1; i >= 0; i--) {
    const m = convo.messages[i]
    if (m.role !== 'user' || !m.attachments?.length) continue
    return m.attachments.map((a) => d.assets.find((x) => x.id === a.id && !x.deleted)).filter((a): a is AssetRec => !!a)
  }
  return []
}

/** 「生成一张图 …」「帮我做个视频 …」：单独生成，不进内容流程（契约第 25.2 节的 generate 动作） */
function generateTask(d: DemoDB, text: string, images: AssetRec[]): Task[] | null {
  const image = text.match(new RegExp(`(?:生成|画|做|出|来|要)\\s*(?:${NUM}|几)?\\s*(?:张|幅)(?:图片|配图|图|海报|封面)?[:：，,\\s]*(.*)`)) ?? text.match(/(?:生成|画)(?:图片|图|海报|封面)[:：，,\s]*(.*)/)
  const video = image ? null : text.match(/(?:生成|做|来|出|拍|要)\s*(?:一|1)?\s*(?:个|段)\s*(?:AI\s*)?(?:短)?视频[:：，,\s]*(.*)/i) ?? text.match(/生成\s*(?:AI\s*)?(?:短)?视频[:：，,\s]*(.*)/i)
  if (!image && !video) return null
  const kind = image ? 'image' : 'video'
  const rest = image ? image[image.length - 1] : video![1]
  const prompt = trimEnd(rest.replace(/^(?:关于|的|是|要)/, ''))
  if (!prompt) {
    return [say(kind === 'image' ? '想要什么样的画面？写一句描述，比如「生成一张图：刚出炉的肉桂卷，暖色的晨光」。' : '想要一段什么样的视频？写一句描述，比如「帮我做个视频：早上开门，第一炉面包出炉」。')]
  }
  const count = image && image.length > 2 && image[1] ? Math.max(1, Math.min(4, cnNumber(image[1]) || 1)) : 1
  return [
    {
      step: { key: 'generate', label: kind === 'image' ? '提交图片生成' : '提交视频生成' },
      run: (r) => {
        const refs = images.slice(0, kind === 'image' ? 4 : 1).map((a) => a.id)
        const g = createGeneration(d, { kind, prompt, ...(kind === 'image' ? { count } : {}), ...(refs.length ? { ref_ids: refs } : {}) })
        const what = kind === 'image' ? ` ${g.count} 张图` : `一段 ${g.seconds ?? 5} 秒的视频`
        const ref = refs.length ? '，照着你发来的图做' : ''
        r.lines.push(`好，开始生成${what}${ref}，这次用 ${g.units} 额度。做好了会显示在下面，也能在[生成工作台](/content/studio?kind=${kind})里看到。`)
        r.cards.push({ type: 'generation', generation_id: g.id })
        r.suggestions.push('AI 额度还剩多少')
      },
    },
  ]
}

/** 「做一条关于 … 的图文」「这周加一条视频」：交给创作现在就做 */
function createTask(d: DemoDB, text: string, images: AssetRec[]): Task[] | null {
  // 「每天多发一条」「每周多排一个选题」说的是节奏，不是做一条
  if (/每天|每日|每周|多发|少发/.test(text)) return null
  const m = text.match(/(?:加|写|做|出|发|来|弄)\s*(?:一|1)\s*(?:条|篇)(.*)/)
  if (!m) return null
  const isVideo = /视频/.test(text)
  const topicText = trimEnd(m[1])
    .replace(/^(?:关于|有关|讲|说说)/, '')
    .replace(/的?(?:图文|笔记|内容|视频|文案|帖子)$/, '')
    .replace(/^的/, '')
    .trim()
  if (!topicText && /关于|有关/.test(text)) return [say('想做关于什么的？比如「做一条关于周末新品的图文」。', ['做一条关于周末新品的图文'])]
  return [
    {
      step: { key: 'create', label: '交给创作' },
      run: (r) => {
        const next = topicText ? undefined : d.topics.filter((t) => t.status === 'planned' && t.planned_date >= bjDay()).sort((a, b) => a.planned_date.localeCompare(b.planned_date))[0]
        const topic = (topicText || next?.title || '店里的新变化').slice(0, 20)
        const c = createContent(d, {
          format: isVideo ? 'mix_cut' : 'image_text',
          topic,
          angle: next?.angle,
          pillar: next?.pillar ?? getStage(d.workflow!.definition, 'plan').pillars[0] ?? '',
          topic_id: next?.id ?? null,
          origin: 'chat',
          instruction: topicText ? text : '',
          asset_ids: images.map((a) => a.id),
        })
        const from = topicText ? '' : next ? '题目用的是选题计划里排着的下一个，' : ''
        const withImages = images.length ? `用上你发来的 ${images.length} 张图，` : ''
        r.lines.push(`好，让创作现在就做一条${isVideo ? '视频' : '图文'}《${c.title}》。${from}${withImages}做好了会放进「等你拍板」。`)
        r.cards.push({ type: 'content', content_id: c.id })
        r.contents.push(c)
        r.suggestions.push('有什么等我处理')
      },
    },
  ]
}

// ───────── 自由提问：从真实的演示数据里取数回答 ─────────

const lookup = (label: string, run: Task['run']): Task => ({ step: { key: 'lookup', label }, run })
const mdDay = (day: string) => `${Number(day.slice(5, 7))}月${Number(day.slice(8, 10))}日`

function reportTask(d: DemoDB): Task {
  return lookup('查今天的记录', (r) => {
    const rep = reportFor(d, bjDay())
    if (!rep.produced && !rep.published && !rep.replies && !rep.leads) {
      r.lines.push('今天到现在团队还没有产出。排好的内容到点会发，做好的会放进「等你拍板」。')
    } else {
      r.lines.push(
        [
          '今天到现在：',
          [`- 做好内容 **${rep.produced}** 条`, `- 发出去 **${rep.published}** 条`, `- 回复评论 **${rep.replies}** 条`, `- 新找到可能的客人 **${rep.leads}** 位，其中意向比较明确的 ${rep.qualified} 位`].join('\n'),
          `这些事自己做，大约要 ${rep.saved_minutes} 分钟。怎么折算的，下面的战报里能点开看。`,
        ].join('\n\n'),
      )
    }
    r.cards.push({ type: 'report', day: rep.day })
    r.suggestions.push('这周怎么样', '有什么等我处理')
  })
}

function weekTask(d: DemoDB): Task {
  return lookup('查最近 7 天的记录', (r) => {
    const today = bjDay()
    const days = Array.from({ length: 7 }, (_, i) => reportFor(d, addDays(today, i - 6)))
    const sum = (key: 'produced' | 'published' | 'replies' | 'leads') => days.reduce((s, x) => s + x[key], 0)
    const rows = days.map((x) => `| ${mdDay(x.day)} ${weekdayName(x.day)} | ${x.produced} | ${x.published} | ${x.replies} | ${x.leads} |`)
    r.lines.push(
      [
        '最近 7 天，团队做了这些：',
        ['| 日期 | 做好内容 | 发出去 | 回复评论 | 新客人 |', '| --- | ---: | ---: | ---: | ---: |', ...rows, `| **合计** | **${sum('produced')}** | **${sum('published')}** | **${sum('replies')}** | **${sum('leads')}** |`].join('\n'),
        '每天的明细在[战报](/team?view=report)里。',
      ].join('\n\n'),
    )
    r.suggestions.push('今天的战报', '有什么等我处理')
  })
}

function pendingTask(d: DemoDB): Task {
  return lookup('查等你处理的事', (r) => {
    const items: string[] = []
    if (d.subscription && !subscriptionActive(d)) items.push('套餐到期了，团队停着 → [去续费](/plan)')
    const drafts = d.contents.filter((c) => c.status === 'draft').length
    if (drafts) items.push(`**${drafts} 条内容**等你拍板 → [去看看](/content?stage=review)`)
    const replies = d.actions.filter((a) => a.state === 'draft').length
    if (replies) items.push(`**${replies} 条回复**等你确认 → [去确认](/leads?tab=drafts)`)
    const problems = d.contents.filter((c) => c.status === 'failed').length + d.publications.filter((p) => p.state === 'failed' || p.state === 'uncertain').length
    if (problems) items.push(`**${problems} 条内容**没发出去或者要你核对 → [去处理](/content?stage=problem)`)
    for (const a of d.accounts.filter((x) => x.state === 'need_login' || x.state === 'risk_paused')) {
      items.push(`${platformName(a.platform)}账号「${a.nickname ?? a.label ?? '未命名'}」${a.state === 'need_login' ? '要重新登录' : '被平台限制了'} → [去处理](/accounts)`)
    }
    if (!usableAccounts(d).length) items.push('还没有能发内容的账号，确认过的内容发不出去 → [去接入](/accounts?connect=1)')
    if (!items.length) {
      r.lines.push('现在没有要你处理的事，团队在按排期干活。')
      r.suggestions.push('今天的战报')
      return
    }
    r.lines.push(`现在有 ${items.length} 件事等你：\n\n${items.map((x) => `- ${x}`).join('\n')}`)
    r.suggestions.push('今天的战报', '团队现在怎么设置的')
  })
}

const USE_ASSETS: Record<string, string> = { prefer_upload: '优先用你上传的', ai_only: '全部用 AI 生成', upload_only: '只用你上传的' }
const FORMATS: Record<string, string> = { image_text: '图文', mix_cut: '混剪视频', ai_video: 'AI 视频' }

/** 每个岗位现在是怎么设置的，一句话 */
function roleSetting(d: DemoDB, role: RoleKey): string {
  const def = d.workflow!.definition
  const plan = getStage(def, 'plan')
  const create = getStage(def, 'create')
  const review = getStage(def, 'review')
  const publish = getStage(def, 'publish')
  const engage = getStage(def, 'engage')
  switch (role) {
    case 'planner':
      return `每周出 ${plan.topics_per_week} 个选题，方向是${plan.pillars.map((p) => `「${p}」`).join('')}`
    case 'creator': {
      const video = create.formats.some((f) => f !== 'image_text') ? `，视频 ${create.video_seconds} 秒` : ''
      return `做${create.formats.map((f) => FORMATS[f]).join('、')}，每条图文配 ${create.images_per_post} 张图${video}；画面${USE_ASSETS[create.use_assets]}；语气「${d.profile?.tone || '默认'}」`
    }
    case 'reviewer':
      return review.mode === 'auto' ? '已经改成自动发布，做好的内容检查通过就直接排期' : '做好的内容先给你确认，你点了才发'
    case 'publisher': {
      const usable = usableAccounts(d).length
      return `每天发 ${publish.per_day} 条，时段 ${publish.slots.join('、')}；${usable ? `发到 ${usable} 个可用的账号` : '还没有能发内容的账号'}`
    }
    default:
      if (!engage.enabled) return '没打开'
      return `已打开，搜${engage.keywords.slice(0, 3).map((k) => `「${k}」`).join('')}${engage.keywords.length > 3 ? `等 ${engage.keywords.length} 个词` : ''}，意向分 ${engage.min_score} 以上才回，${engage.actions.includes('dm') ? (engage.actions.includes('reply') ? '回复评论和发私信' : '只发私信') : '只回复评论'}`
  }
}

function settingsTask(d: DemoDB): Task {
  return lookup('读团队现在的设置', (r) => {
    const wf = d.workflow!
    const def = wf.definition
    const parts = [`团队现在是这样安排的（第 ${wf.revision} 版）${wf.status === 'paused' ? '。**团队现在暂停着**，恢复后才会接着干' : ''}：`]
    parts.push(ROLE_ORDER.map((role) => `- **${ROLE_NAMES[role]}**：${roleSetting(d, role)}`).join('\n'))
    // 你自己加的：员工，和各岗位、各员工身上的要求（契约第 26.2、26.3 节）
    const own: string[] = []
    const staff = staffOf(d)
    const nameOf = (id: string) => (ROLE_ORDER.includes(id as RoleKey) ? ROLE_NAMES[id as RoleKey] : staff.find((s) => s.id === id)?.name ?? id)
    for (const s of staff) {
      const rules = (def.flows as Record<string, { custom: { name: string; enabled: boolean }[] } | undefined> | undefined)?.[s.id]?.custom ?? []
      const on = rules.filter((x) => x.enabled).length
      own.push(`- 员工「${s.name}」，接在${nameOf(s.after)}后面${s.duty ? `，负责${s.duty}` : ''}${s.enabled ? '' : '（已停用）'}${rules.length ? `；${on} 条要求在生效` : ''}`)
    }
    for (const role of ROLE_ORDER) {
      for (const c of customNodesOf(def, role)) own.push(`- 给${ROLE_NAMES[role]}加的要求：「${c.name}」${c.enabled ? '' : '（已停用）'}`)
    }
    if (own.length) parts.push(`你自己加的：\n\n${own.join('\n')}`)
    parts.push('想改哪一项，直接说。细的设置在[团队](/team)里。')
    r.lines.push(parts.join('\n\n'))
    r.suggestions.push('每天多发一条', '发布时间改到晚上 8 点')
  })
}

function roleTask(d: DemoDB, role: RoleKey): Task {
  return lookup(`看${ROLE_NAMES[role]}的情况`, (r) => {
    const info = teamOut(d).roles.find((x) => x.key === role)!
    const parts = [`**${info.name}**现在：${info.status_line}。`]
    if (info.today.length) parts.push(info.today.map((t) => `- ${t.label}：${t.value}`).join('\n'))
    if (info.blocker) parts.push(`卡在：${info.blocker.text} → [${info.blocker.cta_label}](${info.blocker.cta_path})`)
    parts.push(`它现在的设置：${roleSetting(d, role)}。`)
    r.lines.push(parts.join('\n\n'))
    r.suggestions.push('团队现在怎么设置的', '有什么等我处理')
  })
}

const ACCOUNT_STATES: Record<string, string> = {
  new: '还没登录',
  login_pending: '正在登录',
  active: '已连接',
  need_login: '要重新登录',
  paused: '已暂停',
  risk_paused: '被平台限制了',
}

function accountsTask(d: DemoDB): Task {
  return lookup('看账号和脉客助手', (r) => {
    const accounts = d.accounts.filter((a) => a.state !== 'removed')
    const runners = d.runners.filter((x) => !x.revoked)
    if (!accounts.length) {
      r.lines.push(`还没有接账号。${runners.length ? '' : '脉客助手也还没装。'}接上一个，确认过的内容才能发出去 → [去接入](/accounts?connect=1)`)
      r.suggestions.push('怎么接账号')
      return
    }
    const lines = accounts.map((a) => `- ${platformName(a.platform)}「${a.nickname ?? a.label ?? '未命名'}」：${ACCOUNT_STATES[a.state] ?? a.state}`)
    for (const x of runners) lines.push(`- 脉客助手「${x.name}」：${x.online ? '在线' : '不在线，内容暂时发不出去'}`)
    if (!runners.length) lines.push('- 脉客助手：还没装')
    r.lines.push(`账号和脉客助手现在的情况：\n\n${lines.join('\n')}\n\n每个账号允许 AI 做什么、每天做多少，在[账号](/accounts)里设。`)
    r.suggestions.push('会不会封号', '有什么等我处理')
  })
}

function quotaTask(d: DemoDB): Task {
  return lookup('查 AI 额度', (r) => {
    const s = d.subscription
    if (!s) {
      r.lines.push('现在还没有开通套餐，所以没有 AI 额度。套餐在[套餐与用量](/plan)里看。')
      return
    }
    const left = Math.max(0, s.ai_units - s.ai_used)
    const expired = !subscriptionActive(d)
    r.lines.push(
      [`AI 额度还剩 **${left}**（一共 ${s.ai_units}，已用 ${s.ai_used}）。`, `现在的套餐是「${s.plan_name}」，${expired ? '已经到期了' : `${mdDay(bjDay(Date.parse(s.expire_at)))}到期`}。每一项用了多少，在[套餐与用量](/plan)里。`].join('\n\n'),
    )
    r.suggestions.push('怎么收费')
  })
}

/** 这句话在问什么。认不出来返回 null */
function answer(d: DemoDB, text: string): Task | null {
  if (/(?:能不能|可以|可不可以|能|会不会).{0,6}(?:自动发|不用我?确认|直接发)|自动发.{0,4}(?:吗|么|\?|？)/.test(text)) {
    const auto = getStage(d.workflow!.definition, 'review').mode === 'auto'
    return say(
      auto
        ? '能，而且现在已经是自动发布了：做好的内容检查通过就直接排期，不用你点。想改回先给你看，说「改回先确认」。\n\n提醒一句：自动发布出了问题没人把关，平台限流的风险也会高一些。'
        : '能。现在是**先给你确认再发**，这是默认的、也是更稳的做法。想改成做好就自动发，说「改成自动发布」就行，随时能改回来。\n\n提醒一句：自动发布出了问题没人把关，平台限流的风险也会高一些。',
      auto ? ['改回先确认', '会不会封号'] : ['改成自动发布', '会不会封号'],
    )
  }
  const faq = faqAnswer(text)
  if (faq && !['hello', 'thanks', 'abilities'].includes(faq.key)) return say(faq.text, faq.suggestions)
  if (/额度|还剩多少|用了多少/.test(text)) return quotaTask(d)
  if (/账号.{0,8}(?:状态|怎么样|正常|在线|掉线|连着|情况)|脉客助手.{0,6}(?:在线|状态|正常|连着|怎么样|情况)|掉线了/.test(text)) return accountsTask(d)
  const role = text.match(/(策划|创作|发布|获客|拍板|审核)(?:岗位|那边|这边)?.{0,4}(?:在干什么|在做什么|在干嘛|干嘛呢|怎么样|忙什么|做了什么|什么状态|什么情况|进展)/)
  if (role) return roleTask(d, roleOf(role[1])!)
  if (/(?:团队|现在|目前).{0,6}(?:怎么设置|怎么安排|怎么配置|是什么设置|设置|配置|安排)|怎么设置的|当前设置|现在的安排/.test(text)) return settingsTask(d)
  if (/等我|要我(?:做|处理|确认|干)|需要我|待办|轮到我|我该(?:做|干)什么|下一步(?:做|干)?什么|有什么(?:事|要处理)/.test(text)) return pendingTask(d)
  if (/(?:这周|本周|这一周|最近|这几天|七天|7\s*天).{0,6}(?:怎么样|做了|干了|战报|情况|成绩|如何)|周报/.test(text)) return weekTask(d)
  if (/战报|今天.{0,4}(?:怎么样|干了|做了|如何|情况|成绩|进展|产出)|成绩/.test(text)) return reportTask(d)
  if (faq) return say(faq.text, faq.suggestions)
  return null
}

/** 听不懂时：老实说答不了，再给三件能做的事 */
const FALLBACK = [
  '这个我现在答不了。',
  '我能做的事，比如这三件：',
  '- 改团队的安排：「每天发 2 条」「发布时间改到晚上 8 点」\n- 做东西：「做一条关于周末新品的图文」「生成一张图：刚出炉的肉桂卷」\n- 汇报情况：「今天的战报」「有什么等我处理」',
].join('\n\n')

/**
 * 把一句话变成这一轮要做的事。顺序有讲究：
 * 撤销 → 接上文的话（再多一条、不对是…）→ 像提问的先当提问 → 生成、做内容 → 员工 → 改配置 → 暂停恢复 → 提问 → 兜底。
 */
function understand(d: DemoDB, convo: Convo, raw: string, attachments: AssetRec[]): Task[] {
  const text = raw.trim()
  const last = lastPath(convo)
  const def = d.workflow!.definition
  const images = attachments.length ? attachments : /这张图|这几张图|这些图|刚才的图|上面的图|发来的图/.test(text) ? recentAttachments(d, convo) : []

  if (/^(?:那|那就|算了|还是)?[，,\s]*(?:改回去|改回来|撤销|撤回|恢复原样|还是原来那样|还是按原来的|还是原来的|不改了)/.test(text)) return [undoTask(d, convo)]

  // 「再多一条」「再加一条」：在上一次改的数量上加一
  const more = /^(?:那|那就)?再(?:多|加|来|多发|多加|多排)\s*(?:一|1)\s*(?:条|篇|个|张)?[吧啊呀。.！!]*$/.test(text)
  const less = /^(?:那|那就)?(?:再)?少\s*(?:发)?(?:一|1)\s*(?:条|篇|个|张)[吧啊呀。.！!]*$/.test(text)
  if (more || less) {
    if (last && COUNTERS[last]) return [opsTask(d, convo, [{ op: 'set', path: last, value: Number(paramValue(last, def, d.profile) ?? 0) + (more ? 1 : -1) }])]
    return [say('你是指每天发几条，还是每周选题数？', ['每天多发一条', '每周多排一个选题'])]
  }

  // 「不对，是晚上」：用新的值重改上一个字段
  const fix = text.match(/^(?:不对|不是|错了|说错了|搞错了|我是说|我说的是|我的意思是)[，,。.\s]*(?:是|应该是|改成|要)?\s*(.+)/)
  if (fix) {
    const rest = fix[1]
    const again = parseOps(d, rest)
    if (again.length) return [opsTask(d, convo, again)]
    if (last === 'publish.slots') {
      const times = parseTimes(rest)
      if (times.length) return [opsTask(d, convo, [{ op: 'set', path: last, value: times }])]
    } else if (last && (COUNTERS[last] || last === 'create.video_seconds' || last === 'engage.min_score')) {
      const m = rest.match(new RegExp(NUM))
      const v = m ? cnNumber(m[1]) : NaN
      if (Number.isFinite(v)) return [opsTask(d, convo, [{ op: 'set', path: last, value: v }])]
    } else if (last === 'profile.tone') {
      const tone = trimEnd(rest).replace(/(?:一点|一些|点)$/, '')
      if (tone && tone.length <= 8) return [opsTask(d, convo, [{ op: 'set', path: last, value: tone }])]
    }
    return [say(last ? '没听明白要改成什么。把那一项完整说一遍就行，比如「发布时间改到晚上 8 点」。' : '我没找到刚才改了什么。把想改的那一项完整说一遍就行，比如「发布时间改到晚上 8 点」。', ['发布时间改到晚上 8 点', '每天发 2 条'])]
  }

  const fallback = [say(FALLBACK, ['每天发 2 条', '做一条关于周末新品的图文', '今天的战报'])]
  const question = looksLikeQuestion(text)
  if (question) {
    const hit = answer(d, text)
    if (hit) return [hit]
    // 「怎么暂停」「为什么没发」是在问，不是让我去做：答不上来就老实说，不能顺手把团队停了
    if (/^(?:请问)?(?:怎么|怎样|如何|为什么|为啥|什么|哪|多少|几)/.test(text)) return fallback
  }

  // 点了名的「给创作加一条要求：……」先认，免得要求里的字被当成「做一条」或别的修改
  const rule = customRuleOps(text, true)
  if (rule.length) return [opsTask(d, convo, rule)]
  const gen = generateTask(d, text, images)
  if (gen) return gen
  const create = createTask(d, text, images)
  if (create) return create
  const staff = staffTasks(d, convo, text)
  if (staff) return staff

  const tasks: Task[] = []
  let ops = parseOps(d, text)
  if (!ops.length) ops = customRuleOps(text, false)
  if (ops.length) tasks.push(opsTask(d, convo, ops))

  // 暂停、恢复说的是整个团队；「暂停获客」已经在上面当成关掉获客了
  if (!/获客/.test(text)) {
    if (/暂停|先停|停一下|都停|停工|歇一下/.test(text)) {
      tasks.push({
        step: { key: 'pause', label: '暂停团队' },
        run: (r) => {
          d.workflow!.status = 'paused'
          d.workflow!.updated_at = iso()
          r.lines.push('团队先停下了，已经排好的内容也不会发。想继续的时候跟我说「恢复」。')
          r.workflowTouched = true
          r.suggestions.push('恢复')
        },
      })
    } else if (/^恢复|恢复(?:团队|工作|干活)|继续(?:发|干|工作)|接着干|开工|复工/.test(text)) {
      tasks.push({
        step: { key: 'resume', label: '恢复团队' },
        run: (r) => {
          d.workflow!.status = 'active'
          d.workflow!.updated_at = iso()
          r.lines.push('团队接着干活了，排好的内容会按时发。')
          r.workflowTouched = true
          r.suggestions.push('有什么等我处理')
        },
      })
    } else if (/重新(?:排|策划)|换一批选题|再排一?批|重排选题|补(?:几个|一些)?选题/.test(text)) {
      tasks.push({
        step: { key: 'topics', label: '策划选题' },
        run: (r) => {
          const added = planTopics(d, 'ai')
          r.lines.push(added.length ? `策划补了 ${added.length} 个选题，在[选题计划](/content?view=plan)里能看到。` : '这周的选题已经排满了。想换的话，在[选题计划](/content?view=plan)里删掉不想做的，我再补。')
        },
      })
    }
  }
  if (tasks.length) return tasks

  if (!question) {
    const hit = answer(d, text)
    if (hit) return [hit]
  }
  if (attachments.length) {
    const videos = attachments.filter((a) => a.kind === 'video').length
    const got = [attachments.length > videos ? `${attachments.length - videos} 张图` : '', videos ? `${videos} 段视频` : ''].filter(Boolean).join('、')
    return [say(`收到 ${got}。想用它做什么？可以让创作用它做一条内容，也可以照着它再生成一张。`, ['用这张图做一条图文', '照着这张图生成一张：换成暖色的晨光'])]
  }
  return fallback
}

const newDraft = (): Draft => ({ lines: [], cards: [], steps: [], suggestions: [], workflowTouched: false, contents: [] })

/** 做一件事，把结果记进草稿。出了业务错误（额度不够、参数不对）当成这一步没做成，把原因说出来 */
function runTask(task: Task, r: Draft): void {
  let ok = true
  try {
    ok = task.run(r) !== false
  } catch (e) {
    if (!(e instanceof DemoError)) throw e
    ok = false
    r.lines.push(e.code === 'ai_quota_exceeded' ? `${e.message}。套餐在[套餐与用量](/plan)里。` : `${e.message}。`)
  }
  if (task.step) r.steps.push({ ...task.step, state: ok ? 'done' : 'failed' })
}

function finishDraft(convo: Convo, r: Draft, more: Partial<ChatMessage> = {}): ChatMessage {
  const suggestions = Array.from(new Set(r.suggestions)).slice(0, 3)
  return addMessage(convo, 'assistant', r.lines.join('\n\n'), r.cards, { ...(r.steps.length ? { steps: r.steps } : {}), ...(suggestions.length ? { suggestions } : {}), ...more })
}

/** 不等待、不推事件，直接回答一轮（生成演示数据用） */
export function replyNow(d: DemoDB, convo: Convo, text: string, attachments: AssetRec[] = []): ChatMessage {
  const r = newDraft()
  for (const task of understand(d, convo, text, attachments)) runTask(task, r)
  return finishDraft(convo, r)
}

/**
 * 团队搭好之后的一轮回复。主对话和另开的对话都走这里。
 * 中途被断开（用户点了停止）：还没开始的事不再做，已经做了的不回滚；已经写出的那部分正文落库，标 stopped。
 */
export async function replyStream(d: DemoDB, convo: Convo, text: string, attachments: AssetRec[], out: Streamer): Promise<void> {
  const aborted = () => !!out.signal?.aborted
  const r = newDraft()
  await out.wait(300, 700)
  const tasks = aborted() ? [] : understand(d, convo, text, attachments)
  for (const task of tasks) {
    if (aborted()) break
    if (task.step) {
      out.send('step', { ...task.step, state: 'running' })
      await out.wait(400, 800)
      if (aborted()) break
    }
    runTask(task, r)
    if (task.step) out.send('step', r.steps[r.steps.length - 1])
    if (r.workflowTouched) {
      out.send('state', { workflow: workflowOut(d), profile: d.profile })
      r.workflowTouched = false
    }
    for (const c of r.contents.splice(0)) out.send('content', { content: contentOut(c, d) })
    save()
  }
  const reply = r.lines.join('\n\n')
  const typed = aborted() ? 0 : await typeOut(out, reply)
  if (aborted()) {
    r.lines = [reply.slice(0, typed)]
    r.suggestions = []
    finishDraft(convo, r, { stopped: true })
    save()
    return
  }
  const m = finishDraft(convo, r)
  save()
  out.send('message', { message: m })
}

// ───────── 定位卡已出、还没搭建 ─────────

/** 可以接着改定位，重新出卡。带问号的话按提问回答，不往定位里写（不然问句会被当成卖点记进去） */
async function cardStream(s: SessionRec, text: string, out: Streamer): Promise<void> {
  await out.wait(300, 600)
  if (looksLikeQuestion(text)) {
    const faq = faqAnswer(text)
    const reply = faq
      ? `${faq.text}\n\n定位卡没问题的话，点「${BUILD_BUTTON}」，团队搭好我们接着聊。`
      : `这个要等团队搭好之后，我才能照着你的实际情况回答。现在先看看定位卡哪里不准，直接告诉我改；没问题就点「${BUILD_BUTTON}」。`
    await out.type(reply)
    const m = addMessage(s, 'assistant', reply)
    save()
    out.send('message', { message: m })
    return
  }
  const slots = { ...s.slots }
  const brand = text.match(/(?:店名|名字|品牌名?)(?:叫|改成|改为|是)[「“"]?([^」”"，。]{2,12})/)
  const region = text.match(/(?:在|城市是|城市改成)([\u4e00-\u9fa5]{2,4})(?:市|区)?/)
  const tone = text.match(/语气(?:再|更)?(?:改得|变得|换成|改成)?([\u4e00-\u9fa5]{1,4}?)(?:一点|一些|点)/)
  const changed: string[] = []
  if (brand) { slots.brand_name = brand[1]; changed.push(`品牌名改成「${brand[1]}」`) }
  if (region && !brand) { slots.region = region[1]; changed.push(`城市改成${region[1]}`) }
  if (tone) { slots.tone = tone[1]; changed.push(`语气改成「${tone[1]}」`) }
  if (!changed.length) { slots.selling_points = [slots.selling_points, text].filter(Boolean).join('；').slice(0, 300); changed.push('把你说的补进了卖点') }
  s.slots = slots
  await out.step('card', '重新整理定位卡', () => { s.card = buildCard(s.slots) }, [600, 1000])
  const reply = `改好了：${changed.join('，')}。定位卡已经更新，没问题就点「${BUILD_BUTTON}」。`
  await out.type(reply)
  out.send('state', { profile: profileFromSlots(s.slots, s.card, null) })
  const m = addMessage(s, 'assistant', reply, [{ type: 'brand_card' }])
  save()
  out.send('message', { message: m })
}

// ───────── 发消息的三种请求体（契约第 25.2 节） ─────────

export interface Turn {
  text: string
  attachments: AssetRec[]
}

/** 撤销、暂停、恢复没有修改卡片，但同样动了团队的设置 */
const SETTING_STEPS = ['undo', 'pause', 'resume']
/** 这几步已经让团队做了事（开始做一条内容、提交了生成、补了选题）：重答一遍会再做一次 */
const ACTED_STEPS = ['create', 'generate', 'topics']

/**
 * 这条回复为什么不能丢掉重来；能丢就返回 null。
 * 契约只规定了带修改卡片的不能丢（cannot_rewind）；演示里把别的「已经做了事」的回复也算上，
 * 不然重答一句「改回去」会再撤一次，重答一句「做一条」会多做一条。pages/assistant/runtime.tsx 里有同样的判断。
 */
function rewindReason(m: ChatMessage): string | null {
  const did = (keys: string[]) => !!m.steps?.some((s) => s.state === 'done' && keys.includes(s.key))
  if (m.cards?.some((c) => c.type === 'change' && c.revision !== null) || did(SETTING_STEPS)) return '这一步已经改了团队的设置，想改回去请点撤销'
  if (did(ACTED_STEPS)) return '这一步团队已经照着做了，不能重来。想再做一次，直接再说一遍'
  return null
}

function guardRewind(dropped: ChatMessage[]): void {
  for (const m of dropped) {
    const reason = rewindReason(m)
    if (reason) fail(400, 'cannot_rewind', reason)
  }
}

function assetsOf(d: DemoDB, ids: number[]): AssetRec[] {
  return ids.map((id) => d.assets.find((a) => a.id === id && !a.deleted)).filter((a): a is AssetRec => !!a)
}

/**
 * 按请求体整理这条对话的消息，返回这一轮要回答的那句话。校验不过直接抛错（流还没开始，按普通错误体返回）。
 *   {text, asset_ids?}      加一条用户消息
 *   {regenerate: true}      丢掉最后一条助手消息，重新回答最后一条用户消息
 *   {text, edit_of}         把那条用户消息改成新的文字，丢掉它之后的全部消息
 * 后两种只在 ready 阶段可用。
 */
export function prepareTurn(d: DemoDB, convo: Convo, body: Record<string, unknown>, ready: boolean): Turn {
  const messages = convo.messages
  if (body.regenerate) {
    if (!ready) fail(400, 'not_ready', '团队搭好之后才能重新回答')
    let at = -1
    for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === 'user') { at = i; break }
    if (at < 0) fail(400, 'invalid', '还没有可以重新回答的话')
    guardRewind(messages.slice(at + 1))
    messages.splice(at + 1)
    return { text: messages[at].text, attachments: assetsOf(d, (messages[at].attachments ?? []).map((a) => a.id)) }
  }
  const text = textOf(body)
  if (body.edit_of != null) {
    if (!ready) fail(400, 'not_ready', '团队搭好之后才能改已经发出去的话')
    const at = messages.findIndex((m) => m.id === num(body.edit_of) && m.role === 'user')
    if (at < 0) fail(404, 'not_found', '这条消息不存在或已删除')
    guardRewind(messages.slice(at + 1))
    messages.splice(at + 1)
    messages[at].text = text
    return { text, attachments: assetsOf(d, (messages[at].attachments ?? []).map((a) => a.id)) }
  }
  const ids = Array.isArray(body.asset_ids) ? body.asset_ids.map((x) => num(x)) : []
  if (ids.length > MAX_ATTACHMENTS) fail(400, 'invalid', `一次最多带 ${MAX_ATTACHMENTS} 个图片或视频`)
  const attachments = assetsOf(d, ids)
  if (attachments.length !== ids.length) fail(400, 'invalid', '有一个图片或视频已经不在素材库里了，去掉它再发')
  if (attachments.some((a) => a.kind !== 'image' && a.kind !== 'video')) fail(400, 'invalid', '对话里只能带图片和视频')
  addMessage(convo, 'user', text, [], attachments.length ? { attachments: attachments.map(assetRef) } : {})
  return { text, attachments }
}

/** AI 额度用完时不再回答（契约第 15.1 节：出错走 error 事件）。返回 true 表示已经报了错 */
export function quotaExhausted(d: DemoDB, out: Streamer): boolean {
  const s = d.subscription
  if (!s || s.ai_used < s.ai_units) return false
  out.send('error', { code: 'ai_quota_exceeded', message: 'AI 额度用完了，这句话没有回答。升级套餐后可以接着聊' })
  return true
}

/**
 * 给主对话发一句话。`POST /assistant/messages` 和 `POST /assistant/threads/{主对话 id}/messages` 是同一件事（契约第 25.2 节），
 * 所以抽成函数，handlers/threads.ts 也调它。
 */
export function mainMessage(d: DemoDB, body: Record<string, unknown>): Result {
  const s = ensureMain(d)
  const turn = prepareTurn(d, s, body, s.phase === 'ready')
  return stream(async (out) => {
    // 额度用完只拦日常对话；访谈、改定位、搭建是开工之前的事，照常进行
    if (s.phase === 'ready' && quotaExhausted(d, out)) return
    if (d.subscription) d.subscription.ai_used += 1
    if (s.phase === 'interview') return interviewStream(s, turn.text, out)
    if (s.phase === 'card') return cardStream(s, turn.text, out)
    if (s.phase === 'building') {
      await out.wait(300, 500)
      const reply = '团队还在搭建，稍等一下，好了我第一时间告诉你。'
      await out.type(reply)
      out.send('message', { message: addMessage(s, 'assistant', reply) })
      return
    }
    return replyStream(d, s, turn.text, turn.attachments, out)
  })
}

on('POST', '/assistant/messages', ({ body }) => mainMessage(db(), body))
