/**
 * 助手的多个对话（契约第 25.2 节）：列表、新建、改名、删除，以及按对话 id 取状态、发消息。
 *
 * 主对话不在 `d.threads` 里：它仍然是 `d.main` 那份会话数据，对话 id 就是 `d.main.id`。
 * `d.threads` 里只有另开的对话，阶段固定是 ready。
 *
 * 给别的文件用的口子（签名不要改，可以加可选参数）：
 *   seedThreads(d: DemoDB, stage: StageKey): void        seed.ts 建完各阶段数据后调用
 *   threadsOut(d: DemoDB): Thread[]                      主对话排第一，其余按 updated_at 倒序
 *   threadState(d: DemoDB, t: ThreadRec): AssistantState  另开的对话 → 接口返回的形状
 *
 * `POST /assistant/threads/{id}/messages` 认三种请求体（发一句、重新回答、编辑后重发），
 * 整理消息和回答都在 handlers/assistant.ts（prepareTurn、replyStream），主对话和另开的对话走同一套。
 */

import type { AssistantState, Thread } from '../../lib/studio'
import { HOUR, iso, MINUTE } from '../clock'
import { fail, json, notFound, num, ok, str, stream } from '../http'
import type { DemoDB, StageKey, ThreadRec } from '../model'
import { on } from '../router'
import { db, nextId, save } from '../store'
import { checklistOut, stateOut, workflowOut } from '../views'
import { seedFlows } from '../workflow'
import { plainText } from '../writer'
import { addMessage, ensureMain, mainMessage, prepareTurn, quotaExhausted, replyNow, replyStream } from './assistant'

const TITLE_MAX = 30
const THREAD_LIMIT = 50
const NEW_TITLE = '新对话'
const MAIN_TITLE = '主对话'
/** 没手动改过名时，标题取第一条用户消息的前几个字 */
const AUTO_TITLE_LEN = 16
const OPENING = '想调整什么、想做什么，直接说。比如「每天发 2 条」「帮我写一条关于周末新品的」，或者问我今天的战报。'

/** 列表里的摘要：最后一句话，去掉 Markdown 记号。停下来没写出字的那种空消息往前找一条 */
function lastText(messages: { text: string }[]): string {
  for (let i = messages.length - 1; i >= 0; i--) {
    const text = plainText(messages[i].text)
    if (text) return text.slice(0, 60)
  }
  return ''
}

export function threadsOut(d: DemoDB): Thread[] {
  const main = ensureMain(d)
  const mainOut: Thread = {
    id: main.id,
    title: main.title || MAIN_TITLE,
    is_main: true,
    phase: main.phase,
    last_text: lastText(main.messages),
    updated_at: main.messages[main.messages.length - 1]?.created_at ?? main.created_at,
  }
  const rest = [...d.threads]
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) || b.id - a.id)
    .map((t): Thread => ({ id: t.id, title: t.title, is_main: false, phase: 'ready', last_text: lastText(t.messages), updated_at: t.updated_at }))
  return [mainOut, ...rest]
}

export function threadState(d: DemoDB, t: ThreadRec): AssistantState {
  return {
    session_id: t.id,
    phase: 'ready',
    messages: t.messages.slice(-50),
    profile: d.profile,
    workflow: workflowOut(d),
    checklist: d.workflow ? checklistOut(d) : null,
    gift: d.gift,
  }
}

/** 新建一条对话（不校验阶段和数量，给接口和 seedThreads 共用） */
export function newThread(d: DemoDB, title = ''): ThreadRec {
  const now = iso()
  const t: ThreadRec = { id: nextId('session'), title: title || NEW_TITLE, titled: !!title, messages: [], created_at: now, updated_at: now }
  addMessage(t, 'assistant', OPENING)
  d.threads.push(t)
  return t
}

function findThread(d: DemoDB, id: number): ThreadRec {
  const t = d.threads.find((x) => x.id === id)
  if (!t) notFound('这条对话')
  return t!
}

function titleOf(body: Record<string, unknown>): string {
  const title = str(body.title).trim()
  if (!title || title.length > TITLE_MAX) fail(400, 'invalid', `标题要 1 到 ${TITLE_MAX} 个字`, { title: `标题要 1 到 ${TITLE_MAX} 个字` })
  return title
}

