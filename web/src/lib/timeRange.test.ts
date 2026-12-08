import { describe, expect, it } from 'vitest'

import { inDateRange, resolveDateRange } from './timeRange'

describe('timeRange', () => {
  const wed = new Date(2026, 11, 9, 15, 30, 0) // 2026-12-09 (Wednesday)

  it('resolves today, week, month, year presets', () => {
    expect(resolveDateRange('today', '', '', wed)).toEqual({ date_from: '2026-12-09', date_to: '2026-12-09' })
    expect(resolveDateRange('week', '', '', wed)).toEqual({ date_from: '2026-12-07', date_to: '2026-12-09' })
    expect(resolveDateRange('month', '', '', wed)).toEqual({ date_from: '2026-12-01', date_to: '2026-12-09' })
    expect(resolveDateRange('year', '', '', wed)).toEqual({ date_from: '2026-01-01', date_to: '2026-12-09' })
    expect(resolveDateRange('', '', '', wed)).toEqual({})
  })

  it('resolves custom range and filters ISO timestamps inclusively', () => {
    expect(resolveDateRange('custom', '2026-12-01', '2026-12-08', wed)).toEqual({
      date_from: '2026-12-01',
      date_to: '2026-12-08',
    })
    const dec1 = new Date(2026, 11, 1, 0, 5, 0).toISOString()
    const dec8Late = new Date(2026, 11, 8, 23, 59, 0).toISOString()
    const dec9Early = new Date(2026, 11, 9, 0, 1, 0).toISOString()
    expect(inDateRange(dec1, '2026-12-01', '2026-12-08')).toBe(true)
    expect(inDateRange(dec8Late, '2026-12-01', '2026-12-08')).toBe(true)
    expect(inDateRange(dec9Early, '2026-12-01', '2026-12-08')).toBe(false)
  })
})
