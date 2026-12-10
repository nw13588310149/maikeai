import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Activity, AutomationState, BrowseSession } from '../lib/automation'
import { GUEST_OPENING } from '../lib/chat'
import { SYSTEM_NODES } from '../lib/flowNodes'
import { genUnits, type GenOptions, type Generation } from '../lib/gen'
import { parseSseChunk, type StreamEvent } from '../lib/sse'
import { ROLE_ORDER, type Asset, type AssistantState, type Checklist, type Content, type Team, type Thread, type Workflow } from '../lib/studio'
import type { Account, AccountDetail, PlatformInfo } from '../lib/types'
import { timing } from './clock'
import './handlers'
import { Streamer } from './http'
import { emptyDB, type DemoDB } from './model'
import { dispatch } from './router'
import { buildStage } from './seed'
import { registerTick } from './sim'
import { db, migrate, wipeAll } from './store'

timing.scale = 0

async function call(method: string, path: string, body: Record<string, unknown> = {}) {
  const res = await dispatch({ method, url: new URL(`http://demo.local/api/v1${path}`), body, form: null, token: 'demo.test' })
  if (res.kind === 'stream') {
    let buf = ''
    const out = new Streamer((chunk) => (buf += chunk))
    await res.run(out)
    out.send('done', {})
    return { status: 200, data: null as unknown, events: parseSseChunk(buf).events }
  }
  return { status: res.kind === 'json' ? res.status : res.status, data: res.kind === 'json' ? res.data : res.body, events: [] as StreamEvent[] }
}

beforeEach(() => {
  wipeAll()
})

describe('未注册访谈', () => {
  it('第一条助手消息与 GUEST_OPENING 完全一致', async () => {
    const r = await call('POST', '/guest/sessions')
    const { token, state } = r.data as { token: string; state: AssistantState }
    expect(token).toBeTruthy()
    expect(state.messages[0].role).toBe('assistant')
    expect(state.messages[0].text).toBe(GUEST_OPENING)
  })

  it('四五轮之后推出定位卡，按行业追问', async () => {
    const { token } = (await call('POST', '/guest/sessions')).data as { token: string }
    const first = await call('POST', `/guest/sessions/${token}/messages`, { text: '我在成都开了一家美甲店' })
    const reply = first.events.find((e) => e.event === 'message')!.data.message as { text: string }
    expect(reply.text).toContain('美甲')
    let last: StreamEvent[] = []
    for (const text of ['主要做通勤款美甲和美睫', '附近写字楼上班的女生', '先做小红书', '店名叫一颗糖']) {
      last = (await call('POST', `/guest/sessions/${token}/messages`, { text })).events
      if (last.some((e) => e.event === 'step' && e.data.key === 'card')) break
    }
    expect(last.some((e) => e.event === 'step' && e.data.key === 'card' && e.data.state === 'done')).toBe(true)
    const state = (await call('GET', `/guest/sessions/${token}`)).data as AssistantState
    expect(state.phase).toBe('card')
    expect(state.profile?.card?.pillars.length).toBeGreaterThanOrEqual(3)
  })
})

describe('助手搭建团队', () => {
  it('步骤依次为 profile → workflow → topics → write → images，期间推 3 条内容', async () => {
    await buildStage('fresh')
    const r = await call('POST', '/assistant/start')
    const steps = r.events.filter((e) => e.event === 'step').map((e) => `${e.data.key}:${e.data.state}`)
    expect(steps).toEqual([
      'profile:running', 'profile:done',
      'workflow:running', 'workflow:done',
      'topics:running', 'topics:done',
      'write:running', 'write:done',
      'images:running', 'images:done',
    ])
    expect(r.events.filter((e) => e.event === 'content')).toHaveLength(3)
    expect(r.events[r.events.length - 1]?.event).toBe('done')
    const state = (await call('GET', '/assistant')).data as AssistantState
    expect(state.phase).toBe('ready')
    expect(state.gift?.state).toBe('done')
  })

  it('「每天发 2 条」后 per_day=2、版本 +1，撤销后回到 1', async () => {
    await buildStage('built')
    const before = (await call('GET', '/workflow')).data as Workflow
    const perDay = (wf: Workflow) => (wf.definition.stages.find((s) => s.type === 'publish') as { per_day: number }).per_day
    expect(perDay(before)).toBe(1)

    const r = await call('POST', '/assistant/messages', { text: '每天发 2 条' })
    const msg = r.events.find((e) => e.event === 'message')!.data.message as { cards: { type: string }[] }
    expect(msg.cards.some((c) => c.type === 'change')).toBe(true)
    const after = (await call('GET', '/workflow')).data as Workflow
    expect(perDay(after)).toBe(2)
    expect(after.revision).toBe(before.revision + 1)

    const undo = await call('POST', '/workflow/undo')
    expect(undo.status).toBe(200)
    expect(perDay((await call('GET', '/workflow')).data as Workflow)).toBe(1)
  })
})

