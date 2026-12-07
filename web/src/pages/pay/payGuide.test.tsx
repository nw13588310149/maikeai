import { renderToStaticMarkup } from 'react-dom/server'
import { StaticRouter } from 'react-router-dom/server'
import { describe, expect, it } from 'vitest'

import type { Order, PayAction, PayOption } from '@/lib/types'
import { RedeemDone } from '@/pages/wallet/Redeem'

import { CardKeyGuide } from './CardKeyGuide'
import { ManualQrView, PayChooser } from './Cashier'
import { optionHint, orderParam, preferredOption, redeemPath, slowPay } from './payGuide'

const order = (extra: Partial<Order> = {}): Order => ({
  order_no: 'MK20261129001',
  kind: 'plan',
  title: '专业版（30 天）',
  amount_cents: 49900,
  bonus_cents: 0,
  paid_cents: 0,
  refunded_cents: 0,
  status: 0,
  status_text: '待支付',
  pay_channel: null,
  pay_method: null,
  days: 30,
  workspace_id: 101,
  created_at: '',
  paid_at: null,
  expire_at: '',
  closed_at: null,
  ...extra,
})
const opt = (type: PayOption['type'], extra: Partial<PayOption> = {}): PayOption => ({
  type,
  name: { wechat: '微信支付', alipay: '支付宝', bank: '银行转账', balance: '账户余额' }[type],
  available: true,
  ...extra,
})
const html = (node: JSX.Element) => renderToStaticMarkup(<StaticRouter location="/pay/MK20261129001">{node}</StaticRouter>)
const browser = { wechat: false, alipay: false }

describe('哪些支付方式不能及时到账', () => {
  it('个人收款码的微信、支付宝和银行转账要人工核对；真实通道、测试通道、余额是即时的', () => {
    expect(slowPay(opt('wechat', { manual: true }))).toBe(true)
    expect(slowPay(opt('alipay', { manual: true }))).toBe(true)
    expect(slowPay(opt('bank'))).toBe(true)
    expect(slowPay(opt('wechat'))).toBe(false)
    expect(slowPay(opt('alipay', { mock: true }))).toBe(false)
    expect(slowPay(opt('balance'))).toBe(false)
  })

  it('每一行的说明：人工核对的写明不能及时到账并用提醒色，其余照旧', () => {
    expect(optionHint(opt('wechat', { manual: true }), '0.00')).toEqual({ text: '客服人工核对，不能及时到账', warn: true })
    expect(optionHint(opt('bank'), '0.00')).toEqual({ text: '人工核对，不能及时到账', warn: true })
    expect(optionHint(opt('alipay'), '0.00')).toEqual({ text: '即时到账', warn: false })
    expect(optionHint(opt('balance', { balance_cents: 5000 }), '50.00')).toEqual({ text: '可用 ¥50.00', warn: false })
    expect(optionHint(opt('balance', { available: false, reason: '余额不足' }), '5.00')).toEqual({ text: '可用 ¥5.00，余额不足', warn: false })
  })
})

describe('进收银台默认选中哪一种', () => {
  it('余额够就选余额；只剩要人工核对的方式时不预选；有即时通道时预选即时通道', () => {
    expect(preferredOption([opt('wechat', { manual: true }), opt('balance', { balance_cents: 9000 })], browser)).toBe('balance')
    const manual = [opt('wechat', { manual: true }), opt('alipay', { manual: true }), opt('bank')]
    expect(preferredOption(manual, browser)).toBeNull()
    expect(preferredOption([opt('wechat'), opt('alipay')], { wechat: false, alipay: true })).toBe('alipay')
  })
})

describe('带着订单号去兑换', () => {
  it('订单号只接受字母、数字、下划线和短横线', () => {
    expect(orderParam('MK20261129001')).toBe('MK20261129001')
    for (const bad of [null, undefined, '', 'abc', '../wallet', 'a/b/c/d', 'MK1?x=1']) expect(orderParam(bad)).toBeNull()
    expect(redeemPath('MK20261129001')).toBe('/redeem?order=MK20261129001')
    expect(redeemPath('../x')).toBe('/redeem')
  })
})

describe('收银台：卡密引导在最上面，微信支付宝写明不能及时到账', () => {
  const manual = [
    opt('wechat', { manual: true }),
    opt('alipay', { manual: true }),
    opt('bank', { available: false, reason: '暂未开通' }),
    opt('balance', { available: false, balance_cents: 0, reason: '余额不足' }),
  ]
  const page = html(
    <PayChooser order={order()} options={manual} picked={null} shopUrl="https://shop.example/x" hours="每天 10:00–22:00" onPick={() => {}} />,
  )

  it('卡密引导排在其他支付方式之前，带推荐标记、小铺链接和带订单号的兑换入口', () => {
    expect(page.indexOf('卡密支付')).toBeGreaterThan(-1)
    expect(page.indexOf('卡密支付')).toBeLessThan(page.indexOf('其他支付方式'))
    expect(page).toContain('href="https://shop.example/x"')
    expect(page).toContain('href="/redeem?order=MK20261129001"')
    expect(page).toContain('不能及时到账')
    expect(page).not.toContain('aria-checked="true"')
  })

  it('充值订单的引导说的是余额卡；无余额支付的套餐订单不提余额支付', () => {
    const recharge = html(<CardKeyGuide kind="recharge" orderNo="MK20261129001" shopUrl="https://shop.example/x" />)
    expect(recharge).toContain('去官方小铺购买余额卡')
    const plan = html(<CardKeyGuide kind="plan" orderNo="MK20261129001" shopUrl="https://shop.example/x" balancePay={false} />)
    expect(plan).not.toContain('余额支付')
  })
})

describe('收款码页与卡密兑换完成页', () => {
  const action = {
    type: 'manual_qr',
    code: 'wxp://f2f0test',
    method: 'wechat',
    info: { amount: '499.00', remark_code: 'A1B2', note: '' },
  } as unknown as PayAction

  it('收款码未提交前提示不能及时到账，提交后展示等待核对', () => {
    const before = html(<ManualQrView action={action} order={order()} hours="每天 10:00–22:00" onChange={() => {}} onOrder={() => {}} />)
    expect(before).toContain('不能及时到账')
    const after = html(
      <ManualQrView action={action} order={order({ claimed_paid_at: '2026-11-29T12:00:00Z' })} hours="每天 10:00–22:00" onChange={() => {}} onOrder={() => {}} />,
    )
    expect(after).not.toContain('不能及时到账')
    expect(after).toContain('已提交，客服核对到账后立即开通')
  })

  it('余额卡与套餐卡兑换完成后展示对应跳转按钮', () => {
    const balancePage = html(
      <RedeemDone done={order({ status: 1, kind: 'recharge', amount_cents: 5000 })} fromOrder="MK20261129001" onAgain={() => {}} />,
    )
    expect(balancePage).toContain('回到订单，用余额支付')
    expect(balancePage).toContain('href="/pay/MK20261129001"')

    const planPage = html(
      <RedeemDone done={order({ status: 1, kind: 'plan', days: 30 })} fromOrder="MK20261129001" onAgain={() => {}} />,
    )
    expect(planPage).toContain('查看套餐与用量')
    expect(planPage).toContain('不用再付')
  })
})
