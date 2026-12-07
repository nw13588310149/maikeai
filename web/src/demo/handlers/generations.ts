/**
 * 生成工作台：独立生成一张图或一段视频（契约第 27 节）。
 *
 * 给别的文件用的口子（签名定了就不要再变，可以加可选参数）：
 *
 *   createGeneration(d: DemoDB, params: CreateGenParams): GenerationRec
 *       建一条生成任务：校验参数、预扣额度、放进队列，返回这条记录（`id` 就是 generation 卡片要的 generation_id）。
 *       `params` 里只有 `kind` 和 `prompt` 必填，其余不给就用这一类的默认参数（见 DEFAULTS）。
 *       校验不过时抛 DemoError（用 http.ts 的 fail），code 按契约：
 *       bad_params（400）、model_unavailable（400）、ai_quota_exceeded（402）、video_daily_limit（400）。
 *       助手对话里的「生成」动作（handlers/assistant.ts）直接调它，再在消息里放 {type: 'generation', generation_id}。
 *
 *   generationOut(g: GenerationRec, d?: DemoDB): Generation     记录 → 接口返回的形状
 *   seedGenerations(d: DemoDB, stage: StageKey): void          seed.ts 建完各阶段数据后调用
 *   generationImage(a: AssetRec): string | null                这张素材是工作台出的结果时，按任务参数现画一张示意图
 *
 * 接口：选项、列表、详情、创建、取消、重试、删除、存进素材库、扩写描述（「帮我写好」）。
 *
 * 演示里的规矩：
 * - 不接任何真实的生成服务。图片是按描述、比例、风格词现画的示意图（SVG）；视频只存「怎么画」的参数，
 *   要播放时由 demo/video.ts 在浏览器里现录一段，这个文件不碰 canvas 和 MediaRecorder（vitest 里没有）。
 * - 进度用 registerTick 按真实时间推进：图片 6–10 秒，视频 20–30 秒，同时最多做 2 条，其余排队。
 * - 给演示留的可控失败：**描述里带「失败」两个字的任务会失败**（做到六成时停下，额度退回），用来看失败是什么样；
 *   在失败的那条上点「再试一次」重提的任务会成功，用来看重试。
 * - 额度：创建时按 genUnits 预扣；失败、取消、还没做完就删除时退回。演示数据自带的历史任务不扣额度。
 */

import { genUnits, type CreateGenerationBody, type GenDefaults, type GenKind, type GenMode, type GenModel, type GenOptions, type Generation } from '../../lib/gen'
import { bjDay, dayOf, DAY, HOUR, iso, MINUTE, rand } from '../clock'
import { fail, json, notFound, num, ok, paged, str } from '../http'
import type { AssetRec, DemoDB, GenerationRec, IndustryKind, StageKey } from '../model'
import { on } from '../router'
import { addAsset, registerTick } from '../sim'
import { db, nextId } from '../store'
import { assetRef } from '../views'
import { checkText } from '../writer'

/** 模型清单。名字是中性的，不对应任何真实厂商的型号；真实环境里来自站点设置 media.models */
const MODELS: GenModel[] = [
  { id: 'image-standard', name: '通用图片', vendor: '演示', kind: 'image', modes: ['t2i', 'i2i'], ratios: ['3:4', '1:1', '9:16', '4:3', '16:9'], resolutions: ['1K', '2K'], seconds: [], max_count: 4, max_refs: 4, units_each: 20, note: '出图快，适合日常配图', available: true },
  { id: 'image-fine', name: '精细图片', vendor: '演示', kind: 'image', modes: ['t2i', 'i2i'], ratios: ['3:4', '1:1', '9:16', '4:3', '16:9'], resolutions: ['1K', '2K'], seconds: [], max_count: 4, max_refs: 4, units_each: 40, note: '细节更多，用的额度也多', available: true },
  { id: 'video-standard', name: '标准视频', vendor: '演示', kind: 'video', modes: ['t2v', 'i2v', 'frames'], ratios: ['9:16', '3:4', '1:1', '16:9'], resolutions: ['720P', '1080P'], seconds: [5, 10], max_count: 1, max_refs: 1, units_each: 300, note: '5 秒或 10 秒的短片', available: true },
  { id: 'video-hd', name: '高清视频', vendor: '演示', kind: 'video', modes: ['t2v', 'i2v'], ratios: ['9:16', '16:9'], resolutions: ['1080P'], seconds: [5, 10], max_count: 1, max_refs: 1, units_each: 600, note: '还没开通', available: false },
]

const DEFAULTS: Record<GenKind, GenDefaults> = {
  image: { mode: 't2i', model: 'image-standard', ratio: '3:4', resolution: '1K', seconds: null, count: 1 },
  video: { mode: 't2v', model: 'video-standard', ratio: '9:16', resolution: '720P', seconds: 5, count: 1 },
}

/** 每天最多做几段视频（真实环境里是站点设置 media.video_clips_per_day） */
const VIDEO_CLIPS_PER_DAY = 3
/** 同时在做的任务数，超出的排队 */
const MAX_RUNNING = 2
const PROMPT_MAX = 800
/** 「帮我写好」一次扣多少额度（契约第 27 节） */
const PROMPT_UNITS = 2
/** 描述里带这两个字的任务会失败（见文件头） */
const FAIL_WORD = '失败'
const FAIL_AT = 0.6

const RATIO_SIZE: Record<string, [number, number]> = {
  '9:16': [1080, 1920],
  '3:4': [1104, 1472],
  '1:1': [1280, 1280],
  '4:3': [1472, 1104],
  '16:9': [1920, 1080],
}

/** 结果素材上记的「怎么画」：图片按它现画，视频按它现录（demo/video.ts） */
export interface GenPaint {
  generation_id: number
  /** 同一任务里的第几张，从 0 起；几张之间的构图和配色不同 */
  index: number
  kind: GenKind
  mode: GenMode
  prompt: string
  ratio: string
  seed: number
  /** 参考图（或开头的画面）、结尾的画面是哪张素材 */
  ref_id: number | null
  last_id: number | null
  /** 参考图的配色序号：有参考图时结果沿用它的色调 */
  ref_tone: number | null
}

/** createGeneration 的参数：只有 kind 和 prompt 必填 */
export interface CreateGenParams {
  kind: GenKind
  prompt: string
  mode?: GenMode
  model?: string
  ratio?: string
  resolution?: string | null
  seconds?: number | null
  count?: number | null
  ref_ids?: number[]
  last_frame_id?: number | null
}

