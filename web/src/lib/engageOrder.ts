/**
 * 获客号回复评论时先回哪些（团队设置 engage.engage_order）：起草和发送都按这个顺序挑。
 * 和后端 api/mk/engage_order.py 的取值一一对应：newest 评论越新越先回（默认）/ score 意向分越高越先回 / oldest 先找到的先回。
 */
export type EngageOrder = 'newest' | 'score' | 'oldest'

/** 没设过、或者取值不认识时按这个来，和后端一致 */
export const DEFAULT_ENGAGE_ORDER: EngageOrder = 'newest'

export const ENGAGE_ORDER_OPTIONS: { value: EngageOrder; label: string }[] = [
  { value: 'newest', label: '评论越新越先回' },
  { value: 'score', label: '意向分越高越先回' },
  { value: 'oldest', label: '先找到的先回' },
]

export function isEngageOrder(v: unknown): v is EngageOrder {
  return v === 'newest' || v === 'score' || v === 'oldest'
}

/** 保存后的那句说明，和后端返回的措辞一致 */
export function engageOrderNote(v: EngageOrder): string {
  return `回复顺序改为：${ENGAGE_ORDER_OPTIONS.find((o) => o.value === v)?.label ?? v}`
}
