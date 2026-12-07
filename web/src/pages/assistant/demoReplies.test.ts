/**
 * 演示模式里助手回复规则的用例（demo/handlers/assistant.ts、threads.ts、writer.ts）。
 * 放在助手页的目录里，是因为这几条规则是助手页自查清单里要走的流程。
 */
import { beforeEach, describe, expect, it } from 'vitest'

import { parseSseChunk, type StreamEvent } from '../../lib/sse'
import type { AssistantState, ChatMessage, Thread, Workflow } from '../../lib/studio'
import { timing } from '../../demo/clock'
import '../../demo/handlers'
import { Streamer } from '../../demo/http'
import { dispatch } from '../../demo/router'
import { buildStage } from '../../demo/seed'
import { db, wipeAll } from '../../demo/store'
import { cnNumber, looksLikeQuestion, parseTimes, plainText } from '../../demo/writer'

timing.scale = 0

async function call(method: string, path: string, body: Record<string, unknown> = {}, signal?: AbortSignal) {
  const res = await dispatch({ method, url: new URL(`http://demo.local/api/v1${path}`), body, form: null, token: 'demo.test', signal })
  if (res.kind === 'stream') {
    let buf = ''
    const out = new Streamer((chunk) => (buf += chunk), signal)
    await res.run(out)
    return { status: 200, data: null as unknown, events: parseSseChunk(buf).events }
  }
  return { status: res.kind === 'json' ? res.status : 200, data: res.kind === 'json' ? res.data : null, events: [] as StreamEvent[] }
}

const errorCode = (r: { data: unknown }) => (r.data as { error?: { code?: string } })?.error?.code

/** 新开一条对话，返回一个发话的函数：发一句，拿回这一轮落库的助手消息 */
async function openThread() {
  const created = (await call('POST', '/assistant/threads')).data as AssistantState
  const id = created.session_id
  const say = async (text: string, extra: Record<string, unknown> = {}) => {
    const r = await call('POST', `/assistant/threads/${id}/messages`, { text, ...extra })
    return r.events.find((e) => e.event === 'message')!.data.message as ChatMessage
  }
  const state = async () => (await call('GET', `/assistant/threads/${id}`)).data as AssistantState
  return { id, say, state }
}

const workflow = async () => (await call('GET', '/workflow')).data as Workflow
const stage = <T,>(wf: Workflow, type: string) => wf.definition.stages.find((s) => s.type === type) as unknown as T
const perDay = async () => stage<{ per_day: number }>(await workflow(), 'publish').per_day
const slots = async () => stage<{ slots: string[] }>(await workflow(), 'publish').slots

beforeEach(() => {
  wipeAll()
})

describe('听懂时间和数字', () => {
  it('parseTimes', () => {
    expect(parseTimes('发布时间改到晚上 8 点')).toEqual(['20:00'])
    expect(parseTimes('改到 20:00')).toEqual(['20:00'])
    expect(parseTimes('下午三点发')).toEqual(['15:00'])
    expect(parseTimes('中午 12 点和晚上 8 点半')).toEqual(['12:00', '20:30'])
    expect(parseTimes('早上 7 点一刻')).toEqual(['07:15'])
    expect(parseTimes('换成早上发')).toEqual(['08:00'])
    expect(parseTimes('语气活泼一点，晚上发')).toEqual(['20:00'])
    expect(parseTimes('每天发 2 条')).toEqual([])
  })

  it('cnNumber、looksLikeQuestion、plainText', () => {
    expect([cnNumber('3'), cnNumber('两'), cnNumber('十'), cnNumber('十二'), cnNumber('二十')]).toEqual([3, 2, 10, 12, 20])
    expect(looksLikeQuestion('会不会封号')).toBe(true)
    expect(looksLikeQuestion('能每天发 3 条吗')).toBe(true)
    expect(looksLikeQuestion('每天发 2 条')).toBe(false)
    expect(plainText('**好**，[去看看](/content)\n\n- 一\n- 二')).toBe('好 ，去看看 一 二')
  })
})

