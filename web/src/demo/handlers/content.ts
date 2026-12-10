/**
 * 内容、发布记录、素材库、截图（契约第 15.6–15.8 节，第 27 节对这几个接口的改动）。
 *
 * 第 27 节的两处改动在这里的做法：
 * - `POST /contents` 的 `video_asset_id`：用一段已有的视频直接做成一条内容，制作步骤只剩写文案和做封面。
 * - `asset_ids` 里允许出现 AI 生成的图片。sim.ts 的配图步骤只认商家上传的图（它是共用文件，这里不改），
 *   所以把指定的 AI 图记在内容的 `extra.pin_image_ids` 上，等配图步骤做完，由下面的 pinPickedImages 换上去。
 * 被用进内容的草稿素材顺手转正（draft=false），免得 30 天后被清掉。
 */

import type { ContentFormat, Shot } from '../../lib/studio'
import { DAY, iso, rand } from '../clock'
import { fail, json, notFound, num, paged, str, type Result } from '../http'
import { pictureSvg, screenshotSvg } from '../images'
import type { AssetRec, ContentRec, DemoDB, PubRec } from '../model'
import { on } from '../router'
import { addPublication, approveContent, createContent, nextSlot, registerTick, startGen } from '../sim'
import { db, getFile, nextId, putBlob, putFile } from '../store'
import { assetDraftFilter, assetOut, contentOut, PLATFORMS, platformsOf, pubOut, stageOf, usableAccounts } from '../views'
import { getStage } from '../workflow'
import { checkPost, rewritePost } from '../writer'
import { generationImage } from './generations'

const FORMATS: ContentFormat[] = ['image_text', 'mix_cut', 'ai_video']
/** 一条图文最多带几张指定的图 */
const MAX_PICKED = 9
const FIXED_VIDEO_TEXT = '这条用的是现成的视频，没有可以重做或重剪的画面。想换一段，回生成工作台重新生成'

/**
 * 配图步骤做完之后，把商家指定的图（包括 AI 生成的）按他选的顺序排在最前面，不够张数的用配图步骤出的图补。
 * 被挤掉的、别处也没用到的 AI 配图一并删掉，不在素材库里留下没人要的图。
 */
function pinPickedImages(d: DemoDB): void {
  for (const c of d.contents) {
    const pins = c.extra?.pin_image_ids as number[] | undefined
    if (!pins?.length || c.extra?.pinned || c.format !== 'image_text') continue
    if (!c.progress.some((p) => p.key === 'images' && p.state === 'done')) continue
    const usable = (id: number) => d.assets.some((a) => a.id === id && !a.deleted && a.kind === 'image')
    const picked = c.asset_ids.filter(usable).slice(0, MAX_PICKED)
    const target = Math.max(picked.length, c.image_ids.length)
    const next = [...picked, ...c.image_ids.filter((id) => !picked.includes(id))].slice(0, target)
    for (const id of c.image_ids) {
      if (next.includes(id)) continue
      const a = d.assets.find((x) => x.id === id)
      const usedElsewhere = d.contents.some((o) => o.id !== c.id && (o.image_ids.includes(id) || o.cover_id === id))
      if (a && a.source === 'ai' && !usedElsewhere) a.deleted = true
    }
    c.image_ids = next
    c.declare_ai = next.some((id) => d.assets.find((a) => a.id === id)?.source === 'ai')
    c.extra = { ...c.extra, pinned: true }
  }
}

registerTick(pinPickedImages)

function findContent(id: string): ContentRec {
  const c = db().contents.find((x) => x.id === num(id) && x.status !== 'archived')
  if (!c) notFound('内容')
  return c!
}

function findPub(id: string): PubRec {
  const p = db().publications.find((x) => x.id === num(id))
  if (!p) notFound('发布记录')
  return p!
}

const out = (c: ContentRec): Result => json(contentOut(c))

/** 内容页的平台分栏：`none` 是还没定平台、也没排过任何账号的 */
function inPlatform(d: DemoDB, c: ContentRec, platform: string | null): boolean {
  if (!platform) return true
  const codes = platformsOf(c, d.publications.filter((p) => p.content_id === c.id))
  return platform === 'none' ? !codes.length : codes.includes(platform)
}

