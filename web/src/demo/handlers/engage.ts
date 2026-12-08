/** 获客：线索、待确认回复与发送记录、获客任务、产品档案、黑名单（契约第 4 节）。 */

import { provinceOf } from '../../lib/province'
import type { NurtureAction } from '../../lib/studio'
import type { LeadPipeline, Product } from '../../lib/types'
import { bjDay, iso, rand } from '../clock'
import { fail, json, notFound, num, ok, paged, str } from '../http'
import type { AccountRec, ActionRec, CampaignRec, DemoDB, LeadRec } from '../model'
import { on } from '../router'
import { grantAllows, registerTick } from '../sim'
import { db, nextId } from '../store'
import { actionOut, campaignOut, leadOut, subscriptionActive } from '../views'
import { getStage, PROSPECT_STATES } from '../workflow'
import { checkText, suggestKeywords } from '../writer'
import { addActivity, COMMENTS, ensureAutomation, usedToday } from './automation'

// ───────── 线索 ─────────

on('GET', '/leads', ({ query }) => {
  const d = db()
  const status = query.get('status')
  const statuses = status ? status.split(',') : null
  const campaign = query.get('campaign_id')
  const platform = query.get('platform')
  const minScore = query.get('min_score')
  const q = (query.get('q') || '').trim()
  const province = (query.get('province') || '').trim()
  const dateFrom = (query.get('date_from') || '').trim()
  const dateTo = (query.get('date_to') || '').trim()
  const startMs = /^\d{4}-\d{2}-\d{2}$/.test(dateFrom) ? new Date(`${dateFrom}T00:00:00`).getTime() : null
  const endMs = /^\d{4}-\d{2}-\d{2}$/.test(dateTo) ? new Date(`${dateTo}T00:00:00`).getTime() + 86_400_000 : null
  // 养号那边走到哪一步（契约第 30.2 节）：waiting = 是潜在客户、还没安排；其余按状态名，逗号隔开
  const nurture = (query.get('nurture_state') || '').split(',').filter(Boolean)
  const nurtureOk = (l: LeadRec) =>
    !nurture.length || (nurture.includes('waiting') && !l.nurture && PROSPECT_STATES.includes(l.status)) || (!!l.nurture && nurture.includes(l.nurture.state))
  const timeOk = (l: LeadRec) => {
    if (startMs === null && endMs === null) return true
    const ts = Date.parse(l.content_at || l.created_at)
    if (Number.isNaN(ts)) return false
    if (startMs !== null && ts < startMs) return false
    if (endMs !== null && ts >= endMs) return false
    return true
  }
  const items = d.leads
    .filter(nurtureOk)
    .filter(timeOk)
    .filter((l) => !statuses || statuses.includes(l.status))
    .filter((l) => !campaign || l.campaign_id === num(campaign))
    .filter((l) => !platform || l.platform === platform)
    .filter((l) => !minScore || (l.score ?? 0) >= num(minScore))
    .filter((l) => !q || l.content.includes(q) || l.nickname.includes(q))
    .filter((l) => !province || provinceOf(l.ip_location) === province)
    .sort((a, b) => (query.get('sort') === 'time' ? Date.parse(b.created_at) - Date.parse(a.created_at) : (b.score ?? -1) - (a.score ?? -1)))
  const page = paged(items, query)
  return json({ ...page, items: page.items.map((l) => leadOut(l, d)) })
})

function findLead(id: string): LeadRec {
  const l = db().leads.find((x) => x.id === num(id))
  if (!l) notFound('线索')
  return l!
}

// ───────── 找到的人交给养号去互动（契约第 30.2 节） ─────────

on('GET', '/leads/pipeline', () => {
  const d = db()
  const prospects = d.leads.filter((l) => PROSPECT_STATES.includes(l.status))
  const count = (state: string) => prospects.filter((l) => l.nurture?.state === state).length
  const out: LeadPipeline = {
    found: d.leads.length,
    prospects: prospects.length,
    waiting: prospects.filter((l) => !l.nurture).length,
    visiting: count('visiting'),
    engaging: count('engaging'),
    done: count('done'),
    skipped: count('skipped'),
  }
  return json(out)
})

