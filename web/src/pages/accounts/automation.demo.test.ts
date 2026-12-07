/**
 * 演示层里账号授权、日常互动、总开关、扫码登录各阶段的用例（契约第 28 节）。
 * 放在这里是因为 src/demo/demo.test.ts 是共用文件，这一轮不归账号任务改。
 * 时间用假的系统时钟往前拨：演示层全部按 Date.now() 推算，不靠定时器。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { timing } from '@/demo/clock'
import '@/demo/handlers'
import { dispatch } from '@/demo/router'
import { buildStage } from '@/demo/seed'
import { db, wipeAll } from '@/demo/store'
import type { Activity, AutomationState, BrowseSession } from '@/lib/automation'
import type { Account, AccountDetail, OutreachAction, Paged } from '@/lib/types'

timing.scale = 0

async function call<T = unknown>(method: string, path: string, body: Record<string, unknown> = {}) {
  const res = await dispatch({ method, url: new URL(`http://demo.local/api/v1${path}`), body, form: null, token: 'demo.test' })
  if (res.kind === 'stream') throw new Error('这里不该是流式接口')
  const data = res.kind === 'json' ? res.data : res.body
  return { status: res.status, data: data as T, code: (data as { error?: { code?: string } })?.error?.code }
}

/** 北京时间今天 12:10：落在默认的 12:00–13:00 时段里，也在活跃时段里 */
function noonToday(): number {
  const day = new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 10)
  return Date.parse(`${day}T12:10:00+08:00`)
}

const advance = (ms: number) => vi.setSystemTime(Date.now() + ms)

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  wipeAll()
})

afterEach(() => {
  vi.useRealTimers()
})

async function firstAccount(): Promise<Account> {
  const r = await call<Account[]>('GET', '/accounts')
  return r.data[0]
}

describe('按动作授权（PUT /accounts/{id}/grants）', () => {
  it('第一次打开要带 risk_ack，通过后记下授权时间；之后开关不用再确认', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    const refused = await call('PUT', `/accounts/${acc.id}/grants`, { grants: { like: { enabled: true } } })
    expect([refused.status, refused.code]).toEqual([409, 'risk_ack_required'])
    expect((await firstAccount()).grants!.like!.enabled).toBe(false)

    const ok = await call<Account>('PUT', `/accounts/${acc.id}/grants`, { grants: { like: { enabled: true, daily: 20 } }, risk_ack: true })
    expect(ok.status).toBe(200)
    expect(ok.data.grants!.like).toMatchObject({ enabled: true, daily: 20, mode: null })
    expect(ok.data.grants!.like!.granted_at).toBeTruthy()

    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { like: { enabled: false } } })
    const again = await call<Account>('PUT', `/accounts/${acc.id}/grants`, { grants: { like: { enabled: true } } })
    expect(again.status).toBe(200)
    expect(again.data.grants!.like!.enabled).toBe(true)
  })

  it('超过上限、平台不支持的动作、不认识的动作都是 bad_params，而且一项不对整次都不改', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    const over = await call('PUT', `/accounts/${acc.id}/grants`, { grants: { reply: { daily: 20 }, like: { daily: acc.grant_caps!.like!.max + 1 } } })
    expect([over.status, over.code]).toEqual([400, 'bad_params'])
    expect((await firstAccount()).grants!.reply!.daily).toBe(30)
    expect((await call('PUT', `/accounts/${acc.id}/grants`, { grants: { dm: { enabled: true } }, risk_ack: true })).code).toBe('bad_params')
    expect((await call('PUT', `/accounts/${acc.id}/grants`, { grants: { dance: { enabled: true } } })).code).toBe('bad_params')
    expect((await call('PUT', `/accounts/${acc.id}/grants`, { grants: { like: { mode: 'auto' } } })).code).toBe('bad_params')
    expect((await call('PUT', '/accounts/999/grants', { grants: { like: { daily: 1 } } })).status).toBe(404)
  })

  it('回复评论的方式和上限跟原有字段保持一致（Account.mode、limits）', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    const r = await call<Account>('PUT', `/accounts/${acc.id}/grants`, { grants: { reply: { mode: 'auto', daily: 12 }, publish: { daily: 2 } } })
    expect(r.data.mode).toBe('auto')
    expect(r.data.limits.daily_reply).toBe(12)
    expect(r.data.limits.daily_publish).toBe(2)
    expect(r.data.caps_today.reply).toBe(12)
  })

  it('套餐到期后改不了授权（402）', async () => {
    await buildStage('expired')
    const acc = await firstAccount()
    const r = await call('PUT', `/accounts/${acc.id}/grants`, { grants: { reply: { daily: 10 } } })
    expect([r.status, r.code]).toEqual([402, 'subscription_required'])
  })
})

