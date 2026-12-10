/** 团队与工作流、启动清单、品牌画像、选题、战报（契约第 15.3–15.5、15.9、22 节）。 */

import type { Op, Revision, Team, Topic } from '../../lib/studio'
import { addDays, bjDay, dayOf, iso } from '../clock'
import { fail, json, notFound, num, posInt, str } from '../http'
import type { DemoDB, RevisionRec, Slots } from '../model'
import { on } from '../router'
import { planTopics } from '../sim'
import { db, nextId } from '../store'
import { checklistOut, platformName, teamOut, workflowOut } from '../views'
import { applyOps } from '../workflow'
import { buildCard, detectKind } from '../writer'

// 「自己加的要求」记进内容的制作记录（workflow.ts 的 applyFlowNotes）由 sim.ts 的 tick() 在推进制作进度之前直接调用，这里不用再注册。

/** `GET /team` 的返回。自己加的员工（契约第 26.3 节）已经在 views.ts 的 teamOut() 里带上。 */
function teamWithStaff(d: DemoDB = db()): Team {
  return teamOut(d)
}

export function revisionOut(r: RevisionRec): Revision {
  return { revision: r.revision, summary: r.summary, source: r.source, ops: r.ops, created_at: r.created_at }
}

function aliveAccountIds(d: DemoDB): number[] {
  return d.accounts.filter((a) => a.state !== 'removed').map((a) => a.id)
}

function pushRevision(d: DemoDB, summary: string, source: Revision['source'], ops: Op[], base?: number): RevisionRec {
  const wf = d.workflow!
  wf.revision += 1
  wf.updated_at = iso()
  const rec: RevisionRec = {
    revision: wf.revision,
    summary: summary.slice(0, 200),
    source,
    ops,
    created_at: iso(),
    snapshot: { definition: JSON.parse(JSON.stringify(wf.definition)), profile: d.profile ? JSON.parse(JSON.stringify(d.profile)) : null },
    ...(base ? { base } : {}),
  }
  d.revisions.unshift(rec)
  return rec
}

/** 对话和手动修改共用：校验、应用，至少应用了一条就生成新版本 */
export function commitOps(d: DemoDB, ops: Op[], source: Revision['source']): { revision: RevisionRec | null; rejected: { op: Op; reason: string }[]; summary: string } {
  if (!d.workflow) fail(404, 'workflow_missing', '团队还没搭建')
  const r = applyOps(d.workflow!.definition, d.profile, ops, aliveAccountIds(d))
  if (!r.applied.length) return { revision: null, rejected: r.rejected, summary: '' }
  d.workflow!.definition = r.definition
  if (r.profile) d.profile = { ...r.profile, updated_at: iso() }
  return { revision: pushRevision(d, r.summary, source, r.applied), rejected: r.rejected, summary: r.summary }
}

/** 第一个版本（搭建时生成） */
export function firstRevision(d: DemoDB): void {
  const wf = d.workflow!
  wf.revision = 0
  pushRevision(d, '搭好了团队：策划、创作、你来拍板、发布、获客', 'system', [])
}

function effective(d: DemoDB, r: RevisionRec | undefined): number {
  let cur = r
  for (let i = 0; i < 100 && cur?.source === 'undo' && cur.base; i++) {
    const base = cur.base
    cur = d.revisions.find((x) => x.revision === base)
  }
  return cur?.revision ?? 0
}

/** 撤销 = 把上一个版本的快照再应用一次，生成 source=undo 的新版本 */
export function undo(d: DemoDB): RevisionRec {
  if (!d.workflow) fail(404, 'workflow_missing', '团队还没搭建')
  const latest = d.revisions[0]
  const eff = effective(d, latest)
  const target = d.revisions.find((r) => r.revision === eff - 1)
  if (!target) fail(400, 'nothing_to_undo', '已经是最初的样子，没有可以撤销的改动')
  const undone = d.revisions.find((r) => r.revision === eff)
  d.workflow!.definition = JSON.parse(JSON.stringify(target!.snapshot.definition))
  if (target!.snapshot.profile) d.profile = { ...target!.snapshot.profile, updated_at: iso() }
  return pushRevision(d, `撤销了「${undone?.summary ?? '上一次改动'}」`, 'undo', [], target!.revision)
}

