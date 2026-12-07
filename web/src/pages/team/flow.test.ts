/**
 * 岗位里自己加的步骤（契约第 26.2 节）和自己加的员工（第 26.3 节）在演示层的指令：校验、版本、撤销。
 * 放在团队页的目录里，是因为 demo.test.ts 是共用文件，这个任务不能改。
 */

import { beforeEach, describe, expect, it, vi } from 'vitest'

import { timing } from '@/demo/clock'
import '@/demo/handlers'
import { dispatch } from '@/demo/router'
import { buildStage } from '@/demo/seed'
import { createContent } from '@/demo/sim'
import { db, wipeAll } from '@/demo/store'
import { chainOrder, hostRoleOf, orderNodeIds, type CustomNodeDef } from '@/lib/flowNodes'
import { ROLE_ORDER, type Content, type Op, type Revision, type Staff, type StaffDef, type Team, type Workflow } from '@/lib/studio'

import { leftNeighbor, moveOps, placeAfter, positionOf } from './canvas/layout'
import { membersOf, roleCustomSteps, rowPlan, staffOf } from './shared'

timing.scale = 0

async function call(method: string, path: string, body: Record<string, unknown> = {}) {
  const res = await dispatch({ method, url: new URL(`http://demo.local/api/v1${path}`), body, form: null, token: 'demo.test' })
  if (res.kind !== 'json') throw new Error('这里只测普通接口')
  return { status: res.status, data: res.data as unknown }
}

interface OpsResult {
  workflow: Workflow
  team: Team
  revision: Revision | null
  rejected: { op: Op; reason: string }[]
}

async function ops(list: Op[]): Promise<OpsResult> {
  return (await call('POST', '/workflow/ops', { ops: list })).data as OpsResult
}

const ids = (team: Team, owner: string) => team.flows![owner].nodes.map((n) => n.id)
const customIds = (team: Team, owner: string) => team.flows![owner].nodes.filter((n) => !n.system).map((n) => n.id)

beforeEach(() => {
  wipeAll()
})

describe('排顺序（lib/flowNodes.ts）', () => {
  const c = (id: string, after: string): CustomNodeDef => ({ id, name: id, instruction: id, enabled: true, after })

  it('自定义节点紧跟在 after 指向的节点后面；指向同一位的，后放的在前', () => {
    expect(orderNodeIds('creator', [c('a', 'copy')])).toEqual(['brief', 'copy', 'a', 'media', 'quality'])
    expect(orderNodeIds('creator', [c('a', 'copy'), c('b', 'copy')])).toEqual(['brief', 'copy', 'b', 'a', 'media', 'quality'])
    expect(orderNodeIds('creator', [c('a', 'copy'), c('b', 'a')])).toEqual(['brief', 'copy', 'a', 'b', 'media', 'quality'])
    // 指向不存在的节点：排到最后
    expect(orderNodeIds('creator', [c('a', 'nowhere')])).toEqual(['brief', 'copy', 'media', 'quality', 'a'])
  })

  it('员工没有系统节点：after 为空串的排第一', () => {
    expect(orderNodeIds('s_ab12', [c('a', ''), c('b', 'a')])).toEqual(['a', 'b'])
    expect(orderNodeIds('s_ab12', [])).toEqual([])
  })

  it('链条：员工紧跟在 after 指向的那一位后面，要求交给前面最近的固定岗位', () => {
    const s = (id: string, after: string): StaffDef => ({ id, name: id, duty: '', enabled: true, after })
    const staff = [s('s_1', 'creator'), s('s_2', 's_1'), s('s_3', 'publisher')]
    expect(chainOrder(staff).map((m) => m.id)).toEqual(['planner', 'creator', 's_1', 's_2', 'reviewer', 'publisher', 's_3', 'engager'])
    expect(chainOrder(undefined).map((m) => m.id)).toEqual(ROLE_ORDER)
    expect(hostRoleOf('s_2', staff)).toBe('creator')
    expect(hostRoleOf('s_3', staff)).toBe('publisher')
  })
})

