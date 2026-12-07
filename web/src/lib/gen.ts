/**
 * 生成工作台（图片、视频）的类型、额度公式和数据读取，契约第 27 节。
 * 额度公式 genUnits 前端和演示层（src/demo/handlers/generations.ts）共用，按钮上显示的数和实际扣的数是同一个公式。
 */

import { useInfiniteQuery, useMutation, useQuery, useQueryClient, type InfiniteData } from '@tanstack/react-query'

import { api, ApiError, getToken } from './api'
import type { AssetRef } from './studio'
import type { Paged } from './types'

export type GenKind = 'image' | 'video'
/** 图片：t2i 文生图、i2i 参考图生图；视频：t2v 文生视频、i2v 图生视频（refs[0] 是首帧）、frames 首尾帧（refs[0] 首帧加 last_frame） */
export type GenMode = 't2i' | 'i2i' | 't2v' | 'i2v' | 'frames'
export type GenStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

/** 一个结果：素材引用，加上有没有存进素材库 */
export interface GenResult extends AssetRef {
  saved: boolean
}

export interface Generation {
  id: number
  kind: GenKind
  mode: GenMode
  prompt: string
  model: string
  ratio: string
  /** 图片 1K / 2K，视频 480P / 720P / 1080P */
  resolution: string | null
  /** 只对视频有意义 */
  seconds: number | null
  /** 只对图片有意义（1–4） */
  count: number
  refs: AssetRef[]
  last_frame: AssetRef | null
  status: GenStatus
  /** 0–100 */
  progress: number
  queue_pos: number | null
  eta_s: number | null
  results: GenResult[]
  units: number
  error: string | null
  /** 结果来自模拟实现，界面在结果上标「演示」 */
  demo: boolean
  created_at: string
  finished_at: string | null
}

export interface GenModel {
  id: string
  name: string
  vendor: string
  kind: GenKind
  modes: GenMode[]
  ratios: string[]
  resolutions: string[]
  seconds: number[]
  max_count: number
  max_refs: number
  units_each: number
  note: string
  /** false 的模型在列表里显示但不能选，note 说明原因 */
  available: boolean
}

/** 某一类（图片或视频）的默认参数 */
export interface GenDefaults {
  mode: GenMode
  model: string
  ratio: string
  resolution: string | null
  seconds: number | null
  count: number
}

export interface GenOptions {
  models: GenModel[]
  defaults: { image: GenDefaults; video: GenDefaults }
  units_left: number
  video_today: { used: number; limit: number }
}

/** POST /generations 的请求体 */
export interface CreateGenerationBody {
  kind: GenKind
  mode: GenMode
  prompt: string
  model: string
  ratio: string
  resolution?: string
  seconds?: number
  count?: number
  ref_ids?: number[]
  last_frame_id?: number
}

export interface GenerationsQuery {
  kind?: GenKind | ''
  status?: GenStatus | ''
  page?: number
  size?: number
}

export const GEN_RATIOS = ['9:16', '3:4', '1:1', '4:3', '16:9'] as const
export const GEN_PROMPT_MAX = 800
/** 「帮我写好」一次用多少额度（契约第 27 节：POST /generations/prompt 计 2 额度） */
export const GEN_PROMPT_UNITS = 2

export const GEN_KIND_NAMES: Record<GenKind, string> = { image: '图片', video: '视频' }

export const GEN_MODE_NAMES: Record<GenMode, string> = {
  t2i: '文字生成',
  i2i: '参考图生成',
  t2v: '文字生成',
  i2v: '图片生成',
  frames: '首尾帧',
}

export const GEN_STATUS_NAMES: Record<GenStatus, string> = {
  queued: '排队中',
  running: '生成中',
  done: '已完成',
  failed: '没做出来',
  cancelled: '已取消',
}

/**
 * 这次生成用多少额度（契约第 27 节）：
 * 图片 = units_each × 张数；视频 = units_each × ceil(秒数 / 5)。
 * 张数、秒数没给或不合法时按 1 张、5 秒算。
 */