/** 还算数的发布记录（和 sim.ts 的 LIVE 一致）：这些账号上不再重复排 */
const LIVE_PUB: PubRec['state'][] = ['scheduled', 'queued', 'publishing', 'published', 'uncertain']

// ───────── 内容 ─────────

on('GET', '/contents', ({ query }) => {
  const d = db()
  const stage = query.get('stage')
  const format = query.get('format')
  const q = (query.get('q') || '').trim()
  const items = d.contents
    .filter((c) => c.status !== 'archived' && c.status !== 'rejected')
    .filter((c) => !stage || stageOf(c, d.publications.filter((p) => p.content_id === c.id)) === stage)
    .filter((c) => !format || c.format === format)
    .filter((c) => inPlatform(d, c, query.get('platform')))
    .filter((c) => !q || c.title.includes(q) || c.body.includes(q) || c.hashtags.some((t) => t.includes(q)))
    .sort((a, b) => b.id - a.id)
  const page = paged(items, query)
  return json({ ...page, items: page.items.map((c) => contentOut(c, d)) })
})

on('GET', '/contents/counts', ({ query }) => {
  const d = db()
  const counts = { producing: 0, review: 0, scheduled: 0, published: 0, problem: 0 }
  for (const c of d.contents) {
    if (c.status === 'archived' || c.status === 'rejected' || !inPlatform(d, c, query.get('platform'))) continue
    counts[stageOf(c, d.publications.filter((p) => p.content_id === c.id))] += 1
  }
  return json(counts)
})

on('GET', '/contents/platforms', () => {
  const d = db()
  const n: Record<string, number> = { all: 0, none: 0 }
  for (const c of d.contents) {
    if (c.status === 'archived' || c.status === 'rejected') continue
    n.all += 1
    const codes = platformsOf(c, d.publications.filter((p) => p.content_id === c.id))
    if (!codes.length) n.none += 1
    for (const code of codes) n[code] = (n[code] ?? 0) + 1
  }
  return json(n)
})

on('GET', '/contents/:id', ({ params }) => out(findContent(params.id)))

on('POST', '/contents', ({ body }) => {
  const d = db()
  const format = FORMATS.includes(str(body.format) as ContentFormat) ? (str(body.format) as ContentFormat) : 'image_text'
  const topic = d.topics.find((t) => t.id === num(body.topic_id))
  const title = topic?.title || str(body.topic).trim()
  if (!title) fail(400, 'invalid', '先说说要做什么', { topic: '先说说要做什么' })
  const brief = body.brief
  const instruction = typeof brief === 'string' ? brief : brief && typeof brief === 'object' ? str((brief as Record<string, unknown>).instruction) : ''
  const assetIds = Array.isArray(body.asset_ids) ? (body.asset_ids as unknown[]).map((x) => num(x)).filter(Boolean) : []
  const platforms: string[] = []
  for (const raw of Array.isArray(body.platforms) ? (body.platforms as unknown[]) : []) {
    const code = str(raw).trim()
    if (!PLATFORMS.some((p) => p.code === code)) fail(400, 'invalid_platform', '选的平台不支持', { platforms: '选的平台不支持' })
    if (!platforms.includes(code)) platforms.push(code)
  }
  const pillar = topic?.pillar ?? (d.workflow ? getStage(d.workflow.definition, 'plan').pillars[0] : '') ?? ''
  const live = (id: number) => d.assets.find((a) => a.id === id && !a.deleted)

  // 用一段已有的视频直接做成一条内容（契约第 27 节）：形式只能是视频，步骤只剩写文案和做封面
  if (body.video_asset_id != null) {
    const video = live(num(body.video_asset_id))
    if (!video || video.kind !== 'video') fail(400, 'invalid', '这段视频不在素材库里，换一段再试', { video_asset_id: '这段视频不在素材库里' })
    const v = video!
    const videoFormat: ContentFormat = format === 'image_text' ? (v.source === 'ai' ? 'ai_video' : 'mix_cut') : format
    const c = createContent(d, { format: videoFormat, topic: title, angle: topic?.angle, pillar, topic_id: topic?.id ?? null, origin: topic ? 'plan' : 'manual', instruction, platforms })
    const steps = [
      { key: 'write', label: '写文案', ms: rand(2200, 3200) },
      { key: 'cover', label: '做封面', ms: rand(1000, 1600) },
    ]
    c.gen = { start: Date.now(), steps }
    c.progress = steps.map((s, i) => ({ key: s.key, label: s.label, state: i === 0 ? 'running' : 'pending' }))
    c.video_id = v.id
    c.declare_ai = v.source === 'ai'
    c.extra = { video_asset_id: v.id }
    v.draft = false
    if (d.subscription) d.subscription.ai_used += 10
    return out(c)
  }

  const c = createContent(d, { format, topic: title, angle: topic?.angle, pillar, topic_id: topic?.id ?? null, origin: topic ? 'plan' : 'manual', instruction, asset_ids: assetIds, platforms })
  // 指定的图里有 AI 生成的：记下来，配图步骤做完后由 pinPickedImages 换上去
  const aiPicked = assetIds.filter((id) => {
    const a = live(id)
    return !!a && a.kind === 'image' && a.source !== 'upload'
  })
  if (aiPicked.length && format === 'image_text') {
    c.extra = { pin_image_ids: aiPicked }
    for (const id of aiPicked) live(id)!.draft = false
  }
  if (d.subscription) d.subscription.ai_used += 10
  return out(c)
})