describe('画布上挪位置（canvas/layout.ts）', () => {
  it('placeAfter：把一个节点放到另一个后面，其余顺序不变', () => {
    expect(placeAfter(['brief', 'copy', 'a', 'media', 'quality'], 'a', 'media')).toEqual(['brief', 'copy', 'media', 'a', 'quality'])
    expect(placeAfter(['a', 'b', 'c'], 'c', '')).toEqual(['c', 'a', 'b'])
    // 放回原位、放到自己后面：不变
    expect(placeAfter(['brief', 'copy', 'a'], 'a', 'copy')).toEqual(['brief', 'copy', 'a'])
    expect(placeAfter(['brief', 'copy', 'a'], 'a', 'a')).toEqual(['brief', 'copy', 'a'])
  })

  it('leftNeighbor：按落点找左边最近的那一位；拖到第一个之前是空串', () => {
    const order = ['brief', 'copy', 'a', 'media', 'quality']
    const x = (i: number) => positionOf(i).x
    // a 原来在第 3 个位置；往右拖过「生成或选择素材」的左边
    expect(leftNeighbor(order, 'a', x(3) + 10)).toBe('media')
    // 只挪了一点，左边最近的还是「写文案」
    expect(leftNeighbor(order, 'a', x(2) + 30)).toBe('copy')
    expect(leftNeighbor(order, 'a', x(1) - 10)).toBe('brief')
    // 拖到第一个节点左边：没有左邻居（岗位的画布会把它弹回原位）
    expect(leftNeighbor(order, 'a', x(0) - 40)).toBe('')
    expect(leftNeighbor(order, 'a', x(4) + 500)).toBe('quality')
  })

  it('moveOps：从左到右，每个自定义节点接到它前面那一位；已经对的不发指令', () => {
    const after = { a: 'copy', b: 'a' }
    // a、b 对调：先把 b 接到 copy，再把 a 接到 b，中间不会成环
    expect(moveOps('creator', ['brief', 'copy', 'b', 'a', 'media', 'quality'], after, new Set(['brief', 'copy', 'media', 'quality']))).toEqual([
      { op: 'set', path: 'flow.creator.node.b.after', value: 'copy' },
      { op: 'set', path: 'flow.creator.node.a.after', value: 'b' },
    ])
    expect(moveOps('creator', ['brief', 'copy', 'a', 'b', 'media', 'quality'], after, new Set(['brief', 'copy', 'media', 'quality']))).toEqual([])
    // 还没保存的新节点（不在 after 表里）被跳过，它后面的接到它前面那一位
    expect(moveOps('creator', ['brief', 'copy', 'new', 'a', 'b', 'media', 'quality'], after, new Set(['brief', 'copy', 'media', 'quality']))).toEqual([])
  })
})

describe('团队页卡片怎么分排（shared.ts 的 rowPlan）', () => {
  it('5 位一排五张；6 到 11 位分成尽量平均的几排，没有「一排满、下一排只剩一两张」', () => {
    expect(rowPlan(5, 5)).toEqual([5])
    expect(rowPlan(6, 5)).toEqual([3, 3])
    expect(rowPlan(7, 5)).toEqual([4, 3])
    expect(rowPlan(8, 5)).toEqual([4, 4])
    expect(rowPlan(9, 5)).toEqual([5, 4])
    expect(rowPlan(10, 5)).toEqual([5, 5])
    expect(rowPlan(11, 5)).toEqual([4, 4, 3])
    // 每一排和最多的那一排最多差一张；窄一点的屏幕（每排最多 3、4 张）也一样
    for (const max of [3, 4, 5]) {
      for (let n = 5; n <= 11; n++) {
        const plan = rowPlan(n, max)
        expect(plan.reduce((a, b) => a + b, 0)).toBe(n)
        expect(Math.max(...plan)).toBeLessThanOrEqual(max)
        expect(Math.max(...plan) - Math.min(...plan)).toBeLessThanOrEqual(1)
      }
    }
    expect(rowPlan(0, 5)).toEqual([])
  })
})

