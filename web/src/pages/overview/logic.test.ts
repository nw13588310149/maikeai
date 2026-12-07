import { describe, expect, it } from 'vitest'

import type { Checklist, ChecklistStep, Role, RoleKey, Staff, Team } from '@/lib/studio'
import type { Account, Runner } from '@/lib/types'

import { buildChain, columnsFor, greetingWord, pickTodo, quotaOf, summarizeHealth } from './logic'

const NAMES: Record<RoleKey, string> = { planner: '策划', creator: '创作', reviewer: '你来拍板', publisher: '发布', engager: '获客' }

function role(key: RoleKey, patch: Partial<Role> = {}): Role {
  return { key, name: NAMES[key], state: 'idle', status_line: '手上的活做完了', today: [], next: null, blocker: null, config: {}, ...patch }
}

function team(patch: Partial<Team> = {}, roles: Partial<Record<RoleKey, Partial<Role>>> = {}): Team {
  const keys: RoleKey[] = ['planner', 'creator', 'reviewer', 'publisher', 'engager']
  return { workflow_status: 'active', revision: 1, roles: keys.map((k) => role(k, roles[k])), ...patch }
}

function checklist(doneKeys: ChecklistStep['key'][]): Checklist {
  const all: [ChecklistStep['key'], string, string][] = [
    ['profile', '看定位', '/team'],
    ['team', '看团队', '/team'],
    ['account', '去连接', '/accounts?connect=1'],
    ['approve', '去看看', '/content?stage=review'],
    ['publish', '看排期', '/content?view=calendar'],
  ]
  const steps = all.map(([key, cta_label, cta_path]) => ({ key, label: key, done: doneKeys.includes(key), cta_label, cta_path }))
  return { steps, done: doneKeys.length, total: steps.length, first_published: null }
}

const counts = (patch: Partial<Record<'producing' | 'review' | 'scheduled' | 'published' | 'problem', number>> = {}) => ({
  producing: 0,
  review: 0,
  scheduled: 0,
  published: 0,
  problem: 0,
  ...patch,
})

describe('greetingWord', () => {
  it('按北京时间的钟点', () => {
    expect(greetingWord(new Date('2026-12-03T00:30:00Z'))).toBe('早上好')
    expect(greetingWord(new Date('2026-12-03T04:30:00Z'))).toBe('中午好')
    expect(greetingWord(new Date('2026-12-03T13:18:00Z'))).toBe('晚上好')
    expect(greetingWord(new Date('2026-12-03T19:00:00Z'))).toBe('夜深了')
  })
})

