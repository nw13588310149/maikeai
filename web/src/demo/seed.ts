/**
 * 演示阶段的数据：一家开在杭州的社区烘焙店「麦田小作」。
 * 每个阶段都从空库开始，走一遍和真实操作一样的逻辑（访谈、搭建、确认、发布），数字都由记录算出来。
 */

import { addDays, bjAt, bjDay, DAY, HOUR, iso, MINUTE } from './clock'
import { addMessage, ensureMain, runBuild } from './handlers/assistant'
import { makeUser, trialSubscription } from './handlers/account'
import { seedAutomation } from './handlers/automation'
import { seedGenerations } from './handlers/generations'
import { commitOps } from './handlers/studio'
import { seedThreads } from './handlers/threads'
import { emptyDB, type ActionRec, type DemoDB, type LeadRec, type SessionRec, type StageKey } from './model'
import { addAsset, addPublication, approveContent, createContent, markPublished, nextSlot } from './sim'
import { db, nextId, replaceDB, save } from './store'
import { seedFlows } from './workflow'
import { buildCard, interviewTurn } from './writer'

const INTERVIEW = [
  '我在杭州开了一家社区面包店，叫麦田小作',
  '卖得最好的是天然酵种欧包和原味吐司，周末有限定肉桂卷，也接生日蛋糕预订',
  '主要是附近小区的上班族和带孩子的家长，周末也有专门过来打卡的年轻人',
  '小红书和抖音都想做',
]

function replayInterview(s: SessionRec, lines: string[], startMs: number): void {
  let t = startMs
  for (const line of lines) {
    addMessage(s, 'user', line).created_at = iso((t += 40_000))
    s.turns += 1
    const r = interviewTurn(s.slots, s.asked, s.turns - 1, line)
    s.slots = r.slots
    s.asked = r.asked
    if (r.step.ready) {
      s.slots.selling_points = '每天早上 7 点出炉，天然酵种慢发酵，少糖少油'
      s.slots.goal = '让周边三公里的街坊知道这家店，周末多些到店和蛋糕预订'
      s.card = buildCard(s.slots)
      s.phase = 'card'
      addMessage(s, 'assistant', `${r.step.reply}没问题的话，点「搭建我的团队」。`, [{ type: 'brand_card' }]).created_at = iso((t += 8_000))
      return
    }
    addMessage(s, 'assistant', r.step.reply).created_at = iso((t += 6_000))
  }
}

const PHOTOS: { name: string; label: string; tags: string[]; description: string; w: number; h: number }[] = [
  { name: '门头-早上.jpg', label: '麦田小作门头', tags: ['门店', '门头', '早晨'], description: '清晨的店门口，木质招牌亮着暖黄色的灯', w: 1440, h: 1080 },
  { name: '第一炉欧包.jpg', label: '刚出炉的欧包', tags: ['面包', '欧包', '刚出炉'], description: '烤盘上一排刚出炉的欧包，表皮裂开，冒着热气', w: 1080, h: 1440 },
  { name: '原味吐司切片.jpg', label: '原味吐司', tags: ['吐司', '切片', '早餐'], description: '切成厚片的原味吐司，组织细软', w: 1080, h: 1440 },
  { name: '周末肉桂卷.jpg', label: '周末肉桂卷', tags: ['肉桂卷', '周末限定', '甜品'], description: '一盘刷了糖霜的肉桂卷，摆在木托盘上', w: 1080, h: 1080 },
  { name: '凌晨揉面.jpg', label: '凌晨的揉面台', tags: ['后厨', '烘焙师', '揉面'], description: '烘焙师在不锈钢台面上揉面，台面撒着面粉', w: 1080, h: 1440 },
  { name: '面包橱窗.jpg', label: '面包橱窗', tags: ['橱窗', '陈列', '面包'], description: '玻璃橱窗里分层摆着各式面包和价签', w: 1440, h: 1080 },
  { name: '6寸生日蛋糕.jpg', label: '6寸生日蛋糕', tags: ['蛋糕', '生日', '预订'], description: '一个奶油水果生日蛋糕，插着蜡烛', w: 1080, h: 1440 },
]