describe('岗位里自己加的步骤（契约第 26.2 节）', () => {
  it('加一步、改名、改要求、关掉、挪位置、删除，每次都进版本，能撤销', async () => {
    await buildStage('built')
    const before = (await call('GET', '/workflow')).data as Workflow

    const added = await ops([{ op: 'add', path: 'flow.creator.custom', value: { name: '加上门店地址', instruction: '正文最后一行写上门店地址和营业时间', after: 'copy' } }])
    expect(added.rejected).toEqual([])
    expect(added.revision?.summary).toBe('给创作加了一步「加上门店地址」')
    expect(added.workflow.revision).toBe(before.revision + 1)
    const [id] = customIds(added.team, 'creator')
    expect(id).toMatch(/^c_[a-z0-9]{4}$/)
    expect(ids(added.team, 'creator')).toEqual(['brief', 'copy', id, 'media', 'quality'])
    expect(added.team.flows!.creator.nodes[2]).toMatchObject({ type: 'custom', system: false, enabled: true, name: '加上门店地址', instruction: '正文最后一行写上门店地址和营业时间', state: 'idle' })

    const edited = await ops([
      { op: 'set', path: `flow.creator.node.${id}.name`, value: '写上地址' },
      { op: 'set', path: `flow.creator.node.${id}.instruction`, value: '正文最后写上地址' },
      { op: 'set', path: `flow.creator.node.${id}.enabled`, value: false },
      { op: 'set', path: `flow.creator.node.${id}.after`, value: 'media' },
    ])
    expect(edited.rejected).toEqual([])
    expect(ids(edited.team, 'creator')).toEqual(['brief', 'copy', 'media', id, 'quality'])
    expect(edited.team.flows!.creator.nodes[3]).toMatchObject({ name: '写上地址', instruction: '正文最后写上地址', enabled: false, state: 'off' })

    // 撤销：回到刚加上的样子
    const undone = (await call('POST', '/workflow/undo')).data as { team: Team }
    expect(ids(undone.team, 'creator')).toEqual(['brief', 'copy', id, 'media', 'quality'])
    expect(undone.team.flows!.creator.nodes[2]).toMatchObject({ name: '加上门店地址', enabled: true })

    const removed = await ops([{ op: 'remove', path: 'flow.creator.custom', value: id }])
    expect(removed.revision?.summary).toBe('删掉了创作的「加上门店地址」')
    expect(customIds(removed.team, 'creator')).toEqual([])
    expect(removed.workflow.definition.flows?.creator).toBeUndefined()
  })

  it('同一个位置连着加两步，后加的紧跟锚点；删掉中间的，后面的接到前面', async () => {
    await buildStage('built')
    const a = customIds((await ops([{ op: 'add', path: 'flow.planner.custom', value: { name: '甲', instruction: '甲', after: 'topics' } }])).team, 'planner')[0]
    const second = await ops([{ op: 'add', path: 'flow.planner.custom', value: { name: '乙', instruction: '乙', after: 'topics' } }])
    const b = customIds(second.team, 'planner').find((x) => x !== a)!
    expect(ids(second.team, 'planner')).toEqual(['brief', 'research', 'topics', b, a, 'quality'])
    const third = await ops([{ op: 'add', path: 'flow.planner.custom', value: { name: '丙', instruction: '丙', after: b } }])
    const c = customIds(third.team, 'planner').find((x) => x !== a && x !== b)!
    expect(ids(third.team, 'planner')).toEqual(['brief', 'research', 'topics', b, c, a, 'quality'])
    const removed = await ops([{ op: 'remove', path: 'flow.planner.custom', value: b }])
    expect(ids(removed.team, 'planner')).toEqual(['brief', 'research', 'topics', c, a, 'quality'])
  })

  it('不合法的指令逐条拒绝并说明原因，合法的照常应用', async () => {
    await buildStage('built')
    const first = await ops([{ op: 'add', path: 'flow.creator.custom', value: { name: '甲', instruction: '甲', after: 'copy' } }])
    const a = customIds(first.team, 'creator')[0]
    const second = await ops([{ op: 'add', path: 'flow.creator.custom', value: { name: '乙', instruction: '乙', after: a } }])
    const b = customIds(second.team, 'creator').find((x) => x !== a)!

    const r = await ops([
      { op: 'add', path: 'flow.creator.custom', value: { name: '', instruction: '有要求', after: 'copy' } },
      { op: 'add', path: 'flow.creator.custom', value: { name: '这个名称实在是太长了已经超过二十个字的上限了', instruction: '有要求', after: 'copy' } },
      { op: 'add', path: 'flow.creator.custom', value: { name: '没要求', instruction: '', after: 'copy' } },
      { op: 'add', path: 'flow.creator.custom', value: { name: '太长', instruction: '字'.repeat(301), after: 'copy' } },
      { op: 'add', path: 'flow.creator.custom', value: { name: '带联系方式', instruction: '结尾写上加微信 13957126021', after: 'copy' } },
      { op: 'add', path: 'flow.creator.custom', value: { name: '位置不对', instruction: '有要求', after: 'nowhere' } },
      { op: 'add', path: 'flow.creator.custom', value: { name: '排第一', instruction: '有要求', after: '' } },
      { op: 'remove', path: 'flow.creator.custom', value: 'copy' },
      { op: 'remove', path: 'flow.creator.custom', value: 'c_none' },
      { op: 'set', path: 'flow.creator.node.copy.name', value: '改名' },
      { op: 'set', path: 'flow.creator.node.copy.enabled', value: false },
      { op: 'set', path: `flow.creator.node.${a}.enabled`, value: 'yes' },
      { op: 'set', path: `flow.creator.node.${a}.after`, value: a },
      { op: 'set', path: `flow.creator.node.${a}.after`, value: b },
      { op: 'set', path: `flow.creator.node.${a}.after`, value: 'check' },
      { op: 'set', path: 'flow.nobody.custom', value: 1 },
      { op: 'add', path: 'flow.s_none.custom', value: { name: '甲', instruction: '甲', after: '' } },
      { op: 'set', path: 'employee.role:planner.enabled', value: false },
      { op: 'set', path: 'publish.per_day', value: 2 },
    ])
    expect(r.rejected.map((x) => x.reason)).toEqual([
      '名称要写 1–20 个字',
      '名称要写 1–20 个字',
      '要求要写 1–300 个字',
      '要求要写 1–300 个字',
      '这句要求没通过文本检查：不能带联系方式',
      '要排在它后面的那一步不存在',
      '要排在它后面的那一步不存在',
      '系统步骤不能删除',
      '没有这一步',
      '系统步骤不能改名、改要求或挪位置',
      '系统步骤的开关不在这里改',
      '只能打开或关闭',
      '不能排在自己后面',
      '不能排到原本排在它后面的步骤后面',
      '要排在它后面的那一步不存在',
      '修改路径不对',
      '没有这个员工',
      '这个配置项已经停用',
    ])
    // 只有最后一条合法，照常应用并生成版本
    expect(r.revision?.summary).toBe('每天发 2 条')
    expect(ids(r.team, 'creator')).toEqual(['brief', 'copy', a, b, 'media', 'quality'])
  })

  it('每个岗位最多 8 步', async () => {
    await buildStage('built')
    const add = (n: number): Op => ({ op: 'add', path: 'flow.engager.custom', value: { name: `第 ${n} 步`, instruction: '有要求', after: 'draft' } })
    const r = await ops(Array.from({ length: 9 }, (_, i) => add(i + 1)))
    expect(customIds(r.team, 'engager')).toHaveLength(8)
    expect(r.rejected.map((x) => x.reason)).toEqual(['获客最多加 8 步，已经加满了'])
  })

  it('系统节点的开关走它绑定的字段：先让我确认、找客户', async () => {
    await buildStage('built')
    const r = await ops([
      { op: 'set', path: 'review.mode', value: 'auto' },
      { op: 'set', path: 'engage.enabled', value: true },
    ])
    expect(r.team.flows!.reviewer.nodes.find((n) => n.id === 'approval')).toMatchObject({ enabled: false, state: 'off' })
    expect(r.team.flows!.engager.nodes.find((n) => n.id === 'scan')?.enabled).toBe(true)
  })
})