describe('pickTodo', () => {
  it('套餐到期排在最前面', () => {
    const todo = pickTodo({ expired: true, counts: counts({ review: 3 }), team: team() })
    expect(todo.kind).toBe('expired')
    expect(todo.cta?.to).toBe('/plan')
  })

  it('没接账号时先接账号，再说拍板', () => {
    const todo = pickTodo({ checklist: checklist(['profile', 'team']), counts: counts({ review: 3 }), team: team() })
    expect(todo.kind).toBe('account')
    expect(todo.cta).toEqual({ label: '去连接', to: '/accounts?connect=1' })
  })

  it('接过账号但现在用不了：说清是哪个账号怎么了，去账号页', () => {
    const acc = (id: number, state: Account['state']) => ({ id, platform: 'xhs', state, nickname: `号${id}`, label: null }) as Account
    const base = { checklist: checklist(['profile', 'team']), counts: counts({ review: 3 }), team: team() }
    const relogin = pickTodo({ ...base, accounts: [acc(1, 'paused'), acc(2, 'need_login')] })
    expect(relogin).toMatchObject({ kind: 'account', turn: true, title: '「号2」要重新登录', cta: { label: '去账号页', to: '/accounts' } })
    expect(relogin.note).toBe('重新扫码登录小红书之后，你通过的内容才会接着发出去。')
    expect(pickTodo({ ...base, accounts: [acc(1, 'paused')] }).title).toBe('「号1」被你暂停了')
    // 账号没有昵称也没有备注名时用平台名
    expect(pickTodo({ ...base, accounts: [{ ...acc(3, 'risk_paused'), nickname: null }] }).title).toBe('小红书账号被平台暂停了')
    // 一个账号都没有（或只剩已移除的）还是「去接账号」
    expect(pickTodo({ ...base, accounts: [acc(1, 'removed')] }).cta).toEqual({ label: '去连接', to: '/accounts?connect=1' })
  })

  it('有内容等拍板', () => {
    const todo = pickTodo({ checklist: checklist(['profile', 'team', 'account']), counts: counts({ review: 3, problem: 1 }), replies: 5, team: team() })
    expect(todo.kind).toBe('approve')
    expect(todo.turn).toBe(true)
    expect(todo.title).toBe('有 3 条内容等你拍板')
  })

  it('没有待拍板的，依次是没发出去的、待确认的回复、岗位缺条件', () => {
    expect(pickTodo({ counts: counts({ problem: 2 }), replies: 5, team: team() }).kind).toBe('problem')
    expect(pickTodo({ counts: counts(), replies: 5, team: team() }).kind).toBe('replies')
    const blocked = pickTodo({
      counts: counts(),
      team: team({}, { publisher: { state: 'blocked', blocker: { text: '还没有连接发布账号', cta_label: '去连接', cta_path: '/accounts?connect=1' } } }),
    })
    expect(blocked.kind).toBe('blocked')
    expect(blocked.title).toBe('还没有连接发布账号')
    expect(blocked.note).toBe('发布在等这个条件。')
  })

  it('清单下一步是确认内容、但还没有做好的内容时，不硬说轮到你', () => {
    const todo = pickTodo({
      checklist: checklist(['profile', 'team', 'account']),
      counts: counts({ producing: 1 }),
      team: team({}, { creator: { state: 'working', status_line: '正在做 1 条内容' } }),
    })
    expect(todo.kind).toBe('calm')
    expect(todo.turn).toBe(false)
    expect(todo.cta).toBeUndefined()
    expect(todo.note).toBe('创作：正在做 1 条内容。')
  })

  it('团队暂停、什么事都没有', () => {
    expect(pickTodo({ counts: counts(), team: team({ workflow_status: 'paused' }) }).kind).toBe('paused')
    const calm = pickTodo({ counts: counts(), team: team() })
    expect(calm.kind).toBe('calm')
    expect(calm.title).toBe('今天不用你操心')
  })
})

describe('buildChain', () => {
  const staff = (id: string, after: string, patch: Partial<Staff> = {}): Staff => ({ id, name: id, duty: '', enabled: true, after, state: 'idle', status_line: '', ...patch })

  it('没有 staff 字段（旧后端）就是五个岗位', () => {
    expect(buildChain(team()).map((m) => m.id)).toEqual(['planner', 'creator', 'reviewer', 'publisher', 'engager'])
    expect(buildChain(undefined)).toEqual([])
  })

  it('员工跟在 after 指向的那一位后面，after 可以是另一个员工', () => {
    const t = team({ staff: [staff('s_a', 'creator'), staff('s_b', 's_a'), staff('s_c', 'publisher')] })
    expect(buildChain(t).map((m) => m.id)).toEqual(['planner', 'creator', 's_a', 's_b', 'reviewer', 'publisher', 's_c', 'engager'])
  })

  it('岗位顺序乱了也按固定先后排；after 指不到人或成环的员工排在最后，不丢', () => {
    const t = team({ staff: [staff('s_x', 's_gone'), staff('s_p', 's_q'), staff('s_q', 's_p'), staff('s_ok', 'planner')] })
    t.roles.reverse()
    expect(buildChain(t).map((m) => m.id)).toEqual(['planner', 's_ok', 'creator', 'reviewer', 'publisher', 'engager', 's_x', 's_p', 's_q'])
  })
})