function videoToday(d: DemoDB): number {
  const today = bjDay()
  return d.generations.filter((g) => g.kind === 'video' && g.status !== 'failed' && g.status !== 'cancelled' && dayOf(g.created_at) === today).length
}

function unitsLeft(d: DemoDB): number {
  return d.subscription ? Math.max(0, d.subscription.ai_units - d.subscription.ai_used) : 0
}

export function optionsOut(d: DemoDB): GenOptions {
  return {
    models: MODELS,
    defaults: DEFAULTS,
    units_left: unitsLeft(d),
    video_today: { used: videoToday(d), limit: VIDEO_CLIPS_PER_DAY },
  }
}

function imageAsset(d: DemoDB, id: number, what: string): AssetRec {
  const a = d.assets.find((x) => x.id === id && !x.deleted)
  if (!a || a.kind !== 'image') fail(400, 'bad_params', `${what}要从素材库里选一张图片`)
  return a!
}

export function createGeneration(d: DemoDB, params: CreateGenParams): GenerationRec {
  const kind = params.kind
  if (kind !== 'image' && kind !== 'video') fail(400, 'bad_params', '只能生成图片或视频')
  const dflt = DEFAULTS[kind]
  const prompt = (params.prompt ?? '').trim()
  if (!prompt) fail(400, 'bad_params', '先写一句描述，说说想要什么样的画面')
  if (prompt.length > PROMPT_MAX) fail(400, 'bad_params', `描述最多 ${PROMPT_MAX} 字`)
  const blocked = checkText(prompt).hits.find((h) => h.level === 'block')
  if (blocked) fail(400, 'bad_params', `描述里不能带${blocked.word}，去掉之后再试`)

  const model = MODELS.find((m) => m.id === (params.model || dflt.model))
  if (!model || model.kind !== kind) fail(400, 'bad_params', '没有这个模型')
  if (!model!.available) fail(400, 'model_unavailable', `「${model!.name}」${model!.note || '暂时不能用'}`)
  const m = model!

  const refIds = (params.ref_ids ?? []).filter((x) => Number.isFinite(x))
  const lastFrameId = params.last_frame_id ?? null
  const mode: GenMode = params.mode ?? (kind === 'image' ? (refIds.length ? 'i2i' : 't2i') : lastFrameId ? 'frames' : refIds.length ? 'i2v' : 't2v')
  if (!m.modes.includes(mode)) fail(400, 'bad_params', `「${m.name}」不支持这种生成方式`)
  const ratio = params.ratio || dflt.ratio
  if (!m.ratios.includes(ratio)) fail(400, 'bad_params', `「${m.name}」不支持 ${ratio} 这个比例`)
  const resolution = params.resolution || dflt.resolution
  if (resolution && !m.resolutions.includes(resolution)) fail(400, 'bad_params', `「${m.name}」不支持 ${resolution} 这个清晰度`)

  let seconds: number | null = null
  let count = 1
  if (kind === 'video') {
    seconds = params.seconds ?? dflt.seconds
    if (!seconds || !m.seconds.includes(seconds)) fail(400, 'bad_params', `时长只能选 ${m.seconds.join('、')} 秒`)
  } else {
    count = params.count ?? dflt.count
    if (!Number.isInteger(count) || count < 1 || count > m.max_count) fail(400, 'bad_params', `一次最多生成 ${m.max_count} 张`)
  }

  if (refIds.length > m.max_refs) fail(400, 'bad_params', `参考图最多 ${m.max_refs} 张`)
  refIds.forEach((id) => imageAsset(d, id, '参考图'))
  if ((mode === 'i2i' || mode === 'i2v' || mode === 'frames') && !refIds.length) fail(400, 'bad_params', mode === 'i2i' ? '参考图生成需要至少一张参考图' : '需要一张图片做开头的画面')
  if ((mode === 't2i' || mode === 't2v') && refIds.length) fail(400, 'bad_params', '文字生成不用参考图，换成带图的生成方式再试')
  if (mode === 'frames') {
    if (!lastFrameId) fail(400, 'bad_params', '首尾帧需要再选一张结尾的画面')
    imageAsset(d, lastFrameId!, '结尾的画面')
  } else if (lastFrameId) fail(400, 'bad_params', '只有首尾帧的方式才用得上结尾的画面')

  if (kind === 'video' && videoToday(d) >= VIDEO_CLIPS_PER_DAY) fail(400, 'video_daily_limit', `今天已经做了 ${VIDEO_CLIPS_PER_DAY} 段视频，到今天的上限了，明天再来`)
  const units = genUnits(m, { seconds, count })
  if (units > unitsLeft(d)) fail(402, 'ai_quota_exceeded', `这次要用 ${units} 额度，这个月只剩 ${unitsLeft(d)}。升级套餐后可以继续`)
  if (d.subscription) d.subscription.ai_used += units

  const g: GenerationRec = {
    id: nextId('generation'),
    kind,
    mode,
    prompt,
    model: m.id,
    ratio,
    resolution: resolution ?? null,
    seconds,
    count,
    ref_ids: refIds,
    last_frame_id: mode === 'frames' ? lastFrameId : null,
    status: 'queued',
    progress: 0,
    result_ids: [],
    units,
    error: null,
    created_at: iso(),
    started_at: null,
    duration_ms: kind === 'video' ? rand(20_000, 30_000) : rand(6_000, 10_000),
    finished_at: null,
    extra: { charged: true },
  }
  d.generations.push(g)
  return g
}

/** 失败、取消、没做完就删除时把预扣的额度退回；只退一次，演示数据自带的任务没扣过所以不退 */
function refund(d: DemoDB, g: GenerationRec): void {
  if (!g.extra?.charged || g.extra.refunded) return
  g.extra.refunded = true
  if (d.subscription) d.subscription.ai_used = Math.max(0, d.subscription.ai_used - g.units)
}

function hash(s: string): number {
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return h
}

function sizeOf(g: GenerationRec): [number, number] {
  const [w, h] = RATIO_SIZE[g.ratio] ?? RATIO_SIZE['3:4']
  if (g.kind === 'image') return g.resolution === '2K' ? [w * 2, h * 2] : [w, h]
  const scale = g.resolution === '1080P' ? 1 : g.resolution === '480P' ? 480 / 1080 : 720 / 1080
  // 视频的边长要是偶数
  return [Math.round((w * scale) / 2) * 2, Math.round((h * scale) / 2) * 2]
}

