/**
 * 生成工作台左侧面板的状态：图片和视频各记各的参数，上次用的存在本地。
 * 这里都是纯函数：按模型清单把参数收拢到合法的取值、算这次能不能提交、拼请求体。
 *
 * 「按模型清单决定有哪些控件、每个控件有哪些选项」的做法参考
 * open-generative-studio（MIT，Copyright (c) 2026 PoYo AI）的 src/lib/schema.ts 和 src/components/ParamControls.tsx，
 * 这里换成了契约第 27 节的 GenModel 结构。
 */

import { GEN_PROMPT_MAX, genUnits, refLimit, type CreateGenerationBody, type GenKind, type GenMode, type GenModel, type GenOptions, type Generation, type PromptHint } from '@/lib/gen'
import type { AssetRef } from '@/lib/studio'

export interface GenForm {
  mode: GenMode
  prompt: string
  model: string
  ratio: string
  resolution: string | null
  seconds: number | null
  count: number
  /** 参考图。参考图生成最多 max_refs 张；图片生成和首尾帧只用第一张，当开头的画面 */
  refs: AssetRef[]
  /** 首尾帧的结尾画面 */
  lastFrame: AssetRef | null
}

export type GenForms = Record<GenKind, GenForm>

/** 接口还没回来时先用的参数；选项回来后由 fitForm 收拢到模型支持的取值 */
export const BLANK_FORMS: GenForms = {
  image: { mode: 't2i', prompt: '', model: '', ratio: '3:4', resolution: null, seconds: null, count: 1, refs: [], lastFrame: null },
  video: { mode: 't2v', prompt: '', model: '', ratio: '9:16', resolution: null, seconds: 5, count: 1, refs: [], lastFrame: null },
}

const STORE_KEY = 'mk_gen_form_v1'

interface Stored {
  kind?: GenKind
  image?: Partial<GenForm>
  video?: Partial<GenForm>
}

function readStore(): Stored {
  try {
    const raw = localStorage.getItem(STORE_KEY)
    const data = raw ? (JSON.parse(raw) as Stored) : {}
    return data && typeof data === 'object' ? data : {}
  } catch {
    return {}
  }
}

function clean(kind: GenKind, saved: Partial<GenForm> | undefined): GenForm {
  const base = BLANK_FORMS[kind]
  if (!saved || typeof saved !== 'object') return { ...base }
  return {
    ...base,
    mode: typeof saved.mode === 'string' ? saved.mode : base.mode,
    prompt: typeof saved.prompt === 'string' ? saved.prompt.slice(0, GEN_PROMPT_MAX) : '',
    model: typeof saved.model === 'string' ? saved.model : '',
    ratio: typeof saved.ratio === 'string' ? saved.ratio : base.ratio,
    resolution: typeof saved.resolution === 'string' ? saved.resolution : null,
    seconds: typeof saved.seconds === 'number' ? saved.seconds : base.seconds,
    count: typeof saved.count === 'number' ? saved.count : base.count,
  }
}

/** 读出上次用的参数。参考图不存：那是这一次的输入，下次进来多半已经不是想用的那张了 */
export function loadForms(): { kind: GenKind | null; forms: GenForms } {
  const s = readStore()
  return { kind: s.kind === 'image' || s.kind === 'video' ? s.kind : null, forms: { image: clean('image', s.image), video: clean('video', s.video) } }
}

export function saveForms(kind: GenKind, forms: GenForms): void {
  const strip = ({ refs: _refs, lastFrame: _last, ...rest }: GenForm) => rest
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({ kind, image: strip(forms.image), video: strip(forms.video) }))
  } catch {
    /* 存不下（隐私模式）就不记，不影响使用 */
  }
}

export function modelsOf(options: GenOptions | undefined, kind: GenKind): GenModel[] {
  return (options?.models ?? []).filter((m) => m.kind === kind)
}