export function slotsFromProfile(d: DemoDB): Slots {
  const p = d.profile!
  return {
    kind: detectKind(`${p.industry} ${p.offering}`) ?? d.main?.slots.kind ?? 'generic',
    industry: p.industry,
    offering: p.offering,
    audience: p.audience,
    platforms: p.platforms,
    brand_name: p.brand_name,
    region: p.region,
    selling_points: p.selling_points,
    tone: p.tone,
    goal: p.goal,
  }
}

// ───────── 团队与工作流 ─────────

on('GET', '/team', () => json(teamWithStaff()))
on('GET', '/checklist', () => json(checklistOut()))

on('GET', '/workflow', () => {
  const wf = workflowOut()
  if (!wf) fail(404, 'workflow_missing', '团队还没搭建')
  return json(wf)
})

on('POST', '/workflow/ops', ({ body }) => {
  const d = db()
  const ops = Array.isArray(body.ops) ? (body.ops as Op[]) : []
  const r = commitOps(d, ops, 'user')
  return json({ workflow: workflowOut(d), team: teamWithStaff(d), revision: r.revision ? revisionOut(r.revision) : null, rejected: r.rejected })
})

on('POST', '/workflow/undo', () => {
  const d = db()
  const rec = undo(d)
  return json({ workflow: workflowOut(d), team: teamWithStaff(d), revision: revisionOut(rec) })
})

on('GET', '/workflow/revisions', ({ query }) => {
  const d = db()
  const page = posInt(query.get('page'), 1)
  const size = posInt(query.get('size'), 20, 100)
  return json({ total: d.revisions.length, items: d.revisions.slice((page - 1) * size, page * size).map(revisionOut) })
})

on('POST', '/workflow/pause', () => {
  const d = db()
  if (!d.workflow) fail(404, 'workflow_missing', '团队还没搭建')
  d.workflow!.status = 'paused'
  d.workflow!.updated_at = iso()
  return json(workflowOut(d))
}, { always: true })

on('POST', '/workflow/resume', () => {
  const d = db()
  if (!d.workflow) fail(404, 'workflow_missing', '团队还没搭建')
  d.workflow!.status = 'active'
  d.workflow!.updated_at = iso()
  return json(workflowOut(d))
})

// ───────── 品牌画像 ─────────

on('GET', '/profile', () => {
  const d = db()
  if (!d.profile) fail(404, 'profile_missing', '还没有品牌定位')
  return json(d.profile)
})

on('PUT', '/profile', ({ body }) => {
  const d = db()
  if (!d.profile) fail(404, 'profile_missing', '还没有品牌定位')
  const keys = ['brand_name', 'industry', 'offering', 'audience', 'selling_points', 'tone', 'goal', 'region', 'platforms']
  const ops: Op[] = keys.filter((k) => body[k] !== undefined).map((k) => ({ op: 'set', path: `profile.${k}`, value: body[k] }))
  if (d.workflow) {
    const r = commitOps(d, ops, 'user')
    if (r.rejected.length && !r.revision) fail(400, 'invalid', r.rejected[0].reason)
  } else {
    for (const op of ops) (d.profile as unknown as Record<string, unknown>)[op.path.slice(8)] = op.value
    d.profile!.updated_at = iso()
  }
  return json(d.profile)
})

on('POST', '/profile/card', () => {
  const d = db()
  if (!d.profile) fail(404, 'profile_missing', '还没有品牌定位')
  d.profile = { ...d.profile!, card: buildCard(slotsFromProfile(d)), updated_at: iso() }
  if (d.subscription) d.subscription.ai_used += 10
  return json(d.profile)
})

// ───────── 选题 ─────────

const visible = (t: Topic) => t.status !== 'skipped'

on('GET', '/topics', ({ query }) => {
  const from = query.get('from') || bjDay()
  const to = query.get('to') || addDays(from, 13)
  const items = db().topics.filter((t) => visible(t) && t.planned_date >= from && t.planned_date <= to).sort((a, b) => a.planned_date.localeCompare(b.planned_date) || a.id - b.id)
  return json(items)
})

on('POST', '/topics/generate', () => {
  const d = db()
  if (!d.workflow) fail(404, 'workflow_missing', '团队还没搭建')
  planTopics(d, 'ai')
  if (d.subscription) d.subscription.ai_used += 10
  const from = bjDay()
  const to = addDays(from, 6)
  return json(d.topics.filter((t) => visible(t) && t.planned_date >= from && t.planned_date <= to).sort((a, b) => a.planned_date.localeCompare(b.planned_date)))
})