function editable(c: ContentRec): boolean {
  if (c.status === 'draft') return true
  if (c.status !== 'approved') return false
  return !db().publications.some((p) => p.content_id === c.id && ['queued', 'publishing', 'published'].includes(p.state))
}

on('PUT', '/contents/:id', ({ params, body }) => {
  const c = findContent(params.id)
  if (!editable(c)) fail(400, 'not_editable', '这条已经在发或者发出去了，不能再改')
  if (typeof body.title === 'string') c.title = body.title.slice(0, 120)
  if (typeof body.body === 'string') c.body = body.body
  if (Array.isArray(body.hashtags)) c.hashtags = (body.hashtags as unknown[]).map((x) => str(x).replace(/^#/, '')).filter(Boolean).slice(0, 10)
  if (Array.isArray(body.image_ids)) c.image_ids = (body.image_ids as unknown[]).map((x) => num(x)).filter(Boolean)
  if (body.cover_id !== undefined) c.cover_id = body.cover_id == null ? null : num(body.cover_id)
  c.check = checkPost(c.title, c.body)
  c.updated_at = iso()
  return out(c)
})

on('POST', '/contents/:id/rewrite', ({ params, body }) => {
  const c = findContent(params.id)
  if (!editable(c)) fail(400, 'not_editable', '这条已经在发或者发出去了，不能再改')
  const instruction = str(body.instruction).trim()
  if (!instruction) fail(400, 'invalid', '说一句想怎么改', { instruction: '说一句想怎么改' })
  const r = rewritePost(c, instruction)
  c.title = r.title
  c.body = r.body
  c.hashtags = r.hashtags
  c.check = checkPost(c.title, c.body)
  c.updated_at = iso()
  if (db().subscription) db().subscription!.ai_used += 5
  return out(c)
})

on('POST', '/contents/:id/regenerate', ({ params, body }) => {
  const c = findContent(params.id)
  if (c.status === 'generating') fail(400, 'busy', '这条正在做，等它做完再说')
  if (!['draft', 'failed', 'approved'].includes(c.status) || !editable(c) && c.status !== 'failed') fail(400, 'not_editable', '这条已经在发或者发出去了，不能重做')
  const part = ['text', 'images', 'video', 'all'].includes(str(body.part)) ? str(body.part) : 'all'
  // 直接用现成视频做的内容没有脚本和分镜可重做：整条重做只重写文案，视频还是那一段
  const fixedVideo = c.extra?.video_asset_id != null
  if (fixedVideo && part === 'video') fail(400, 'invalid', FIXED_VIDEO_TEXT)
  db().publications.filter((p) => p.content_id === c.id && p.state === 'scheduled').forEach((p) => (p.state = 'cancelled'))
  c.approved_at = c.status === 'approved' ? null : c.approved_at
  startGen(c, fixedVideo ? 'text' : part)
  if (fixedVideo) {
    // sim.ts 给视频形式的「重写文案」排的是写脚本那一步；这里换成只写文案，免得凭空多出一份分镜
    const ms = c.gen?.steps[0]?.ms ?? 2600
    c.gen = { start: Date.now(), steps: [{ key: 'write', label: '写文案', ms }] }
    c.progress = [{ key: 'write', label: '写文案', state: 'running' }]
  }
  // 换一组图之后，商家指定的图要重新排到前面
  if (c.extra?.pin_image_ids && (part === 'images' || part === 'all')) c.extra = { ...c.extra, pinned: false }
  return out(c)
})

on('PUT', '/contents/:id/script', ({ params, body }) => {
  const c = findContent(params.id)
  if (c.format === 'image_text') fail(400, 'invalid', '图文没有脚本')
  if (c.extra?.video_asset_id != null) fail(400, 'invalid', FIXED_VIDEO_TEXT)
  const shots = Array.isArray(body.shots) ? (body.shots as Shot[]) : []
  c.script = { voice: c.script?.voice ?? '', shots }
  startGen(c, 'recut')
  return out(c)
})

on('POST', '/contents/:id/recut', ({ params, body }) => {
  const c = findContent(params.id)
  if (c.format === 'image_text') fail(400, 'invalid', '图文不需要重剪')
  if (c.extra?.video_asset_id != null) fail(400, 'invalid', FIXED_VIDEO_TEXT)
  c.instruction = str(body.instruction)
  startGen(c, 'recut')
  if (db().subscription) db().subscription!.ai_used += 5
  return out(c)
})

on('POST', '/contents/:id/approve', ({ params, body }) => {
  const d = db()
  const c = findContent(params.id)
  if (c.status !== 'draft') fail(400, 'not_draft', '只有待确认的内容能通过')
  if (c.check && !c.check.ok) fail(400, 'check_blocked', '内容里有不能发的词，改掉之后再通过')
  const ids = Array.isArray(body.account_ids) ? (body.account_ids as unknown[]).map((x) => num(x)) : undefined
  approveContent(d, c, ids, typeof body.scheduled_at === 'string' ? body.scheduled_at : undefined)
  return out(c)
})

// 发到选定的账号：现在发、定时发，或者把已经确认、发过的内容再发到别的账号。规则和后端 publish_item 一样
on('POST', '/contents/:id/publish', ({ params, body }) => {
  const d = db()
  const c = findContent(params.id)
  const ids = Array.isArray(body.account_ids) ? (body.account_ids as unknown[]).map((x) => num(x)).filter(Boolean) : []
  if (!ids.length) fail(400, 'account_required', '先选一个要发的账号')
  const now = Date.now()
  let at = typeof body.scheduled_at === 'string' ? Date.parse(body.scheduled_at) : NaN
  if (!Number.isNaN(at) && at < now) at = now
  if (!Number.isNaN(at) && at > now + 30 * DAY) fail(400, 'invalid_time', '定时最多排到 30 天以内')
  if (c.status !== 'draft' && c.status !== 'approved') fail(400, 'invalid_state', '这条内容现在不能发布，等它做好、你确认后再发')
  if (c.check && !c.check.ok) fail(400, 'content_check_failed', '文案里有不能发的内容，改掉之后再发')
  const fresh = usableAccounts(d).filter((a) => ids.includes(a.id) && !d.publications.some((p) => p.content_id === c.id && p.account_id === a.id && LIVE_PUB.includes(p.state)))
  if (!fresh.length) fail(409, 'already_scheduled', '选的账号上已经排过或发过这条了')
  const approvedAt = c.status === 'approved' ? c.approved_at : null
  approveContent(d, c, fresh.map((a) => a.id), Number.isNaN(at) ? undefined : iso(at))
  if (approvedAt) c.approved_at = approvedAt
  return out(c)
})

on('POST', '/contents/:id/reject', ({ params }) => {
  const c = findContent(params.id)
  if (!['draft', 'approved'].includes(c.status)) fail(400, 'invalid', '这条现在不能驳回')
  c.status = 'rejected'
  c.updated_at = iso()
  db().publications.filter((p) => p.content_id === c.id && (p.state === 'scheduled' || p.state === 'queued')).forEach((p) => (p.state = 'cancelled'))
  return out(c)
}, { always: true })

on('DELETE', '/contents/:id', ({ params }) => {
  const d = db()
  const c = findContent(params.id)
  c.status = 'archived'
  c.updated_at = iso()
  d.publications.filter((p) => p.content_id === c.id && (p.state === 'scheduled' || p.state === 'queued')).forEach((p) => (p.state = 'cancelled'))
  if (c.topic_id) {
    const t = d.topics.find((x) => x.id === c.topic_id)
    if (t && t.content_id === c.id) t.status = 'skipped'
  }
  return json({ ok: true })
}, { always: true })

// ───────── 发布记录 ─────────

on('GET', '/publications', ({ query }) => {
  const d = db()
  const from = query.get('from')
  const to = query.get('to')
  const state = query.get('state')
  const accountId = query.get('account_id')
  const fromMs = from ? Date.parse(`${from}T00:00:00+08:00`) : -Infinity
  const toMs = to ? Date.parse(`${to}T00:00:00+08:00`) + DAY : Infinity
  const items = d.publications
    .filter((p) => p.state !== 'cancelled' || state === 'cancelled')
    .filter((p) => {
      const t = Date.parse(p.scheduled_at ?? p.published_at ?? p.created_at)
      return t >= fromMs && t < toMs
    })
    .filter((p) => !state || state.split(',').includes(p.state))
    .filter((p) => !accountId || p.account_id === num(accountId))
    .filter((p) => d.contents.some((c) => c.id === p.content_id && c.status !== 'archived'))
    .sort((a, b) => Date.parse(a.scheduled_at ?? '') - Date.parse(b.scheduled_at ?? ''))
  return json(items.map((p) => pubOut(p, d)))
})

on('PUT', '/publications/:id', ({ params, body }) => {
  const p = findPub(params.id)
  if (p.state !== 'scheduled') fail(400, 'invalid_state', '只有还没开始发的才能改时间')
  const t = Date.parse(str(body.scheduled_at))
  if (Number.isNaN(t)) fail(400, 'invalid', '时间不对', { scheduled_at: '时间不对' })
  p.scheduled_at = iso(Math.max(t, Date.now()))
  p.updated_at = iso()
  return json(pubOut(p))
})

on('POST', '/publications/:id/now', ({ params }) => {
  const p = findPub(params.id)
  if (p.state !== 'scheduled') fail(400, 'invalid_state', '只有还没开始发的才能改成现在发')
  p.scheduled_at = iso()
  p.updated_at = iso()
  return json(pubOut(p))
})

on('POST', '/publications/:id/cancel', ({ params }) => {
  const p = findPub(params.id)
  if (p.state !== 'scheduled' && p.state !== 'queued') fail(400, 'invalid_state', '已经在发了，取消不了')
  p.state = 'cancelled'
  p.updated_at = iso()
  return json(pubOut(p))
}, { always: true })

on('POST', '/publications/:id/retry', ({ params }) => {
  const d = db()
  const p = findPub(params.id)
  if (p.state !== 'failed') fail(400, 'invalid_state', '只有没发出去的才能重试')
  const c = d.contents.find((x) => x.id === p.content_id)!
  const acc = d.accounts.find((a) => a.id === p.account_id)
  if (!acc) notFound('账号')
  const np = addPublication(d, c, acc!, nextSlot(d, acc!.id, Date.now() + 30_000))
  return json(pubOut(np))
})

on('POST', '/publications/:id/resolve', ({ params, body }) => {
  const p = findPub(params.id)
  if (p.state !== 'uncertain') fail(400, 'invalid_state', '只有要核对的记录能改')
  p.state = str(body.result) === 'published' ? 'published' : 'failed'
  if (p.state === 'published') {
    p.published_at = p.published_at ?? iso()
    if (typeof body.url === 'string' && body.url) p.url = body.url
  } else {
    p.error_code = p.error_code ?? 'rejected'
    p.error = p.error ?? '你核对后标记为没发出去'
  }
  p.updated_at = iso()
  return json(pubOut(p))
})

// ───────── 素材库 ─────────

const QUOTA = 2 * 1024 * 1024 * 1024

on('GET', '/assets', ({ query }) => {
  const d = db()
  const kind = query.get('kind')
  const source = query.get('source')
  const q = (query.get('q') || '').trim()
  const items = d.assets
    .filter((a) => !a.deleted)
    // 生成工作台的草稿结果默认不出现在素材列表里，带 draft=1 时只返回草稿（契约第 27 节）
    .filter(assetDraftFilter(query.get('draft')))
    .filter((a) => !kind || a.kind === kind)
    .filter((a) => !source || source.split(',').includes(a.source))
    .filter((a) => !q || a.name.includes(q) || a.description.includes(q) || a.tags.some((t) => t.includes(q)))
    .sort((a, b) => b.id - a.id)
  const page = paged(items, query)
  return json({ ...page, items: page.items.map((a) => assetOut(a, d)) })
})

on('GET', '/assets/usage', () => json({ used_bytes: db().assets.filter((a) => !a.deleted).reduce((s, a) => s + a.size, 0), quota_bytes: QUOTA }))

const TAG_WORDS: [RegExp, string[]][] = [
  [/面包|bread|欧包|吐司|toast/i, ['面包', '刚出炉']],
  [/蛋糕|cake/i, ['蛋糕', '甜品']],
  [/咖啡|coffee|latte/i, ['咖啡', '饮品']],
  [/店|门头|shop|store/i, ['门店', '店面']],
  [/人|老板|师傅|staff|people/i, ['店里的人']],
  [/菜|饭|food|dish/i, ['菜品']],
]

function guessTags(name: string, kind: AssetRec['kind']): { tags: string[]; description: string } {
  const tags = new Set<string>()
  for (const [re, words] of TAG_WORDS) if (re.test(name)) words.forEach((w) => tags.add(w))
  if (kind === 'video') ['店里实拍', '竖屏'].forEach((w) => tags.add(w))
  else ['店里实拍', '暖色调', '自然光'].forEach((w) => tags.add(w))
  const base = name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim()
  const description = kind === 'video' ? `一段店里的实拍视频，${base ? `内容是「${base.slice(0, 16)}」，` : ''}画面稳定，适合做混剪` : `店里的实拍照片，${base ? `拍的是「${base.slice(0, 16)}」，` : ''}光线柔和，可以当图文配图`
  return { tags: Array.from(tags).slice(0, 6), description }
}

function readImage(file: File): Promise<{ url: string; width: number; height: number } | null> {
  if (typeof document === 'undefined' || typeof createImageBitmap === 'undefined') return Promise.resolve(null)
  return createImageBitmap(file)
    .then((bmp) => {
      const scale = Math.min(1, 720 / Math.max(bmp.width, bmp.height))
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(bmp.width * scale)
      canvas.height = Math.round(bmp.height * scale)
      canvas.getContext('2d')!.drawImage(bmp, 0, 0, canvas.width, canvas.height)
      return { url: canvas.toDataURL('image/jpeg', 0.82), width: bmp.width, height: bmp.height }
    })
    .catch(() => null)
}

on('POST', '/assets', async ({ form }) => {
  const d = db()
  const file = form?.get('file')
  if (!file || typeof file === 'string') fail(400, 'invalid', '没有收到文件')
  const f = file as File
  const mime = f.type || ''
  const kind: AssetRec['kind'] | null = /^image\/(jpeg|png|webp)$/.test(mime) ? 'image' : /^video\/(mp4|quicktime)$/.test(mime) ? 'video' : /^audio\//.test(mime) ? 'audio' : null
  if (!kind) fail(400, 'unsupported_file', '只支持 jpg、png、webp 图片，mp4、mov 视频和 mp3、wav、m4a 音频')
  const limit = kind === 'video' ? 300 : 20
  if (f.size > limit * 1024 * 1024) fail(400, 'file_too_large', `${kind === 'video' ? '视频' : '图片'}不能超过 ${limit} MB`)
  const used = d.assets.filter((a) => !a.deleted).reduce((s, a) => s + a.size, 0)
  if (used + f.size > QUOTA) fail(400, 'storage_full', '素材库的容量用完了。')
  const same = d.assets.find((a) => !a.deleted && a.name === f.name && a.size === f.size)
  if (same) return json(assetOut(same, d))
  const img = kind === 'image' ? await readImage(f) : null
  const rec: AssetRec = {
    id: nextId('asset'),
    kind: kind!,
    source: 'upload',
    name: f.name.slice(0, 120),
    mime,
    size: f.size,
    width: img?.width ?? (kind === 'video' ? 1080 : null),
    height: img?.height ?? (kind === 'video' ? 1920 : null),
    duration_ms: kind === 'video' ? 15_000 : null,
    tags: [],
    description: '',
    status: 'processing',
    created_at: iso(),
    ready_at: Date.now() + 2500,
    pending: guessTags(f.name, kind!),
    deleted: false,
    tone: d.assets.length % 8,
    label: f.name.replace(/\.[^.]+$/, '').slice(0, 12),
  }
  d.assets.push(rec)
  if (img) putFile(rec.id, img.url)
  else if (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') putBlob(rec.id, URL.createObjectURL(f))
  return json(assetOut(rec, d))
})

function findAsset(id: string): AssetRec {
  const a = db().assets.find((x) => x.id === num(id) && !x.deleted)
  if (!a) notFound('素材')
  return a!
}

on('PUT', '/assets/:id', ({ params, body }) => {
  const a = findAsset(params.id)
  if (typeof body.name === 'string' && body.name.trim()) a.name = body.name.trim().slice(0, 120)
  if (Array.isArray(body.tags)) a.tags = (body.tags as unknown[]).map((x) => str(x).trim()).filter(Boolean).slice(0, 12)
  return json(assetOut(a))
})

on('DELETE', '/assets/:id', ({ params }) => {
  findAsset(params.id).deleted = true
  return json({ ok: true })
}, { always: true })

/** 图片地址：<img> 由 install 里的地址改写处理，这里给直接 fetch 的情况用 */
export function assetImage(id: number): string | null {
  const a = db().assets.find((x) => x.id === id)
  if (!a) return null
  if (a.source === 'upload') {
    const f = getFile(a.id)
    if (f) return f
  }
  // 生成工作台出的结果（图片，或视频的封面）按任务的描述和参数现画
  const generated = generationImage(a)
  if (generated) return generated
  return pictureSvg({ label: a.label, sub: a.source === 'cover' ? '' : a.source === 'ai' ? 'AI 配图' : '', tone: a.tone, width: a.width, height: a.height })
}

export function artifactImage(id: number): string | null {
  const a = db().artifacts.find((x) => x.id === id)
  if (!a) return null
  const t = new Date(a.created_at)
  return screenshotSvg({ title: a.title, platform: a.platform, nickname: a.nickname, when: `${t.getMonth() + 1}月${t.getDate()}日 ${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}` })
}

function svgResult(dataUrl: string | null): Result {
  if (!dataUrl) notFound('文件')
  const svg = decodeURIComponent(dataUrl!.replace(/^data:image\/svg\+xml;charset=utf-8,/, ''))
  return { kind: 'raw', status: 200, body: svg, type: 'image/svg+xml' }
}

on('GET', '/assets/:id/file', ({ params }) => svgResult(assetImage(num(params.id))))
on('GET', '/artifacts/:id', ({ params }) => svgResult(artifactImage(num(params.id))))