on('POST', '/leads/:id/nurture', ({ params }) => {
  const d = db()
  const l = findLead(params.id)
  if (l.nurture && l.nurture.state !== 'skipped') fail(400, 'nurture_busy', '这位潜在客户的互动已经在做或做完了')
  if (!PROSPECT_STATES.includes(l.status)) fail(400, 'not_prospect', '只有潜在客户才会安排养号互动')
  l.nurture = null
  return json(leadOut(l, d))
})

const NURTURE_STEP_MS = 6_000
const NURTURE_GAP_MS = 15_000
const NURTURE_NAMES: Record<NurtureAction, string> = { like: '点赞', comment: '评论', follow: '关注' }
/** 演示里潜在客户主页上「最近的一条作品」：写好的示例标题 */
const NURTURE_POSTS = ['周末给孩子做的无糖小饼干', '下班后的十分钟晚餐', '小区楼下新开的早餐店', '带娃逛公园的一天', '最近在喝的几款茶']

function nurtureAccount(d: DemoDB, platform: string): AccountRec | undefined {
  return d.accounts.find((a) => {
    const runner = d.runners.find((r) => r.id === a.runner_id && !r.revoked)
    return a.state === 'active' && a.platform === platform && (a.purpose === 'nurture' || a.purpose === 'both' || a.purpose === undefined) && !!runner?.online
  })
}

/**
 * 演示里的养号互动：开了「养号去互动」以后，一次安排一位潜在客户，进主页 → 点赞、评论 → 做完，每一步隔几秒。
 * 和真实流程一样看授权：养号的点赞、评论、关注没打开就不做，一样都做不了时记成跳过并写明原因。
 * 评论按那个账号的授权方式来：「先给我看」时写成一条等确认的草稿，「直接发」时记一条做完的活动。
 */
function advanceNurture(d: DemoDB, now: number): void {
  const def = d.workflow?.definition
  if (!def || d.workflow?.status === 'paused' || d.automation?.paused || !subscriptionActive(d)) return
  const stage = getStage(def, 'engage')
  if (!stage.enabled || !stage.nurture_enabled) return
  const wanted = stage.nurture_actions ?? ['like', 'comment']
  const today = bjDay(now)

  for (const l of d.leads) {
    const n = l.nurture
    if (!n || !n.account || now - Date.parse(n.at ?? '') < NURTURE_STEP_MS) continue
    const acc = d.accounts.find((a) => a.id === n.account!.id)
    if (!acc) continue
    const { grants } = ensureAutomation(acc)
    const can = (a: NurtureAction) => wanted.includes(a) && !!grants[a]?.enabled && usedToday(d, acc.id, a, today) < grants[a]!.daily
    const title = NURTURE_POSTS[l.id % NURTURE_POSTS.length]
    if (n.state === 'visiting') {
      const todo = (['like', 'comment', 'follow'] as const).filter(can)
      if (!todo.length) {
        l.nurture = { ...n, state: 'skipped', note: '进了主页，但这个养号今天的互动次数用完了，或者动作没有授权', at: iso(now) }
        continue
      }
      l.nurture = { ...n, state: 'engaging', note: `进了主页，《${title}》：${todo.map((a) => NURTURE_NAMES[a]).join('、')}`, at: iso(now) }
      continue
    }
    if (n.state !== 'engaging') continue
    const base = { account_id: acc.id, platform: acc.platform, session_id: null, created_at: iso(now), error: null }
    const post = { kind: 'post' as const, title, author: l.nickname, url: '' }
    const why = `潜在客户「${l.nickname}」主页上最近的一条作品`
    const done: string[] = []
    if (can('like')) {
      addActivity(d, { ...base, action: 'like', state: 'done', target: post, text: null, reason: why })
      done.push('点赞')
    }
    if (can('comment')) {
      const text = COMMENTS[l.id % COMMENTS.length]
      if (grants.comment!.mode !== 'auto') {
        const draft: ActionRec = {
          id: nextId('action'), kind: 'comment', origin: 'outreach', platform: acc.platform, state: 'draft', text, check: checkText(text), edited: false,
          account_id: acc.id, lead_id: null, target_name: l.nickname, target: { title, author: l.nickname, url: '', reason: why },
          error_code: null, error: null, artifact_id: null, approved_at: null, sent_at: null, created_at: iso(now), send_at: null,
        }
        d.actions.push(draft)
        addActivity(d, { ...base, action: 'comment', state: 'pending_review', target: post, text, reason: why, extra: { src: `act:${draft.id}` } })
        done.push('评论（等你确认）')
      } else {
        addActivity(d, { ...base, action: 'comment', state: 'done', target: post, text, reason: why })
        done.push('评论')
      }
    }
    if (can('follow')) {
      addActivity(d, { ...base, action: 'follow', state: 'done', target: { kind: 'user', title: l.nickname, author: l.nickname, url: '' }, text: null, reason: `潜在客户「${l.nickname}」` })
      done.push('关注')
    }
    acc.last_action_at = iso(now)
    l.nurture = { ...n, state: 'done', note: done.length ? `做了：${done.join('、')}` : '点赞和评论都没做成', at: iso(now) }
  }

  // 一次只安排一位：上一位做完（或跳过）一会儿之后再排下一位
  if (d.leads.some((l) => l.nurture?.state === 'visiting' || l.nurture?.state === 'engaging')) return
  const last = Math.max(0, ...d.leads.map((l) => (l.nurture?.at ? Date.parse(l.nurture.at) : 0)))
  if (now - last < NURTURE_GAP_MS) return
  const next = d.leads.find((l) => !l.nurture && l.source === 'comment' && PROSPECT_STATES.includes(l.status) && !!nurtureAccount(d, l.platform))
  if (!next) return
  const acc = nurtureAccount(d, next.platform)!
  next.nurture = { state: 'visiting', note: null, at: iso(now), account: { id: acc.id, nickname: acc.nickname ?? acc.label, platform: acc.platform } }
}

