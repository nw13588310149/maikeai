/**
 * 画布的排版和挪位置的算法。都是纯函数，不碰 React 和 React Flow，方便单独测。
 *
 * 画布上的顺序用一个 id 列表表示（从左到右）。保存时再把它换算成一组 `set …after` 指令：
 * 从左到右，每个自定义节点接到它前面那一位。按这个顺序发，中间任何一步都不会成环
 * （轮到某个节点时，它前面那一位已经接好了，顺着往前走只会经过更靠左的节点）。
 */

import type { Op } from '@/lib/studio'

/** 节点卡片的宽、两张卡片之间的空隙（连线和加号在这里） */
export const NODE_W = 220
export const NODE_GAP = 64
/** 总图里一位成员的卡片宽、间隔：比岗位画布挤一点，五个岗位加一个员工能一屏看全 */
export const MEMBER_W = 216
export const MEMBER_GAP = 48

/** 一条线从左到右排开，第 index 个的左上角 */
export function positionOf(index: number, width = NODE_W, gap = NODE_GAP): { x: number; y: number } {
  return { x: index * (width + gap), y: 0 }
}

/**
 * 把 id 放到 anchor 后面，其余的先后不变。anchor 是空串 = 放到最前面。
 * anchor 不在列表里、或者就是它自己：原样返回。
 */
export function placeAfter(order: readonly string[], id: string, anchor: string): string[] {
  if (id === anchor || !order.includes(id)) return [...order]
  const rest = order.filter((x) => x !== id)
  const at = anchor === '' ? 0 : rest.indexOf(anchor) + 1
  if (anchor !== '' && at === 0) return [...order]
  rest.splice(at, 0, id)
  return rest
}

/**
 * 拖完松手：按落点找它左边最近的那一位（左上角的 x 比落点小的里面最靠右的）。
 * 其他节点在拖的时候不动，所以它们的位置就是按当前顺序排出来的位置。
 * 左边一个都没有时返回空串（落在最前面）。
 */
export function leftNeighbor(order: readonly string[], id: string, dropX: number, width = NODE_W): string {
  let found = ''
  let best = -Infinity
  order.forEach((other, i) => {
    if (other === id) return
    const x = positionOf(i, width).x
    if (x < dropX && x > best) {
      best = x
      found = other
    }
  })
  return found
}

/**
 * 把画布上的顺序换算成挪位置的指令。
 * - `order`：现在想要的顺序（从左到右）
 * - `after`：已经保存过的自定义节点现在各自排在谁后面（id → after）；不在这张表里又不是固定节点的，是还没保存的新节点
 * - `fixed`：固定节点（系统节点）的 id，它们不能挪
 * - `path`：这个节点的 after 字段的路径，默认是岗位里的步骤；员工在链条上的位置传 `(id) => 'staff.<id>.after'`
 */
export function moveOps(
  owner: string,
  order: readonly string[],
  after: Readonly<Record<string, string>>,
  fixed: ReadonlySet<string>,
  path: (id: string) => string = (id) => `flow.${owner}.node.${id}.after`,
): Op[] {
  const ops: Op[] = []
  let prev = ''
  for (const id of order) {
    const saved = Object.prototype.hasOwnProperty.call(after, id)
    if (!fixed.has(id) && !saved) continue
    if (saved && after[id] !== prev) ops.push({ op: 'set', path: path(id), value: prev })
    prev = id
  }
  return ops
}
