import { renderToStaticMarkup } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'
import { describe, expect, it } from 'vitest'

import type { Order } from '@/lib/types'

import { PaidView } from './Cashier'
import { paidNext } from './paidNext'

const order = (extra: Partial<Order> = {}): Order => ({
  order_no: 'MK1',
  kind: 'plan',
  title: '专业版（30 天）',
  amount_cents: 49900,
  bonus_cents: 0,
  paid_cents: 49900,
  refunded_cents: 0,
  status: 1,
  status_text: '已支付',
  pay_channel: 'wechat',
  pay_method: null,
  days: 30,
  workspace_id: 101,
  created_at: '',
  paid_at: '',
  expire_at: '',
  closed_at: null,
  ...extra,
})
const render = (o: Order) => renderToStaticMarkup(<StaticRouter location="/pay/MK1"><PaidView order={o} /></StaticRouter>)

describe('支付成功后主按钮去向', () => {
  it('套餐与加购订单前往套餐与用量页；充值订单前往钱包页', () => {
    expect(paidNext(order({ kind: 'plan' }))).toEqual({ label: '查看套餐与用量', to: '/plan' })
    expect(paidNext(order({ kind: 'addon' }))).toEqual({ label: '查看套餐与用量', to: '/plan' })
    expect(paidNext(order({ kind: 'recharge' }))).toEqual({ label: '查看钱包', to: '/wallet' })
  })
})

describe('支付成功页渲染', () => {
  it('套餐支付成功：引导查看套餐与用量或返回总览', () => {
    const html = render(order())
    expect(html).toContain('href="/plan"')
    expect(html).toContain('查看套餐与用量')
    expect(html).toContain('返回总览')
  })

  it('充值支付成功：引导查看钱包', () => {
    const html = render(order({ kind: 'recharge', title: '账户余额充值' }))
    expect(html).toContain('href="/wallet"')
    expect(html).toContain('查看钱包')
  })
})