describe('各阶段的读接口', () => {
  const GETS = [
    '/site', '/me', '/workspace', '/overview', '/usage', '/plans', '/messages', '/messages/unread-count', '/me/sessions',
    '/assistant', '/team', '/checklist', '/workflow/revisions', '/topics', '/contents', '/contents/counts', '/contents/platforms', '/contents?platform=none', '/publications',
    '/assets', '/assets/usage', '/report', '/report/recent?days=7', '/platforms', '/accounts', '/runners', '/runners/download',
    '/leads', '/actions?state=draft', '/actions?state=sent', '/blacklist', '/campaigns', '/products', '/orders', '/wallet', '/agent',
    // 契约第 25–28 节
    '/assistant/threads', '/generations/options', '/generations', '/automation', '/activities', '/activities/sessions', '/assets?draft=1',
  ]
  for (const stage of ['fresh', 'built', 'review', 'published', 'expired'] as const) {
    it(`${stage} 阶段都能正常返回`, async () => {
      await buildStage(stage)
      for (const p of GETS) {
        const r = await call('GET', p)
        expect([p, r.status]).toEqual([p, 200])
      }
      const contents = (await call('GET', '/contents')).data as { items: { id: number }[] }
      for (const c of contents.items) expect((await call('GET', `/contents/${c.id}`)).status).toBe(200)
    })
  }
})

describe('内容删除与配图移除', () => {
  it('可编辑图文能删配图、清封面，也能整条删除', async () => {
    await buildStage('review')
    const list = (await call('GET', '/contents')).data as { items: Content[] }
    const draft = list.items.find((c) => c.format === 'image_text' && c.status === 'draft' && (c.images?.length || c.cover))
    expect(draft).toBeTruthy()
    const detail = (await call('GET', `/contents/${draft!.id}`)).data as Content
    const before = (detail.cover && !detail.images.some((i) => i.id === detail.cover?.id) ? [detail.cover, ...detail.images] : detail.images).map((i) => i.id)
    expect(before.length).toBeGreaterThan(0)
    const removeId = before[0]
    const remaining = detail.images.filter((i) => i.id !== removeId).map((i) => i.id)
    const nextCover = detail.cover?.id === removeId ? remaining[0] ?? null : detail.cover?.id ?? null
    const updated = await call('PUT', `/contents/${detail.id}`, { image_ids: remaining, cover_id: nextCover })
    expect(updated.status).toBe(200)
    const after = updated.data as Content
    const shown = (after.cover && !after.images.some((i) => i.id === after.cover?.id) ? [after.cover, ...after.images] : after.images).map((i) => i.id)
    expect(shown).not.toContain(removeId)
    expect(shown.length).toBe(before.length - 1)

    const deleted = await call('DELETE', `/contents/${detail.id}`)
    expect(deleted.status).toBe(200)
    expect(deleted.data).toEqual({ ok: true })
    const again = (await call('GET', '/contents')).data as { items: Content[] }
    expect(again.items.some((c) => c.id === detail.id)).toBe(false)
  })
})