/** 当前选中的模型；选的那个不存在或不能用时，退到这一类的默认模型，再退到第一个能用的 */
export function pickModel(options: GenOptions | undefined, kind: GenKind, id: string): GenModel | null {
  const list = modelsOf(options, kind)
  const usable = list.filter((m) => m.available)
  return usable.find((m) => m.id === id) ?? usable.find((m) => m.id === options?.defaults[kind]?.model) ?? usable[0] ?? list[0] ?? null
}

/**
 * 把参数收拢到所选模型支持的取值：方式、比例、清晰度、时长、张数不在清单里的换成默认值或第一个；
 * 参考图多出来的去掉，文字生成不带参考图。选项还没回来时原样返回。
 */
export function fitForm(form: GenForm, kind: GenKind, options: GenOptions | undefined): GenForm {
  const model = pickModel(options, kind, form.model)
  if (!options || !model) return form
  const dflt = options.defaults[kind]
  const within = <T,>(list: T[], value: T | null, fallback: T | null | undefined): T | null => (value != null && list.includes(value) ? value : fallback != null && list.includes(fallback) ? fallback : (list[0] ?? null))
  const mode = within(model.modes, form.mode, dflt?.mode) ?? form.mode
  const limit = refLimit(mode, model)
  const next: GenForm = {
    ...form,
    model: model.id,
    mode,
    ratio: within(model.ratios, form.ratio, dflt?.ratio) ?? form.ratio,
    resolution: within(model.resolutions, form.resolution, dflt?.resolution),
    seconds: kind === 'video' ? within(model.seconds, form.seconds, dflt?.seconds) : null,
    count: kind === 'image' ? Math.min(Math.max(1, Math.round(form.count) || 1), Math.max(1, model.max_count)) : 1,
    refs: form.refs.slice(0, limit),
    lastFrame: mode === 'frames' ? form.lastFrame : null,
  }
  const same = (Object.keys(next) as (keyof GenForm)[]).every((key) => (key === 'refs' ? next.refs.length === form.refs.length : next[key] === form[key]))
  return same ? form : next
}

/** 这次生成用多少额度：和后端同一个公式（lib/gen.ts 的 genUnits） */
export function formUnits(form: GenForm, model: GenModel | null): number {
  return model ? genUnits(model, { seconds: form.seconds, count: form.count }) : 0
}

export type BlockCode = 'loading' | 'expired' | 'model' | 'prompt' | 'refs' | 'quota' | 'video_limit'

export interface SubmitBlock {
  code: BlockCode
  text: string
  /** 旁边要不要给去套餐页的入口 */
  toPlan?: boolean
}

/**
 * 现在为什么不能点「生成」。能点时返回 null。
 * 顺序是先说商家自己能马上解决的（写描述、选图），再说额度和上限。
 */
export function submitBlock(
  kind: GenKind,
  form: GenForm,
  options: GenOptions | undefined,
  model: GenModel | null,
  subscriptionActive: boolean,
): SubmitBlock | null {
  if (!options || !model) return { code: 'loading', text: '正在读取可以用的模型' }
  if (!subscriptionActive) return { code: 'expired', text: '套餐到期了，续费后才能接着生成。', toPlan: true }
  if (!model.available) return { code: 'model', text: `「${model.name}」${model.note || '现在用不了'}，换一个模型。` }
  if (!form.prompt.trim()) return { code: 'prompt', text: '先写一句描述，说说想要什么样的画面。' }
  if (form.prompt.trim().length > GEN_PROMPT_MAX) return { code: 'prompt', text: `描述最多 ${GEN_PROMPT_MAX} 字，删掉一些再生成。` }
  if (form.mode === 'i2i' && !form.refs.length) return { code: 'refs', text: '先选一张参考图。' }
  if (form.mode === 'i2v' && !form.refs.length) return { code: 'refs', text: '先选一张图片，做视频开头的画面。' }
  if (form.mode === 'frames' && !form.refs.length) return { code: 'refs', text: '先选开头的画面。' }
  if (form.mode === 'frames' && !form.lastFrame) return { code: 'refs', text: '再选一张结尾的画面。' }
  if (kind === 'video' && options.video_today.limit > 0 && options.video_today.used >= options.video_today.limit) {
    return { code: 'video_limit', text: `今天已经做了 ${options.video_today.used} 段视频，每天最多 ${options.video_today.limit} 段，明天再来。图片不受影响。` }
  }
  const units = formUnits(form, model)
  if (units > options.units_left) return { code: 'quota', text: `额度不够：这次要用 ${units} 点，这个月还剩 ${options.units_left} 点。`, toPlan: true }
  return null
}