function seedAssets(d: DemoDB): void {
  PHOTOS.forEach((p, i) => {
    addAsset(d, { source: 'upload', mime: 'image/jpeg', name: p.name, label: p.label, tags: p.tags, description: p.description, width: p.w, height: p.h, tone: i, created_at: iso(Date.now() - 2 * DAY + i * MINUTE) })
  })
  addAsset(d, { source: 'upload', kind: 'video', mime: 'video/mp4', name: '店里的早晨.mp4', label: '店里的早晨', tags: ['店里实拍', '视频', '早晨'], description: '店里早上开门前后的实拍，有出炉和摆台的画面', width: 1080, height: 1920, duration_ms: 12_000, size: 8_650_000, tone: 7, created_at: iso(Date.now() - 2 * DAY + 10 * MINUTE) })
}

function seedEngage(d: DemoDB, withSent: boolean): void {
  const product = { id: nextId('product'), name: '麦田小作·每日现烤', summary: '社区烘焙店，天然酵种欧包、吐司、周末肉桂卷和生日蛋糕预订', selling_points: '每天早上 7 点出炉；天然酵种慢发酵；少糖少油', audience: '附近小区的上班族、带孩子的家长、周末来打卡的年轻人', intent_signals: '问在哪里、能不能预订、有没有少糖的、周末还有没有', exclude_signals: '同行广告、代运营推销', faq: [{ q: '蛋糕要提前多久订？', a: '提前一天就行，6 寸和 8 寸都有。' }], banned_words: [], tone: '亲切自然', cta: '欢迎到店尝尝，或者提前一天预订蛋糕', archived: false, created_at: iso(Date.now() - DAY), updated_at: iso(Date.now() - DAY) }
  d.products.push(product)
  const account = d.accounts.find((a) => a.state === 'active')
  const campaign = {
    id: nextId('campaign'), name: '杭州社区烘焙获客', status: 'active' as const, product_id: product.id, platforms: ['xhs'], keywords: ['杭州面包店', '少糖面包', '生日蛋糕预订', '欧包推荐'],
    account_ids: account ? [account.id] : [], targets: ['comment' as const, 'post' as const], actions: ['reply' as const], min_score: 60, auto_draft: true, scan_interval_min: 180,
    max_items: 10, max_comments: 50, comment_max_age_days: 30, daily_lead_cap: 200, last_scan_at: iso(Date.now() - 2 * HOUR), next_scan_at: iso(Date.now() + HOUR), created_at: iso(Date.now() - DAY),
  }
  d.campaigns.push(campaign)
  const items = [
    { id: 1, title: '杭州滨江早餐店合集｜上班族收藏', url: 'https://www.xiaohongshu.com/explore/65f1a2b3c4d5e6f708192a3b', author_name: '早起的阿桃' },
    { id: 2, title: '少糖面包到底好不好吃？实测了5家', url: 'https://www.xiaohongshu.com/explore/65f2b3c4d5e6f708192a3b4c', author_name: '控糖日记' },
    { id: 3, title: '周末带娃去哪儿｜城西亲子好去处', url: 'https://www.xiaohongshu.com/explore/65f3c4d5e6f708192a3b4c5d', author_name: '两个娃的妈' },
  ]
  const raw: [string, string, number, 'high' | 'medium' | 'low', string, number, string, number][] = [
    ['豆豆妈', '求问周末能订生日蛋糕吗，6寸的就够', 92, 'high', '明确要预订蛋糕', 2, '浙江', 0],
    ['Lynn在滨江', '滨江这边有没有好吃的欧包店推荐？不要太甜的', 86, 'high', '在找附近的欧包店，口味和店里一致', 0, '浙江', 1],
    ['下班吃什么', '公司下午茶想订一批小面包，能送吗', 84, 'high', '有批量采购需求', 0, '浙江', 3],
    ['小核桃', '家里小孩对糖敏感，有没有少糖的面包店', 78, 'medium', '关注少糖，正是店里的卖点', 1, '浙江', 5],
    ['周末去哪呀', '上次买的肉桂卷绝了，这周还有吗', 72, 'medium', '老客人，问周末限定', 2, '浙江', 8],
    ['阿May', '看着好香，在哪里呀', 66, 'medium', '有兴趣但还没说需求', 0, '浙江', 20],
    ['烘焙小白', '天然酵种难养吗？想自己在家试试', 41, 'low', '想自己做，不太会来买', 1, '上海', 26],
    ['路过的猫', '这个可颂层次好清楚', 35, 'low', '只是夸，没有需求', 0, '江苏', 30],
  ]
  raw.forEach(([nickname, content, score, intent, reason, itemIdx, ip, hoursAgo], i) => {
    const l: LeadRec = {
      id: nextId('lead'), campaign_id: campaign.id, platform: 'xhs', source: 'comment', platform_uid: `5f${(1234567 + i * 7919).toString(16)}`, nickname, avatar_url: null,
      content, content_at: iso(Date.now() - hoursAgo * HOUR - 30 * MINUTE), like_count: (i * 3) % 11, ip_location: ip, score, intent, reason, tags: score >= 80 ? ['意向明确'] : [],
      status: score >= 60 ? 'qualified' : 'unqualified', item: items[itemIdx], created_at: iso(Date.now() - hoursAgo * HOUR), 
    }
    d.leads.push(l)
  })
  if (!account) return
  const draftText = [
    '可以的～6 寸和 8 寸都能订，提前一天说就行。口味可以到店挑，也可以先来尝尝蛋糕胚。',
    '可以来试试我们的核桃全麦和原味乡村，糖放得少，每天早上 7 点出炉，第一批最香。',
    '可以的，提前一天预订，附近三公里内我们可以安排送过去，数量多的话价格也好商量。',
    '我们的面包都是少糖少油的配方，原味吐司很多家长买给小朋友，可以先买一条试试。',
    '这周六日都有！下午卖得快，想要的话上午来比较稳。',
  ]
  const now = Date.now()
  d.leads.filter((l) => (l.score ?? 0) >= 60).slice(0, 5).forEach((l, i) => {
    const sent = withSent && i >= 3
    const a: ActionRec = {
      id: nextId('action'), kind: 'reply', origin: 'outreach', platform: 'xhs', state: sent ? 'sent' : 'draft', text: draftText[i], check: { ok: true, hits: [] }, edited: false,
      account_id: account.id, lead_id: l.id, target_name: l.nickname, error_code: null, error: null, artifact_id: null,
      approved_at: sent ? iso(now - (5 - i) * HOUR) : null, sent_at: sent ? iso(now - (4 - i) * HOUR) : null, created_at: iso(now - (6 - i) * HOUR), send_at: null,
    }
    d.actions.push(a)
    l.status = sent ? (i === 4 ? 'replied' : 'contacted') : 'drafted'
  })
  d.blacklist.push(
    { id: nextId('blacklist'), platform: null, platform_uid: null, keyword: '代运营', note: '同行推销，不回', created_at: iso(now - DAY) },
    { id: nextId('blacklist'), platform: 'xhs', platform_uid: '5e8a90c1d2', keyword: null, note: '反复留广告的账号', created_at: iso(now - DAY) },
  )
}

