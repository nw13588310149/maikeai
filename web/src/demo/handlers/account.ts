/** 站点、登录注册、个人中心、站内信、工作区、套餐订单与钱包（契约第 1、4 节「现有接口原样保留」部分）。 */

import type { Order, Plan, SiteInfo, User } from '../../lib/types'
import { addDays, bjDay, dayOf, DAY, HOUR, iso, MINUTE, rand } from '../clock'
import { fail, json, notFound, num, ok, paged, str } from '../http'
import { captchaSvg } from '../images'
import { emptyDB } from '../model'
import { on } from '../router'
import { db, nextId, replaceDB } from '../store'
import { subscriptionActive, workspaceOut } from '../views'

const SITE: SiteInfo = {
  brand: { name: '脉客星球', slogan: '给小店配一支营销团队', logo_text: '脉' },
  contact: { wechat: '', qq: '', hours: '工作日 9:00–18:00', note: '有问题可以在站内信里留言' },
  announcement: { enabled: false, text: '' },
  register: { enabled: true, require_invite: false, captcha: true, trial_days: 7, invite_gift_days: 0 },
  faq: [
    { q: '需要我自己写内容吗？', a: '不需要。团队会按你的定位每周排选题、写好图文，你只要看一眼，点通过或者说一句怎么改。' },
    { q: '内容是怎么发出去的？', a: '在你自己的电脑上装一个「脉客助手」，它会打开平台的创作者后台替你发布。账号一直在你自己手里。' },
    { q: '会不会乱发？', a: '默认每一条都要你确认后才发。想省事也可以在团队里改成自动发布，随时能改回来。' },
    { q: '试用到期后会怎样？', a: '团队会停下来，已经排好的内容不会再发出去。数据都还在，续费后接着干。' },
  ],
  features: [
    { icon: 'calendar', title: '每周排好选题', desc: '按你的定位排一周的内容方向和题目' },
    { icon: 'pen', title: '写好图文和视频', desc: '用你店里的照片配图，也可以让 AI 生成' },
    { icon: 'send', title: '按时发出去', desc: '在你自己的电脑上替你发布，留截图' },
    { icon: 'users', title: '评论区找客人', desc: '在相关笔记下找到有需要的人，回复前先给你看' },
  ],
  agreements: {
    user: '欢迎使用脉客星球。\n\n1. 你需要对通过本服务发布的内容负责，遵守各平台的社区规范。\n2. 自动化发布和回复存在被平台限流的风险，请保持保守的节奏。\n3. 我们只在提供服务所需的范围内处理你的数据。',
    privacy: '我们会收集你的手机号用于登录，收集你上传的素材和填写的店铺信息用于生成内容。平台账号的登录状态保存在你自己的电脑上，不上传到服务器。',
  },
  risk: {
    require_ack: true,
    notice: '自动发布、评论和私信属于第三方自动化操作，可能违反平台用户协议，账号有被限流或封禁的风险。脉客星球默认使用保守的节奏，并且每一条都先给你确认。',
    version: 1,
  },
  version: 'demo',
}

const PLANS: Plan[] = [
  { id: 2, code: 'starter_30', name: '入门版', days: 30, price_cents: 19900, original_cents: null, badge: null, description: '一家店、一两个账号', limit_per_user: 0, per_day_cents: 663, tier: 1, local_seats: 2, cloud_seats: 0, ai_units: 5000, features: ['每周 5 个选题', '图文自动排期发布', '2 个平台账号'] },
  { id: 3, code: 'pro_30', name: '专业版', days: 30, price_cents: 49900, original_cents: null, badge: '常用', description: '多个账号一起做，带视频', limit_per_user: 0, per_day_cents: 1663, tier: 2, local_seats: 6, cloud_seats: 0, ai_units: 20000, features: ['每周最多 14 个选题', '混剪视频与 AI 视频', '6 个平台账号', '评论区获客'] },
  { id: 4, code: 'team_30', name: '团队版', days: 30, price_cents: 129900, original_cents: null, badge: null, description: '连锁门店、多人协作', limit_per_user: 0, per_day_cents: 4330, tier: 3, local_seats: 20, cloud_seats: 0, ai_units: 80000, features: ['20 个平台账号', '更高的 AI 额度', '多门店分别排期'] },
  { id: 5, code: 'starter_365', name: '入门版·年付', days: 365, price_cents: 199000, original_cents: 238800, badge: null, description: '按年付更省', limit_per_user: 0, per_day_cents: 545, tier: 1, local_seats: 2, cloud_seats: 0, ai_units: 5000, features: ['同入门版'] },
  { id: 6, code: 'pro_365', name: '专业版·年付', days: 365, price_cents: 499000, original_cents: 598800, badge: null, description: '按年付更省', limit_per_user: 0, per_day_cents: 1367, tier: 2, local_seats: 6, cloud_seats: 0, ai_units: 20000, features: ['同专业版'] },
]