registerTick(advanceNurture)

on('GET', '/leads/:id', ({ params }) => {
  const d = db()
  const l = findLead(params.id)
  return json({ ...leadOut(l, d), actions: d.actions.filter((a) => a.lead_id === l.id).map((a) => actionOut(a, d)), conversation_id: null })
})

const REPLIES = [
  '可以的～我们每天早上 7 点开门，出炉第一批最新鲜，路过可以进来先尝尝。',
  '谢谢喜欢！这周六日都有，下午卖得快，想要的话早点来。',
  '我们的面包都是少糖少油的配方，小朋友吃也放心，可以先买一个小的试试。',
  '有的，6 寸和 8 寸都能订，提前一天说就行，口味可以到店挑。',
]

export function draftFor(leadId: number): ActionRec {
  const d = db()
  const l = d.leads.find((x) => x.id === leadId)!
  const acc = d.accounts.find((a) => a.state === 'active' && a.platform === l.platform) ?? d.accounts.find((a) => a.state !== 'removed')
  if (!acc) fail(400, 'no_account', '先连接一个平台账号，才能起草回复')
  d.actions.filter((a) => a.lead_id === leadId && a.state === 'draft').forEach((a) => (a.state = 'cancelled'))
  const text = REPLIES[(leadId + rand(0, 3)) % REPLIES.length]
  const a: ActionRec = {
    id: nextId('action'),
    kind: 'reply',
    origin: 'outreach',
    platform: l.platform,
    state: 'draft',
    text,
    check: checkText(text),
    edited: false,
    account_id: acc!.id,
    lead_id: leadId,
    target_name: l.nickname,
    error_code: null,
    error: null,
    artifact_id: null,
    approved_at: null,
    sent_at: null,
    created_at: iso(),
    send_at: null,
  }
  d.actions.push(a)
  l.status = 'drafted'
  return a
}

on('POST', '/leads/:id/draft', ({ params }) => {
  const l = findLead(params.id)
  if (db().subscription) db().subscription!.ai_used += 5
  return json(actionOut(draftFor(l.id)))
})

on('POST', '/leads/batch', ({ body }) => {
  const d = db()
  const ids = Array.isArray(body.ids) ? (body.ids as unknown[]).map((x) => num(x)) : []
  const op = str(body.op)
  const failed: { id: number; message: string }[] = []
  let okCount = 0
  for (const id of ids) {
    const l = d.leads.find((x) => x.id === id)
    if (!l) {
      failed.push({ id, message: '线索不存在' })
      continue
    }
    if (op === 'ignore') l.status = 'ignored'
    else if (op === 'restore') l.status = (l.score ?? 0) >= 60 ? 'qualified' : 'unqualified'
    else if (op === 'won') l.status = 'won'
    else if (op === 'lost') l.status = 'lost'
    else if (op === 'blacklist') {
      d.blacklist.unshift({ id: nextId('blacklist'), platform: l.platform, platform_uid: l.platform_uid, keyword: null, note: `来自线索「${l.nickname}」`, created_at: iso() })
      l.status = 'ignored'
    } else if (op === 'draft') {
      try {
        draftFor(l.id)
      } catch (e) {
        failed.push({ id, message: (e as Error).message })
        continue
      }
    } else {
      failed.push({ id, message: '不支持的操作' })
      continue
    }
    okCount++
  }
  return json({ ok: okCount, failed })
})