describe('日常对话：改团队的安排', () => {
  it('两条原来不生效的快捷指令', async () => {
    await buildStage('review')
    const t = await openThread()
    const m = await t.say('发布时间改到晚上 8 点')
    expect(m.cards.some((c) => c.type === 'change' && c.revision !== null)).toBe(true)
    expect(await slots()).toEqual(['20:00'])
    expect(m.steps).toEqual([{ key: 'apply', label: '调整团队', state: 'done' }])
    expect(m.suggestions?.length).toBeGreaterThan(0)

    const contents = db().contents.length
    const v = await t.say('这周加一条视频')
    expect(v.cards.some((c) => c.type === 'content')).toBe(true)
    expect(db().contents.length).toBe(contents + 1)
    expect(db().contents[db().contents.length - 1].format).toBe('mix_cut')
    // 发布时段没被这句话改掉
    expect(await slots()).toEqual(['20:00'])
  })

  it('上下文：再多一条、改回去、不对是晚上', async () => {
    await buildStage('review')
    const t = await openThread()
    expect(await perDay()).toBe(1)
    await t.say('每天多发一条')
    expect(await perDay()).toBe(2)
    await t.say('再多一条')
    expect(await perDay()).toBe(3)
    const back = await t.say('改回去')
    expect(back.text).toContain('改回去了')
    expect(await perDay()).toBe(2)

    await t.say('发布时间改到下午三点')
    expect(await slots()).toContain('15:00')
    await t.say('不对，是晚上')
    expect(await slots()).toEqual(['12:00', '20:00'])
  })

  it('没有上文时先问一句，不乱改', async () => {
    await buildStage('review')
    const t = await openThread()
    const before = (await workflow()).revision
    const m = await t.say('再多一条')
    expect(m.text).toContain('你是指每天发几条，还是每周选题数')
    expect(m.cards).toEqual([])
    expect((await workflow()).revision).toBe(before)
  })

  it('白名单里的其他字段', async () => {
    await buildStage('review')
    const t = await openThread()
    const expectStage = async <T,>(type: string, check: (s: T) => void) => check(stage<T>(await workflow(), type))
    await t.say('每周排 7 个选题')
    await expectStage<{ topics_per_week: number }>('plan', (s) => expect(s.topics_per_week).toBe(7))
    await t.say('加一个内容方向：节日限定')
    await expectStage<{ pillars: string[] }>('plan', (s) => expect(s.pillars).toContain('节日限定'))
    await t.say('去掉内容方向 节日限定')
    await expectStage<{ pillars: string[] }>('plan', (s) => expect(s.pillars).not.toContain('节日限定'))
    await t.say('每条配 5 张图')
    await expectStage<{ images_per_post: number }>('create', (s) => expect(s.images_per_post).toBe(5))
    await t.say('视频改成 20 秒')
    await expectStage<{ video_seconds: number }>('create', (s) => expect(s.video_seconds).toBe(20))
    await t.say('改成自动发布')
    await expectStage<{ mode: string }>('review', (s) => expect(s.mode).toBe('auto'))
    await t.say('还是先给我确认')
    await expectStage<{ mode: string }>('review', (s) => expect(s.mode).toBe('manual'))
    await t.say('获客也发私信')
    await expectStage<{ actions: string[] }>('engage', (s) => expect(s.actions).toEqual(['reply', 'dm']))
    await t.say('只回复评论')
    await expectStage<{ actions: string[] }>('engage', (s) => expect(s.actions).toEqual(['reply']))
    await t.say('关掉获客')
    await expectStage<{ enabled: boolean }>('engage', (s) => expect(s.enabled).toBe(false))
    // 超出范围的改不了，原因说出来，不产生版本
    const before = (await workflow()).revision
    const m = await t.say('每天发 9 条')
    expect(m.text).toContain('这个改不了')
    expect(m.steps?.[0].state).toBe('failed')
    expect((await workflow()).revision).toBe(before)
  })

  it('问句不会被当成指令：能不能自动发、怎么暂停', async () => {
    await buildStage('review')
    const t = await openThread()
    const before = await workflow()
    const a = await t.say('能不能自动发')
    expect(a.text).toContain('先给你确认再发')
    const b = await t.say('怎么暂停团队？')
    expect(b.text).toContain('这个我现在答不了')
    const after = await workflow()
    expect(after.revision).toBe(before.revision)
    expect(after.status).toBe('active')
  })

  it('员工和自定义要求：发出对应的指令，被拒绝时把原因说出来', async () => {
    await buildStage('review')
    const t = await openThread()
    const m = await t.say('加一个负责检查错别字的员工')
    expect(m.cards.some((c) => c.type === 'change')).toBe(true)
    const rule = await t.say('给创作加一条要求：正文最后写上门店地址')
    expect(rule.cards.some((c) => c.type === 'change')).toBe(true)
    const ask = await t.say('加一个员工，负责 ')
    expect(ask.text).toContain('叫什么')
    expect(ask.cards).toEqual([])
  })
})

