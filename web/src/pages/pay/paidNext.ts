import type { Order } from '@/lib/types'

export interface PaidNext {
  label: string
  to: string
}

/**
 * 支付成功页的主按钮去向：
 * - 套餐或云端加购位订单：前往「套餐与用量」查看最新有效期与额度；
 * - 充值订单：前往「钱包」查看入账余额。
 */
export function paidNext(order: Pick<Order, 'kind'>): PaidNext {
  if (order.kind === 'plan' || order.kind === 'addon') {
    return { label: '查看套餐与用量', to: '/plan' }
  }
  return { label: '查看钱包', to: '/wallet' }
}