on('GET', '/leads/export', () => ({ kind: 'raw', status: 200, body: '\ufeff昵称,内容,分数\n', type: 'text/csv' }))

// ───────── 待确认回复与发送记录 ─────────

on('GET', '/actions', ({ query }) => {
  const d = db()
  const state = query.get('state')
  const states = state ? state.split(',') : null
  const items = d.actions
    .filter((a) => !states || states.includes(a.state))
    .filter((a) => !query.get('campaign_id') || d.leads.find((l) => l.id === a.lead_id)?.campaign_id === num(query.get('campaign_id')))
    .filter((a) => !query.get('account_id') || a.account_id === num(query.get('account_id')))
    .filter((a) => !query.get('kind') || a.kind === query.get('kind'))
    .filter((a) => !query.get('origin') || a.origin === query.get('origin'))
    .sort((a, b) => b.id - a.id)
  const page = paged(items, query)
  return json({ ...page, items: page.items.map((a) => actionOut(a, d)) })
})

function findAction(id: string): ActionRec {
  const a = db().actions.find((x) => x.id === num(id))
  if (!a) notFound('回复')
  return a!
}

on('PUT', '/actions/:id', ({ params, body }) => {
  const a = findAction(params.id)
  if (a.state !== 'draft' && a.state !== 'approved') fail(400, 'invalid_state', '已经发出的不能再改')
  if (body.text === undefined && body.image_ids === undefined) fail(400, 'empty_update', '请至少改文案或附图')
  const text = body.text === undefined ? a.text : str(body.text).slice(0, 500)
  let imageIds = a.image_ids ?? []
  if (body.image_ids !== undefined) {
    if (a.kind === 'dm') fail(400, 'images_not_allowed', '私信不能带图片')
    const raw = Array.isArray(body.image_ids) ? (body.image_ids as unknown[]).map((x) => num(x)) : []
    const ids = Array.from(new Set(raw)).slice(0, 1)
    for (const id of ids) {
      const asset = db().assets.find((x) => x.id === id && !x.deleted)
      if (!asset || asset.kind !== 'image') fail(400, 'invalid_image', '附图只能选图片素材')
    }
    imageIds = ids
  }
  if (!text.trim() && !imageIds.length) fail(400, 'empty_action', '文案和附图不能都为空')
  a.text = text
  a.image_ids = imageIds
  a.check = text.trim() ? checkText(a.text) : { ok: true, hits: [] }
  a.edited = true
  return json(actionOut(a))
})

on('POST', '/actions/:id/regenerate', ({ params }) => {
  const a = findAction(params.id)
  if (a.state !== 'draft' || (!a.lead_id && !a.target)) fail(400, 'invalid_state', '只有待确认的回复能重写')
  if (!a.lead_id) {
    // 浏览时起草的评论没有客人：在同一张草稿上换一句
    const others = COMMENTS.filter((t) => t !== a.text)
    a.text = others[rand(0, others.length - 1)]
    a.check = checkText(a.text)
    a.edited = false
    return json(actionOut(a))
  }
  return json(actionOut(draftFor(a.lead_id)))
})