describe('日常对话：做东西和提问', () => {
  it('生成一张图：消息带 generation 卡片，扣了额度', async () => {
    await buildStage('review')
    const t = await openThread()
    const used = db().subscription!.ai_used
    const m = await t.say('生成一张图：刚出炉的肉桂卷')
    const card = m.cards.find((c) => c.type === 'generation') as { generation_id: number }
    expect(card).toBeTruthy()
    const g = db().generations.find((x) => x.id === card.generation_id)!
    expect(g).toMatchObject({ kind: 'image', prompt: '刚出炉的肉桂卷' })
    expect(db().subscription!.ai_used).toBe(used + 1 + g.units)
    const video = await t.say('帮我做个视频 早上开门第一炉面包出炉')
    expect(db().generations.find((x) => x.id === (video.cards[0] as { generation_id: number }).generation_id)?.kind).toBe('video')
    const blank = await t.say('生成一张图：')
    expect(blank.cards).toEqual([])
  })

  it('带一张素材库的图发一句话', async () => {
    await buildStage('review')
    const t = await openThread()
    const asset = db().assets.find((a) => a.kind === 'image' && a.source === 'upload')!
    const m = await t.say('用这张图做一条图文', { asset_ids: [asset.id] })
    expect(m.cards.some((c) => c.type === 'content')).toBe(true)
    expect(db().contents[db().contents.length - 1].asset_ids).toEqual([asset.id])
    const state = await t.state()
    expect(state.messages.find((x) => x.role === 'user')?.attachments?.[0].id).toBe(asset.id)
    const tooMany = await call('POST', `/assistant/threads/${t.id}/messages`, { text: '看看', asset_ids: [1, 2, 3, 4, 5] })
    expect(tooMany.status).toBe(400)
  })

  it('自由提问按类型从数据里取数；答不了就说答不了', async () => {
    await buildStage('review')
    const t = await openThread()
    const today = await t.say('今天怎么样')
    expect(today.cards.some((c) => c.type === 'report')).toBe(true)
    expect((await t.say('这周怎么样')).text).toContain('| 日期 |')
    expect((await t.say('有什么等我处理')).text).toContain('/content?stage=review')
    const settings = await t.say('团队现在怎么设置的')
    for (const name of ['策划', '创作', '你来拍板', '发布', '获客']) expect(settings.text).toContain(`**${name}**`)
    expect((await t.say('创作在干什么')).text).toContain('**创作**现在')
    expect((await t.say('账号现在什么状态')).text).toContain('麦田小作')
    expect((await t.say('AI 额度还剩多少')).text).toMatch(/还剩 \*\*\d+\*\*/)
    expect((await t.say('会不会封号')).text).toContain('有这个风险')
    expect((await t.say('怎么收费')).text).toContain('/plan')
    expect((await t.say('怎么接账号')).text).toContain('/accounts?connect=1')
    expect((await t.say('你能做什么')).text).toContain('改团队的安排')
    const unknown = await t.say('明天杭州下雨吗')
    expect(unknown.text).toContain('这个我现在答不了')
    expect(unknown.suggestions).toHaveLength(3)
  })
})