describe('日常互动（PUT /accounts/{id}/routine）', () => {
  it('没开浏览时打不开（grant_required）；范围不对是 bad_params', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    const refused = await call('PUT', `/accounts/${acc.id}/routine`, { enabled: true })
    expect([refused.status, refused.code]).toEqual([409, 'grant_required'])

    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { browse: { enabled: true } }, risk_ack: true })
    const bad = async (body: Record<string, unknown>) => (await call('PUT', `/accounts/${acc.id}/routine`, body)).code
    expect(await bad({ topics: Array.from({ length: 11 }, (_, i) => `话题${i}`) })).toBe('bad_params')
    expect(await bad({ topics: ['一个超过二十个字的话题名字实在是太长了不能用的'] })).toBe('bad_params')
    expect(await bad({ windows: [] })).toBe('bad_params')
    expect(await bad({ windows: [{ start: '08:00', end: '09:30' }] })).toBe('bad_params')
    expect(await bad({ windows: [{ start: '21:00', end: '23:00' }] })).toBe('bad_params')
    expect(await bad({ windows: [{ start: '13:00', end: '12:00' }] })).toBe('bad_params')
    expect(await bad({ session_minutes: 4 })).toBe('bad_params')
    expect(await bad({ sessions_per_day: 5 })).toBe('bad_params')

    const ok = await call<Account>('PUT', `/accounts/${acc.id}/routine`, { enabled: true, topics: ['烘焙', '烘焙', ' 社区美食 '], windows: [{ start: '20:00', end: '21:00' }, { start: '12:00', end: '13:00' }], session_minutes: 15, sessions_per_day: 3 })
    expect(ok.status).toBe(200)
    expect(ok.data.routine).toEqual({ enabled: true, topics: ['烘焙', '社区美食'], windows: [{ start: '12:00', end: '13:00' }, { start: '20:00', end: '21:00' }], session_minutes: 15, sessions_per_day: 3 })
  })

  it('关掉浏览授权，日常互动跟着停；账号要重新登录时自动停，恢复后不会自己打开', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { browse: { enabled: true } }, risk_ack: true })
    await call('PUT', `/accounts/${acc.id}/routine`, { enabled: true })
    const off = await call<Account>('PUT', `/accounts/${acc.id}/grants`, { grants: { browse: { enabled: false } } })
    expect(off.data.routine!.enabled).toBe(false)

    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { browse: { enabled: true } } })
    await call('PUT', `/accounts/${acc.id}/routine`, { enabled: true })
    db().accounts[0].state = 'need_login'
    expect((await firstAccount()).routine!.enabled).toBe(false)
    expect((await call('PUT', `/accounts/${acc.id}/routine`, { enabled: true })).code).toBe('bad_params')
    db().accounts[0].state = 'active'
    expect((await firstAccount()).routine!.enabled).toBe(false)
  })
})

