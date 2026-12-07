import { describe, expect, it } from 'vitest'

import { benchmarkPlatform, subscriptionNotice } from './studio'

describe('对标账号的链接认平台', () => {
  it('小红书、抖音的主页和短链都认得，别的站和伪装的链接不认', () => {
    expect(benchmarkPlatform('https://www.xiaohongshu.com/user/profile/5f1')).toBe('xhs')
    expect(benchmarkPlatform(' https://xhslink.com/a/AbC ')).toBe('xhs')
    expect(benchmarkPlatform('https://v.douyin.com/iAbCdE/')).toBe('douyin')
    expect(benchmarkPlatform('https://www.douyin.com/user/MS4wLj')).toBe('douyin')
    expect(benchmarkPlatform('https://evil.com/xiaohongshu.com')).toBeNull()
    expect(benchmarkPlatform('https://notdouyin.com/u')).toBeNull()
    expect(benchmarkPlatform('javascript:alert(1)')).toBeNull()
    expect(benchmarkPlatform('同行A')).toBeNull()
  })
})

const now = Date.parse('2026-12-03T04:00:00Z')
const inDays = (n: number) => new Date(now + n * 86400_000).toISOString()

describe('套餐到期提示只说真实会停下来的东西', () => {
  it('到期后写出排好没发的内容和等确认的回复', () => {
    const n = subscriptionNotice({ active: false, expire_at: inDays(-1) }, { scheduled: 3, replies: 2 }, now)
    expect(n).toEqual({ kind: 'expired', text: '套餐到期了，团队停下来了：3 条排好的内容没有发，2 条回复等你确认。' })
  })

  it('为 0 的那一项不写', () => {
    expect(subscriptionNotice({ active: false, expire_at: null }, { scheduled: 0, replies: 4 }, now)?.text).toBe(
      '套餐到期了，团队停下来了：4 条回复等你确认。',
    )
    expect(subscriptionNotice({ active: false, expire_at: null }, { scheduled: 5, replies: 0 }, now)?.text).toBe(
      '套餐到期了，团队停下来了：5 条排好的内容没有发。',
    )
  })

  it('两个数都为 0 或还没取到时只说团队停下来了', () => {
    expect(subscriptionNotice({ active: false, expire_at: null }, { scheduled: 0, replies: 0 }, now)?.text).toBe('套餐到期了，团队停下来了。')
    expect(subscriptionNotice({ active: false, expire_at: null }, {}, now)?.text).toBe('套餐到期了，团队停下来了。')
  })

  it('标记为有效但到期时间已过，也按到期处理', () => {
    expect(subscriptionNotice({ active: true, expire_at: inDays(-0.5) }, { scheduled: 1 }, now)?.kind).toBe('expired')
  })

  it('3 天内到期只说还有几天，不出现倒计时和催促的说法', () => {
    const n = subscriptionNotice({ active: true, expire_at: inDays(2.5) }, { scheduled: 9, replies: 9 }, now)
    expect(n).toEqual({ kind: 'expiring', text: '套餐还有 3 天到期，到期后团队会停下来。' })
    expect(subscriptionNotice({ active: true, expire_at: inDays(0.2) }, {}, now)?.text).toBe('套餐还有 1 天到期，到期后团队会停下来。')
    for (const text of [n?.text ?? '']) {
      expect(text).not.toMatch(/仅剩|只剩|倒计时|小时|分钟|！/)
    }
  })

  it('离到期还远或没有订阅记录时不提示', () => {
    expect(subscriptionNotice({ active: true, expire_at: inDays(10) }, {}, now)).toBeNull()
    expect(subscriptionNotice({ active: true, expire_at: null }, {}, now)).toBeNull()
    expect(subscriptionNotice(null, { scheduled: 3 }, now)).toBeNull()
  })
})