describe('自己加的员工（契约第 26.3 节）', () => {
  it('加一个员工、给它加两步、改名、挪位置、停用、撤掉、撤销', async () => {
    await buildStage('built')
    expect(((await call('GET', '/team')).data as Team).staff).toEqual([])

    const added = await ops([{ op: 'add', path: 'staff', value: { name: '加上门店地址', duty: '正文最后写上地址和营业时间', after: 'creator' } }])
    expect(added.revision?.summary).toBe('加了员工「加上门店地址」，接在创作后面')
    const one = added.team.staff![0]
    expect(one.id).toMatch(/^s_[a-z0-9]{4}$/)
    expect(one).toMatchObject({ name: '加上门店地址', duty: '正文最后写上地址和营业时间', enabled: true, after: 'creator', state: 'idle', status_line: '接在创作后面，还没有要求' })
    expect(added.team.flows![one.id]).toEqual({ role: one.id, nodes: [] })
    expect(added.workflow.definition.staff).toEqual([{ id: one.id, name: '加上门店地址', duty: '正文最后写上地址和营业时间', enabled: true, after: 'creator' }])

    // 它没有系统节点：第一步排在「空」后面，第二步排在第一步后面
    const step1 = await ops([{ op: 'add', path: `flow.${one.id}.custom`, value: { name: '写地址', instruction: '最后一行写上门店地址', after: '' } }])
    expect(step1.revision?.summary).toBe('给员工「加上门店地址」加了一步「写地址」')
    const n1 = ids(step1.team, one.id)[0]
    const step2 = await ops([{ op: 'add', path: `flow.${one.id}.custom`, value: { name: '写营业时间', instruction: '地址后面写上营业时间', after: n1 } }])
    const n2 = ids(step2.team, one.id)[1]
    expect(ids(step2.team, one.id)).toEqual([n1, n2])
    expect(step2.team.staff![0].status_line).toBe('接在创作后面，2 条要求在生效')
    // 把第二步挪到最前面
    const moved = await ops([{ op: 'set', path: `flow.${one.id}.node.${n2}.after`, value: '' }, { op: 'set', path: `flow.${one.id}.node.${n1}.after`, value: n2 }])
    expect(moved.rejected).toEqual([])
    expect(ids(moved.team, one.id)).toEqual([n2, n1])

    const renamed = await ops([
      { op: 'set', path: `staff.${one.id}.name`, value: '地址小助手' },
      { op: 'set', path: `staff.${one.id}.duty`, value: '' },
      { op: 'set', path: `staff.${one.id}.after`, value: 'publisher' },
    ])
    expect(renamed.rejected).toEqual([])
    expect(renamed.team.staff![0]).toMatchObject({ name: '地址小助手', duty: '', after: 'publisher', status_line: '接在发布后面，2 条要求只做备注' })
    expect(Object.keys(renamed.team.flows!)).toEqual(['planner', 'creator', 'reviewer', 'publisher', one.id, 'engager'])

    const off = await ops([{ op: 'set', path: `staff.${one.id}.enabled`, value: false }])
    expect(off.team.staff![0]).toMatchObject({ enabled: false, state: 'off', status_line: '已停用，接在发布后面' })
    expect(off.team.flows![one.id].nodes.every((n) => n.state === 'off' && n.enabled)).toBe(true)

    const removed = await ops([{ op: 'remove', path: 'staff', value: one.id }])
    expect(removed.revision?.summary).toBe('撤掉了员工「地址小助手」和它的 2 步要求')
    expect(removed.team.staff).toEqual([])
    expect(removed.team.flows![one.id]).toBeUndefined()
    expect(removed.workflow.definition.staff).toBeUndefined()
    expect(removed.workflow.definition.flows?.[one.id]).toBeUndefined()

    // 撤销：员工和它的两步都回来
    const undone = (await call('POST', '/workflow/undo')).data as { team: Team }
    expect(undone.team.staff![0]).toMatchObject({ id: one.id, name: '地址小助手', enabled: false })
    expect(ids(undone.team, one.id)).toEqual([n2, n1])
  })

  it('最多 6 个；撤掉中间的，后面的改接到它原来接的那一位', async () => {
    await buildStage('built')
    const add = (name: string, after: string): Op => ({ op: 'add', path: 'staff', value: { name, duty: '', after } })
    const first = (await ops([add('甲', 'planner')])).team.staff![0]
    const second = (await ops([add('乙', first.id)])).team.staff!.find((s) => s.name === '乙')!
    const full = await ops([add('丙', 'creator'), add('丁', 'creator'), add('戊', 'engager'), add('己', 'engager'), add('庚', 'engager')])
    expect(full.team.staff!.map((s) => s.name)).toEqual(['甲', '乙', '丁', '丙', '己', '戊'])
    expect(full.rejected.map((x) => x.reason)).toEqual(['最多加 6 个员工，已经加满了'])

    // 团队页排链条用的 membersOf：和接口给的顺序（flows 的键）一致，接在同一位后面的不会排反
    expect(membersOf(full.team.roles, full.team.staff!).map((m) => m.id)).toEqual(Object.keys(full.team.flows!))
    expect(membersOf(full.team.roles, staffOf(undefined, full.workflow)).map((m) => m.id)).toEqual(Object.keys(full.team.flows!))

    const removed = await ops([{ op: 'remove', path: 'staff', value: first.id }])
    const after = removed.team.staff!
    expect(after.map((s) => s.name)).toEqual(['乙', '丁', '丙', '己', '戊'])
    expect(after.find((s) => s.id === second.id)?.after).toBe('planner')
  })

  it('加员工时带上第一条要求（first）：一条指令、一个版本，撤销一次员工和要求一起撤掉', async () => {
    await buildStage('built')
    const before = ((await call('GET', '/workflow/revisions')).data as { total: number }).total
    const added = await ops([
      { op: 'add', path: 'staff', value: { name: '错别字检查', duty: '写好的文案再过一遍', after: 'creator', first: { name: '错别字检查', instruction: '通读一遍正文，把错别字改掉。' } } },
    ])
    expect(added.rejected).toEqual([])
    expect(added.revision?.summary).toBe('加了员工「错别字检查」，接在创作后面，带一条要求「错别字检查」')
    expect(added.revision?.ops).toHaveLength(1)
    // 改动记录里只多了一条
    expect(((await call('GET', '/workflow/revisions')).data as { total: number }).total).toBe(before + 1)
    const one = added.team.staff![0]
    expect(one).toMatchObject({ name: '错别字检查', after: 'creator', status_line: '接在创作后面，1 条要求在生效' })
    const nodes = added.team.flows![one.id].nodes
    expect(nodes).toHaveLength(1)
    expect(nodes[0]).toMatchObject({ name: '错别字检查', instruction: '通读一遍正文，把错别字改掉。', enabled: true, system: false })
    expect(nodes[0].id).toMatch(/^c_[a-z0-9]{4}$/)
    expect(added.workflow.definition.flows?.[one.id]?.custom[0].after).toBe('')

    // 撤销一次：员工和它的要求都没了
    const undone = (await call('POST', '/workflow/undo')).data as { team: Team; workflow: Workflow }
    expect(undone.team.staff).toEqual([])
    expect(undone.team.flows![one.id]).toBeUndefined()
    expect(undone.workflow.definition.flows?.[one.id]).toBeUndefined()
  })

  it('first 不合格时整条指令不生效，不会留下一个没有要求的员工；不带 first 和原来一样', async () => {
    await buildStage('built')
    const bad = await ops([
      { op: 'add', path: 'staff', value: { name: '甲', duty: '', after: 'creator', first: { name: '甲', instruction: '' } } },
      { op: 'add', path: 'staff', value: { name: '乙', duty: '', after: 'creator', first: { name: '', instruction: '有要求' } } },
      { op: 'add', path: 'staff', value: { name: '丙', duty: '', after: 'creator', first: { name: '丙', instruction: '字'.repeat(301) } } },
      { op: 'add', path: 'staff', value: { name: '丁', duty: '', after: 'creator', first: '检查错别字' } },
    ])
    expect(bad.revision).toBeNull()
    expect(bad.rejected.map((x) => x.reason)).toEqual(['要求要写 1–300 个字', '第一条要求的名称要写 1–20 个字', '要求要写 1–300 个字', '第一条要求要写清楚名称和内容'])
    expect(bad.team.staff).toEqual([])

    const plain = await ops([{ op: 'add', path: 'staff', value: { name: '戊', duty: '', after: 'creator', first: null } }])
    expect(plain.revision?.summary).toBe('加了员工「戊」，接在创作后面')
    expect(plain.team.flows![plain.team.staff![0].id].nodes).toEqual([])
  })

  it('不合法的指令逐条拒绝', async () => {
    await buildStage('built')
    const a = (await ops([{ op: 'add', path: 'staff', value: { name: '甲', duty: '', after: 'creator' } }])).team.staff![0]
    const b = (await ops([{ op: 'add', path: 'staff', value: { name: '乙', duty: '', after: a.id } }])).team.staff!.find((s: Staff) => s.name === '乙')!
    const r = await ops([
      { op: 'add', path: 'staff', value: { name: '', duty: '', after: 'creator' } },
      { op: 'add', path: 'staff', value: { name: '这个名字超过了十二个字的上限', duty: '', after: 'creator' } },
      { op: 'add', path: 'staff', value: { name: '职责太长', duty: '字'.repeat(101), after: 'creator' } },
      { op: 'add', path: 'staff', value: { name: '没地方接', duty: '', after: 's_none' } },
      { op: 'remove', path: 'staff', value: 'planner' },
      { op: 'remove', path: 'staff', value: 's_none' },
      { op: 'set', path: 'staff.creator.enabled', value: false },
      { op: 'set', path: `staff.${a.id}.enabled`, value: 1 },
      { op: 'set', path: `staff.${a.id}.after`, value: a.id },
      { op: 'set', path: `staff.${a.id}.after`, value: b.id },
      { op: 'set', path: `staff.${a.id}.salary`, value: 1 },
      { op: 'set', path: 'staff', value: [] },
    ])
    expect(r.revision).toBeNull()
    expect(r.rejected.map((x) => x.reason)).toEqual([
      '名字要写 1–12 个字',
      '名字要写 1–12 个字',
      '职责最多写 100 个字',
      '要接在它后面的那一位不存在',
      '固定岗位不能撤掉',
      '没有这个员工',
      '固定岗位不能这样改',
      '只能启用或停用',
      '不能接在自己后面',
      '不能接到原本排在它后面的员工后面',
      '修改路径不对',
      '员工只能添加或撤掉',
    ])
  })

  it('已接账号的阶段有一个示例员工，带一条要求，排在创作后面', async () => {
    await buildStage('review')
    const team = (await call('GET', '/team')).data as Team
    expect(team.staff).toHaveLength(1)
    expect(team.staff![0]).toMatchObject({ id: 's_demo', name: '错别字检查', after: 'creator', enabled: true, status_line: '接在创作后面，1 条要求在生效' })
    expect(Object.keys(team.flows!)).toEqual(['planner', 'creator', 's_demo', 'reviewer', 'publisher', 'engager'])
    expect(team.flows!.s_demo.nodes).toHaveLength(1)
    expect(team.flows!.s_demo.nodes[0]).toMatchObject({ id: 'c_demo2', type: 'custom', system: false, enabled: true })
    // 示例是写进最新版本快照的：改一次再撤销，它们还在
    await ops([{ op: 'set', path: 'publish.per_day', value: 2 }])
    const undone = (await call('POST', '/workflow/undo')).data as { team: Team }
    expect(undone.team.staff).toHaveLength(1)
    expect(undone.team.flows!.creator.nodes.some((n) => n.id === 'c_demo1')).toBe(true)
  })
})