/** 做完：把结果放进素材库（草稿）。素材上记着怎么画，同一任务的几张构图和配色不同 */
function finish(d: DemoDB, g: GenerationRec, at: number): void {
  const [width, height] = sizeOf(g)
  const label = g.prompt.replace(/\s+/g, '').slice(0, 14)
  const created_at = iso(at)
  const ref = g.ref_ids.length ? d.assets.find((a) => a.id === g.ref_ids[0]) : undefined
  const paint = (index: number): GenPaint => ({
    generation_id: g.id,
    index,
    kind: g.kind,
    mode: g.mode,
    prompt: g.prompt,
    ratio: g.ratio,
    seed: hash(`${g.prompt}#${g.id}`),
    ref_id: g.ref_ids[0] ?? null,
    last_id: g.last_frame_id,
    ref_tone: ref ? ref.tone : null,
  })
  const base = { label, width, height, tags: ['AI 生成'], description: g.prompt.slice(0, 300), draft: true, created_at }
  if (g.kind === 'video') {
    const a = addAsset(d, { ...base, kind: 'video', mime: 'video/mp4', name: `${label}.mp4`, duration_ms: (g.seconds ?? 5) * 1000, size: rand(4_000_000, 12_000_000), tone: g.id % 8, extra: { gen: paint(0) } })
    g.result_ids = [a.id]
  } else {
    g.result_ids = Array.from({ length: g.count }, (_, i) => addAsset(d, { ...base, name: `${label}-${i + 1}.png`, tone: (g.id * 3 + i) % 8, extra: { gen: paint(i) } }).id)
  }
  g.status = 'done'
  g.progress = 100
  g.finished_at = created_at
}

function failGen(d: DemoDB, g: GenerationRec, at: number, error: string): void {
  g.status = 'failed'
  g.error = error
  g.finished_at = iso(at)
  refund(d, g)
}

/** 按真实时间推进：先让排队的开工（同时最多 MAX_RUNNING 条），再按用时算进度，到点就出结果 */
function advance(d: DemoDB, now: number): void {
  let running = d.generations.filter((g) => g.status === 'running').length
  for (const g of d.generations) {
    if (g.status !== 'queued' || running >= MAX_RUNNING) continue
    g.status = 'running'
    g.started_at = now
    running++
  }
  for (const g of d.generations) {
    if (g.status !== 'running' || g.started_at == null) continue
    const elapsed = now - g.started_at
    const willFail = g.prompt.includes(FAIL_WORD) && !g.extra?.retry_of
    if (willFail && elapsed >= g.duration_ms * FAIL_AT) {
      g.progress = Math.round(FAIL_AT * 100)
      failGen(d, g, now, `画面没生成出来。这是演示：描述里带「${FAIL_WORD}」两个字的任务会失败，点「再试一次」重提的那条会成功。`)
    } else if (elapsed >= g.duration_ms) finish(d, g, now)
    else g.progress = Math.min(99, Math.floor((elapsed / g.duration_ms) * 100))
  }
}

registerTick(advance)

export function generationOut(g: GenerationRec, d: DemoDB = db()): Generation {
  const asset = (id: number | null) => (id ? d.assets.find((a) => a.id === id && !a.deleted) : undefined)
  const refs = g.ref_ids.map(asset).filter((a): a is AssetRec => !!a).map(assetRef)
  const last = asset(g.last_frame_id)
  const queued = d.generations.filter((x) => x.status === 'queued')
  return {
    id: g.id,
    kind: g.kind,
    mode: g.mode,
    prompt: g.prompt,
    model: g.model,
    ratio: g.ratio,
    resolution: g.resolution,
    seconds: g.seconds,
    count: g.count,
    refs,
    last_frame: last ? assetRef(last) : null,
    status: g.status,
    progress: g.progress,
    queue_pos: g.status === 'queued' ? queued.indexOf(g) + 1 : null,
    eta_s: g.status === 'running' && g.started_at != null ? Math.max(1, Math.ceil((g.started_at + g.duration_ms - Date.now()) / 1000)) : null,
    results: g.result_ids.map(asset).filter((a): a is AssetRec => !!a).map((a) => ({ ...assetRef(a), saved: !a.draft })),
    units: g.units,
    error: g.error,
    demo: true,
    created_at: g.created_at,
    finished_at: g.finished_at,
  }
}

/**
 * 各阶段的初始数据：已接账号之后的阶段放四条历史，工作台打开就有东西看。
 * 两条做好的图片（比例不同，其中一张已经存进素材库）、一条做好的视频、一条没做出来的，分在今天和昨天。
 * 视频放在昨天，不占今天的段数。这些是演示数据自带的，不扣额度。
 */
export function seedGenerations(d: DemoDB, stage: StageKey): void {
  if (stage === 'fresh' || stage === 'built') return
  const now = Date.now()
  const base = (kind: GenKind, at: number, init: Partial<GenerationRec> & { prompt: string }): GenerationRec => {
    const m = MODELS.find((x) => x.id === (init.model ?? DEFAULTS[kind].model))!
    const seconds = kind === 'video' ? (init.seconds ?? 5) : null
    const count = kind === 'image' ? (init.count ?? 1) : 1
  const g: GenerationRec = {
    id: nextId('generation'),
      kind,
      mode: DEFAULTS[kind].mode,
    model: m.id,
      ratio: DEFAULTS[kind].ratio,
      resolution: DEFAULTS[kind].resolution,
    ref_ids: [],
    last_frame_id: null,
    status: 'running',
    progress: 0,
    result_ids: [],
    error: null,
    created_at: iso(at),
    started_at: at,
      duration_ms: kind === 'video' ? 24_000 : 8_000,
    finished_at: null,
      ...init,
      seconds,
      count,
      units: genUnits(m, { seconds, count }),
  }
  d.generations.push(g)
    return g
  }
  const done = (g: GenerationRec) => finish(d, g, g.started_at! + g.duration_ms)

  const rolls = base('image', now - DAY - 2 * HOUR, { prompt: '刚出炉的肉桂卷摆在木托盘上，暖色的晨光从侧面照进来', count: 2 })
  done(rolls)
  const kept = d.assets.find((a) => a.id === rolls.result_ids[0])
  if (kept) kept.draft = false

  done(base('video', now - DAY - HOUR, { prompt: '清晨开门，镜头从店门口缓慢推进到柜台上刚出炉的欧包，热气慢慢升起' }))
  done(base('image', now - 40 * MINUTE, { prompt: '俯拍一桌刚出炉的面包和一杯热拿铁，原木桌面，极简，留白多一点', ratio: '1:1', count: 4 }))

  const bad = base('image', now - 25 * MINUTE, { prompt: '橱窗里摆满面包的全景，画面上写满今日特价的文字和价格', ratio: '4:3' })
  bad.progress = 48
  failGen(d, bad, bad.started_at! + 5_000, '画面里要写的字太多，没生成出来。把要写的字去掉，只描述画面再试。')
}