export function genUnits(model: Pick<GenModel, 'kind' | 'units_each'>, opts: { seconds?: number | null; count?: number | null }): number {
  if (model.kind === 'video') {
    const seconds = opts.seconds && opts.seconds > 0 ? opts.seconds : 5
    return model.units_each * Math.ceil(seconds / 5)
  }
  const count = opts.count && opts.count > 0 ? Math.floor(opts.count) : 1
  return model.units_each * count
}

/**
 * 套餐页的额度说明里讲生成花多少：一张图、每 5 秒视频各多少点，用 genUnits 按能选的模型算，
 * 模型之间不一样时给出范围。哪一类一个能选的模型都没有就不提它；都没有返回空串。
 */
export function genCostText(models: readonly GenModel[]): string {
  const span = (kind: GenKind) => {
    const units = models.filter((m) => m.kind === kind && m.available).map((m) => genUnits(m, { count: 1, seconds: 5 }))
    if (!units.length) return ''
    const lo = Math.min(...units)
    const hi = Math.max(...units)
    return lo === hi ? `${lo}` : `${lo}–${hi}`
  }
  const image = span('image')
  const video = span('video')
  const parts = [image && `生成一张图 ${image} 点`, video && `视频每 5 秒 ${video} 点`].filter(Boolean)
  if (!parts.length) return ''
  return `${parts.join('，')}${image.includes('–') || video.includes('–') ? '（看用哪个模型）' : ''}`
}

/** 还在排队或生成中（界面这时每 2 秒轮询一次） */
export function genActive(g: Pick<Generation, 'status'> | null | undefined): boolean {
  return g?.status === 'queued' || g?.status === 'running'
}

/** 「3:4」→ 0.75。认不出来时按 3:4 算，免得占位块塌掉。 */
export function ratioNumber(ratio: string | null | undefined): number {
  const m = /^(\d+(?:\.\d+)?)\s*[:：/x]\s*(\d+(?:\.\d+)?)$/.exec((ratio || '').trim())
  if (!m) return 0.75
  const w = Number(m[1])
  const h = Number(m[2])
  return w > 0 && h > 0 ? w / h : 0.75
}

/** 这种方式要几张参考图：文字生成 0；参考图生成按模型上限（最多 4）；图片生成和首尾帧的开头各 1。 */
export function refLimit(mode: GenMode, model: Pick<GenModel, 'max_refs'> | null | undefined): number {
  if (mode === 'i2i') return Math.max(1, Math.min(4, model?.max_refs ?? 1))
  if (mode === 'i2v' || mode === 'frames') return 1
  return 0
}

/** 只有素材 id 时拼一个引用出来（地址参数 ?ref= 带进来的）。文件地址的写法见契约第 15.8 节。 */
export function assetRefFromId(id: number): AssetRef {
  return {
    id,
    kind: 'image',
    source: '',
    url: `/api/v1/assets/${id}/file`,
    thumb_url: `/api/v1/assets/${id}/file?thumb=1`,
    width: null,
    height: null,
    duration_ms: null,
  }
}

/** 生成工作台的地址（契约第 25.1 节）：指定图片或视频、带上参考图、带上描述。 */
export function studioPath(opts: { kind?: GenKind; ref?: number | null; prompt?: string | null } = {}): string {
  const q = new URLSearchParams()
  if (opts.kind) q.set('kind', opts.kind)
  if (opts.ref) q.set('ref', String(opts.ref))
  const prompt = (opts.prompt || '').trim().slice(0, GEN_PROMPT_MAX)
  if (prompt) q.set('prompt', prompt)
  const s = q.toString()
  return `/content/studio${s ? `?${s}` : ''}`
}

/**
 * 提交失败时给商家看的话。契约规定的四种错误各有各的说法；其余的用服务端给的 message。
 * `toPlan` 为真时界面旁边给一个去套餐页的入口。
 */
