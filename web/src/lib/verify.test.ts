import { describe, expect, it } from 'vitest'

import type { Account } from './types'
import { addDismissed, clockText, readDismissed, VERIFY_WAIT_MIN, verifySecondsLeft, verifyWaits } from './verify'

const T0 = Date.parse('2026-12-08T04:00:00Z')
const iso = (ms: number) => new Date(ms).toISOString()

/** 只填这里用得到的字段 */
function acc(id: number, verify?: { reason: string; since: string | null; doing?: string } | null, jobId = id * 10): Account {
  return { id, platform: 'douyin', nickname: `号${id}`, label: null, current_job: verify === undefined ? null : { id: jobId, kind: 'engage', since: null, verify } } as unknown as Account
}

describe('正在等验证的账号', () => {
  it('只算当前任务在等验证的号，等得最久的排前面，不知道从什么时候开始等的排最后', () => {
    const list = verifyWaits([
      acc(1),
      acc(2, { reason: '要拖滑块', since: iso(T0 - 60_000), doing: '搜索' }),
      acc(3, null),
      acc(4, { reason: '要短信验证', since: iso(T0 - 300_000) }),
      acc(5, { reason: '要验证', since: null }),
    ])
    expect(list.map((w) => w.account.id)).toEqual([4, 2, 5])
    expect(list[0]).toMatchObject({ jobId: 40, reason: '要短信验证', doing: '' })
    expect(list[1].doing).toBe('搜索')
  })

  it('没有账号、数据还没回来都算没有', () => {
    expect(verifyWaits(undefined)).toEqual([])
    expect(verifyWaits([])).toEqual([])
  })
})

describe('离时限还剩多久', () => {
  it(`从开始等算起 ${VERIFY_WAIT_MIN} 分钟，过了时限是 0，不会是负数`, () => {
    expect(verifySecondsLeft(iso(T0), T0)).toBe(600)
    expect(verifySecondsLeft(iso(T0), T0 + 55_500)).toBe(545)
    expect(verifySecondsLeft(iso(T0), T0 + 11 * 60_000)).toBe(0)
  })

  it('不知道从什么时候开始等、时间写得不对，都不给倒计时', () => {
    expect(verifySecondsLeft(null, T0)).toBeNull()
    expect(verifySecondsLeft('不是时间', T0)).toBeNull()
  })

  it('秒数写成分和秒', () => {
    expect([clockText(600), clockText(545), clockText(59), clockText(0), clockText(-3)]).toEqual(['10:00', '9:05', '0:59', '0:00', '0:00'])
  })
})

describe('点过「知道了」的那几次验证', () => {
  it('去重，只留最近 50 次', () => {
    expect(addDismissed([1, 2], [2, 3])).toEqual([1, 2, 3])
    const many = addDismissed(
      Array.from({ length: 60 }, (_, i) => i),
      [100],
    )
    expect(many.length).toBe(50)
    expect(many[many.length - 1]).toBe(100)
    expect(many[0]).toBe(11)
  })

  it('没有浏览器存储时当作没记过，不报错', () => {
    expect(readDismissed()).toEqual([])
  })
})