on('POST', '/actions/batch', ({ body }) => {
  const d = db()
  const ids = Array.isArray(body.ids) ? (body.ids as unknown[]).map((x) => num(x)) : []
  const op = str(body.op)
  const failed: { id: number; message: string }[] = []
  let okCount = 0
  let delay = 0
  for (const id of ids) {
    const a = d.actions.find((x) => x.id === id)
    if (!a) {
      failed.push({ id, message: '回复不存在' })
      continue
    }
    if (op === 'approve') {
      if (a.state !== 'draft') { failed.push({ id, message: '这条已经处理过了' }); continue }
      if (a.check && !a.check.ok) { failed.push({ id, message: '里面有不能发的词' }); continue }
      if (a.check?.hits.length && !body.force) { failed.push({ id, message: '有需要留意的词，确认没问题再发' }); continue }
      // 授权关着或全部暂停时不排队，当场说清楚（契约第 28.4 节）
      if (!grantAllows(d, a.account_id, a.kind)) {
        const name = a.kind === 'dm' ? '私信' : a.kind === 'comment' ? '评论别人的内容' : '回复评论'
        failed.push({ id, message: d.automation?.paused ? '你点了「全部暂停」，先到账号页恢复再发' : `这个账号的「${name}」授权关着，先到账号页打开再发` })
        continue
      }
      a.state = 'queued'
      a.approved_at = iso()
      delay += rand(4000, 7000)
      a.send_at = Date.now() + delay
      const l = d.leads.find((x) => x.id === a.lead_id)
      if (l) l.status = 'queued'
    } else if (op === 'retry') {
      // 没发出去的再发一次（契约第 33 节）
      if (a.state !== 'failed') { failed.push({ id, message: '只有没发出去的才能再发一次' }); continue }
      if (['rejected', 'target_gone', 'not_allowed'].includes(a.error_code ?? '')) {
        failed.push({ id, message: '这条再发也发不出去：对方的内容没了、不让回，或者平台拒绝了这段话' })
        continue
      }
      a.state = 'queued'
      a.approved_at = iso()
      a.error_code = null
      a.error = null
      delay += rand(4000, 7000)
      a.send_at = Date.now() + delay
      const l = d.leads.find((x) => x.id === a.lead_id)
      if (l) l.status = 'queued'
    } else if (op === 'reject' || op === 'cancel') {
      if (!['draft', 'approved', 'queued'].includes(a.state)) { failed.push({ id, message: '已经发出的取消不了' }); continue }
      a.state = op === 'reject' ? 'rejected' : 'cancelled'
    } else {
      failed.push({ id, message: '不支持的操作' })
      continue
    }
    okCount++
  }
  return json({ ok: okCount, failed })
})

on('POST', '/actions/:id/resolve', ({ params, body }) => {
  const a = findAction(params.id)
  if (a.state !== 'uncertain') fail(400, 'invalid_state', '只有要核对的记录能改')
  a.state = str(body.result) === 'sent' ? 'sent' : 'failed'
  if (a.state === 'sent') a.sent_at = a.sent_at ?? iso()
  return json(actionOut(a))
})

// ───────── 收件箱（M2，演示里先是空的） ─────────

on('GET', '/conversations', ({ query }) => json(paged([], query)))

// ───────── 获客任务 ─────────

function findCampaign(id: string): CampaignRec {
  const c = db().campaigns.find((x) => x.id === num(id) && x.status !== 'archived')
  if (!c) notFound('获客任务')
  return c!
}

on('GET', '/campaigns', () => {
  const d = db()
  return json(d.campaigns.filter((c) => c.status !== 'archived').map((c) => campaignOut(c, d)))
})
on('GET', '/campaigns/:id', ({ params }) => json(campaignOut(findCampaign(params.id))))

function campaignFields(c: CampaignRec, body: Record<string, unknown>): void {
  if (typeof body.name === 'string') c.name = body.name.slice(0, 60)
  if (body.product_id !== undefined) c.product_id = num(body.product_id)
  for (const k of ['platforms', 'keywords', 'account_ids', 'targets', 'actions'] as const) {
    if (Array.isArray(body[k])) (c as unknown as Record<string, unknown>)[k] = body[k]
  }
  for (const k of ['min_score', 'scan_interval_min', 'max_items', 'max_comments', 'comment_max_age_days', 'daily_lead_cap'] as const) {
    if (body[k] !== undefined) c[k] = num(body[k], c[k])
  }
  if (typeof body.auto_draft === 'boolean') c.auto_draft = body.auto_draft
}

