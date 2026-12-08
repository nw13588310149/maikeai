import { describe, expect, it } from 'vitest'

import { accountStatus, riskPlan, workState } from './shared'

const paused = (risk_code: string | null) => accountStatus({ state: 'risk_paused', risk_code, status_note: null })

describe('被平台拦下以后怎么处理', () => {
  it('被限流：算严重的，先调低上限，确认状态放在次要位置', () => {
    expect(riskPlan('rate_limited')).toMatchObject({ serious: true, primary: 'grants', loginLabel: '歇够了，确认状态' })
  })

  it('被限制：算严重的，去平台看过通知再确认状态', () => {
    expect(riskPlan('account_restricted')).toMatchObject({ serious: true, primary: 'login', loginLabel: '确认状态' })
  })

  it('只是要验证，或者说不清是哪一种：不算严重，去处理就行', () => {
    for (const code of ['captcha', '没见过的', null, undefined]) {
      expect(riskPlan(code)).toEqual({ serious: false, title: '', primary: 'login', loginLabel: '去处理' })
    }
  })
})

describe('账号状态的人话', () => {
  it('被限流、被限制用红色（出了问题），只是要验证用橙色（轮到你动手）', () => {
    expect([paused('rate_limited').tone, paused('account_restricted').tone]).toEqual(['negative', 'negative'])
    expect([paused('captcha').tone, paused(null).tone]).toEqual(['warning', 'warning'])
    expect(accountStatus({ state: 'need_login', risk_code: null, status_note: null }).tone).toBe('warning')
  })

  it('说明里提到的按钮，就是卡片上真有的那个按钮', () => {
    for (const code of ['captcha', 'rate_limited', 'account_restricted']) {
      const st = paused(code)
      expect(st.needsAction).toBe(true)
      expect(st.guide).toContain(`「${riskPlan(code).loginLabel}」`)
    }
  })

  it('被限流时说清楚 AI 已经停下、要歇一歇、别反复重试', () => {
    const guide = paused('rate_limited').guide ?? ''
    expect(guide).toContain('AI 已经自动停下')
    expect(guide).toContain('不要反复重试')
    expect(guide).toContain('上限调低')
  })
})

describe('现在有没有账号能让 AI 用', () => {
  const acc = (state: string, runner_online: boolean, runtime: 'local' | 'cloud' = 'local') => ({ state, runner_online, runtime }) as Parameters<typeof workState>[0][number]

  it('状态正常的账号里有一个的脉客助手在线，就算在干活', () => {
    expect(workState([acc('active', false), acc('active', true)])).toBe('working')
  })

  it('账号都正常但脉客助手都不在线：不能说在干活', () => {
    expect(workState([acc('active', false), acc('active', false)])).toBe('offline')
  })

  it('在线的号要先处理、正常的号离线：还是离线', () => {
    expect(workState([acc('risk_paused', true), acc('active', false)])).toBe('offline')
  })

  it('没有状态正常的账号：算都要先处理', () => {
    expect(workState([acc('need_login', true), acc('paused', true), acc('risk_paused', false)])).toBe('blocked')
    expect(workState([])).toBe('blocked')
  })

  it('云端运行的账号不靠本机的脉客助手', () => {
    expect(workState([acc('active', false, 'cloud')])).toBe('working')
  })
})