function connectAccount(d: DemoDB): void {
  const t = Date.now() - 20 * HOUR
  d.workspace.risk_acked = true
  d.runners.push({ id: nextId('runner'), name: '店里的电脑', os: 'Windows 11', version: '0.3.1', hostname: 'MAITIAN-PC', online: true, last_seen_at: iso(), created_at: iso(t), revoked: false })
  d.accounts.push({
    id: nextId('account'), platform: 'xhs', runner_id: d.runners[0].id, label: '店铺主号', platform_uid: '61a0c3f2000000000102b7e9', nickname: '麦田小作', state: 'active', status_note: null,
    risk_code: null, mode: 'review', limits_custom: null, created_at: iso(t), last_action_at: null, login: { job_id: nextId('job'), status: 'done', error_code: null, error: null, done_at: t + 30_000 },
  })
}

/** 把搭建产生的记录往前挪，看起来是前一天搭的 */
function backdate(d: DemoDB, ms: number): void {
  const shift = (v: string | null) => (v ? iso(Date.parse(v) - ms) : v)
  for (const c of d.contents) {
    c.created_at = shift(c.created_at)!
    c.updated_at = shift(c.updated_at)!
    c.produced_at = shift(c.produced_at)
  }
  for (const m of d.main?.messages ?? []) m.created_at = shift(m.created_at)!
  for (const r of d.revisions) r.created_at = shift(r.created_at)!
  if (d.profile) d.profile.updated_at = shift(d.profile.updated_at)
}

/**
 * 第 25–28 节的数据由各模块自己放：对话、生成任务、账号授权和活动记录、岗位的自定义节点。
 * 每个阶段的现有数据都建完之后调用（包括 fresh），所以这四个函数拿到的是那个阶段的完整数据。
 */
