import { describe, expect, it } from 'vitest'

import type { PlatformInfo } from '@/lib/types'

import { connectStep, fileSizeLabel, isPublishReady, pairCodeExpired, resumableAccount, slotsLabel } from './connect'

const limits = { daily_reply: 30, daily_comment: 10, daily_dm: 0, min_gap_s: 180 }
const xhs: PlatformInfo = { code: 'xhs', name: '小红书', enabled: true, capabilities: ['publish', 'search', 'reply'], defaults: limits, max: limits, note: null }
const zhihu: PlatformInfo = { code: 'zhihu', name: '知乎', enabled: true, capabilities: ['search', 'reply'], defaults: limits, max: limits, note: null }
const douyinOff: PlatformInfo = { code: 'douyin', name: '抖音', enabled: false, capabilities: ['publish'], defaults: limits, max: limits, note: null }
const platforms = [xhs, zhihu, douyinOff]

const online = { online: true }
const offline = { online: false }

describe('接入向导从哪一步开始', () => {
  it('没有脉客助手或全部离线时从第一步开始', () => {
    expect(connectStep([], [], platforms)).toBe('runner')
    expect(connectStep([offline, offline], [], platforms)).toBe('runner')
  })

  it('账号可用但脉客助手都离线，仍回到第一步', () => {
    expect(connectStep([offline], [{ id: 1, state: 'active', platform: 'xhs' }], platforms)).toBe('runner')
  })

  it('脉客助手在线、还没有能发布的账号时进第二步', () => {
    expect(connectStep([offline, online], [], platforms)).toBe('account')
    expect(connectStep([online], [{ id: 1, state: 'login_pending', platform: 'xhs' }], platforms)).toBe('account')
    expect(connectStep([online], [{ id: 1, state: 'need_login', platform: 'xhs' }], platforms)).toBe('account')
  })

  it('可用账号所在平台不支持发布或没开放时不算接好', () => {
    expect(connectStep([online], [{ id: 1, state: 'active', platform: 'zhihu' }], platforms)).toBe('account')
    expect(connectStep([online], [{ id: 1, state: 'active', platform: 'douyin' }], platforms)).toBe('account')
    expect(connectStep([online], [{ id: 1, state: 'active', platform: 'unknown' }], platforms)).toBe('account')
  })

  it('有在线脉客助手和一个能发布的可用账号时直接完成', () => {
    const accounts = [
      { id: 1, state: 'risk_paused' as const, platform: 'xhs' },
      { id: 2, state: 'active' as const, platform: 'xhs' },
    ]
    expect(connectStep([online], accounts, platforms)).toBe('done')
    expect(isPublishReady(accounts[0], platforms)).toBe(false)
    expect(isPublishReady(accounts[1], platforms)).toBe(true)
  })
})

describe('第二步接着用没登录完的账号', () => {
  const accounts = [
    { id: 1, state: 'need_login' as const, platform: 'xhs' },
    { id: 2, state: 'new' as const, platform: 'xhs' },
    { id: 3, state: 'login_pending' as const, platform: 'douyin' },
    { id: 4, state: 'active' as const, platform: 'xhs' },
  ]

  it('按「等扫码、刚建、登录失效」的顺序挑同平台的账号', () => {
    expect(resumableAccount(accounts, 'xhs')?.id).toBe(2)
    expect(resumableAccount(accounts, 'douyin')?.id).toBe(3)
    expect(resumableAccount([accounts[0]], 'xhs')?.id).toBe(1)
  })

  it('没有可接着用的账号时返回空，由向导新建', () => {
    expect(resumableAccount(accounts, 'zhihu')).toBeNull()
    expect(resumableAccount([accounts[3]], 'xhs')).toBeNull()
  })
})

describe('配对码与安装包信息', () => {
  const now = Date.parse('2026-12-03T04:00:00Z')

  it('按服务端给的到期时间判断配对码过期', () => {
    expect(pairCodeExpired('2026-12-03T04:05:00Z', now)).toBe(false)
    expect(pairCodeExpired('2026-12-03T04:00:00Z', now)).toBe(true)
    expect(pairCodeExpired('2026-12-03T03:50:00Z', now)).toBe(true)
    expect(pairCodeExpired(null, now)).toBe(true)
    expect(pairCodeExpired('不是时间', now)).toBe(true)
  })

  it('安装包大小用人话写，拿不到时不显示', () => {
    expect(fileSizeLabel(90_596_966)).toBe('86.4 MB')
    expect(fileSizeLabel(920 * 1024)).toBe('920 KB')
    expect(fileSizeLabel(0)).toBe('')
    expect(fileSizeLabel(undefined)).toBe('')
  })

  it('发布时段去重排序后拼成一句', () => {
    expect(slotsLabel(['20:00', '12:00', '20:00'])).toBe('12:00、20:00')
    expect(slotsLabel([])).toBe('')
    expect(slotsLabel(undefined)).toBe('')
  })
})