export function genErrorText(err: unknown): { text: string; toPlan: boolean } {
  if (!(err instanceof ApiError)) return { text: '没提交上，可能是网络不稳，稍后再试一次。', toPlan: false }
  switch (err.code) {
    case 'ai_quota_exceeded':
      return { text: err.message || '这个月的 AI 额度不够这一次用了。升级套餐后可以接着生成。', toPlan: true }
    case 'video_daily_limit':
      return { text: err.message || '今天能做的视频已经到上限了，明天再来。图片不受影响。', toPlan: false }
    case 'model_unavailable':
      return { text: `${err.message || '这个模型现在用不了'}。换一个模型再试。`.replace(/。。/g, '。'), toPlan: false }
    case 'bad_params':
      return { text: err.message || '有一项参数不对，检查一下再试。', toPlan: false }
    case 'subscription_required':
      return { text: err.message || '套餐到期了，续费后才能接着生成。', toPlan: true }
    default:
      if (err.status === 404 || err.status === 405) return { text: '这个功能还没开放，开放之后就能在这里生成。', toPlan: false }
      return { text: err.message || '没提交上，稍后再试一次。', toPlan: false }
  }
}

export const genKeys = {
  all: ['generations'] as const,
  options: ['generations', 'options'] as const,
  list: (params: GenerationsQuery) => ['generations', 'list', params] as const,
  pages: (params: GenerationsQuery) => ['generations', 'pages', params] as const,
  one: (id: number) => ['generations', 'one', id] as const,
}

export function useGenOptions(enabled = true) {
  return useQuery({
    queryKey: genKeys.options,
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<GenOptions>('/generations/options'),
    staleTime: 30_000,
    // 接口还没上线（404）时不反复重试，界面直接显示「还没开放」
    retry: (count, err) => !(err instanceof ApiError) && count < 2,
  })
}

/** 列表里有任务在排队或生成时每 2 秒刷新，否则不轮询。 */
export function useGenerations(params: GenerationsQuery = {}, enabled = true) {
  return useQuery({
    queryKey: genKeys.list(params),
    enabled: enabled && !!getToken(),
    queryFn: () => api.get<Paged<Generation>>('/generations', params as Record<string, string | number | undefined>),
    refetchInterval: (q) => (q.state.data?.items.some(genActive) ? 2_000 : false),
  })
}

export const GEN_PAGE_SIZE = 12

/** 工作台的结果列表：往下滚动把后面的页接上。有任务在排队或生成时每 2 秒刷新一次。 */
export function useGenerationPages(params: Pick<GenerationsQuery, 'kind'> = {}, enabled = true) {
  return useInfiniteQuery({
    queryKey: genKeys.pages(params),
    enabled: enabled && !!getToken(),
    initialPageParam: 1,
    queryFn: ({ pageParam }) => api.get<Paged<Generation>>('/generations', { kind: params.kind || undefined, page: pageParam, size: GEN_PAGE_SIZE }),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0)
      return loaded < last.total && last.items.length > 0 ? pages.length + 1 : undefined
    },
    refetchInterval: (q) => (q.state.data?.pages.some((page) => page.items.some(genActive)) ? 2_000 : false),
    retry: (count, err) => !(err instanceof ApiError) && count < 2,
  })
}

/** 一条任务；queued / running 时每 2 秒轮询（契约第 27 节）。 */
export function useGeneration(id: number | null | undefined) {
  return useQuery({
    queryKey: id ? genKeys.one(id) : ['generations', 'one', 'none'],
    enabled: !!id && !!getToken(),
    queryFn: () => api.get<Generation>(`/generations/${id}`),
    refetchInterval: (q) => (genActive(q.state.data) ? 2_000 : false),
    retry: (count, err) => !(err instanceof ApiError) && count < 2,
  })
}

type GenPages = InfiniteData<Paged<Generation>>

/**
 * 把一条任务的最新数据写进已经加载的缓存：单条、列表各页都换掉；`prepend` 时放到每个列表的最前面
 * （刚提交的任务要立刻出现在结果区，不等下一次轮询）。
 */