function seedExtras(d: DemoDB, stage: StageKey): void {
  // seedFlows 要排在 seedThreads 前面：示例对话里那次修改的版本快照要带上示例员工和示例要求，撤销时才不会把它们弄丢。
  seedFlows(d, stage)
  seedThreads(d, stage)
  seedGenerations(d, stage)
  seedAutomation(d, stage)
}

export async function buildStage(stage: StageKey): Promise<void> {
  const keep = db().flags
  replaceDB(emptyDB())
  const d = db()
  d.flags = keep
  d.stage = stage
  d.user = makeUser('13957126021', '小禾')
  d.subscription = trialSubscription()
  d.messages.push({ id: nextId('message'), kind: 'system', title: '欢迎来到脉客星球', body: '试用期 7 天。先在助手里聊几句你的生意，团队就能开工。', link: '/', read: true, created_at: iso(Date.now() - DAY) })

  const s = ensureMain(d)
  s.messages[0].created_at = iso(Date.now() - DAY - 10 * MINUTE)
  replayInterview(s, INTERVIEW, Date.now() - DAY - 9 * MINUTE)
  if (stage === 'fresh') {
    seedExtras(d, stage)
    save()
    return
  }

  seedAssets(d)
  await runBuild(d, null)
  backdate(d, stage === 'built' ? 2 * HOUR : 20 * HOUR)

  if (stage !== 'built') {
    connectAccount(d)
    // 示例里已经有等确认的回复，所以「获客号回复评论」是开着的
    commitOps(d, [{ op: 'set', path: 'engage.enabled', value: true }, { op: 'set', path: 'engage.scout_reply', value: true }], 'user')
    seedEngage(d, stage !== 'review')
    // 策划按选题排着的下一条，现在正在做
    const next = d.topics.find((t) => t.status === 'planned' && t.planned_date >= bjDay())
    if (next) createContent(d, { format: 'image_text', topic: next.title, angle: next.angle, pillar: next.pillar, topic_id: next.id, origin: 'plan' })
  }

  if (stage === 'published' || stage === 'expired') {
    const [first, second] = d.contents.filter((c) => c.origin === 'gift')
    const acc = d.accounts[0]
    approveContent(d, first)
    first.approved_at = iso(Date.now() - 6 * HOUR)
    d.publications.filter((p) => p.content_id === first.id).forEach((p) => (p.state = 'cancelled'))
    const today = bjDay()
    const noon = bjAt(today, '12:00')
    const at = noon < Date.now() - 30 * MINUTE ? noon : bjAt(addDays(today, -1), '20:00')
    const pub = addPublication(d, first, acc, at)
    markPublished(d, pub, at + 2 * MINUTE)
    if (second) approveContent(d, second, undefined, iso(nextSlot(d, acc.id)))
  }

  if (stage === 'expired') {
    d.subscription = { ...trialSubscription(), expire_at: iso(Date.now() - 20 * HOUR) }
    d.messages.unshift({ id: nextId('message'), kind: 'billing', title: '试用已到期', body: '团队停下来了，已经排好的内容不会再发出去。续费后会接着按排期发布。', link: '/plan', read: false, created_at: iso(Date.now() - 20 * HOUR) })
  }
  seedExtras(d, stage)
  save()
}

/** 浮标里「模拟第一条内容发布成功」 */
export function simulateFirstPublish(): string {
  const d = db()
  if (!d.workflow) return '先把团队搭起来，才有内容可以发'
  let acc = d.accounts.find((a) => a.state === 'active')
  if (!acc) {
    connectAccount(d)
    acc = d.accounts[d.accounts.length - 1]
  }
  let pub = d.publications.find((p) => ['scheduled', 'queued', 'publishing'].includes(p.state))
  if (!pub) {
    const c = d.contents.find((x) => x.status === 'approved') ?? d.contents.find((x) => x.status === 'draft')
    if (!c) return '还没有做好的内容，等创作做完一条再试'
    if (c.status === 'draft') approveContent(d, c, [acc.id], iso())
    pub = d.publications.find((p) => p.content_id === c.id && p.state === 'scheduled') ?? addPublication(d, c, acc, Date.now())
  }
  markPublished(d, pub)
  save()
  const c = d.contents.find((x) => x.id === pub!.content_id)
  return `《${c?.title ?? ''}》已经发出去了`
}