on('POST', '/campaigns', ({ body }) => {
  const d = db()
  const c: CampaignRec = {
    id: nextId('campaign'), name: '新的获客任务', status: 'draft', product_id: d.products[0]?.id ?? 0, platforms: ['xhs'], keywords: [], account_ids: [],
    targets: ['comment', 'post'], actions: ['reply'], min_score: 60, auto_draft: true, scan_interval_min: 180, max_items: 10, max_comments: 50,
    comment_max_age_days: 30, daily_lead_cap: 200, last_scan_at: null, next_scan_at: null, created_at: iso(),
  }
  campaignFields(c, body)
  d.campaigns.push(c)
  return json(campaignOut(c, d))
})
on('PUT', '/campaigns/:id', ({ params, body }) => {
  const c = findCampaign(params.id)
  campaignFields(c, body)
  return json(campaignOut(c))
})
on('DELETE', '/campaigns/:id', ({ params }) => {
  findCampaign(params.id).status = 'archived'
  return ok()
}, { always: true })
on('POST', '/campaigns/:id/start', ({ params }) => {
  const c = findCampaign(params.id)
  c.status = 'active'
  c.next_scan_at = iso(Date.now() + 3 * 3600_000)
  return json(campaignOut(c))
})
on('POST', '/campaigns/:id/pause', ({ params }) => {
  const c = findCampaign(params.id)
  c.status = 'paused'
  return json(campaignOut(c))
}, { always: true })
on('POST', '/campaigns/:id/scan', ({ params }) => {
  const c = findCampaign(params.id)
  c.last_scan_at = iso()
  return json(campaignOut(c))
})
on('POST', '/campaigns/suggest-keywords', () => json({ keywords: suggestKeywords(db().profile) }))

// ───────── 产品档案 ─────────

function findProduct(id: string): Product {
  const p = db().products.find((x) => x.id === num(id) && !x.archived)
  if (!p) notFound('产品档案')
  return p!
}

function productFields(p: Product, body: Record<string, unknown>): void {
  for (const k of ['name', 'summary', 'selling_points', 'audience', 'intent_signals', 'exclude_signals', 'tone', 'cta'] as const) {
    if (typeof body[k] === 'string') p[k] = body[k] as string
  }
  if (Array.isArray(body.faq)) p.faq = body.faq as Product['faq']
  if (Array.isArray(body.banned_words)) p.banned_words = body.banned_words as string[]
}

on('GET', '/products', () => json(db().products.filter((p) => !p.archived)))
on('GET', '/products/:id', ({ params }) => json(findProduct(params.id)))
on('POST', '/products', ({ body }) => {
  const p: Product = { id: nextId('product'), name: '', summary: '', selling_points: '', audience: '', intent_signals: '', exclude_signals: '', faq: [], banned_words: [], tone: '真诚自然', cta: '', archived: false, created_at: iso(), updated_at: iso() }
  productFields(p, body)
  if (!p.name.trim()) fail(400, 'invalid', '起个名字吧', { name: '起个名字吧' })
  db().products.push(p)
  return json(p)
})
on('PUT', '/products/:id', ({ params, body }) => {
  const p = findProduct(params.id)
  productFields(p, body)
  p.updated_at = iso()
  return json(p)
})
on('DELETE', '/products/:id', ({ params }) => {
  const d = db()
  const p = findProduct(params.id)
  if (d.campaigns.some((c) => c.product_id === p.id && c.status === 'active')) fail(400, 'product_in_use', '有正在进行的获客任务用着它，先暂停任务')
  p.archived = true
  return ok()
}, { always: true })
on('POST', '/products/ai-draft', ({ body }) => {
  const name = str(body.name) || '这款产品'
  return json({
    selling_points: `${name}每天现做，用料实在，少糖少油`,
    audience: '住在附近、在意吃得健康的上班族和家长',
    intent_signals: '问在哪里、能不能预订、有没有少糖的、周末还有没有',
    exclude_signals: '同行打广告、只是来晒图没有需求的',
    cta: '欢迎到店尝尝，或者提前一天预订',
  })
})

// ───────── 黑名单 ─────────

on('GET', '/blacklist', () => json(db().blacklist))
on('POST', '/blacklist', ({ body }) => {
  if (!body.platform_uid && !body.keyword) fail(400, 'invalid', '填一个用户 ID 或关键词')
  const e = { id: nextId('blacklist'), platform: body.platform ? str(body.platform) : null, platform_uid: body.platform_uid ? str(body.platform_uid) : null, keyword: body.keyword ? str(body.keyword).slice(0, 60) : null, note: body.note ? str(body.note).slice(0, 200) : null, created_at: iso() }
  db().blacklist.unshift(e)
  return json(e)
})
on('DELETE', '/blacklist/:id', ({ params }) => {
  const d = db()
  d.blacklist = d.blacklist.filter((x) => x.id !== num(params.id))
  return ok()
}, { always: true })