// ───────── 示意图：按描述、比例、风格词现画 ─────────

/** 墙面、台面、主体、主体暗部、高光 */
const PALETTES: [string, string, string, string, string][] = [
  ['#F6E7D0', '#C99A62', '#E0A458', '#8A5A2B', '#FFF6E6'],
  ['#F3E9E2', '#B98B73', '#D9A08A', '#7A4638', '#FFF4EE'],
  ['#FBEBD0', '#E0A04A', '#C97B3A', '#6E3F17', '#FFF7E3'],
  ['#E9EFE6', '#9FB59A', '#C8B07A', '#4E6B50', '#F7FBF4'],
  ['#E8EEF4', '#93A9BE', '#D6B38A', '#3F566C', '#F6FAFD'],
  ['#F7F3EC', '#D9CFC0', '#C9A77C', '#6B5B48', '#FFFFFF'],
]

type Subject = 'roll' | 'bread' | 'cake' | 'drink' | 'shop' | 'dish' | 'thing'

function subjectOf(prompt: string): Subject {
  // 说到门脸、橱窗的先算门店（「面包店的橱窗」画的是店，不是面包）
  if (/门头|店门|橱窗|招牌|店面/.test(prompt)) return 'shop'
  if (/肉桂卷|蜗牛卷|卷/.test(prompt)) return 'roll'
  if (/面包|欧包|吐司|可颂|贝果|烘焙|法棍/.test(prompt)) return 'bread'
  if (/蛋糕|慕斯|甜品|甜点/.test(prompt)) return 'cake'
  if (/咖啡|拿铁|奶茶|茶|饮|杯/.test(prompt)) return 'drink'
  if (/门口|门店|开门/.test(prompt)) return 'shop'
  if (/菜|饭|面|锅|餐|小吃|料理/.test(prompt)) return 'dish'
  return 'thing'
}

function palettesFor(prompt: string): number[] {
  if (/暖|晨光|夕阳|黄昏|烛光/.test(prompt)) return [0, 2, 1]
  if (/极简|留白|纯色/.test(prompt)) return [5, 4]
  if (/冷|清爽|蓝|清晨的雾/.test(prompt)) return [4, 3]
  return [0, 1, 2, 3, 4, 5]
}

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
const n1 = (v: number) => Math.round(v * 10) / 10