describe('按平台做内容、选账号发布', () => {
  it('做的时候选平台，内容页能按平台筛', async () => {
    await buildStage('published')
    const made = (await call('POST', '/contents', { topic: '周末新品试吃', platforms: ['douyin', 'douyin'] })).data as Content
    expect(made.platforms).toEqual(['douyin'])
    const ids = async (q: string) => ((await call('GET', `/contents?${q}`)).data as { items: Content[] }).items.map((c) => c.id)
    expect(await ids('platform=douyin')).toContain(made.id)
    expect(await ids('platform=xhs')).not.toContain(made.id)
    expect(await ids('platform=none')).not.toContain(made.id)
    const tabs = (await call('GET', '/contents/platforms')).data as Record<string, number>
    expect(tabs.douyin).toBeGreaterThanOrEqual(1)
    expect(tabs.all).toBeGreaterThanOrEqual(tabs.douyin)
    expect((await call('POST', '/contents', { topic: '乱选平台', platforms: ['nope'] })).status).toBe(400)
    // 还在做的不能发
    expect((await call('POST', `/contents/${made.id}/publish`, { account_ids: [1] })).status).toBe(400)
  })

  it('待确认的定时发，发过的不能在同一个账号上重复发', async () => {
    await buildStage('published')
    const list = ((await call('GET', '/contents')).data as { items: Content[] }).items
    const sent = list.find((c) => c.publications.some((p) => p.state !== 'cancelled'))!
    const accountId = sent.publications[0].account.id
    expect((await call('POST', `/contents/${sent.id}/publish`, { account_ids: [] })).status).toBe(400)
    expect((await call('POST', `/contents/${sent.id}/publish`, { account_ids: [accountId] })).status).toBe(409)

    const draft = list.find((c) => c.status === 'draft' && c.check?.ok !== false)
    expect(draft).toBeTruthy()
    const at = new Date(Date.now() + 2 * 3600_000)
    const r = await call('POST', `/contents/${draft!.id}/publish`, { account_ids: [accountId], scheduled_at: at.toISOString() })
    expect(r.status).toBe(200)
    const after = r.data as Content
    expect(after.status).toBe('approved')
    const pub = after.publications.find((p) => p.account.id === accountId)!
    expect(Date.parse(pub.scheduled_at!)).toBe(at.getTime())
    expect(after.platforms).toContain(pub.platform)
    expect((await call('POST', `/contents/${draft!.id}/publish`, { account_ids: [accountId], scheduled_at: new Date(Date.now() + 40 * 86400_000).toISOString() })).status).toBe(400)
  })
})

describe('启动清单', () => {
  it('五步的文字和路径按契约 22.3', async () => {
    await buildStage('built')
    const c = (await call('GET', '/checklist')).data as Checklist
    expect(c.steps.map((s) => [s.key, s.label, s.cta_label, s.cta_path])).toEqual([
      ['profile', '明确定位', '看定位', '/team'],
      ['team', '搭建团队', '看团队', '/team'],
      ['account', '连接发布账号', '去连接', '/accounts?connect=1'],
      ['approve', '确认第一条内容', '去看看', '/content?stage=review'],
      ['publish', '发出第一条内容', '看排期', '/content?view=calendar'],
    ])
    expect(c.total).toBe(5)
    expect(c.done).toBe(2)
    expect(c.first_published).toBeNull()
  })

  it('已发出第一条时 first_published 带截图，到期后写接口返回 402', async () => {
    await buildStage('published')
    const c = (await call('GET', '/checklist')).data as Checklist
    expect(c.first_published?.artifact_id).toBeTruthy()
    expect(c.done).toBe(5)
    await buildStage('expired')
    const r = await call('POST', '/workflow/ops', { ops: [{ op: 'set', path: 'publish.per_day', value: 3 }] })
    expect(r.status).toBe(402)
    expect((r.data as { error: { code: string } }).error.code).toBe('subscription_required')
  })
})

