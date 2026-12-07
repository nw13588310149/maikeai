import { describe, expect, it } from 'vitest'

import { humanHint, humanInterventionMeta, leadStatus } from './bits'

describe('客户页的提醒（走查 Z18）', () => {
  it('要商家动手时说具体的事', () => {
    expect(humanInterventionMeta('replied', null).label).toBe('客人回你了，去看看')
    expect(humanInterventionMeta('contacted', 'failed').label).toBe('没发出去，去看看原因')
    expect(humanInterventionMeta('contacted', 'uncertain').label).toBe('不确定发出没有，去核对')
    for (const [status, state] of [
      ['replied', null],
      ['contacted', 'sent'],
      ['new', null],
      ['lost', null],
      ['queued', 'queued'],
    ] as const) {
      const m = humanInterventionMeta(status, state)
      expect(m.label + m.detail).not.toMatch(/人工|介入/)
    }
  })

  it('没事的时候不挂提醒', () => {
    expect(humanHint(humanInterventionMeta('contacted', 'sent'))).toBeNull()
    expect(humanHint(humanInterventionMeta('new', null))).toBeNull()
    expect(humanHint(humanInterventionMeta('lost', null))).toBeNull()
    expect(humanHint(humanInterventionMeta('queued', 'queued'))).toBeNull()
    expect(humanHint(null)).toBeNull()
  })

  it('和旁边的状态标签说的是一回事时不重复挂', () => {
    // 待确认的线索：状态标签已经是「等你确认」
    expect(humanHint(humanInterventionMeta('drafted', 'draft'), leadStatus('drafted').label)).toBeNull()
    // 客人回话了：状态是「对方回话了」，提醒要说该做什么
    expect(humanHint(humanInterventionMeta('replied', null), leadStatus('replied').label)).toBe('客人回你了，去看看')
  })
})
