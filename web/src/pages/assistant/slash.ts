/**
 * 快捷指令：在输入框里打 `/` 弹出的小菜单。
 * 选中后只是把对应的话填进输入框，不直接发，商家可以改了再发。
 */

export interface SlashCommand {
  /** 菜单里显示的名字，带斜杠 */
  name: string
  /** 填进输入框的话。以空格或冒号结尾的，是留给商家接着往下写的 */
  fill: string
  /** 一句话说明它干什么 */
  hint: string
}

export const SLASH_COMMANDS: SlashCommand[] = [
  { name: '/每天发几条', fill: '每天发 2 条', hint: '改每天发布的条数' },
  { name: '/发布时间', fill: '发布时间改到晚上 8 点', hint: '改几点发' },
  { name: '/做一条', fill: '做一条关于 的图文', hint: '让创作现在就做一条内容' },
  { name: '/生成图片', fill: '生成一张图：', hint: '单独生成一张图' },
  { name: '/战报', fill: '今天的战报', hint: '看今天团队做了什么' },
  { name: '/暂停', fill: '先暂停团队', hint: '整个团队先停下' },
  { name: '/找客户', fill: '打开获客，关键词改成 ', hint: '打开获客，定搜哪些词' },
  { name: '/加员工', fill: '加一个员工，负责 ', hint: '在团队里加一个自己的员工' },
]

/** 输入框里的字是不是在打指令：以 `/` 开头、还没有空格和换行。返回斜杠后面的字；不是就返回 null */
export function slashQuery(text: string): string | null {
  if (!text.startsWith('/')) return null
  const rest = text.slice(1)
  return /[\s]/.test(rest) ? null : rest
}

export function matchSlash(query: string): SlashCommand[] {
  const q = query.trim()
  if (!q) return SLASH_COMMANDS
  return SLASH_COMMANDS.filter((c) => c.name.slice(1).includes(q))
}

/**
 * 选中之后光标放哪：「做一条关于 的图文」这种中间留了空的，放在空格那里；其余放在最后。
 */
export function caretAfterFill(fill: string): number {
  const gap = fill.indexOf(' 的')
  return gap >= 0 && fill.startsWith('做一条关于') ? gap : fill.length
}