export function buildBody(kind: GenKind, form: GenForm): CreateGenerationBody {
  const body: CreateGenerationBody = { kind, mode: form.mode, prompt: form.prompt.trim(), model: form.model, ratio: form.ratio }
  if (form.resolution) body.resolution = form.resolution
  if (kind === 'video' && form.seconds) body.seconds = form.seconds
  if (kind === 'image') body.count = form.count
  if (form.mode === 'i2i') body.ref_ids = form.refs.map((r) => r.id)
  if (form.mode === 'i2v' || form.mode === 'frames') body.ref_ids = form.refs.slice(0, 1).map((r) => r.id)
  if (form.mode === 'frames' && form.lastFrame) body.last_frame_id = form.lastFrame.id
  return body
}

/** 「帮我写好」带上的面板设置：生成方式、模型、时长和参考图（首尾帧时依次是开头、结尾）。没选的不带。 */
export function buildPromptHint(kind: GenKind, form: GenForm): PromptHint {
  const hint: PromptHint = { mode: form.mode }
  if (form.model) hint.model = form.model
  if (kind === 'video' && form.seconds) hint.seconds = form.seconds
  const refs = form.mode === 'i2i' ? form.refs : form.mode === 'i2v' || form.mode === 'frames' ? form.refs.slice(0, 1) : []
  const ids = refs.map((r) => r.id)
  if (form.mode === 'frames' && form.lastFrame) ids.push(form.lastFrame.id)
  if (ids.length) hint.ref_ids = ids.slice(0, 4)
  return hint
}

/** 「用同样的设置再来一次」：把一条任务的参数填回面板 */
export function formFromGeneration(g: Generation): GenForm {
  return {
    mode: g.mode,
    prompt: g.prompt,
    model: g.model,
    ratio: g.ratio,
    resolution: g.resolution,
    seconds: g.seconds,
    count: g.kind === 'image' ? g.count : 1,
    refs: g.mode === 't2i' || g.mode === 't2v' ? [] : g.refs,
    lastFrame: g.mode === 'frames' ? g.last_frame : null,
  }
}

// ───────── 风格胶囊 ─────────

/**
 * 契约里没有单独的风格字段，所以风格胶囊就是往描述末尾加几个词，再点一次去掉。
 * 选没选中看描述里有没有这串词，不另外存状态：商家手动把词删了，胶囊也跟着灭。
 */
export const STYLE_CHIPS: { label: string; words: string }[] = [
  { label: '实拍感', words: '实拍质感，自然光' },
  { label: '暖色', words: '暖色调，柔和的光' },
  { label: '俯拍', words: '俯拍视角' },
  { label: '极简', words: '极简构图，留白多一点' },
  { label: '特写', words: '近景特写，背景虚化' },
]

export function hasStyle(prompt: string, words: string): boolean {
  return prompt.includes(words)
}

export function toggleStyle(prompt: string, words: string): string {
  if (hasStyle(prompt, words)) {
    return prompt
      .replace(new RegExp(`[，,、。\\s]*${words.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`), '')
      .replace(/^[，,、。\s]+/, '')
      .slice(0, GEN_PROMPT_MAX)
  }
  const base = prompt.replace(/[，,、。\s]+$/, '')
  return `${base}${base ? '，' : ''}${words}`.slice(0, GEN_PROMPT_MAX)
}