on('POST', '/topics', ({ body }) => {
  const d = db()
  const title = str(body.title).trim()
  if (!title) fail(400, 'invalid', '题目不能为空', { title: '题目不能为空' })
  const t: Topic = {
    id: nextId('topic'),
    pillar: str(body.pillar).slice(0, 40),
    title: title.slice(0, 120),
    angle: str(body.angle).slice(0, 300),
    format: (['image_text', 'mix_cut', 'ai_video'].includes(str(body.format)) ? str(body.format) : 'image_text') as Topic['format'],
    planned_date: /^\d{4}-\d{2}-\d{2}$/.test(str(body.planned_date)) ? str(body.planned_date) : bjDay(),
    status: 'planned',
    content_id: null,
    origin: 'user',
  }
  d.topics.push(t)
  return json(t)
})

on('PUT', '/topics/:id', ({ params, body }) => {
  const t = db().topics.find((x) => x.id === num(params.id))
  if (!t) notFound('选题')
  if (typeof body.title === 'string' && body.title.trim()) t!.title = body.title.trim().slice(0, 120)
  if (typeof body.pillar === 'string') t!.pillar = body.pillar.slice(0, 40)
  if (typeof body.angle === 'string') t!.angle = body.angle.slice(0, 300)
  if (typeof body.format === 'string' && ['image_text', 'mix_cut', 'ai_video'].includes(body.format)) t!.format = body.format as Topic['format']
  if (typeof body.planned_date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(body.planned_date)) t!.planned_date = body.planned_date
  return json(t)
})

on('DELETE', '/topics/:id', ({ params }) => {
  const t = db().topics.find((x) => x.id === num(params.id))
  if (!t) notFound('选题')
  if (t!.status === 'used') fail(400, 'topic_used', '这个选题已经做成内容了，去内容里删除')
  t!.status = 'skipped'
  return json({ ok: true })
})

// ───────── 战报（数字全部来自记录，saved_minutes = Σ count × minutes_each） ─────────

const BASIS = [
  { key: 'post', label: '写一条图文', minutes_each: 40 },
  { key: 'video', label: '做一条视频', minutes_each: 90 },
  { key: 'publish', label: '发布一次', minutes_each: 5 },
  { key: 'reply', label: '回复一条评论', minutes_each: 2 },
  { key: 'screen', label: '筛一条评论', minutes_each: 0.5 },
]

export function reportFor(d: DemoDB, day: string) {
  const produced = d.contents.filter((c) => c.status !== 'archived' && dayOf(c.produced_at) === day)
  const posts = produced.filter((c) => c.format === 'image_text').length
  const videos = produced.length - posts
  const published = d.publications.filter((p) => p.state === 'published' && dayOf(p.published_at) === day)
  const replies = d.actions.filter((a) => a.state === 'sent' && dayOf(a.sent_at) === day).length
  const leads = d.leads.filter((l) => dayOf(l.created_at) === day)
  const counts: Record<string, number> = { post: posts, video: videos, publish: published.length, reply: replies, screen: leads.length }
  const basis = BASIS.map((b) => ({ ...b, count: counts[b.key] }))
  const saved = Math.round(basis.reduce((s, b) => s + b.count * b.minutes_each, 0))
  const highlights: string[] = []
  for (const p of published.slice(0, 2)) {
    const c = d.contents.find((x) => x.id === p.content_id)
    highlights.push(`《${c?.title ?? ''}》发到了${platformName(p.platform)}`)
  }
  if (produced.length) highlights.push(`创作做好了 ${produced.length} 条内容`)
  const top = leads.filter((l) => (l.score ?? 0) >= 80)
  if (top.length) highlights.push(`评论区找到 ${top.length} 位意向明确的客人`)
  return {
    day,
    produced: produced.length,
    published: published.length,
    replies,
    leads: leads.length,
    qualified: leads.filter((l) => (l.score ?? 0) >= 60).length,
    won: 0,
    saved_minutes: saved,
    basis,
    highlights,
    top_content: [],
  }
}

on('GET', '/report', ({ query }) => json(reportFor(db(), query.get('day') || bjDay())))

on('GET', '/report/recent', ({ query }) => {
  const d = db()
  const n = posInt(query.get('days'), 7, 31)
  const today = bjDay()
  return json(Array.from({ length: n }, (_, i) => {
    const r = reportFor(d, addDays(today, i - n + 1))
    return { day: r.day, produced: r.produced, published: r.published, replies: r.replies, leads: r.leads, saved_minutes: r.saved_minutes }
  }))
})
