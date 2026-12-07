/**
 * 支付环节的引导规则：优先引导用卡密（兑换后马上到账），微信、支付宝走个人收款码时要等客服人工核对，
 * 不能及时到账，要在选择前就说清楚。
 */
import type { PayOption } from '@/lib/types'

/** 付款后要等人工核对才到账的方式：个人收款码（微信 / 支付宝）和银行转账。测试通道和真实支付通道是即时的。 */
export function slowPay(o: Pick<PayOption, 'type' | 'manual'>): boolean {
  return o.type === 'bank' || ((o.type === 'wechat' || o.type === 'alipay') && !!o.manual)
}

/** 支付方式那一行的说明；warn 表示要用提醒色显示 */
export function optionHint(o: PayOption, balanceText: string): { text: string; warn: boolean } {
  if (o.type === 'balance') return { text: `可用 ¥${balanceText}${o.reason ? `，${o.reason}` : ''}`, warn: false }
  if (o.reason) return { text: o.reason, warn: false }
  if (o.type === 'bank') return { text: '人工核对，不能及时到账', warn: true }
  if (o.manual) return { text: '客服人工核对，不能及时到账', warn: true }
  return { text: '即时到账', warn: false }
}

/**
 * 进收银台默认选中哪一种：余额够就选余额（刚兑换完余额卡回来，直接付）；
 * 否则只在当前环境有即时到账的通道时预选它；只剩要人工核对的方式时不预选，让用户先看到卡密引导再自己选。
 */
export function preferredOption(options: readonly PayOption[], inApp: { wechat: boolean; alipay: boolean }): PayOption['type'] | null {
  const avail = options.filter((o) => o.available)
  const balance = avail.find((o) => o.type === 'balance')
  if (balance) return balance.type
  const instant = avail.filter((o) => !slowPay(o))
  const prefer = inApp.wechat ? 'wechat' : inApp.alipay ? 'alipay' : null
  return (instant.find((o) => o.type === prefer) || instant[0])?.type ?? null
}

/** 订单号只允许字母、数字、下划线和短横线，防止把别的地址带进站内跳转 */
export function orderParam(value: string | null | undefined): string | null {
  return value && /^[A-Za-z0-9_-]{4,64}$/.test(value) ? value : null
}

/** 从收银台去兑换卡密：带上订单号，兑换完能回到这笔订单 */
export const redeemPath = (orderNo?: string | null) => (orderParam(orderNo) ? `/redeem?order=${orderNo}` : '/redeem')