describe('要求在内容的制作记录里留痕', () => {
  it('新做的内容：写文案之后多一步「按你的要求」，原文存在 extra.flow_notes', async () => {
    await buildStage('review')
    await ops([{ op: 'add', path: 'flow.reviewer.custom', value: { name: '看价格', instruction: '提到价格的地方再核对一遍', after: 'check' } }])
    const d = db()
    const c = createContent(d, { format: 'image_text', topic: '周末限定肉桂卷', origin: 'manual' })
    await call('GET', '/team')
    const rec = d.contents.find((x) => x.id === c.id)!
    const labels = (rec.gen?.steps ?? []).map((s) => s.label)
    expect(labels).toEqual(['写文案', '按你的要求：标题不用感叹号', '按你的要求：检查错别字', '配图', '做封面', '按你的要求检查：看价格'])
    expect(rec.progress.map((p) => p.label)).toEqual(labels)
    expect((rec.extra?.flow_notes as { text: string }[]).map((n) => n.text)).toEqual([
      '按你的要求：标题里不要用感叹号，语气平实一点。',
      '按你的要求：通读一遍正文，把错别字、重复的字和多余的标点改掉。',
      '按你的要求检查：提到价格的地方再核对一遍',
    ])
    // 接口输出里带上要求的名称和原文（Content.flow_notes），role 是岗位 key 或员工 id
    const out = (await call('GET', `/contents/${c.id}`)).data as Content
    expect(out.flow_notes).toEqual([
      { role: 'creator', name: '标题不用感叹号', instruction: '标题里不要用感叹号，语气平实一点。' },
      { role: 's_demo', name: '检查错别字', instruction: '通读一遍正文，把错别字、重复的字和多余的标点改掉。' },
      { role: 'reviewer', name: '看价格', instruction: '提到价格的地方再核对一遍' },
    ])
    // 列表接口也带；开始制作之后再改要求，这条内容记的还是当时的
    await ops([{ op: 'set', path: 'flow.creator.node.c_demo1.instruction', value: '标题里可以用感叹号了' }])
    const listed = ((await call('GET', '/contents?size=50')).data as { items: Content[] }).items.find((x) => x.id === c.id)!
    expect(listed.flow_notes?.[0].instruction).toBe('标题里不要用感叹号，语气平实一点。')
    // 同一轮制作只记一次
    await call('GET', '/team')
    expect(d.contents.find((x) => x.id === c.id)!.gen?.steps).toHaveLength(6)
    // 画布上那一步写着用在了几条内容上
    const team = (await call('GET', '/team')).data as Team
    expect(team.flows!.creator.nodes.find((n) => n.id === 'c_demo1')?.state_line).toMatch(/^(已经用在 \d+ 条内容上|正在用在《.+》上)$/)
  })

  it('两次请求之间就做完的内容（页面在后台、很久没有请求）也记得上要求', async () => {
    await buildStage('review')
    const d = db()
    vi.useFakeTimers({ toFake: ['Date'] })
    try {
      const c = createContent(d, { format: 'image_text', topic: '周末限定肉桂卷', origin: 'manual' })
      // 一分钟里一个请求都没有：原来的三步在时间上早就做完了
      vi.setSystemTime(Date.now() + 60_000)
      const first = (await call('GET', `/contents/${c.id}`)).data as Content
      expect(first.flow_notes?.map((n) => n.name)).toEqual(['标题不用感叹号', '检查错别字'])
      // 要求插在写文案后面，不是排到最后
      expect(first.progress.map((p) => p.label)).toEqual(['写文案', '按你的要求：标题不用感叹号', '按你的要求：检查错别字', '配图', '做封面'])
      vi.setSystemTime(Date.now() + 60_000)
      const done = (await call('GET', `/contents/${c.id}`)).data as Content
      expect(done.status).toBe('draft')
      expect(done.progress.every((p) => p.state === 'done')).toBe(true)
      expect(done.flow_notes).toHaveLength(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('停用的员工、关掉的步骤不记', async () => {
    await buildStage('review')
    await ops([
      { op: 'set', path: 'staff.s_demo.enabled', value: false },
      { op: 'set', path: 'flow.creator.node.c_demo1.enabled', value: false },
    ])
    const d = db()
    const c = createContent(d, { format: 'image_text', topic: '周末限定肉桂卷', origin: 'manual' })
    await call('GET', '/team')
    const rec = d.contents.find((x) => x.id === c.id)!
    expect((rec.gen?.steps ?? []).map((s) => s.label)).toEqual(['写文案', '配图', '做封面'])
    expect(rec.extra?.flow_notes).toEqual([])
    // 没有生效的要求时，接口输出里不带 flow_notes 这个字段
    const out = (await call('GET', `/contents/${c.id}`)).data as Content
    expect('flow_notes' in out).toBe(false)
  })

  it('岗位卡片上「N 条要求在生效」用的数：只算挂在这个岗位自己名下、开着的', async () => {
    await buildStage('review')
    const r = await ops([
      { op: 'add', path: 'flow.planner.custom', value: { name: '多出问答题', instruction: '每周至少一个客人常问的问题', after: 'research' } },
      { op: 'add', path: 'flow.engager.custom', value: { name: '先问需求', instruction: '回复里先问一句对方想要什么', after: 'draft' } },
      { op: 'add', path: 'flow.engager.custom', value: { name: '不报价', instruction: '回复里不写具体价格', after: 'draft' } },
    ])
    const off = r.team.flows!.engager.nodes.find((n) => n.name === '不报价')!
    const after = await ops([{ op: 'set', path: `flow.engager.node.${off.id}.enabled`, value: false }])
    expect(roleCustomSteps('planner', after.team, after.workflow)).toEqual({ total: 1, active: 1 })
    expect(roleCustomSteps('engager', after.team, after.workflow)).toEqual({ total: 2, active: 1 })
    // 创作只算自己的那一条，接在它后面的员工的要求不算在它头上
    expect(roleCustomSteps('creator', after.team, after.workflow)).toEqual({ total: 1, active: 1 })
    expect(roleCustomSteps('publisher', after.team, after.workflow)).toEqual({ total: 0, active: 0 })
    // 接口里还没有 flows 时，从团队干法里读，结果一样
    expect(roleCustomSteps('engager', undefined, after.workflow)).toEqual({ total: 2, active: 1 })
  })
})