describe('columnsFor', () => {
  it('放得下就一行，放不下就分成差不多一样长的几行', () => {
    expect(columnsFor(0, 5)).toBe(1)
    expect(columnsFor(5, 5)).toBe(5)
    expect(columnsFor(6, 5)).toBe(3)
    expect(columnsFor(6, 7)).toBe(6)
    expect(columnsFor(7, 7)).toBe(7)
    expect(columnsFor(8, 7)).toBe(4)
    // 五个岗位加满六个员工
    expect(columnsFor(11, 7)).toBe(6)
    expect(columnsFor(11, 5)).toBe(4)
  })
})

describe('summarizeHealth', () => {
  const account = (id: number, state: Account['state'], patch: Partial<Account> = {}): Account =>
    ({ id, platform: 'xhs', state, nickname: `号${id}`, label: null, ...patch }) as Account
  const runner = (id: number, online: boolean): Runner => ({ id, kind: 'local', name: '店里的电脑', os: null, version: null, hostname: null, online, last_seen_at: null, accounts: 1 })

  it('都正常就是一句话', () => {
    const h = summarizeHealth([account(1, 'active')], [runner(1, true)])
    expect(h.allGood).toBe(true)
    expect(h.noAccounts).toBe(false)
  })

  it('一个账号都没有：给登录入口；脉客助手没装只是顺带一提', () => {
    const h = summarizeHealth([account(1, 'removed')], [])
    expect(h.allGood).toBe(false)
    expect(h.noAccounts).toBe(true)
    expect(h.lines.map((l) => l.tone)).toEqual(['turn', 'muted'])
    expect(h.lines.every((l) => !l.to)).toBe(true)
  })

  it('要重新登录、被暂停的各列一行，点了去账号页', () => {
    const h = summarizeHealth([account(1, 'active'), account(2, 'need_login'), account(3, 'paused'), account(4, 'risk_paused')], [runner(1, true)])
    expect(h.allGood).toBe(false)
    expect(h.lines.map((l) => [l.key, l.tone, l.to])).toEqual([
      ['account-2', 'turn', '/accounts'],
      ['account-4', 'turn', '/accounts'],
      ['account-3', 'muted', '/accounts'],
      ['account-ok', 'ok', undefined],
      ['runner', 'ok', undefined],
    ])
    expect(h.lines[0].text).toBe('「号2」（小红书）要重新登录')
  })

  it('有问题的账号太多时合成一句', () => {
    const h = summarizeHealth([1, 2, 3, 4, 5].map((id) => account(id, 'need_login')), [runner(1, true)])
    expect(h.lines.map((l) => l.key)).toEqual(['account-1', 'account-2', 'account-3', 'account-more', 'runner'])
    expect(h.lines[3].text).toBe('还有 2 个账号要处理')
  })

  it('脉客助手不在线要商家处理', () => {
    const h = summarizeHealth([account(1, 'active')], [runner(1, false)])
    expect(h.allGood).toBe(false)
    expect(h.lines.find((l) => l.key === 'runner')).toMatchObject({ tone: 'turn', to: '/accounts?tab=runners' })
    const part = summarizeHealth([account(1, 'active')], [runner(1, true), runner(2, false)])
    expect(part.lines.find((l) => l.key === 'runner')?.text).toBe('1 台电脑上的脉客助手不在线')
  })

  it('哪个列表没拿到，那一半不说，也不算全部正常', () => {
    const h = summarizeHealth(undefined, [runner(1, true)])
    expect(h.allGood).toBe(false)
    expect(h.lines.map((l) => l.key)).toEqual(['runner'])
  })
})

describe('quotaOf', () => {
  it('剩余不小于 0，用到 85% 提醒', () => {
    expect(quotaOf(null)).toBeNull()
    expect(quotaOf({ ai_units: 1500, ai_used: 0 })).toEqual({ total: 1500, used: 0, left: 1500, low: false })
    expect(quotaOf({ ai_units: 1000, ai_used: 850 })?.low).toBe(true)
    expect(quotaOf({ ai_units: 1000, ai_used: 1200 })).toMatchObject({ left: 0, low: true })
    expect(quotaOf({ ai_units: 0, ai_used: 0 })?.low).toBe(false)
  })
})
