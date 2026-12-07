import { describe, expect, it } from 'vitest'

import { evaluatePlanPurchase, featuredPlan, saleEndText } from './plans'

describe('限时套餐截止日', () => {
  it('北京时间 12-11 0 点停售显示为 12月10日；没有停售时间不显示', () => {
    expect(saleEndText('2026-12-10T16:00:00Z')).toBe('12月10日')
    expect(saleEndText(null)).toBeNull()
    expect(saleEndText('坏数据')).toBeNull()
  })
})

const p = (id: number, days: number, per_day_cents: number) => ({ id, days, per_day_cents })

describe('价格区唯一突出的套餐', () => {
  it('天数不少于 30 天的套餐里，按天价格最低的一档', () => {
    expect(featuredPlan([p(1, 7, 80), p(2, 30, 100), p(3, 90, 70), p(4, 365, 40)])?.id).toBe(4)
    expect(featuredPlan([p(1, 30, 100), p(2, 90, 70), p(3, 180, 90)])?.id).toBe(2)
  })

  it('不足 30 天的套餐不参与，哪怕它按天更便宜', () => {
    expect(featuredPlan([p(1, 7, 10), p(2, 29, 5), p(3, 30, 100)])?.id).toBe(3)
  })

  it('30 天整算够长（边界）', () => {
    expect(featuredPlan([p(1, 30, 100), p(2, 7, 99)])?.id).toBe(1)
  })

  it('按天价格并列时取天数更长的，与列表顺序无关', () => {
    expect(featuredPlan([p(1, 30, 100), p(2, 90, 100), p(3, 60, 100)])?.id).toBe(2)
    expect(featuredPlan([p(3, 60, 100), p(2, 90, 100), p(1, 30, 100)])?.id).toBe(2)
  })

  it('天数和按天价格都相同时取列表里靠前的', () => {
    expect(featuredPlan([p(1, 30, 100), p(2, 30, 100)])?.id).toBe(1)
  })

  it('没有天数够长的套餐，或套餐为空：不突出任何一档', () => {
    expect(featuredPlan([p(1, 1, 100), p(2, 7, 90)])).toBeUndefined()
    expect(featuredPlan([])).toBeUndefined()
  })
})

describe('套餐购买规则判断（契约第 1 节）', () => {
  const starter = { tier: 1, days: 30, name: '入门版' }
  const pro = { tier: 2, days: 30, name: '专业版' }
  const team = { tier: 3, days: 30, name: '团队版' }

  it('无订阅、已过期或试用中（tier=0）时视为新购立即生效', () => {
    for (const sub of [null, undefined, { active: false, tier: 2, plan_name: '专业版' }, { active: true, tier: 0, plan_name: '试用' }]) {
      const r = evaluatePlanPurchase(starter, sub)
      expect(r.kind).toBe('new')
      expect(r.allowed).toBe(true)
      expect(r.buttonLabel).toBe('立即开通')
    }
  })

  it('同档续费顺延有效期并允许下单', () => {
    const r = evaluatePlanPurchase(pro, { active: true, tier: 2, plan_name: '专业版' })
    expect(r.kind).toBe('renew')
    expect(r.allowed).toBe(true)
    expect(r.hint).toContain('顺延 30 天')
  })

  it('购买更高档时立即升级并提示折算旧套餐剩余时长', () => {
    const r = evaluatePlanPurchase(team, { active: true, tier: 2, plan_name: '专业版' })
    expect(r.kind).toBe('upgrade')
    expect(r.allowed).toBe(true)
    expect(r.hint).toContain('专业版')
    expect(r.hint).toContain('折算')
  })

  it('当前套餐未到期时禁止购买更低档位', () => {
    const r = evaluatePlanPurchase(starter, { active: true, tier: 2, plan_name: '专业版' })
    expect(r.kind).toBe('downgrade_blocked')
    expect(r.allowed).toBe(false)
    expect(r.hint).toContain('到期后才能购买更低档')
  })
})
