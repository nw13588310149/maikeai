import { describe, expect, it } from 'vitest'

import { customerTabParams, panelParams, parseCustomerTab } from './tab'

describe('客户页页签与地址栏', () => {
  it('认出三个页签，缺省或认不出时是意向客户', () => {
    expect(parseCustomerTab(new URLSearchParams(''))).toBe('leads')
    expect(parseCustomerTab(new URLSearchParams('tab=leads'))).toBe('leads')
    expect(parseCustomerTab(new URLSearchParams('tab=drafts'))).toBe('drafts')
    expect(parseCustomerTab(new URLSearchParams('tab=sent'))).toBe('sent')
    expect(parseCustomerTab(new URLSearchParams('tab=DRAFTS'))).toBe('drafts')
    expect(parseCustomerTab(new URLSearchParams('tab=review'))).toBe('leads')
  })

  it('切换页签只留页签本身，默认页签不写进地址栏', () => {
    expect(customerTabParams('leads').toString()).toBe('')
    expect(customerTabParams('drafts').toString()).toBe('tab=drafts')
    expect(customerTabParams('sent').toString()).toBe('tab=sent')
  })

  it('旧路径重定向过来的地址能落到对应页签', () => {
    expect(parseCustomerTab(new URLSearchParams('/leads?tab=drafts'.split('?')[1]))).toBe('drafts')
    expect(parseCustomerTab(new URLSearchParams('/leads?tab=sent'.split('?')[1]))).toBe('sent')
  })

  it('面板写筛选条件时保留页签、去掉空值和别的旧参数', () => {
    const prev = new URLSearchParams('tab=sent&state=failed&q=旧的')
    expect(panelParams(prev, { state: 'uncertain', page: null, q: '' }).toString()).toBe('tab=sent&state=uncertain')
    expect(panelParams(new URLSearchParams(''), { min_score: 60, sort: undefined }).toString()).toBe('min_score=60')
    const roundTrip = panelParams(new URLSearchParams('tab=drafts'), {})
    expect(parseCustomerTab(roundTrip)).toBe('drafts')
  })
})