describe('多个对话（契约第 25.2 节）', () => {
  it('主对话排第一，id 就是 session_id；团队没搭好不能开新对话', async () => {
    await buildStage('fresh')
    const main = (await call('GET', '/assistant')).data as AssistantState
    const list = (await call('GET', '/assistant/threads')).data as Thread[]
    expect(list).toHaveLength(1)
    expect(list[0]).toMatchObject({ id: main.session_id, is_main: true, phase: 'card' })
    const r = await call('POST', '/assistant/threads')
    expect(r.status).toBe(409)
    expect((r.data as { error: { code: string } }).error.code).toBe('team_not_ready')
  })

  it('新建、发消息、改名、删除；主对话不受影响也不能删', async () => {
    await buildStage('built')
    const main = (await call('GET', '/assistant')).data as AssistantState
    const created = (await call('POST', '/assistant/threads')).data as AssistantState
    expect(created.phase).toBe('ready')
    expect(created.session_id).not.toBe(main.session_id)
    expect(created.messages.every((m) => m.role === 'assistant')).toBe(true)

    const sent = await call('POST', `/assistant/threads/${created.session_id}/messages`, { text: '每天发 2 条' })
    const msg = sent.events.find((e) => e.event === 'message')!.data.message as { cards: { type: string }[] }
    expect(msg.cards.some((c) => c.type === 'change')).toBe(true)
    const state = (await call('GET', `/assistant/threads/${created.session_id}`)).data as AssistantState
    expect(state.messages.filter((m) => m.role === 'user').map((m) => m.text)).toEqual(['每天发 2 条'])
    expect(((await call('GET', '/assistant')).data as AssistantState).messages).toHaveLength(main.messages.length)

    let list = (await call('GET', '/assistant/threads')).data as Thread[]
    expect(list.map((t) => t.is_main)).toEqual([true, false])
    expect(list[1].title).toBe('每天发 2 条')

    expect((await call('PUT', `/assistant/threads/${created.session_id}`, { title: '' })).status).toBe(400)
    expect((await call('PUT', `/assistant/threads/${created.session_id}`, { title: '发布节奏' })).status).toBe(200)
    list = (await call('GET', '/assistant/threads')).data as Thread[]
    expect(list[1].title).toBe('发布节奏')

    const delMain = await call('DELETE', `/assistant/threads/${main.session_id}`)
    expect((delMain.data as { error: { code: string } }).error.code).toBe('main_thread')
    expect((await call('DELETE', `/assistant/threads/${created.session_id}`)).status).toBe(200)
    expect((await call('GET', '/assistant/threads')).data).toHaveLength(1)
    expect((await call('GET', `/assistant/threads/${created.session_id}`)).status).toBe(404)
  })

  it('按主对话的 id 发消息，等同于 /assistant/messages', async () => {
    await buildStage('built')
    const main = (await call('GET', '/assistant')).data as AssistantState
    const r = await call('POST', `/assistant/threads/${main.session_id}/messages`, { text: '每天发 2 条' })
    expect(r.events.some((e) => e.event === 'message')).toBe(true)
    const after = (await call('GET', `/assistant/threads/${main.session_id}`)).data as AssistantState
    expect(after.messages.length).toBe(main.messages.length + 2)
  })
})