/** 画主体。`top` 是俯拍：画它从上往下看的样子 */
function drawSubject(kind: Subject, cx: number, cy: number, s: number, c: [string, string, string, string, string], top: boolean): string {
  const [, , main, dark, hi] = c
  const line = (d: string, w = 0.07, color = dark, op = 0.5) => `<path d="${d}" stroke="${color}" stroke-opacity="${op}" stroke-width="${n1(s * w)}" fill="none" stroke-linecap="round"/>`
  switch (kind) {
    case 'roll': {
      const r = s * (top ? 0.95 : 0.9)
      const ry = top ? r : r * 0.78
      const rings = [0.74, 0.5, 0.27].map((k) => `<ellipse cx="${n1(cx)}" cy="${n1(cy)}" rx="${n1(r * k)}" ry="${n1(ry * k)}" fill="none" stroke="${dark}" stroke-opacity=".55" stroke-width="${n1(s * 0.08)}"/>`).join('')
      const icing = line(`M${n1(cx - r * 0.6)} ${n1(cy - ry * 0.25)} q${n1(r * 0.3)} ${n1(-ry * 0.5)} ${n1(r * 0.6)} ${n1(-ry * 0.1)} t${n1(r * 0.6)} ${n1(ry * 0.25)}`, 0.11, hi, 0.95)
      return `<ellipse cx="${n1(cx)}" cy="${n1(cy)}" rx="${n1(r)}" ry="${n1(ry)}" fill="${main}"/>${rings}${icing}`
    }
    case 'bread': {
      const rx = s * 1.25
      const ry = s * (top ? 0.8 : 0.68)
      const cuts = [-0.5, 0, 0.5].map((k) => line(`M${n1(cx + k * s - s * 0.2)} ${n1(cy - ry * 0.45)} q${n1(s * 0.24)} ${n1(ry * 0.4)} ${n1(s * 0.38)} ${n1(ry * 0.85)}`, 0.08, hi, 0.85)).join('')
      const under = top ? '' : `<path d="M${n1(cx - rx)} ${n1(cy)} a${n1(rx)} ${n1(ry)} 0 0 0 ${n1(rx * 2)} 0 a${n1(rx)} ${n1(ry * 0.72)} 0 0 1 ${n1(-rx * 2)} 0" fill="${dark}" fill-opacity=".28"/>`
      return `<ellipse cx="${n1(cx)}" cy="${n1(cy)}" rx="${n1(rx)}" ry="${n1(ry)}" fill="${main}"/>${under}${cuts}`
    }
    case 'cake': {
      if (top) {
        const dots = [0, 1, 2, 3, 4, 5].map((i) => `<circle cx="${n1(cx + Math.cos(i * 1.05) * s * 0.55)}" cy="${n1(cy + Math.sin(i * 1.05) * s * 0.55)}" r="${n1(s * 0.13)}" fill="${dark}" fill-opacity=".7"/>`).join('')
        return `<circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(s)}" fill="${hi}"/><circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(s * 0.82)}" fill="${main}" fill-opacity=".55"/>${dots}`
      }
      const w = s * 1.7
      const h = s * 1.0
      const candles = [-0.4, 0, 0.4].map((k) => `<rect x="${n1(cx + k * s - s * 0.04)}" y="${n1(cy - h * 0.5 - s * 0.5)}" width="${n1(s * 0.08)}" height="${n1(s * 0.4)}" rx="${n1(s * 0.03)}" fill="${dark}" fill-opacity=".7"/><circle cx="${n1(cx + k * s)}" cy="${n1(cy - h * 0.5 - s * 0.58)}" r="${n1(s * 0.07)}" fill="#F2A33A"/>`).join('')
      return `<rect x="${n1(cx - w / 2)}" y="${n1(cy - h * 0.5)}" width="${n1(w)}" height="${n1(h)}" rx="${n1(s * 0.12)}" fill="${main}"/><rect x="${n1(cx - w / 2)}" y="${n1(cy - h * 0.5)}" width="${n1(w)}" height="${n1(h * 0.34)}" rx="${n1(s * 0.12)}" fill="${hi}"/>${candles}`
    }
    case 'drink': {
      if (top) {
        return `<circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(s * 1.05)}" fill="${hi}"/><circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(s * 0.72)}" fill="${main}"/><path d="M${n1(cx)} ${n1(cy + s * 0.34)} c${n1(-s * 0.5)} ${n1(-s * 0.3)} ${n1(-s * 0.3)} ${n1(-s * 0.7)} 0 ${n1(-s * 0.42)} c${n1(s * 0.3)} ${n1(-s * 0.28)} ${n1(s * 0.5)} ${n1(s * 0.12)} 0 ${n1(s * 0.42)} z" fill="${hi}" fill-opacity=".9"/>`
      }
      const w = s * 1.25
      const h = s * 1.3
      const steam = [-0.25, 0.15].map((k) => line(`M${n1(cx + k * s)} ${n1(cy - h * 0.5 - s * 0.15)} q${n1(s * 0.16)} ${n1(-s * 0.22)} 0 ${n1(-s * 0.44)} t0 ${n1(-s * 0.4)}`, 0.06, hi, 0.9)).join('')
      return `<path d="M${n1(cx - w / 2)} ${n1(cy - h / 2)} h${n1(w)} l${n1(-s * 0.14)} ${n1(h)} h${n1(-w + s * 0.28)} z" fill="${hi}"/><rect x="${n1(cx - w / 2)}" y="${n1(cy - h / 2)}" width="${n1(w)}" height="${n1(h * 0.2)}" fill="${main}"/>${line(`M${n1(cx + w / 2 - s * 0.03)} ${n1(cy - h * 0.2)} h${n1(s * 0.2)} a${n1(s * 0.28)} ${n1(s * 0.28)} 0 0 1 0 ${n1(s * 0.56)} h${n1(-s * 0.26)}`, 0.11, hi, 1)}${steam}`
    }
    case 'shop': {
      const w = s * 2.6
      const h = s * 1.9
      const x = cx - w / 2
      const y = cy - h / 2
      // 门脸：墙身、条纹雨棚、中间的门、两边的橱窗，橱窗里摆着几样东西
      const stripes = [0, 1, 2, 3, 4, 5, 6, 7].map((i) => `<rect x="${n1(x - s * 0.1 + ((w + s * 0.2) / 8) * i)}" y="${n1(y + h * 0.1)}" width="${n1((w + s * 0.2) / 8)}" height="${n1(h * 0.18)}" fill="${i % 2 ? hi : dark}" fill-opacity="${i % 2 ? 1 : 0.8}"/>`).join('')
      const pane = (px: number) =>
        `<rect x="${n1(px)}" y="${n1(y + h * 0.4)}" width="${n1(s * 0.72)}" height="${n1(h * 0.38)}" rx="${n1(s * 0.04)}" fill="${hi}"/>${[0.18, 0.5, 0.82].map((k) => `<ellipse cx="${n1(px + s * 0.72 * k)}" cy="${n1(y + h * 0.7)}" rx="${n1(s * 0.09)}" ry="${n1(s * 0.06)}" fill="${dark}" fill-opacity=".55"/>`).join('')}`
      return `<rect x="${n1(x)}" y="${n1(y)}" width="${n1(w)}" height="${n1(h)}" rx="${n1(s * 0.06)}" fill="${main}"/>${stripes}<rect x="${n1(cx - s * 0.3)}" y="${n1(y + h * 0.4)}" width="${n1(s * 0.6)}" height="${n1(h * 0.6)}" rx="${n1(s * 0.04)}" fill="${dark}" fill-opacity=".8"/><circle cx="${n1(cx + s * 0.18)}" cy="${n1(y + h * 0.72)}" r="${n1(s * 0.035)}" fill="${hi}"/>${pane(x + s * 0.16)}${pane(x + w - s * 0.88)}`
    }
    case 'dish': {
      const rx = s * 1.3
      const ry = top ? rx : s * 0.6
      const mounds = [-0.45, 0.05, 0.5].map((k, i) => `<ellipse cx="${n1(cx + k * s)}" cy="${n1(cy - (top ? 0 : ry * 0.25))}" rx="${n1(s * (0.42 - i * 0.05))}" ry="${n1(s * (top ? 0.4 : 0.3))}" fill="${i === 1 ? dark : main}" fill-opacity="${i === 1 ? 0.6 : 1}"/>`).join('')
      return `<ellipse cx="${n1(cx)}" cy="${n1(cy)}" rx="${n1(rx)}" ry="${n1(ry)}" fill="${hi}"/><ellipse cx="${n1(cx)}" cy="${n1(cy)}" rx="${n1(rx * 0.8)}" ry="${n1(ry * 0.78)}" fill="none" stroke="${dark}" stroke-opacity=".18" stroke-width="${n1(s * 0.05)}"/>${mounds}`
    }
    default: {
      const w = s * 1.3
      return `<rect x="${n1(cx - w / 2)}" y="${n1(cy - w * 0.62)}" width="${n1(w)}" height="${n1(w * 1.24)}" rx="${n1(s * 0.16)}" fill="${main}"/><rect x="${n1(cx - w * 0.3)}" y="${n1(cy - w * 0.2)}" width="${n1(w * 0.6)}" height="${n1(w * 0.36)}" rx="${n1(s * 0.06)}" fill="${hi}"/><circle cx="${n1(cx + w * 0.82)}" cy="${n1(cy + w * 0.36)}" r="${n1(s * 0.3)}" fill="${dark}" fill-opacity=".55"/>`
    }
  }
}