describe('按时间产生活动记录', () => {
  async function enable(accId: number, grants: Record<string, unknown>, routine: Record<string, unknown> = {}) {
    await call('PUT', `/accounts/${accId}/grants`, { grants, risk_ack: true })
    return call<Account>('PUT', `/accounts/${accId}/routine`, { enabled: true, topics: ['烘焙'], ...routine })
  }

  it('刚打开日常互动：马上开始一小段浏览，按授权点赞，不超过每天上限；做成的写动作带留证图', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    expect((await enable(acc.id, { browse: { enabled: true }, like: { enabled: true, daily: 2 } })).status).toBe(200)

    let sessions = (await call<BrowseSession[]>('GET', `/activities/sessions?account_id=${acc.id}`)).data
    expect(sessions).toHaveLength(1)
    expect(sessions[0].ended_at).toBeNull()

    advance(3 * 60_000)
    sessions = (await call<BrowseSession[]>('GET', `/activities/sessions?account_id=${acc.id}`)).data
    expect(sessions).toHaveLength(1)
    expect(sessions[0].ended_at).toBeTruthy()
    expect(sessions[0].viewed).toBeGreaterThanOrEqual(8)
    expect(sessions[0].minutes).toBeGreaterThanOrEqual(1)
    expect(sessions[0].summary).toContain('「烘焙」')

    const acts = (await call<Paged<Activity>>('GET', `/activities?account_id=${acc.id}&action=like&size=100`)).data
    const counted = acts.items.filter((a) => a.state === 'done' || a.state === 'uncertain')
    expect(counted.length).toBeLessThanOrEqual(2)
    expect(sessions[0].liked).toBe(acts.items.filter((a) => a.state === 'done').length)
    for (const a of acts.items) {
      expect(a.session_id).toBe(sessions[0].id)
      expect(a.target?.title).toBeTruthy()
      expect(a.reason).toBeTruthy()
      expect(a.target?.url).toBe('')
      if (a.state === 'done') {
        const shot = await call<string>('GET', `/artifacts/${a.artifact_id}`)
        expect(shot.status).toBe(200)
        expect(shot.data).toContain('演示示意图')
      }
    }
    // 别的动作没授权，一条都不该有
    for (const action of ['favorite', 'follow', 'comment']) {
      expect((await call<Paged<Activity>>('GET', `/activities?account_id=${acc.id}&action=${action}`)).data.total).toBe(0)
    }
    const today = (await call<AutomationState>('GET', '/automation')).data.today
    expect(today.browse).toBe(sessions[0].minutes)
  })

  it('评论的方式是「先给我看」时只落等确认的记录，不直接发', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    vi.spyOn(Math, 'random').mockReturnValue(0)
    await enable(acc.id, { browse: { enabled: true }, comment: { enabled: true, daily: 2 } })
    // 浏览在打开之后的下一次请求时开始
    await call('GET', '/automation')
    advance(3 * 60_000)
    const acts = (await call<Paged<Activity>>('GET', `/activities?account_id=${acc.id}&action=comment`)).data
    vi.restoreAllMocks()
    expect(acts.total).toBe(2)
    expect(acts.items.every((a) => a.state === 'pending_review' && !!a.text && a.artifact_id === null)).toBe(true)
    expect((await call<BrowseSession[]>('GET', '/activities/sessions')).data[0].commented).toBe(0)
  })

  it('浏览时起草的评论进客户页的「等你确认」：没有客人，带目标内容；能改、换写法、通过发出、不发，活动跟着变', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    const before = (await call<Paged<OutreachAction>>('GET', '/actions?state=draft&size=50')).data.total
    vi.spyOn(Math, 'random').mockReturnValue(0)
    await enable(acc.id, { browse: { enabled: true }, comment: { enabled: true, daily: 2 } })
    await call('GET', '/automation')
    advance(3 * 60_000)
    const drafts = (await call<Paged<OutreachAction>>('GET', '/actions?state=draft&kind=comment&size=50')).data
    vi.restoreAllMocks()
    expect(drafts.total).toBe(2)
    expect((await call<Paged<OutreachAction>>('GET', '/actions?state=draft&size=50')).data.total).toBe(before + 2)
    for (const a of drafts.items) {
      expect(a.lead).toBeNull()
      expect(a.account.id).toBe(acc.id)
      expect(a.target?.title).toBeTruthy()
      expect(a.target?.author).toBe(a.target_name)
      expect(a.target?.reason).toBeTruthy()
    }
    const [one, two] = drafts.items
    const listActs = async () => (await call<Paged<Activity>>('GET', `/activities?account_id=${acc.id}&action=comment&size=50`)).data.items
    // 活动里每条草稿只有一条留痕，内容对得上
    expect((await listActs()).map((x) => x.text).sort()).toEqual(drafts.items.map((x) => x.text).sort())

    const edited = await call<OutreachAction>('PUT', `/actions/${one.id}`, { text: '看着就很香，周末去试试。' })
    expect(edited.data).toMatchObject({ text: '看着就很香，周末去试试。', edited: true })
    const regen = await call<OutreachAction>('POST', `/actions/${two.id}/regenerate`)
    expect(regen.status).toBe(200)
    expect(regen.data.id).toBe(two.id)
    expect(regen.data.text).not.toBe(two.text)

    const r = await call<{ ok: number }>('POST', '/actions/batch', { ids: [one.id], op: 'approve', force: true })
    expect(r.data.ok).toBe(1)
    await call('POST', '/actions/batch', { ids: [two.id], op: 'reject' })
    advance(10_000)
    await call('GET', '/automation')
    const sent = (await call<Paged<OutreachAction>>('GET', '/actions?state=sent&kind=comment&size=50')).data.items
    expect(sent.map((x) => x.id)).toEqual([one.id])
    const acts = await listActs()
    expect(acts).toHaveLength(1)
    expect(acts[0]).toMatchObject({ state: 'done', text: '看着就很香，周末去试试。' })
    expect(acts[0].target).toMatchObject({ kind: 'post', title: one.target!.title })
  })

  it('全部暂停：手上这次浏览到此为止，之后不再开始新的；发布不归它管；恢复后接着按时段来', async () => {
    await buildStage('review')
    vi.setSystemTime(noonToday())
    const acc = await firstAccount()
    await enable(acc.id, { browse: { enabled: true } })
    expect((await call<BrowseSession[]>('GET', '/activities/sessions')).data[0].ended_at).toBeNull()

    const paused = await call<AutomationState>('POST', '/automation/pause')
    expect(paused.data.paused).toBe(true)
    expect(paused.data.paused_at).toBeTruthy()
    advance(30_000)
    let sessions = (await call<BrowseSession[]>('GET', '/activities/sessions')).data
    expect(sessions).toHaveLength(1)
    expect(sessions[0].ended_at).toBeTruthy()
    advance(20 * 60_000)
    expect((await call<BrowseSession[]>('GET', '/activities/sessions')).data).toHaveLength(1)
    expect(db().workflow!.status).toBe('active')

    const resumed = await call<AutomationState>('POST', '/automation/resume')
    expect(resumed.data).toMatchObject({ paused: false, paused_at: null })
    sessions = (await call<BrowseSession[]>('GET', '/activities/sessions')).data
    expect(sessions).toHaveLength(2)
    expect(sessions[0].ended_at).toBeNull()
    // 一个时段里不会连着开第二次
    advance(40 * 60_000)
    expect((await call<BrowseSession[]>('GET', '/activities/sessions')).data).toHaveLength(2)
  })

  it('关掉「发布」授权：到点的内容先不发并记一条「没做」，打开后接着发（契约第 28.4 节）', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { publish: { enabled: false } } })
    const d = db()
    const content = d.contents.find((c) => c.status === 'draft' && (!c.check || c.check.ok))!
    expect((await call('POST', `/contents/${content.id}/approve`)).status).toBe(200)
    const pub = d.publications.find((p) => p.content_id === content.id)!
    pub.scheduled_at = new Date(Date.now() - 60_000).toISOString()

    advance(60_000)
    const held = (await call<Paged<Activity>>('GET', '/activities?action=publish&state=skipped')).data
    expect(pub.state).toBe('scheduled')
    expect(held.items).toHaveLength(1)
    expect(held.items[0].error).toContain('授权关着')

    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { publish: { enabled: true } } })
    advance(10_000)
    await call('GET', '/activities')
    advance(10_000)
    const after = (await call<Paged<Activity>>('GET', '/activities?action=publish')).data
    expect(pub.state).toBe('published')
    expect(after.items.some((a) => a.state === 'skipped')).toBe(false)
    expect(after.items.some((a) => a.state === 'done')).toBe(true)
  })

  it('关掉「回复评论」授权或全部暂停：确认发送当场被挡下，说清原因', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    const draft = db().actions.find((a) => a.state === 'draft' && a.kind === 'reply' && !(a.check && (!a.check.ok || a.check.hits.length)))!
    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { reply: { enabled: false } } })
    const off = (await call<{ ok: number; failed: { message: string }[] }>('POST', '/actions/batch', { ids: [draft.id], op: 'approve' })).data
    expect(off.ok).toBe(0)
    expect(off.failed[0].message).toContain('授权关着')
    expect(draft.state).toBe('draft')

    await call('PUT', `/accounts/${acc.id}/grants`, { grants: { reply: { enabled: true } } })
    await call('POST', '/automation/pause')
    const paused = (await call<{ ok: number; failed: { message: string }[] }>('POST', '/actions/batch', { ids: [draft.id], op: 'approve' })).data
    expect(paused.failed[0].message).toContain('全部暂停')

    await call('POST', '/automation/resume')
    const ok = (await call<{ ok: number }>('POST', '/actions/batch', { ids: [draft.id], op: 'approve' })).data
    expect(ok.ok).toBe(1)
    expect(draft.state).toBe('queued')
  })

  it('套餐到期后仍然可以暂停，但恢复要先续费', async () => {
    await buildStage('expired')
    expect((await call<AutomationState>('POST', '/automation/pause')).data.paused).toBe(true)
    expect((await call('POST', '/automation/resume')).status).toBe(402)
  })

  it('活动记录按账号、动作、状态、日期筛选，能分页', async () => {
    await buildStage('published')
    const all = (await call<Paged<Activity>>('GET', '/activities?size=100')).data
    const sessions = (await call<BrowseSession[]>('GET', '/activities/sessions')).data
    expect(sessions.length).toBeGreaterThanOrEqual(1)
    expect(sessions.every((s) => !!s.ended_at && s.viewed > 0)).toBe(true)
    const likes = all.items.filter((a) => a.action === 'like')
    expect(likes.length).toBeGreaterThan(0)
    expect(likes.every((a) => sessions.some((s) => s.id === a.session_id))).toBe(true)

    const p1 = (await call<Paged<Activity>>('GET', '/activities?size=2&page=1')).data
    const p2 = (await call<Paged<Activity>>('GET', '/activities?size=2&page=2')).data
    expect(p1.total).toBe(all.total)
    expect([...p1.items, ...p2.items].map((a) => a.id)).toEqual(all.items.slice(0, 4).map((a) => a.id))
    const day = new Date(Date.parse(all.items[0].created_at) + 8 * 3600_000).toISOString().slice(0, 10)
    const onDay = (await call<Paged<Activity>>('GET', `/activities?day=${day}&size=100`)).data
    expect(onDay.total).toBeGreaterThan(0)
    expect(onDay.total).toBeLessThanOrEqual(all.total)
    expect((await call<Paged<Activity>>('GET', '/activities?day=2020-01-01')).data.total).toBe(0)
    expect((await call<BrowseSession[]>('GET', '/activities/sessions?day=2020-01-01')).data).toEqual([])
    // 账号开了浏览和点赞，其余主动互动保持关闭
    const acc = await firstAccount()
    expect(acc.grants!.browse!.enabled && acc.grants!.like!.enabled && acc.routine!.enabled).toBe(true)
    expect(acc.grants!.follow!.enabled || acc.grants!.comment!.enabled || acc.grants!.favorite!.enabled).toBe(false)
  })

  it('回复草稿被确认发出后，对应的活动从「等你确认」变成「做了」', async () => {
    await buildStage('review')
    const pending = (await call<Paged<Activity>>('GET', '/activities?action=reply&state=pending_review&size=100')).data
    expect(pending.total).toBeGreaterThan(0)
    const d = db()
    const draft = d.actions.find((a) => a.state === 'draft')!
    draft.state = 'sent'
    draft.sent_at = new Date().toISOString()
    const after = (await call<Paged<Activity>>('GET', '/activities?action=reply&size=100')).data
    expect(after.items.filter((a) => a.state === 'pending_review')).toHaveLength(pending.total - 1)
    const done = after.items.find((a) => a.state === 'done' && a.text === draft.text)!
    expect(done.artifact_id).toBeTruthy()
    d.actions.find((a) => a.state === 'draft')!.state = 'rejected'
    expect((await call<Paged<Activity>>('GET', '/activities?action=reply&state=pending_review&size=100')).data.total).toBe(pending.total - 2)
  })
})