describe('岗位的工作节点（契约第 26 节）', () => {
  it('GET /team 带 flows：21 个系统节点按表排好，没有 employees', async () => {
    await buildStage('built')
    const team = (await call('GET', '/team')).data as Team & { employees?: unknown }
    expect(team.employees).toBeUndefined()
    const flows = team.flows!
    expect(Object.keys(flows).sort()).toEqual([...ROLE_ORDER].sort())
    for (const role of ROLE_ORDER) {
      expect(flows[role].role).toBe(role)
      expect(flows[role].nodes.filter((n) => n.system).map((n) => n.id)).toEqual(SYSTEM_NODES[role].map((n) => n.id))
    }
    expect(ROLE_ORDER.reduce((sum, role) => sum + flows[role].nodes.length, 0)).toBe(21)
    // 有开关的两个节点按绑定的字段算：先确认 = 开；获客还没打开 = 关
    expect(flows.reviewer.nodes.find((n) => n.id === 'approval')).toMatchObject({ enabled: true, locked: false, toggle: { path: 'review.mode', on: 'manual', off: 'auto' } })
    expect(flows.engager.nodes.find((n) => n.id === 'scan')).toMatchObject({ enabled: false, state: 'off' })
    expect(flows.planner.nodes[0]).toMatchObject({ id: 'brief', locked: true, lock_reason: '没有定位就没法选题', instruction: null })
  })

  it('已接账号的阶段：创作岗位有一个示例自定义节点，排在写文案后面', async () => {
    await buildStage('review')
    const team = (await call('GET', '/team')).data as Team
    const nodes = team.flows!.creator.nodes
    expect(nodes.map((n) => n.id)).toEqual(['brief', 'copy', 'c_demo1', 'media', 'quality'])
    expect(nodes[2]).toMatchObject({ type: 'custom', system: false, enabled: true, locked: false, toggle: null })
    expect(nodes[2].instruction).toBeTruthy()
    expect(team.flows!.engager.nodes.find((n) => n.id === 'scan')?.enabled).toBe(true)
  })

  it('flow.* 指令：加一步生效并出新版本，不认识的节点和路径被拒绝，employee.* 指令已停用', async () => {
    await buildStage('built')
    const before = (await call('GET', '/workflow')).data as Workflow
    const r = await call('POST', '/workflow/ops', {
      ops: [
        { op: 'add', path: 'flow.creator.custom', value: { name: '加上门店地址', instruction: '正文最后一行写上门店地址', after: 'copy' } },
        { op: 'set', path: 'flow.creator.node.c_x.enabled', value: false },
        { op: 'set', path: 'flow.nobody.custom', value: 1 },
        { op: 'set', path: 'employee.role:planner.enabled', value: false },
      ],
    })
    const data = r.data as { revision: { revision: number } | null; rejected: { reason: string }[]; team: Team }
    expect(data.revision?.revision).toBe(before.revision + 1)
    expect(data.rejected.map((x) => x.reason)).toEqual(['没有这一步', '修改路径不对', '这个配置项已经停用'])
    const nodes = data.team.flows!.creator.nodes
    const added = nodes.find((n) => !n.system)!
    expect(added).toMatchObject({ type: 'custom', name: '加上门店地址', enabled: true })
    expect(nodes[nodes.indexOf(added) - 1].id).toBe('copy')

    // 撤销后这一步没了，版本号继续往前
    const undo = await call('POST', '/workflow/undo')
    expect(undo.status).toBe(200)
    const team = (await call('GET', '/team')).data as Team
    expect(team.flows!.creator.nodes.every((n) => n.system)).toBe(true)
  })

  it('自己加的员工（契约第 26.3 节）：加、改、撤，GET /team 带 staff 和它的节点', async () => {
    await buildStage('built')
    const add = await call('POST', '/workflow/ops', { ops: [{ op: 'add', path: 'staff', value: { name: '错别字检查', duty: '发出去之前再看一遍错别字', after: 'creator' } }] })
    const addData = add.data as { revision: unknown; rejected: unknown[]; team: Team }
    expect(addData.revision).toBeTruthy()
    expect(addData.rejected).toEqual([])
    const staff = addData.team.staff!
    expect(staff).toHaveLength(1)
    expect(staff[0]).toMatchObject({ name: '错别字检查', enabled: true, after: 'creator', state: 'idle' })
    expect(staff[0].id).toMatch(/^s_/)
    expect(addData.team.flows![staff[0].id]).toBeTruthy()

    const id = staff[0].id
    const step = await call('POST', '/workflow/ops', { ops: [{ op: 'add', path: `flow.${id}.custom`, value: { name: '看错别字', instruction: '逐句检查错别字和标点', after: '' } }] })
    const stepTeam = (step.data as { team: Team }).team
    expect(stepTeam.flows![id].nodes).toHaveLength(1)

    const off = await call('POST', '/workflow/ops', { ops: [{ op: 'set', path: `staff.${id}.enabled`, value: false }] })
    expect((off.data as { team: Team }).team.staff![0]).toMatchObject({ enabled: false, state: 'off' })

    const removed = await call('POST', '/workflow/ops', { ops: [{ op: 'remove', path: 'staff', value: id }] })
    const removedTeam = (removed.data as { team: Team }).team
    expect(removedTeam.staff).toEqual([])
    expect(removedTeam.flows![id]).toBeUndefined()

    // 固定岗位不能撤
    const bad = await call('POST', '/workflow/ops', { ops: [{ op: 'remove', path: 'staff', value: 'creator' }] })
    const badData = bad.data as { revision: unknown; rejected: unknown[] }
    expect(badData.revision).toBeNull()
    expect(badData.rejected).toHaveLength(1)
  })
})

