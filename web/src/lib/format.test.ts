import { describe, expect, it } from 'vitest'

import { daysUntil, duration, formatGapSeconds, formatPairCode, percent, yuan } from './format'

describe('配对码格式化（formatPairCode）', () => {
  it('把 8 位大写字母数字格式化为 XXXX-XXXX', () => {
    expect(formatPairCode('ab12cd34')).toBe('AB12-CD34')
    expect(formatPairCode('AB12-CD34')).toBe('AB12-CD34')
    expect(formatPairCode('  ab12 cd34!! ')).toBe('AB12-CD34')
  })

  it('不足 4 位不加连字符，超过 8 位自动截断', () => {
    expect(formatPairCode('k9')).toBe('K9')
    expect(formatPairCode('abcd')).toBe('ABCD')
    expect(formatPairCode('abcdefghijkl')).toBe('ABCD-EFGH')
  })
})

describe('金额、时长与间隔格式化', () => {
  it('金额分转元：整数不带小数位，非整数保留两位，支持正号', () => {
    expect(yuan(19900)).toBe('199')
    expect(yuan(49950)).toBe('499.50')
    expect(yuan(500, { sign: true })).toBe('+5')
    expect(yuan(-500, { sign: true })).toBe('-5')
    expect(yuan(0)).toBe('0')
  })

  it('发送间隔秒数转中文可读格式', () => {
    expect(formatGapSeconds(45)).toBe('45 秒')
    expect(formatGapSeconds(180)).toBe('3 分钟')
    expect(formatGapSeconds(90)).toBe('1 分 30 秒')
  })

  it('剩余时长与剩余天数计算', () => {
    expect(duration(0)).toBe('0 分钟')
    expect(duration(90000)).toBe('1 天 1 小时')
    expect(duration(3600)).toBe('1 小时')
    const base = Date.parse('2026-12-01T00:00:00Z')
    expect(daysUntil('2026-12-04T00:00:00Z', base)).toBe(3)
    expect(daysUntil('2026-11-30T00:00:00Z', base)).toBe(-1)
    expect(daysUntil(null, base)).toBeNull()
  })

  it('万分比佣金比例格式化', () => {
    expect(percent(1500)).toBe('15%')
    expect(percent(1250)).toBe('12.5%')
    expect(percent(null)).toBe('—')
  })
})