describe('账号不限数量，按用途分工', () => {
  it('试用套餐也能接很多个账号，每个账号可以选只发内容、只找客户或都做', async () => {
    await buildStage('review')
    const d = db()
    const seats = async () => (await call<{ subscription: { seats_used: { local: number } } }>('GET', '/workspace')).data.subscription
    expect((await seats()).seats_used.local).toBe(1)

    for (const platform of ['douyin', 'xhs', 'xhs', 'douyin']) {
      const r = await call<Account>('POST', '/accounts', { platform, runtime: 'local', runner_id: d.runners[0].id, purpose: 'acquire' })
      expect(r.status).toBe(200)
      expect(r.data.purpose).toBe('acquire')
    }
    expect((await seats()).seats_used.local).toBe(5)

    const first = d.accounts[0]
    expect((await call<Account>('PUT', `/accounts/${first.id}`, { purpose: 'publish' })).data.purpose).toBe('publish')
    expect((await call<Account>('GET', `/accounts/${first.id}`)).data.purpose).toBe('publish')
  })

  it('新注册的工作区也是 2 个账号位', async () => {
    await call('POST', '/auth/register', { phone: '13900000001', password: '123456' })
    expect(db().subscription).toMatchObject({ plan_code: 'trial', local_seats: 2 })
  })
})