function useGenCache() {
  const qc = useQueryClient()
  const put = (g: Generation, prepend = false) => {
    qc.setQueryData(genKeys.one(g.id), g)
    for (const [key, old] of qc.getQueriesData<GenPages>({ queryKey: ['generations', 'pages'] })) {
      if (!old) continue
      const has = old.pages.some((p) => p.items.some((x) => x.id === g.id))
      if (has) {
        qc.setQueryData<GenPages>(key, { ...old, pages: old.pages.map((p) => ({ ...p, items: p.items.map((x) => (x.id === g.id ? g : x)) })) })
        continue
      }
      // 只看另一类（图片或视频）的列表里不该出现这条
      const only = (key[2] as GenerationsQuery | undefined)?.kind
      if (!prepend || !old.pages.length || (only && only !== g.kind)) continue
      const [first, ...rest] = old.pages
      qc.setQueryData<GenPages>(key, { ...old, pages: [{ ...first, total: first.total + 1, items: [g, ...first.items] }, ...rest] })
    }
  }
  const drop = (id: number) => {
    qc.removeQueries({ queryKey: genKeys.one(id) })
    qc.setQueriesData<GenPages>({ queryKey: ['generations', 'pages'] }, (old) =>
      old ? { ...old, pages: old.pages.map((p) => ({ ...p, total: Math.max(0, p.total - (p.items.some((x) => x.id === id) ? 1 : 0)), items: p.items.filter((x) => x.id !== id) })) } : old,
    )
  }
  /** 额度、今天的视频段数、素材库都可能跟着变 */
  const refresh = (assets = false) => {
    void qc.invalidateQueries({ queryKey: genKeys.all })
    void qc.invalidateQueries({ queryKey: ['workspace'] })
    if (assets) void qc.invalidateQueries({ queryKey: ['assets'] })
  }
  return { put, drop, refresh }
}

/** 提交一条生成任务。成功后立刻出现在列表最前面，并刷新额度；出错原样抛出，由调用方按 code 提示。 */
export function useCreateGeneration() {
  const cache = useGenCache()
  return useMutation({
    mutationFn: (body: CreateGenerationBody) => api.post<Generation>('/generations', body),
    onSuccess: (g) => {
      cache.put(g, true)
      cache.refresh()
    },
  })
}

/** 取消、重试、删除、存进素材库（契约第 27 节）。出错原样抛出。 */
export function useGenActions() {
  const cache = useGenCache()
  return {
    /** 取消一条排队中或生成中的任务，预扣的额度会退回 */
    cancel: async (id: number): Promise<Generation> => {
      const g = await api.post<Generation>(`/generations/${id}/cancel`)
      cache.put(g)
      cache.refresh()
      return g
    },
    /** 用同样的参数再提一条（原来那条留着），返回新的那条 */
    retry: async (id: number): Promise<Generation> => {
      const g = await api.post<Generation>(`/generations/${id}/retry`)
      cache.put(g, true)
      cache.refresh()
      return g
    },
    /** 删除一条任务；没存进素材库的结果一并删除 */
    remove: async (id: number): Promise<void> => {
      await api.del(`/generations/${id}`)
      cache.drop(id)
      cache.refresh(true)
    },
    /** 把结果存进素材库；不给 assetIds 就是这条任务的全部结果 */
    save: async (id: number, assetIds?: number[]): Promise<Generation> => {
      const g = await api.post<Generation>(`/generations/${id}/save`, assetIds?.length ? { asset_ids: assetIds } : {})
      cache.put(g)
      cache.refresh(true)
      return g
    },
    refresh: cache.refresh,
  }
}

/** 「帮我写好」可以带上的面板设置：后端按生成方式、所选模型、时长和参考图来决定怎么写。都可以不给。 */
export interface PromptHint {
  mode?: GenMode
  model?: string
  seconds?: number
  ref_ids?: number[]
}

/** 「帮我写好」：把一句短话扩写成适合出图或出片的描述，计 2 额度。 */
export async function expandPrompt(kind: GenKind, text: string, hint: PromptHint = {}): Promise<string> {
  const res = await api.post<{ text: string }>('/generations/prompt', { kind, text, ...hint })
  return (res?.text || '').slice(0, GEN_PROMPT_MAX)
}

/**
 * 素材页的「AI 草稿」只知道素材 id，而存进素材库的接口是按任务走的（POST /generations/{id}/save）。
 * 这里翻已完成的任务，找出这张草稿是哪条任务出的。最多翻 5 页（每页 100 条），找不到返回 null。
 */
export async function findGenerationOfAsset(assetId: number): Promise<Generation | null> {
  for (let page = 1; page <= 5; page++) {
    const res = await api.get<Paged<Generation>>('/generations', { status: 'done', page, size: 100 })
    const hit = res.items.find((g) => g.results.some((r) => r.id === assetId))
    if (hit) return hit
    if (page * 100 >= res.total || !res.items.length) break
  }
  return null
}