describe('生成工作台（契约第 27 节）', () => {
  it('选项、创建、按时间推进到完成；结果是草稿素材，不进素材列表', async () => {
    await buildStage('review')
    const options = (await call('GET', '/generations/options')).data as GenOptions
    const model = options.models.find((m) => m.id === options.defaults.image.model)!
    expect(model.available).toBe(true)
    expect(options.video_today).toEqual({ used: 0, limit: 3 })

    const created = await call('POST', '/generations', { kind: 'image', mode: 't2i', prompt: '刚出炉的肉桂卷', model: model.id, ratio: '3:4', count: 2 })
    expect(created.status).toBe(200)
    const g = created.data as Generation
    expect(g).toMatchObject({ kind: 'image', mode: 't2i', count: 2, results: [], demo: true })
    expect(['queued', 'running']).toContain(g.status)
    expect(g.units).toBe(genUnits(model, { count: 2 }))
    expect(((await call('GET', '/generations/options')).data as GenOptions).units_left).toBe(options.units_left - g.units)

    // 把用时改成 0，下一次请求进来时就做完了
    db().generations.find((x) => x.id === g.id)!.duration_ms = 0
    const done = (await call('GET', `/generations/${g.id}`)).data as Generation
    expect(done).toMatchObject({ status: 'done', progress: 100 })
    expect(done.results).toHaveLength(2)
    expect(done.results.every((r) => r.kind === 'image' && r.saved === false)).toBe(true)

    const ids = done.results.map((r) => r.id)
    const assets = (await call('GET', '/assets?size=100')).data as { items: Asset[] }
    expect(assets.items.some((a) => ids.includes(a.id))).toBe(false)
    const drafts = (await call('GET', '/assets?draft=1&size=100')).data as { items: Asset[] }
    expect(drafts.items.filter((a) => ids.includes(a.id))).toHaveLength(2)
    expect(drafts.items.every((a) => a.draft === true)).toBe(true)

    const list = (await call('GET', '/generations?kind=image')).data as { total: number; items: Generation[] }
    expect(list.total).toBeGreaterThanOrEqual(2)
    expect(list.items[0].id).toBe(g.id)
  })

  it('额度公式：图片按张数，视频按每 5 秒一段', () => {
    expect(genUnits({ kind: 'image', units_each: 20 }, { count: 4 })).toBe(80)
    expect(genUnits({ kind: 'image', units_each: 20 }, {})).toBe(20)
    expect(genUnits({ kind: 'video', units_each: 300 }, { seconds: 5 })).toBe(300)
    expect(genUnits({ kind: 'video', units_each: 300 }, { seconds: 6 })).toBe(600)
    expect(genUnits({ kind: 'video', units_each: 300 }, { seconds: 10, count: 4 })).toBe(600)
  })

  it('参数不对、模型没开通、额度不够，各有各的错误码', async () => {
    await buildStage('review')
    const code = async (body: Record<string, unknown>) => {
      const r = await call('POST', '/generations', body)
      return [r.status, (r.data as { error: { code: string } }).error.code]
    }
    expect(await code({ kind: 'image', prompt: '' })).toEqual([400, 'bad_params'])
    expect(await code({ kind: 'image', prompt: '一张图', ratio: '2:1' })).toEqual([400, 'bad_params'])
    expect(await code({ kind: 'video', prompt: '一段视频', model: 'video-hd' })).toEqual([400, 'model_unavailable'])
    db().subscription!.ai_used = db().subscription!.ai_units - 10
    expect(await code({ kind: 'image', prompt: '一张图' })).toEqual([402, 'ai_quota_exceeded'])
    expect((await call('GET', '/generations/999999')).status).toBe(404)
  })
})