describe('在网页里扫码登录的各个阶段（契约第 28.3 节）', () => {
  const detail = async (id: number) => (await call<AccountDetail>('GET', `/accounts/${id}`)).data

  it('小红书：打开登录页 → 二维码 → 已扫码 → 登录好了', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    expect((await call('POST', `/accounts/${acc.id}/login`)).status).toBe(200)
    expect((await detail(acc.id)).login).toMatchObject({ stage: 'opening', qr: null })

    advance(2_500)
    const qr = (await detail(acc.id)).login!
    expect(qr.stage).toBe('qr')
    expect(qr.qr).toMatchObject({ surface: 'creator' })
    expect(qr.qr!.image.startsWith('data:image/svg+xml')).toBe(true)
    expect(decodeURIComponent(qr.qr!.image)).toContain('演示')
    expect(Date.parse(qr.qr!.expires_at)).toBeGreaterThan(Date.now())

    advance(6_000)
    expect((await detail(acc.id)).login).toMatchObject({ stage: 'scanned', qr: null })
    advance(3_000)
    const done = await detail(acc.id)
    expect(done.state).toBe('active')
    expect(done.login).toMatchObject({ stage: 'done', status: 'done', qr: null })
  })

  it('抖音要扫两次：第一次是创作面，第二次是浏览面', async () => {
    await buildStage('review')
    const d = db()
    // 试用有 2 个账号位：已经接了小红书，还能再接一个抖音
    const created = await call<Account>('POST', '/accounts', { platform: 'douyin', runtime: 'local', runner_id: d.runners[0].id })
    expect(created.status).toBe(200)
    const id = created.data.id
    await call('POST', `/accounts/${id}/login`)
    const seen: string[] = []
    for (let i = 0; i < 30; i++) {
      advance(1_000)
      const acc = await detail(id)
      const tag = acc.state === 'active' ? 'active' : `${acc.login!.stage}${acc.login!.qr ? `:${acc.login!.qr.surface}` : ''}`
      if (seen[seen.length - 1] !== tag) seen.push(tag)
      if (acc.state === 'active') break
    }
    expect(seen).toEqual(['opening', 'qr:creator', 'scanned', 'qr:web', 'scanned', 'active'])
    const acc = await detail(id)
    expect(acc.nickname).toBeTruthy()
    // 新接的账号：发布和回复评论默认开，其余关
    expect(acc.grants!.publish!.enabled && acc.grants!.reply!.enabled).toBe(true)
    expect(acc.grants!.dm).toMatchObject({ enabled: false, daily: 0 })
    expect(acc.grants!.browse!.enabled).toBe(false)
  })

  it('二维码一分钟过期，过几秒换一张新的', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    await call('POST', `/accounts/${acc.id}/login`)
    const plan = db().accounts[0].login!.extra!.plan as { mode: string }
    plan.mode = 'slow'
    db().accounts[0].login!.done_at = Date.now() + 86_000
    advance(3_000)
    const first = (await detail(acc.id)).login!.qr!
    advance(60_000)
    const stale = (await detail(acc.id)).login!.qr!
    expect(stale.image).toBe(first.image)
    expect(Date.parse(stale.expires_at)).toBeLessThanOrEqual(Date.now())
    advance(4_000)
    const next = (await detail(acc.id)).login!.qr!
    expect(next.image).not.toBe(first.image)
    expect(Date.parse(next.expires_at)).toBeGreaterThan(Date.now())
  })

  it('脉客助手不在线时不能开始；登录到一半掉线记为失败；回传不了二维码时 qr 为空', async () => {
    await buildStage('review')
    const acc = await firstAccount()
    const d = db()
    d.runners[0].online = false
    const refused = await call('POST', `/accounts/${acc.id}/login`)
    expect([refused.status, refused.code]).toEqual([400, 'runner_offline'])

    d.runners[0].online = true
    await call('POST', `/accounts/${acc.id}/login`)
    advance(3_000)
    d.runners[0].online = false
    const failed = await detail(acc.id)
    expect(failed.login).toMatchObject({ stage: 'failed', status: 'failed', qr: null })
    expect(failed.login!.error).toBeTruthy()
    expect(failed.state).toBe('need_login')

    d.runners[0].online = true
    await call('POST', `/accounts/${acc.id}/login`)
    ;(d.accounts[0].login!.extra!.plan as { mode: string }).mode = 'none'
    advance(3_000)
    expect((await detail(acc.id)).login).toMatchObject({ stage: 'qr', qr: null })
  })
})