/** 俯拍时桌面上的小东西：餐巾、刀叉、一杯饮料、一小碟，四张各摆各的 */
function topProps(v: number, W: number, H: number, s: number, c: [string, string, string, string, string]): string {
  const [, , main, dark, hi] = c
  const napkin = (x: number, y: number, rot: number) => `<rect x="${n1(x)}" y="${n1(y)}" width="${n1(s * 0.9)}" height="${n1(s * 0.9)}" rx="${n1(s * 0.14)}" fill="${hi}" fill-opacity=".85" transform="rotate(${rot} ${n1(x + s * 0.45)} ${n1(y + s * 0.45)})"/>`
  const knife = (x: number, y: number, dx: number) => `<path d="M${n1(x)} ${n1(y)} l${n1(s * dx)} ${n1(s * 1.4)}" stroke="${dark}" stroke-opacity=".4" stroke-width="${n1(s * 0.09)}" stroke-linecap="round"/>`
  const cup = (x: number, y: number) => `<circle cx="${n1(x)}" cy="${n1(y)}" r="${n1(s * 0.62)}" fill="${hi}"/><circle cx="${n1(x)}" cy="${n1(y)}" r="${n1(s * 0.42)}" fill="${dark}" fill-opacity=".62"/>`
  const saucer = (x: number, y: number) => `<circle cx="${n1(x)}" cy="${n1(y)}" r="${n1(s * 0.4)}" fill="${hi}"/><circle cx="${n1(x)}" cy="${n1(y)}" r="${n1(s * 0.2)}" fill="${main}"/>`
  switch (v) {
    case 0:
      return napkin(W * 0.08, H * 0.12, -12) + knife(W * 0.84, H * 0.66, 0.5)
    case 1:
      return cup(W * 0.8, H * 0.24) + napkin(W * 0.7, H * 0.72, 9)
    case 2:
      return saucer(W * 0.16, H * 0.8) + knife(W * 0.12, H * 0.14, -0.3) + knife(W * 0.2, H * 0.14, -0.3)
    default:
      return cup(W * 0.22, H * 0.76) + saucer(W * 0.84, H * 0.84) + napkin(W * 0.1, H * 0.1, 18)
  }
}

/**
 * 示意图。四种构图轮着来（平视近景、偏一侧留白、俯拍、退远一点），配色按描述里的风格词挑；
 * 有参考图时沿用参考图的色调。左下角一行小字是描述的开头，说明这张是按哪句话画的。
 */
