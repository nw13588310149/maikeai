import type { Plan, WorkspaceSubscription } from './types'

/** 限时套餐的截止日：停售时间是某天 0 点时，最后一天是前一天。例：12-11 00:00 停售 → “12月10日” */
export function saleEndText(endsAt: string | null | undefined): string | null {
  if (!endsAt) return null
  const end = new Date(endsAt)
  if (Number.isNaN(end.getTime())) return null
  const last = new Date(end.getTime() - 1)
  return `${last.getMonth() + 1}月${last.getDate()}日`
}

/** 够得上“长期套餐”的最短天数：低于它的短期套餐不参与“哪一档最划算”的比较 */
export const FEATURED_MIN_DAYS = 30

export function featuredPlan<T extends Pick<Plan, 'days' | 'per_day_cents'>>(plans: readonly T[]): T | undefined {
  let best: T | undefined
  for (const p of plans) {
    if (!(p.days >= FEATURED_MIN_DAYS)) continue
    if (!best || p.per_day_cents < best.per_day_cents || (p.per_day_cents === best.per_day_cents && p.days > best.days)) best = p
  }
  return best
}

export type PlanPurchaseKind = 'new' | 'renew' | 'upgrade' | 'downgrade_blocked'

export interface PlanPurchaseRule {
  kind: PlanPurchaseKind
  allowed: boolean
  buttonLabel: string
  hint: string
}

/**
 * 契约第 1 节套餐购买规则判断：
 * - 无有效订阅（或试用 tier=0）：新购生效
 * - 同档：到期时间顺延，额度更新为新套餐
 * - 更高档：立即生效，旧套餐剩余时长按价值折算成新套餐时长叠加
 * - 更低档且当前订阅未到期：下单时拒绝（到期后才能购买更低档）
 */
export function evaluatePlanPurchase(
  plan: Pick<Plan, 'tier' | 'days' | 'name'>,
  sub: Pick<WorkspaceSubscription, 'active' | 'tier' | 'plan_name'> | null | undefined,
): PlanPurchaseRule {
  if (!sub || !sub.active || sub.tier === 0) {
    return {
      kind: 'new',
      allowed: true,
      buttonLabel: '立即开通',
      hint: `购买后立即生效，有效期 ${plan.days} 天。`,
    }
  }
  if (plan.tier === sub.tier) {
    return {
      kind: 'renew',
      allowed: true,
      buttonLabel: '续费此档',
      hint: `同档续费：在当前到期时间基础上顺延 ${plan.days} 天，额度按此套餐更新。`,
    }
  }
  if (plan.tier > sub.tier) {
    return {
      kind: 'upgrade',
      allowed: true,
      buttonLabel: '升级此档',
      hint: `立即升级生效：当前「${sub.plan_name || '原套餐'}」剩余时长会按价值折算并叠加到新套餐里。`,
    }
  }
  return {
    kind: 'downgrade_blocked',
    allowed: false,
    buttonLabel: '到期后可换购',
    hint: '当前套餐尚未到期，到期后才能购买更低档位的套餐。',
  }
}