export function trialSubscription(daysLeftMs = 6 * DAY - 2 * HOUR) {
  // 试用额度 1500：够在生成工作台里试几张图和两三段视频（一段 5 秒视频 300 点）。只是演示数据，真实环境以后台套餐为准。
  // 账号位 2 个：基本用法是小红书加抖音各接一个号，和入门版一样；只给 1 个的话接了小红书就接不了抖音。
  return { plan_code: 'trial', plan_name: '试用', tier: 0, expire_at: iso(Date.now() + daysLeftMs), local_seats: 2, cloud_seats: 0, ai_units: 1500, ai_used: 0 }
}

export function makeUser(phone: string, nickname: string | null = null): User {
  return {
    id: 1001,
    phone,
    username: null,
    nickname,
    role: 'user',
    balance_cents: 0,
    commission_cents: 0,
    agent_level: 0,
    invite_code: 'MT7Q2K',
    has_parent: false,
    created_at: iso(Date.now() - DAY),
  }
}

function token(): string {
  return `demo.${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`
}

function userOut(): User {
  const d = db()
  const unread = d.messages.filter((m) => !m.read).length
  return { ...d.user!, stats: { unread_messages: unread, unread } }
}

function orderOut(o: Order): Order {
  return o
}

on('GET', '/site', () => json(SITE), { public: true })
on('GET', '/version', () => json({ version: 'demo' }), { public: true })