function paintPicture(p: GenPaint, width: number | null, height: number | null): string {
  const w = width && width > 0 ? width : 1104
  const h = height && height > 0 ? height : 1472
  const scale = 640 / Math.max(w, h)
  const W = Math.round(w * scale)
  const H = Math.round(h * scale)
  const pool = palettesFor(p.prompt)
  const tone = p.ref_tone != null ? p.ref_tone % PALETTES.length : pool[(p.seed + p.index) % pool.length]
  const c = PALETTES[tone]
  const [wall, table, , dark, hi] = c
  const kind = subjectOf(p.prompt)
  const overhead = /俯拍|俯视|从上往下/.test(p.prompt)
  const layout = overhead ? 2 : (p.seed + p.index) % 4
  const top = layout === 2 && kind !== 'shop'
  const m = Math.min(W, H)
  // 描述里写了俯拍时几张都是俯拍，靠主体的大小和位置拉开差别
  const v = p.index % 4
  const topScale = overhead ? [1, 0.78, 1.12, 0.66][v] : 1
  const isShop = kind === 'shop'
  const s = isShop ? m * (layout === 3 ? 0.17 : 0.22) : m * (layout === 3 ? 0.13 : layout === 1 ? 0.17 : 0.2) * topScale
  const horizon = top ? 0 : H * (isShop ? 0.76 : layout === 3 ? 0.7 : 0.62)
  const cx = W * (isShop ? 0.5 : layout === 1 ? 0.62 : overhead ? [0.5, 0.4, 0.56, 0.62][v] : 0.5)
  // 门脸立在地面上；别的主体放在台面上
  const cy = top ? H * (overhead ? [0.5, 0.56, 0.46, 0.42][v] : 0.5) : isShop ? horizon - s * 0.95 : horizon - s * 0.15
  const lightX = layout === 1 ? W * 0.9 : W * 0.12
  const uid = `g${p.generation_id}x${p.index}`
  const real = /实拍|真实|质感|胶片/.test(p.prompt)

  const bg = top
    ? `<rect width="${W}" height="${H}" fill="${table}"/><g stroke="${dark}" stroke-opacity=".1" stroke-width="2">${[0.18, 0.4, 0.63, 0.85].map((k) => `<path d="M0 ${n1(H * k)} H${W}"/>`).join('')}</g>`
    : `<rect width="${W}" height="${H}" fill="${wall}"/>${layout === 3 && !isShop ? `<rect x="${n1(W * 0.6)}" y="${n1(H * 0.1)}" width="${n1(W * 0.28)}" height="${n1(H * 0.34)}" rx="6" fill="${hi}" fill-opacity=".8"/><path d="M${n1(W * 0.74)} ${n1(H * 0.1)} v${n1(H * 0.34)} M${n1(W * 0.6)} ${n1(H * 0.27)} h${n1(W * 0.28)}" stroke="${wall}" stroke-width="4"/>` : ''}<rect y="${n1(horizon)}" width="${W}" height="${n1(H - horizon)}" fill="${table}"/><rect y="${n1(horizon)}" width="${W}" height="${n1(m * 0.012)}" fill="${dark}" fill-opacity=".18"/>`
  const plate = top && kind !== 'drink' && kind !== 'dish' ? `<circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(s * 1.7)}" fill="${hi}"/><circle cx="${n1(cx)}" cy="${n1(cy)}" r="${n1(s * 1.42)}" fill="none" stroke="${dark}" stroke-opacity=".14" stroke-width="3"/>` : ''
  const shadow = top || kind === 'shop' ? '' : `<ellipse cx="${n1(cx + (lightX < cx ? s * 0.25 : -s * 0.25))}" cy="${n1(horizon + s * 0.52)}" rx="${n1(s * 1.5)}" ry="${n1(s * 0.2)}" fill="${dark}" fill-opacity=".2"/>`
  // 偏一侧和退远的构图里补一两件小东西，画面不至于空
  const extras = isShop
    ? ''
    : layout === 1
      ? `<circle cx="${n1(W * 0.2)}" cy="${n1(horizon + s * 0.1)}" r="${n1(s * 0.42)}" fill="${hi}"/><circle cx="${n1(W * 0.2)}" cy="${n1(horizon + s * 0.1)}" r="${n1(s * 0.26)}" fill="${dark}" fill-opacity=".35"/>`
      : layout === 3
        ? `<rect x="${n1(W * 0.14)}" y="${n1(horizon - s * 1.3)}" width="${n1(s * 0.7)}" height="${n1(s * 1.3)}" rx="${n1(s * 0.1)}" fill="${dark}" fill-opacity=".3"/><circle cx="${n1(W * 0.8)}" cy="${n1(horizon - s * 0.3)}" r="${n1(s * 0.34)}" fill="${hi}"/>`
        : top
          ? topProps(v, W, H, m * 0.2, c)
          : ''
  const flat = p.prompt.replace(/\s+/g, '')
  const caption = esc(flat.length > 12 ? `${flat.slice(0, 12)}…` : flat)
  const fontSize = Math.max(11, Math.round(m * 0.034))
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <defs>
    <radialGradient id="${uid}l" cx="${n1(lightX)}" cy="${n1(H * 0.16)}" r="${n1(m * 0.95)}" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#fff" stop-opacity=".62"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
    <radialGradient id="${uid}v" cx="50%" cy="50%" r="72%"><stop offset=".62" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity="${real ? 0.3 : 0.14}"/></radialGradient>
  </defs>
  ${bg}
  ${plate}${shadow}${extras}
  ${drawSubject(kind, cx, cy, s, c, top)}
  <rect width="${W}" height="${H}" fill="url(#${uid}l)"/>
  <rect width="${W}" height="${H}" fill="url(#${uid}v)"/>
  <text x="${n1(m * 0.045)}" y="${n1(H - m * 0.045)}" font-family="'PingFang SC','Microsoft YaHei','Noto Sans SC',sans-serif" font-size="${fontSize}" fill="${dark}" fill-opacity=".62">${caption}</text>
</svg>`
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

/** 工作台出的结果（图片，或视频的封面）按任务参数现画；不是工作台出的素材返回 null，由调用方用别的画法 */
export function generationImage(a: AssetRec): string | null {
  const p = a.extra?.gen as GenPaint | undefined
  if (!p || typeof p !== 'object' || typeof p.prompt !== 'string') return null
  return paintPicture(p, a.width, a.height)
}

// ───────── 「帮我写好」：按规则把一句话扩成描述，不调任何外部服务 ─────────

const SCENES: Record<IndustryKind, { place: string[]; props: string[]; light: string[] }> = {
  bakery: { place: ['面包店的原木柜台上', '烤箱旁的操作台上'], props: ['一张烘焙纸', '一只藤编面包篮', '一块原木托盘'], light: ['清晨的自然光从侧面照进来', '暖黄色的灯光打在表面上'] },
  coffee: { place: ['咖啡店的吧台上', '靠窗的小圆桌上'], props: ['一只陶瓷杯', '一块木质杯垫', '一小碟咖啡豆'], light: ['午后的阳光透过窗户照进来', '吧台上方的暖光打下来'] },
  food: { place: ['店里的餐桌上', '出餐口的台面上'], props: ['一只粗陶盘', '一双木筷', '一小碟蘸料'], light: ['暖色的顶灯照着', '窗边的自然光照进来'] },
  beauty: { place: ['店里的操作台上', '化妆镜前'], props: ['一条干净的白毛巾', '几支常用的工具', '一小盆绿植'], light: ['柔和均匀的白光', '镜前灯的暖光'] },
  edu: { place: ['明亮的教室里', '靠窗的书桌上'], props: ['一本摊开的笔记本', '几支彩笔', '一摞练习册'], light: ['白天的自然光照进来', '台灯的暖光照着'] },
  apparel: { place: ['店里的陈列架旁', '试衣镜前'], props: ['一只木质衣架', '一双搭配的鞋', '一只帆布包'], light: ['柔和的侧光', '橱窗透进来的自然光'] },
  local: { place: ['店门口', '店里的接待台前'], props: ['一块手写的小黑板', '一盆绿植', '一张价目牌'], light: ['白天的自然光', '傍晚暖色的灯光'] },
  generic: { place: ['干净的桌面上', '店里的一角'], props: ['一块浅色的桌布', '一盆绿植', '一件相关的小物'], light: ['柔和的自然光', '暖色的侧光'] },
}

const COMPOSITIONS = ['近景特写，主体放在画面中间偏下，背景虚化', '45 度俯视，主体占画面的三分之二，四周留一点空', '平视拍摄，主体在画面左侧三分之一处，右边留白']
const CAMERAS = ['镜头缓慢推近，最后停在主体的特写上', '镜头从左向右慢慢平移，带过整个画面', '固定机位，画面里有一点自然的动静，比如热气慢慢升起']

function shopKind(d: DemoDB): IndustryKind {
  const k = d.main?.slots.kind
  if (k && k !== 'generic') return k
  const text = `${d.profile?.industry ?? ''}${d.profile?.offering ?? ''}`
  if (/面包|烘焙|蛋糕|甜品/.test(text)) return 'bakery'
  if (/咖啡|茶饮|奶茶/.test(text)) return 'coffee'
  if (/餐|饭|菜|火锅|小吃|烧烤/.test(text)) return 'food'
  if (/美甲|美容|美发|美睫|护肤/.test(text)) return 'beauty'
  if (/教育|培训|课程|辅导/.test(text)) return 'edu'
  if (/服装|女装|男装|饰品|鞋/.test(text)) return 'apparel'
  return 'generic'
}

/** 带参考图的生成方式，开头先交代图怎么用（和后端 skill 包里的说法一样） */
const REF_LEADS: Record<string, string> = {
  i2i: '参考图一，保持图中主体的外形、颜色和比例不变',
  i2v: '以图片的画面作为开头，图片中主体的外观、颜色和包装从头到尾保持不变',
  frames: '从第一张图的画面自然过渡到最后一张图的画面，主体的外观和颜色保持不变',
}

/**
 * 加主体、场景、光线、构图、风格；视频再加一句镜头怎么动。原话里已经说到的那一项不重复加。
 * 带参考图时主体和场景由图决定：只在开头交代图怎么用，不再补场景、光线和构图。
 */
export function expandText(kind: GenKind, text: string, d: DemoDB = db(), mode = ''): string {
  const subject = text.trim().replace(/[。.．！!，,；;\s]+$/u, '')
  const lead = REF_LEADS[mode]
  if (lead) {
    const tail = kind === 'video' ? '一个连续镜头，不切换画面。画面不出现字幕和任何文字' : '画面里不出现文字、标志和水印'
    return `${lead}。${subject}。${tail}。`.slice(0, PROMPT_MAX)
  }
  const scene = SCENES[shopKind(d)]
  const h = hash(subject)
  const pick = <T,>(list: T[], salt: number): T => list[(h + salt) % list.length]
  const parts = [subject]
  if (!/柜台|桌|台面|店里|门口|教室|镜前|背景/.test(subject)) parts.push(`放在${pick(scene.place, 0)}，旁边有${pick(scene.props, 1)}`)
  if (!/光|灯/.test(subject)) parts.push(`${pick(scene.light, 2)}，整体是暖色调`)
  if (!/特写|俯拍|俯视|全景|近景|平视|构图|留白/.test(subject)) parts.push(pick(COMPOSITIONS, 3))
  if (kind === 'video' && !/镜头|推近|推进|平移|环绕|机位/.test(subject)) parts.push(`${pick(CAMERAS, 4)}，一个连续镜头，不切换画面`)
  if (!/实拍|插画|风格|质感|水印/.test(subject)) parts.push('实拍质感，画面干净，不出现文字和水印')
  return `${parts.join('。')}。`.slice(0, PROMPT_MAX)
}

// ───────── 接口 ─────────

function findGen(d: DemoDB, id: string): GenerationRec {
  const g = d.generations.find((x) => x.id === num(id))
  if (!g) notFound('这条生成任务')
  return g!
}

on('GET', '/generations/options', () => json(optionsOut(db())))

on('GET', '/generations', ({ query }) => {
  const d = db()
  const kind = query.get('kind')
  const status = query.get('status')
  const items = d.generations
    .filter((g) => !kind || g.kind === kind)
    .filter((g) => !status || g.status === status)
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id)
  const page = paged(items, query)
  return json({ ...page, items: page.items.map((g) => generationOut(g, d)) })
})

on('GET', '/generations/:id', ({ params }) => {
  const d = db()
  return json(generationOut(findGen(d, params.id), d))
})

on('POST', '/generations', ({ body }) => {
  const d = db()
  const b = body as Partial<CreateGenerationBody>
  const g = createGeneration(d, {
    kind: str(b.kind) as GenKind,
    prompt: str(b.prompt),
    mode: b.mode ? (str(b.mode) as GenMode) : undefined,
    model: b.model ? str(b.model) : undefined,
    ratio: b.ratio ? str(b.ratio) : undefined,
    resolution: b.resolution ? str(b.resolution) : undefined,
    seconds: b.seconds == null ? undefined : num(b.seconds),
    count: b.count == null ? undefined : num(b.count),
    ref_ids: Array.isArray(b.ref_ids) ? b.ref_ids.map((x) => num(x)) : undefined,
    last_frame_id: b.last_frame_id == null ? undefined : num(b.last_frame_id),
  })
  return json(generationOut(g, d))
})

on('POST', '/generations/prompt', ({ body }) => {
  const d = db()
  const kind: GenKind = str(body.kind) === 'video' ? 'video' : 'image'
  const text = str(body.text).trim()
  if (!text) fail(400, 'bad_params', '先写一句话，说说想要什么样的画面')
  if (text.length > PROMPT_MAX) fail(400, 'bad_params', `描述最多 ${PROMPT_MAX} 字`)
  if (unitsLeft(d) < PROMPT_UNITS) fail(402, 'ai_quota_exceeded', `帮你写一次要用 ${PROMPT_UNITS} 额度，这个月只剩 ${unitsLeft(d)}。升级套餐后可以继续`)
  if (d.subscription) d.subscription.ai_used += PROMPT_UNITS
  return json({ text: expandText(kind, text, d, str(body.mode)) })
})

// 取消：只有排队中和生成中的能取消，预扣的额度退回。订阅到期了也允许取消
on('POST', '/generations/:id/cancel', ({ params }) => {
  const d = db()
  const g = findGen(d, params.id)
  if (g.status !== 'queued' && g.status !== 'running') fail(400, 'invalid_state', '这条已经结束了，不用取消')
  g.status = 'cancelled'
  g.finished_at = iso()
  refund(d, g)
  return json(generationOut(g, d))
}, { always: true })

// 重试：只有没做出来或取消了的能重试，新建一条同参数的（要重新过校验、重新扣额度），原来那条留着
on('POST', '/generations/:id/retry', ({ params }) => {
  const d = db()
  const old = findGen(d, params.id)
  if (old.status !== 'failed' && old.status !== 'cancelled') fail(400, 'invalid_state', '只有没做出来或取消了的任务能再试一次')
  const g = createGeneration(d, {
    kind: old.kind,
    prompt: old.prompt,
    mode: old.mode,
    model: old.model,
    ratio: old.ratio,
    resolution: old.resolution,
    seconds: old.seconds,
    count: old.kind === 'image' ? old.count : undefined,
    ref_ids: old.ref_ids,
    last_frame_id: old.last_frame_id,
  })
  g.extra = { ...g.extra, retry_of: old.id }
  return json(generationOut(g, d))
})

// 删除：没存进素材库的结果一并删除；还在排队或生成的先退回额度
on('DELETE', '/generations/:id', ({ params }) => {
  const d = db()
  const g = findGen(d, params.id)
  if (g.status === 'queued' || g.status === 'running') refund(d, g)
  for (const id of g.result_ids) {
    const a = d.assets.find((x) => x.id === id)
    if (a?.draft) a.deleted = true
  }
  d.generations = d.generations.filter((x) => x.id !== g.id)
  return ok()
}, { always: true })

// 存进素材库：不给 asset_ids 就是全部结果。存过的再存一次不报错
on('POST', '/generations/:id/save', ({ params, body }) => {
  const d = db()
  const g = findGen(d, params.id)
  if (g.status !== 'done') fail(400, 'invalid_state', '做好之后才能存进素材库')
  const want = Array.isArray(body.asset_ids) ? (body.asset_ids as unknown[]).map((x) => num(x)).filter(Boolean) : []
  if (want.some((id) => !g.result_ids.includes(id))) fail(400, 'bad_params', '要存的不是这条任务的结果')
  const ids = want.length ? want : g.result_ids
  for (const id of ids) {
    const a = d.assets.find((x) => x.id === id && !x.deleted)
    if (a) a.draft = false
  }
  return json(generationOut(g, d))
})