describe('重新回答、编辑后重发、停止', () => {
  it('重新回答丢掉最后一条助手消息；带修改卡片时拒绝', async () => {
    await buildStage('review')
    const t = await openThread()
    await t.say('会不会封号')
    const before = (await t.state()).messages
    const r = await call('POST', `/assistant/threads/${t.id}/messages`, { regenerate: true })
    expect(r.events.some((e) => e.event === 'message')).toBe(true)
    const after = (await t.state()).messages
    expect(after).toHaveLength(before.length)
    expect(after[after.length - 1].id).not.toBe(before[before.length - 1].id)

    await t.say('每天发 2 条')
    const refused = await call('POST', `/assistant/threads/${t.id}/messages`, { regenerate: true })
    expect([refused.status, errorCode(refused)]).toEqual([400, 'cannot_rewind'])
  })

  it('已经做了事的回复不能重答：撤销不会再撤一次，做一条不会多做一条', async () => {
    await buildStage('review')
    const t = await openThread()
    await t.say('每天多发一条')
    await t.say('改回去')
    expect(await perDay()).toBe(1)
    const revision = (await workflow()).revision
    const again = await call('POST', `/assistant/threads/${t.id}/messages`, { regenerate: true })
    expect([again.status, errorCode(again)]).toEqual([400, 'cannot_rewind'])
    expect((await workflow()).revision).toBe(revision)

    const made = await openThread()
    await made.say('做一条关于周末新品的图文')
    const contents = db().contents.length
    const dup = await call('POST', `/assistant/threads/${made.id}/messages`, { regenerate: true })
    expect([dup.status, errorCode(dup)]).toEqual([400, 'cannot_rewind'])
    expect((dup.data as { error: { message: string } }).error.message).toContain('直接再说一遍')
    expect(db().contents.length).toBe(contents)
  })

  it('编辑后重发：改掉那条用户消息，丢掉它之后的', async () => {
    await buildStage('review')
    const t = await openThread()
    await t.say('会不会封号')
    await t.say('怎么收费')
    const first = (await t.state()).messages.find((m) => m.role === 'user')!
    const r = await call('POST', `/assistant/threads/${t.id}/messages`, { text: '你能做什么', edit_of: first.id })
    expect(r.events.some((e) => e.event === 'message')).toBe(true)
    const after = (await t.state()).messages
    expect(after.filter((m) => m.role === 'user').map((m) => m.text)).toEqual(['你能做什么'])
    expect(after[after.length - 1].text).toContain('改团队的安排')
    // 没手动改过名的对话，标题跟着第一句话变
    const list = (await call('GET', '/assistant/threads')).data as Thread[]
    expect(list.find((x) => x.id === t.id)?.title).toBe('你能做什么')
  })

  it('主对话没搭好时不能重新回答', async () => {
    await buildStage('fresh')
    const main = (await call('GET', '/assistant')).data as AssistantState
    const r = await call('POST', `/assistant/threads/${main.session_id}/messages`, { regenerate: true })
    expect([r.status, errorCode(r)]).toEqual([400, 'not_ready'])
  })

  it('中途断开：已经写出的部分落库并标 stopped', async () => {
    await buildStage('review')
    const t = await openThread()
    const ctrl = new AbortController()
    ctrl.abort()
    await call('POST', `/assistant/threads/${t.id}/messages`, { text: '每天发 2 条' }, ctrl.signal)
    const last = (await t.state()).messages.pop()!
    expect(last).toMatchObject({ role: 'assistant', stopped: true, text: '' })
    // 还没开始做的事不再做
    expect(await perDay()).toBe(1)
  })

  it('额度用完：走 error 事件，不回答', async () => {
    await buildStage('review')
    const t = await openThread()
    db().subscription!.ai_used = db().subscription!.ai_units
    const r = await call('POST', `/assistant/threads/${t.id}/messages`, { text: '今天怎么样' })
    expect(r.events.find((e) => e.event === 'error')?.data.code).toBe('ai_quota_exceeded')
    expect(r.events.some((e) => e.event === 'message')).toBe(false)
  })
})