on('GET', '/auth/captcha', () => {
  const code = Array.from({ length: 4 }, () => 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'[rand(0, 31)]).join('')
  return json({ id: `cap_${Date.now()}`, image: captchaSvg(code) })
}, { public: true })

// 短信和图形验证码：演示里任何验证码都算对
for (const p of ['/auth/sms', '/auth/sms-code', '/auth/send-code', '/auth/sms/send', '/auth/captcha/verify']) {
  on('POST', p, () => json({ ok: true, ttl: 60, cooldown: 60 }), { public: true })
}
on('POST', '/auth/reset-password', () => ok(), { public: true })

/**
 * 演示用的测试账号：用它登录会得到一个已经搭好团队、接好账号、有内容等确认的工作台（「麦田小作」）。
 * 其他手机号登录是一个空的新工作台。演示里密码不校验，填什么都行。
 */
export const TEST_ACCOUNT = '13800000000'

on('POST', '/auth/login', async ({ body }) => {
  const account = str(body.account ?? body.phone).trim()
  if (!account) fail(400, 'invalid', '请输入手机号', { account: '请输入手机号' })
  if (!str(body.password)) fail(400, 'invalid', '请输入密码', { password: '请输入密码' })
  if (account === TEST_ACCOUNT) {
    // 已经是这个账号的数据就接着用（退出再登录不丢改动），否则现搭一份
    if (db().user?.phone !== TEST_ACCOUNT) {
      const { buildStage } = await import('../seed')
      await buildStage('review')
      const d = db()
      d.user!.phone = TEST_ACCOUNT
      d.stage = 'custom'
    }
    return json({ token: token(), user: userOut() })
  }
  const d = db()
  if (!d.user || d.user.phone === TEST_ACCOUNT) {
    if (d.user) {
      const next = emptyDB()
      next.guests = d.guests
      next.flags = d.flags
      replaceDB(next)
    }
    const fresh = db()
    fresh.user = makeUser(account)
    fresh.subscription = trialSubscription()
    fresh.stage = 'custom'
  }
  return json({ token: token(), user: userOut() })
}, { public: true })

on('POST', '/auth/register', ({ body }) => {
  const phone = str(body.phone).trim()
  if (!phone) fail(400, 'invalid', '请输入手机号', { phone: '请输入手机号' })
  if (str(body.password).length < 6) fail(400, 'invalid', '密码至少 6 位', { password: '密码至少 6 位' })
  const prev = db()
  if (prev.user) {
    // 重新注册 = 新的工作区；未注册的访谈还留着，注册后能认领
    const next = emptyDB()
    next.guests = prev.guests
    next.flags = prev.flags
    next.seq = prev.seq
    replaceDB(next)
  }
  const d = db()
  d.user = makeUser(phone)
  d.subscription = trialSubscription()
  d.stage = 'custom'
  d.messages.unshift({ id: nextId('message'), kind: 'system', title: '欢迎来到脉客星球', body: '试用期 7 天。先在助手里聊几句你的生意，团队就能开工。', link: '/', read: false, created_at: iso() })
  return json({ token: token(), user: userOut() })
}, { public: true })

on('POST', '/auth/logout', () => ok(), { public: true })

on('GET', '/me', () => json(userOut()))
on('PATCH', '/me', ({ body }) => {
  const d = db()
  if (typeof body.nickname === 'string') d.user!.nickname = body.nickname.slice(0, 30)
  return json(userOut())
}, { always: true })
on('POST', '/me/password', ({ body }) => {
  if (str(body.new_password).length < 6) fail(400, 'invalid', '新密码至少 6 位', { new_password: '新密码至少 6 位' })
  return ok()
}, { always: true })

on('GET', '/me/sessions', () => {
  const d = db()
  if (!d.devices.length) {
    d.devices = [
      { id: 1, device_name: navigatorName(), platform: 'web', ip: '115.236.*.*', created_at: iso(Date.now() - DAY), last_seen_at: iso(), current: true },
      { id: 2, device_name: 'iPhone · Safari', platform: 'h5', ip: '223.104.*.*', created_at: iso(Date.now() - 3 * DAY), last_seen_at: iso(Date.now() - 5 * HOUR), current: false },
    ]
  }
  return json({ items: d.devices })
})
on('DELETE', '/me/sessions/:id', ({ params }) => {
  const d = db()
  d.devices = d.devices.filter((s) => s.current || s.id !== num(params.id))
  return ok()
}, { always: true })
on('POST', '/me/sessions/revoke-others', () => {
  const d = db()
  const count = d.devices.filter((s) => !s.current).length
  d.devices = d.devices.filter((s) => s.current)
  return json({ count })
}, { always: true })

function navigatorName(): string {
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent : ''
  if (/Edg\//.test(ua)) return 'Windows · Edge'
  if (/Chrome\//.test(ua)) return `${/Mac/.test(ua) ? 'Mac' : 'Windows'} · Chrome`
  return '这台电脑'
}

// ───────── 站内信 ─────────

on('GET', '/messages', ({ query }) => {
  const d = db()
  return json({ ...paged(d.messages, query), unread: d.messages.filter((m) => !m.read).length })
})
on('GET', '/messages/unread-count', () => json({ unread: db().messages.filter((m) => !m.read).length }))
on('POST', '/messages/:id/read', ({ params }) => {
  const m = db().messages.find((x) => x.id === num(params.id))
  if (m) m.read = true
  return ok()
}, { always: true })
on('POST', '/messages/read-all', () => {
  db().messages.forEach((m) => (m.read = true))
  return ok()
}, { always: true })

// ───────── 工作区、总览、用量 ─────────

on('GET', '/workspace', () => json(workspaceOut()))
on('PUT', '/workspace', ({ body }) => {
  const d = db()
  if (typeof body.name === 'string') d.workspace.name = body.name.slice(0, 60)
  if (typeof body.industry === 'string') d.workspace.industry = body.industry.slice(0, 40)
  if (body.settings && typeof body.settings === 'object') d.workspace.settings = { ...d.workspace.settings, ...(body.settings as object) }
  return json(workspaceOut())
})

on('GET', '/overview', () => {
  const d = db()
  const today = bjDay()
  const todayLeads = d.leads.filter((l) => dayOf(l.created_at) === today)
  const sentOn = (day: string) => d.actions.filter((a) => a.state === 'sent' && dayOf(a.sent_at) === day).length
  const repliesOn = (day: string) => d.leads.filter((l) => l.status === 'replied' && dayOf(l.content_at) === day).length
  return json({
    today: {
      leads: todayLeads.length,
      qualified: todayLeads.filter((l) => (l.score ?? 0) >= 60).length,
      drafts_pending: d.actions.filter((a) => a.state === 'draft').length,
      sent: sentOn(today),
      uncertain: d.actions.filter((a) => a.state === 'uncertain').length,
      failed: d.actions.filter((a) => a.state === 'failed' && dayOf(a.created_at) === today).length,
      replies: repliesOn(today),
    },
    accounts: {
      total: d.accounts.filter((a) => a.state !== 'removed').length,
      active: d.accounts.filter((a) => a.state === 'active').length,
      need_login: d.accounts.filter((a) => a.state === 'need_login').length,
      risk_paused: d.accounts.filter((a) => a.state === 'risk_paused').length,
    },
    runners: { total: d.runners.filter((r) => !r.revoked).length, online: d.runners.filter((r) => !r.revoked && r.online).length },
    trend: Array.from({ length: 7 }, (_, i) => {
      const day = addDays(today, i - 6)
      return { day, leads: d.leads.filter((l) => dayOf(l.created_at) === day).length, sent: sentOn(day), replies: repliesOn(day) }
    }),
  })
})

on('GET', '/usage', () => {
  const d = db()
  const today = bjDay()
  return json({
    ai: { quota: d.subscription?.ai_units ?? 0, used: d.subscription?.ai_used ?? 0, period: today.slice(0, 7) },
    daily: Array.from({ length: 14 }, (_, i) => {
      const day = addDays(today, i - 13)
      const sent = d.actions.filter((a) => a.state === 'sent' && dayOf(a.sent_at) === day)
      return {
        day,
        reply: sent.filter((a) => a.kind === 'reply').length,
        comment: sent.filter((a) => a.kind === 'comment').length,
        dm: sent.filter((a) => a.kind === 'dm').length,
        leads: d.leads.filter((l) => dayOf(l.created_at) === day).length,
      }
    }),
  })
})

// ───────── 套餐、订单、模拟支付 ─────────

on('GET', '/plans', () => json({ items: PLANS }), { public: true })

on('POST', '/orders', ({ body }) => {
  const plan = PLANS.find((p) => p.id === num(body.plan_id))
  if (!plan) notFound('套餐')
  const d = db()
  const sub = d.subscription
  if (sub && subscriptionActive(d) && plan!.tier < sub.tier) fail(400, 'plan_downgrade', '当前套餐到期后才能购买更低档的套餐')
  const o: Order = {
    order_no: `MK${bjDay().replace(/-/g, '')}${String(rand(100000, 999999))}`,
    kind: 'plan',
    title: plan!.name,
    amount_cents: plan!.price_cents,
    bonus_cents: 0,
    paid_cents: 0,
    refunded_cents: 0,
    status: 0,
    status_text: '待支付',
    pay_channel: null,
    pay_method: null,
    days: plan!.days,
    workspace_id: d.workspace.id,
    meta: { plan_id: plan!.id },
    created_at: iso(),
    paid_at: null,
    expire_at: iso(Date.now() + 15 * MINUTE),
    closed_at: null,
  }
  d.orders.unshift(o)
  return json(orderOut(o))
}, { always: true })

function findOrder(no: string): Order {
  const o = db().orders.find((x) => x.order_no === no)
  if (!o) notFound('订单')
  return o!
}

on('GET', '/orders', ({ query }) => {
  const status = query.get('status')
  const items = db().orders.filter((o) => status == null || status === '' || String(o.status) === status)
  return json(paged(items, query))
})
on('GET', '/orders/:no', ({ params }) => json(findOrder(params.no)))
on('GET', '/orders/:no/pay-options', ({ params }) => json({
  scene: 'pc',
  order: findOrder(params.no),
  options: [
    { type: 'wechat', name: '微信支付', available: true },
    { type: 'alipay', name: '支付宝', available: true },
  ],
}))
on('POST', '/orders/:no/pay', ({ params, body }) => {
  const o = findOrder(params.no)
  o.pay_channel = str(body.pay_type, 'wechat')
  return json({ action: { type: 'mock', message: '演示环境：点「模拟支付成功」即可开通' }, paid: false, order: o })
}, { always: true })
on('POST', '/orders/:no/check', ({ params }) => json(findOrder(params.no)), { always: true })
on('POST', '/orders/:no/cancel', ({ params }) => {
  const o = findOrder(params.no)
  if (o.status === 0) {
    o.status = 2
    o.status_text = '已取消'
    o.closed_at = iso()
  }
  return json(o)
}, { always: true })
on('POST', '/orders/:no/claim-transfer', ({ params }) => json(findOrder(params.no)), { always: true })

on('POST', '/pay/mock/:no/complete', ({ params }) => {
  const o = findOrder(params.no)
  if (o.status !== 0) return json(o)
  const plan = PLANS.find((p) => p.id === num((o.meta as { plan_id?: number } | null)?.plan_id))!
  const d = db()
  const sub = d.subscription
  const base = sub && subscriptionActive(d) && sub.tier === plan.tier ? Date.parse(sub.expire_at) : Date.now()
  d.subscription = { plan_code: plan.code, plan_name: plan.name, tier: plan.tier, expire_at: iso(base + plan.days * DAY), local_seats: plan.local_seats, cloud_seats: plan.cloud_seats, ai_units: plan.ai_units, ai_used: sub?.ai_used ?? 0 }
  o.status = 1
  o.status_text = '已支付'
  o.paid_cents = o.amount_cents
  o.paid_at = iso()
  d.messages.unshift({ id: nextId('message'), kind: 'billing', title: `${plan.name}已开通`, body: `有效期到 ${dayOf(d.subscription.expire_at)}。团队已经接着干活了。`, link: '/plan', read: false, created_at: iso() })
  return json(o)
}, { always: true })

// ───────── 钱包、卡密、代理（演示里都是空的） ─────────

on('GET', '/wallet', ({ query }) => json({ ...paged([], query), balance_cents: 0, commission_cents: 0, recharge_enabled: false, balance_pay_enabled: false }))
on('GET', '/recharge-packages', () => json({ enabled: false, min_cents: 1000, max_cents: 100000, items: [] }))
on('POST', '/cardkey/redeem', () => fail(400, 'cardkey_invalid', '卡密不存在或已经用过了'), { always: true })
on('GET', '/agent', () => json({
  enabled: false, is_agent: false, level: 0, rate_bp: 0, invite_code: 'MT7Q2K', direct_users: 0, direct_agents: 0,
  pending_cents: 0, settled_cents: 0, total_cents: 0, debt_cents: 0, balance_cents: 0, has_withdrawals: false,
  settle_days: 7, max_levels: 2, mode: 'none', can_apply: false, upline_rate_bp: null, invite_gift_days: 0,
}))
on('POST', '/agent/apply', () => fail(400, 'agent_disabled', '代理功能暂未开放'), { always: true })
on('GET', '/agent/downlines', ({ query }) => json(paged([], query)))
on('GET', '/agent/commissions', ({ query }) => json(paged([], query)))
on('GET', '/agent/withdrawals', () => json({ items: [] }))