/** 没手动改过名时，标题跟着第一条用户消息走（编辑了第一条也跟着变） */
function autoTitle(t: ThreadRec): void {
  if (t.titled) return
  const first = t.messages.find((m) => m.role === 'user')
  if (first) t.title = first.text.replace(/\s+/g, ' ').slice(0, AUTO_TITLE_LEN)
}

/**
 * 示例对话：已接账号之后的阶段，除主对话外放两条有内容的，让对话列表一打开不是空的。
 * 回复不是写死的，是让同一套规则现答一遍（replyNow），所以数字和当时的演示数据对得上；
 * 第二条真的改了发布时段、生成了一个版本，卡片上的「撤销」是好使的。
 */
export function seedThreads(d: DemoDB, stage: StageKey): void {
  if (stage === 'fresh' || stage === 'built' || !d.workflow) return
  // seed.ts 里 seedFlows 排在本函数后面，而它只把示例员工和示例要求同步进「当时最新」的那个版本快照。
  // 下面这条示例对话会生成一个新版本：不先放好示例数据的话，在这条对话里点撤销会回到一个没有它们的快照，示例员工就没了。
  // seedFlows 按 id 判重，这里先调一次、seed.ts 之后再调一次不会放重。
  seedFlows(d, stage)
  const now = Date.now()
  const play = (title: string, ask: string, at: number): ThreadRec => {
    const t = newThread(d, title)
    t.messages[0].created_at = iso(at - MINUTE)
    addMessage(t, 'user', ask).created_at = iso(at)
    replyNow(d, t, ask).created_at = iso(at + 4_000)
    t.created_at = iso(at - MINUTE)
    t.updated_at = iso(at + 4_000)
    return t
  }
  const before = d.revisions.length
  play('调整发布时间', '发布时间改成中午 12 点和晚上 8 点半', now - 5 * HOUR)
  // 这次修改的版本时间和对话对上
  if (d.revisions.length > before) d.revisions[0].created_at = iso(now - 5 * HOUR + 4_000)
  play('今天的战报', '今天怎么样', now - 25 * MINUTE)
}

// ───────── 接口 ─────────

on('GET', '/assistant/threads', () => json(threadsOut(db())))

on('POST', '/assistant/threads', ({ body }) => {
  const d = db()
  if (ensureMain(d).phase !== 'ready') fail(409, 'team_not_ready', '先把团队搭好，再开新的对话')
  if (d.threads.length + 1 >= THREAD_LIMIT) fail(400, 'thread_limit', `最多保留 ${THREAD_LIMIT} 条对话，先删掉几条不用的`)
  const title = body.title == null || str(body.title).trim() === '' ? '' : titleOf(body)
  return json(threadState(d, newThread(d, title)))
})

on('GET', '/assistant/threads/:id', ({ params }) => {
  const d = db()
  const main = ensureMain(d)
  const id = num(params.id)
  return json(id === main.id ? stateOut(main, d) : threadState(d, findThread(d, id)))
})

on('PUT', '/assistant/threads/:id', ({ params, body }) => {
  const d = db()
  const main = ensureMain(d)
  const id = num(params.id)
  const title = titleOf(body)
  if (id === main.id) main.title = title
  else {
    const t = findThread(d, id)
    t.title = title
    t.titled = true
  }
  return json(threadsOut(d).find((t) => t.id === id))
})

on('DELETE', '/assistant/threads/:id', ({ params }) => {
  const d = db()
  const id = num(params.id)
  if (id === ensureMain(d).id) fail(400, 'main_thread', '主对话不能删，团队就是在这里搭起来的')
  findThread(d, id)
  d.threads = d.threads.filter((t) => t.id !== id)
  return ok()
})

on('POST', '/assistant/threads/:id/messages', ({ params, body }) => {
  const d = db()
  const id = num(params.id)
  if (id === ensureMain(d).id) return mainMessage(d, body)
  const t = findThread(d, id)
  const turn = prepareTurn(d, t, body, true)
  autoTitle(t)
  t.updated_at = iso()
  return stream(async (out) => {
    if (quotaExhausted(d, out)) return
    if (d.subscription) d.subscription.ai_used += 1
    await replyStream(d, t, turn.text, turn.attachments, out)
    t.updated_at = iso()
    save()
  })
})
