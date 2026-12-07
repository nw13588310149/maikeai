import { describe, expect, it } from 'vitest'

import { num } from './http'

describe('演示层取数（走查 Z13）', () => {
  it('没传、传空串时用默认值，不当成 0', () => {
    expect(num(null, 20)).toBe(20)
    expect(num(undefined, 20)).toBe(20)
    expect(num('', 20)).toBe(20)
    expect(num('  ', 20)).toBe(20)
    expect(num('abc', 20)).toBe(20)
  })

  it('传了就照用，包括 0', () => {
    expect(num('5', 20)).toBe(5)
    expect(num('0', 20)).toBe(0)
    expect(num(3, 20)).toBe(3)
  })
})
