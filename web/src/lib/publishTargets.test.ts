import { describe, expect, it } from 'vitest'

import { defaultLater, defaultPicked, laterError, publishGroups, scheduledAt } from './publishTargets'
import type { Publication } from './studio'
import type { Account, PlatformInfo } from './types'

function account(id: number, platform: string, extra: Partial<Account> = {}): Account {
  return { id, platform, state: 'active', purpose: 'both', nickname: `号${id}` , ...extra } as Account
}

function platform(code: string, name: string, publish: boolean): PlatformInfo {
  return { code, name, enabled: true, capabilities: publish ? ['publish'] : [], defaults: {}, max: {}, note: null } as unknown as PlatformInfo
}

const PLATFORMS = [platform('xhs', '小红书', true), platform('douyin', '抖音', false)]

describe('publishGroups', () => {
  it('按平台分组，说清楚不能发的原因', () => {
    const accounts = [
      account(1, 'xhs'),
      account(2, 'xhs', { state: 'expired' as Account['state'] }),
      account(3, 'xhs', { purpose: 'acquire' }),
      account(4, 'douyin'),
    ]
    const groups = publishGroups({ publications: [] }, accounts, PLATFORMS)
    expect(groups.map((g) => [g.platform, g.closed])).toEqual([['xhs', false], ['douyin', true]])
    const xhs = groups[0].targets
    expect(xhs.map((t) => t.ok)).toEqual([true, false, false])
    expect(xhs[1].reason).toContain('重新扫码')
    expect(xhs[2].reason).toContain('只找客户')
    expect(groups[1].targets[0].reason).toContain('还没开放')
  })

  it('站点开关关着的平台，支持发布也不能选', () => {
    const off = { ...platform('xhs', '小红书', true), enabled: false }
    const groups = publishGroups({ publications: [] }, [account(1, 'xhs')], [off])
    expect(groups[0].closed).toBe(true)
    expect(groups[0].targets[0].ok).toBe(false)
    expect(groups[0].targets[0].reason).toContain('还没开放')
  })

  it('已经排过、发过的账号不能再选，取消的可以', () => {
    const pub = (id: number, accountId: number, state: Publication['state']) =>
      ({ id, state, account: { id: accountId, nickname: '', platform: 'xhs' }, platform: 'xhs' }) as Publication
    const groups = publishGroups({ publications: [pub(1, 1, 'published'), pub(2, 5, 'cancelled')] }, [account(1, 'xhs'), account(5, 'xhs')], PLATFORMS)
    expect(groups[0].targets.map((t) => [t.ok, t.reason])).toEqual([[false, '已经发过'], [true, null]])
  })
})

describe('defaultPicked', () => {
  const groups = publishGroups({ publications: [] }, [account(1, 'xhs'), account(2, 'fake'), account(3, 'fake')], [...PLATFORMS, platform('fake', '演示平台', true)])
  it('优先勾内容选过的平台', () => {
    expect(defaultPicked(groups, ['fake'])).toEqual([2, 3])
  })
  it('没选过平台就勾第一个能发的平台', () => {
    expect(defaultPicked(groups, [])).toEqual([1])
  })
})

describe('发布时间', () => {
  const now = new Date(2026, 11, 11, 9, 40)
  it('定时默认是至少半小时后的整点', () => {
    expect(defaultLater(now)).toBe('2026-12-11T11:00')
    expect(defaultLater(new Date(2026, 11, 11, 9, 10))).toBe('2026-12-11T10:00')
  })
  it('检查定时时间', () => {
    expect(laterError('', now)).toBeTruthy()
    expect(laterError('2026-12-11T09:00', now)).toContain('之后')
    expect(laterError('2027-02-01T09:00', now)).toContain('30 天')
    expect(laterError('2026-12-12T09:00', now)).toBeNull()
  })
  it('按排期时段时不带时间', () => {
    expect(scheduledAt('slot', '', now)).toBeUndefined()
    expect(scheduledAt('now', '', now)).toBe(now.toISOString())
    expect(scheduledAt('at', '2026-12-12T09:00', now)).toBe(new Date(2026, 11, 12, 9, 0).toISOString())
  })
})