describe('定位卡阶段和搭建', () => {
  it('问句按提问回答，不写进定位', async () => {
    await buildStage('fresh')
    const before = db().main!.slots.selling_points
    const r = await call('POST', '/assistant/messages', { text: '会不会封号？' })
    const m = r.events.find((e) => e.event === 'message')!.data.message as ChatMessage
    expect(m.text).toContain('有这个风险')
    expect(m.cards).toEqual([])
    expect(db().main!.slots.selling_points).toBe(before)
    // 不是问句的话照旧补进卖点、重新出卡
    const r2 = await call('POST', '/assistant/messages', { text: '我们家的蛋糕可以当天订当天取' })
    expect((r2.events.find((e) => e.event === 'message')!.data.message as ChatMessage).cards).toEqual([{ type: 'brand_card' }])
    expect(db().main!.slots.selling_points).toContain('当天订当天取')
  })

  it('搭建的五个步骤落在那条助手消息上；做完的步骤再调不重做', async () => {
    await buildStage('fresh')
    const r = await call('POST', '/assistant/start')
    const m = r.events.find((e) => e.event === 'message')!.data.message as ChatMessage
    expect(m.steps?.map((s) => `${s.key}:${s.state}`)).toEqual(['profile:done', 'workflow:done', 'topics:done', 'write:done', 'images:done'])
    expect(m.cards.map((c) => c.type)).toEqual(['team', 'gift', 'checklist'])
    const again = await call('POST', '/assistant/start')
    expect(again.events.filter((e) => e.event === 'step')).toHaveLength(0)
  })

  it('示例对话：review 阶段有两条，带修改卡片的那条版本对得上', async () => {
    await buildStage('review')
    const list = (await call('GET', '/assistant/threads')).data as Thread[]
    expect(list.map((x) => x.title)).toEqual(['主对话', '今天的战报', '调整发布时间'])
    const change = (await call('GET', `/assistant/threads/${list[2].id}`)).data as AssistantState
    const card = change.messages.flatMap((m) => m.cards).find((c) => c.type === 'change') as { revision: number }
    const revisions = (await call('GET', '/workflow/revisions')).data as { items: { revision: number; summary: string; source: string }[] }
    expect(revisions.items.find((x) => x.revision === card.revision)).toMatchObject({ source: 'ai', summary: '发布时段改成 12:00、20:30' })
    expect(await slots()).toEqual(['12:00', '20:30'])
    const report = (await call('GET', `/assistant/threads/${list[1].id}`)).data as AssistantState
    expect(report.messages.some((m) => m.cards.some((c) => c.type === 'report'))).toBe(true)
  })

  it('撤销示例对话里的那次修改：时段改回去，演示自带的示例员工和示例要求还在', async () => {
    await buildStage('review')
    const own = (wf: Workflow) => ({ staff: (wf.definition.staff ?? []).map((s) => s.id), custom: (wf.definition.flows?.creator?.custom ?? []).map((c) => c.id) })
    const before = own(await workflow())
    expect(before.custom.length).toBeGreaterThan(0)
    expect((await call('POST', '/workflow/undo')).status).toBe(200)
    expect(await slots()).toEqual(['12:00', '20:00'])
    expect(own(await workflow())).toEqual(before)
  })
})
