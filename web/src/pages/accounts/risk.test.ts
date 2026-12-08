import { describe, expect, it } from 'vitest'

import type { ActionKey, Grant, Grants } from '@/lib/automation'

import { FOCUS_RISK, inlineRiskHint, OPT_IN_ACTIONS, riskLadder, riskLevel, riskPromptFor, sawRiskNotice } from './risk'

const grant = (over: Partial<Grant> = {}): Grant => ({ enabled: false, daily: 5, mode: null, granted_at: null, ...over })

/** 刚接入的账号：发布、回复评论默认开着（接入时说明过），其余都没开过 */
const freshGrants = (): Grants => ({
  publish: grant({ enabled: true, daily: 3, granted_at: '2026-12-01T02:00:00Z' }),
  reply: grant({ enabled: true, daily: 30, mode: 'review', granted_at: '2026-12-01T02:00:00Z' }),
  dm: grant({ daily: 0, mode: 'review' }),
  browse: grant({ daily: 20 }),
  like: grant({ daily: 15 }),
  favorite: grant(),
  follow: grant({ daily: 3 }),
  comment: grant({ mode: 'review' }),
})

describe('风险分档', () => {
  it('浏览、点赞、收藏较低，私信中等，关注、评论较高；发布和回复评论不分档', () => {
    expect((['browse', 'like', 'favorite'] as ActionKey[]).map(riskLevel)).toEqual(['low', 'low', 'low'])
    expect(riskLevel('dm')).toBe('mid')
    expect((['follow', 'comment'] as ActionKey[]).map(riskLevel)).toEqual(['high', 'high'])
    expect([riskLevel('publish'), riskLevel('reply')]).toEqual([null, null])
    expect(OPT_IN_ACTIONS.every((a) => riskLevel(a) !== null)).toBe(true)
  })

  it('风险更高的每一项都有自己要说的话', () => {
    for (const a of OPT_IN_ACTIONS.filter((x) => riskLevel(x) !== 'low')) expect(FOCUS_RISK[a]?.length).toBeGreaterThan(10)
  })
})

describe('第一次打开一个动作时怎么提醒', () => {
  it('账号还没看过整段说明：不管先开哪一项，都弹整段', () => {
    const g = freshGrants()
    expect(sawRiskNotice(g)).toBe(false)
    expect(OPT_IN_ACTIONS.map((a) => riskPromptFor(a, g))).toEqual(['full', 'full', 'full', 'full', 'full', 'full'])
  })

  it('只有发布和回复评论开过，不算看过整段说明', () => {
    expect(sawRiskNotice({ publish: grant({ granted_at: '2026-12-01T02:00:00Z' }), reply: grant({ granted_at: '2026-12-01T02:00:00Z' }) })).toBe(false)
  })

  it('看过整段以后：风险较低的不再弹窗，风险更高的每项再单独提醒一次', () => {
    const g = freshGrants()
    g.like = grant({ enabled: true, daily: 15, granted_at: '2026-12-08T03:00:00Z' })
    expect(sawRiskNotice(g)).toBe(true)
    expect(riskPromptFor('like', g)).toBe('none')
    expect([riskPromptFor('browse', g), riskPromptFor('favorite', g)]).toEqual(['inline', 'inline'])
    expect([riskPromptFor('dm', g), riskPromptFor('follow', g), riskPromptFor('comment', g)]).toEqual(['focus', 'focus', 'focus'])
  })

  it('开过的动作关掉再开不提醒；平台不支持的动作不提醒', () => {
    const g = freshGrants()
    g.comment = grant({ enabled: false, mode: 'review', granted_at: '2026-12-08T03:00:00Z' })
    expect(riskPromptFor('comment', g)).toBe('none')
    delete g.dm
    expect(riskPromptFor('dm', g)).toBe('none')
  })

  it('只看高风险的那一项开过，也算看过整段：再开另一项高风险的还会单独提醒', () => {
    const g = freshGrants()
    g.follow = grant({ enabled: true, daily: 3, granted_at: '2026-12-08T03:00:00Z' })
    expect(riskPromptFor('comment', g)).toBe('focus')
    expect(riskPromptFor('like', g)).toBe('inline')
  })
})

describe('说明里的文字', () => {
  it('按档列出这个平台支持的动作，低的在前；平台没有的动作不列，整档都没有就不出这一档', () => {
    expect(riskLadder(freshGrants())).toEqual([
      { level: 'low', names: ['浏览', '点赞', '收藏'] },
      { level: 'mid', names: ['私信'] },
      { level: 'high', names: ['关注', '评论别人的内容'] },
    ])
    const xhs = freshGrants()
    delete xhs.dm
    expect(riskLadder(xhs).map((r) => r.level)).toEqual(['low', 'high'])
    expect(riskLadder({})).toEqual([])
  })

  it('不弹窗时那一行下面的提示写明动作、每天上限和单位', () => {
    expect(inlineRiskHint('like', 15)).toBe('打开了。自动点赞做得太勤也可能被平台限流，现在每天最多 15 次，可以再调低。')
    expect(inlineRiskHint('browse', 20)).toContain('20 分钟')
  })
})