describe('账号的 AI 授权与活动记录（契约第 28 节）', () => {
  it('账号带默认授权：发布和回复评论默认开，其余关；小红书没有私信', async () => {
    await buildStage('review')
    const [acc] = (await call('GET', '/accounts')).data as Account[]
    expect(acc.platform).toBe('xhs')
    const grants = acc.grants!
    expect(Object.keys(grants).sort()).toEqual(['browse', 'comment', 'favorite', 'follow', 'like', 'publish', 'reply'])
    expect(grants.publish).toMatchObject({ enabled: true, daily: 3, mode: null })
    expect(grants.reply).toMatchObject({ enabled: true, daily: 30, mode: acc.mode })
    expect(grants.reply!.granted_at).toBeTruthy()
    expect(grants.like).toEqual({ enabled: false, daily: 15, mode: null, granted_at: null })
    expect(grants.comment).toMatchObject({ enabled: false, daily: 5, mode: 'review' })
    expect(acc.grant_caps!.browse).toEqual({ max: 90, default: 20 })
    expect(acc.grant_caps!.dm).toBeUndefined()
    expect(acc.routine).toMatchObject({ enabled: false, session_minutes: 10, sessions_per_day: 2 })
  })

  it('平台能力和后端一致：小红书不支持私信，抖音支持；都有浏览、点赞、收藏、关注', async () => {
    await buildStage('built')
    const platforms = (await call('GET', '/platforms')).data as PlatformInfo[]
    const caps = (code: string) => platforms.find((p) => p.code === code)!.capabilities
    expect(caps('xhs')).not.toContain('dm')
    expect(caps('douyin')).toContain('dm')
    for (const code of ['xhs', 'douyin']) expect(caps(code)).toEqual(expect.arrayContaining(['browse', 'like', 'favorite', 'follow']))
  })

  it('总开关、活动记录、浏览会话都能读，活动按时间倒序、能筛选', async () => {
    await buildStage('published')
    const state = (await call('GET', '/automation')).data as AutomationState
    expect(state.paused).toBe(false)
    expect(state.paused_at).toBeNull()
    expect(typeof state.today).toBe('object')

    const all = (await call('GET', '/activities?size=100')).data as { total: number; items: Activity[] }
    expect(all.total).toBeGreaterThan(0)
    expect(all.items.some((a) => a.action === 'publish' && a.state === 'done' && !!a.artifact_id)).toBe(true)
    const times = all.items.map((a) => Date.parse(a.created_at))
    expect(times).toEqual([...times].sort((a, b) => b - a))
    const pending = (await call('GET', '/activities?action=reply&state=pending_review')).data as { items: Activity[] }
    expect(pending.items.length).toBeGreaterThan(0)
    expect(pending.items.every((a) => a.action === 'reply' && a.state === 'pending_review' && !!a.text)).toBe(true)
    expect(((await call('GET', '/activities?account_id=999')).data as { total: number }).total).toBe(0)

    const sessions = (await call('GET', '/activities/sessions')).data as BrowseSession[]
    expect(Array.isArray(sessions)).toBe(true)
  })

  it('登录任务带 stage 和 qr', async () => {
    await buildStage('review')
    const [acc] = (await call('GET', '/accounts')).data as Account[]
    expect((await call('POST', `/accounts/${acc.id}/login`)).status).toBe(200)
    const detail = (await call('GET', `/accounts/${acc.id}`)).data as AccountDetail
    expect(detail.login).toMatchObject({ stage: 'opening', qr: null })
  })
})

describe('演示层的口子', () => {
  it('registerTick：每次请求都按注册顺序调一次，出错不影响接口', async () => {
    await buildStage('built')
    const calls: number[] = []
    let boom = true
    registerTick((d, now) => {
      expect(d).toBe(db())
      calls.push(now)
    })
    registerTick(() => {
      if (boom) throw new Error('测试用的错误')
    })
    const logged = vi.spyOn(console, 'error').mockImplementation(() => {})
    const r = await call('GET', '/team')
    boom = false
    expect(logged).toHaveBeenCalledTimes(1)
    logged.mockRestore()
    expect(r.status).toBe(200)
    expect(calls).toHaveLength(1)
    await call('GET', '/team')
    expect(calls).toHaveLength(2)
  })

  it('旧的本地数据缺新表时补默认值，定义里的 employees 丢掉', () => {
    const { threads: _t, generations: _g, activities: _a, browseSessions: _b, automation: _m, ...old } = emptyDB()
    const definition = { version: 1, stages: [], employees: [{ id: 'role:planner' }] }
    const legacy = {
      ...old,
      workflow: { id: 1, status: 'active', revision: 1, definition, updated_at: '', gift_state: 'done' },
      revisions: [{ revision: 1, summary: '', source: 'system', ops: [], created_at: '', snapshot: { definition: { ...definition }, profile: null } }],
    } as unknown as DemoDB
    const d = migrate(legacy)
    expect(d.threads).toEqual([])
    expect(d.generations).toEqual([])
    expect(d.activities).toEqual([])
    expect(d.browseSessions).toEqual([])
    expect(d.automation).toEqual({ paused: false, paused_at: null })
    expect('employees' in d.workflow!.definition).toBe(false)
    expect('employees' in d.revisions[0].snapshot.definition).toBe(false)
  })
})
