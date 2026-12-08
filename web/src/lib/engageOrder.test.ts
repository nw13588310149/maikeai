import { describe, expect, it } from 'vitest'

import { ENGAGE_ORDER_OPTIONS, engageOrderNote, isEngageOrder } from './engageOrder'

describe('获客回复先回哪些', () => {
  it('只认三种取值，和后端一致', () => {
    expect(ENGAGE_ORDER_OPTIONS.map((o) => o.value)).toEqual(['newest', 'score', 'oldest'])
    expect(isEngageOrder('newest')).toBe(true)
    expect(isEngageOrder('score')).toBe(true)
    expect(isEngageOrder('oldest')).toBe(true)
    expect(isEngageOrder('')).toBe(false)
    expect(isEngageOrder(undefined)).toBe(false)
    expect(isEngageOrder(null)).toBe(false)
  })

  it('保存后的说明用选项上的字', () => {
    expect(engageOrderNote('newest')).toBe('回复顺序改为：评论越新越先回')
    expect(engageOrderNote('oldest')).toBe('回复顺序改为：先找到的先回')
  })
})
