/** 素材库的纯逻辑：上传前校验、人话错误、上传排队、筛选参数（契约第 15.8 节）。 */

import { ApiError } from './api'
import type { Asset } from './studio'

type AssetKind = Asset['kind']

/** 契约第 15.8 节：图片 jpg / png / webp ≤ 20 MB；视频 mp4 / mov ≤ 300 MB；音频 mp3 / wav / m4a ≤ 20 MB。 */
export const ASSET_LIMITS: Record<AssetKind, { extensions: string[]; maxBytes: number }> = {
  image: { extensions: ['jpg', 'jpeg', 'png', 'webp'], maxBytes: 20 * 1024 * 1024 },
  video: { extensions: ['mp4', 'mov'], maxBytes: 300 * 1024 * 1024 },
  audio: { extensions: ['mp3', 'wav', 'm4a'], maxBytes: 20 * 1024 * 1024 },
}

export const ASSET_KIND_NAMES: Record<AssetKind, string> = { image: '图片', video: '视频', audio: '音频' }

/** 给 <input type="file"> 的 accept。 */
export const ASSET_ACCEPT = Object.values(ASSET_LIMITS)
  .flatMap((limit) => limit.extensions.map((ext) => `.${ext}`))
  .join(',')

/** 同时最多传几个，其余排队。 */
export const MAX_PARALLEL_UPLOADS = 3

function trimZero(value: number, digits: number): string {
  return value.toFixed(digits).replace(/\.0+$/, '')
}

/** 用人话的单位显示大小：1 MB 以下用 KB，1 GB 以下用 MB，再往上用 GB。 */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 KB'
  const mb = 1024 * 1024
  const gb = 1024 * mb
  if (bytes < mb) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  if (bytes < gb) return `${trimZero(bytes / mb, bytes >= 100 * mb ? 0 : 1)} MB`
  return `${trimZero(bytes / gb, 1)} GB`
}

/** 时长显示成「分:秒」，没有时长时返回空串。 */
export function durationLabel(ms: number | null | undefined): string {
  if (!ms || ms <= 0) return ''
  const seconds = Math.max(1, Math.round(ms / 1000))
  const minutes = Math.floor(seconds / 60)
  if (minutes >= 60) {
    return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
  }
  return `${minutes}:${String(seconds % 60).padStart(2, '0')}`
}

function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.')
  if (dot <= 0 || dot === name.length - 1) return ''
  return name.slice(dot + 1).toLowerCase()
}

/** 按扩展名判断素材种类；扩展名不在支持范围内时返回 null（后端也按扩展名和文件头核对）。 */
export function assetKindForFile(file: Pick<File, 'name'>): AssetKind | null {
  const ext = extensionOf(file.name)
  for (const kind of Object.keys(ASSET_LIMITS) as AssetKind[]) {
    if (ASSET_LIMITS[kind].extensions.includes(ext)) return kind
  }
  return null
}

function kindFromMime(mime: string): AssetKind | null {
  if (mime.startsWith('image/')) return 'image'
  if (mime.startsWith('video/')) return 'video'
  if (mime.startsWith('audio/')) return 'audio'
  return null
}

function extensionList(kind: AssetKind): string {
  return ASSET_LIMITS[kind].extensions.filter((ext) => ext !== 'jpeg').join('、')
}

/**
 * 上传前的校验，不合格时返回一句说给商家听的原因，合格返回 null。
 * 先看格式（扩展名），再看是不是空文件，最后看大小上限。
 */
export function validateAssetFile(file: Pick<File, 'name' | 'size' | 'type'>): string | null {
  const kind = assetKindForFile(file)
  if (!kind) {
    const ext = extensionOf(file.name)
    const guessed = kindFromMime(file.type || '')
    if (guessed) {
      const what = ext ? `这个是 ${ext.toUpperCase()} 格式` : '这个文件没有扩展名'
      return `${ASSET_KIND_NAMES[guessed]}只支持 ${extensionList(guessed)}，${what}。`
    }
    return '这种文件放不进素材库。可以传图片（jpg、png、webp）、视频（mp4、mov）或音频（mp3、wav、m4a）。'
  }
  if (file.size <= 0) return '这个文件是空的，换一个再试。'
  const limit = ASSET_LIMITS[kind]
  if (file.size > limit.maxBytes) {
    return `这个${ASSET_KIND_NAMES[kind]}有 ${formatBytes(file.size)}，最大 ${formatBytes(limit.maxBytes)}。`
  }
  return null
}

export interface FileCheck<F> {
  accepted: F[]
  rejected: { file: F; reason: string }[]
}

/** 把一批文件分成能传的和不能传的，不能传的逐个带上原因。 */
export function splitAssetFiles<F extends Pick<File, 'name' | 'size' | 'type'>>(files: F[]): FileCheck<F> {
  const result: FileCheck<F> = { accepted: [], rejected: [] }
  for (const file of files) {
    const reason = validateAssetFile(file)
    if (reason) result.rejected.push({ file, reason })
    else result.accepted.push(file)
  }
  return result
}

/** 上传失败时给商家看的话：服务端的 message 原样展示，容量满了另外告诉他怎么办。 */
export function uploadErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'storage_full') return `${error.message} 删掉一些不用的素材就能腾出空间。`
    return error.message
  }
  return '没传上去，请稍后再试。'
}

export function isAbortError(error: unknown): boolean {
  return (error as { name?: string } | null)?.name === 'AbortError'
}

export type UploadState = 'queued' | 'uploading' | 'done' | 'failed' | 'cancelled' | 'rejected'

/** 排队调度：按加入顺序，挑出现在可以开始传的几个（同时最多 MAX_PARALLEL_UPLOADS 个）。 */
export function pickUploadsToStart<T extends { id: string; state: UploadState }>(items: T[], max = MAX_PARALLEL_UPLOADS): string[] {
  const running = items.filter((item) => item.state === 'uploading').length
  const room = Math.max(0, max - running)
  return items
    .filter((item) => item.state === 'queued')
    .slice(0, room)
    .map((item) => item.id)
}

// ───────── 筛选条件（放在地址栏里） ─────────

export type AssetKindFilter = '' | AssetKind
export type AssetSourceFilter = '' | 'upload' | 'ai' | 'render'

export interface AssetFilters {
  kind: AssetKindFilter
  source: AssetSourceFilter
  q: string
}

const KIND_VALUES: AssetKindFilter[] = ['', 'image', 'video', 'audio']
const SOURCE_VALUES: AssetSourceFilter[] = ['', 'upload', 'ai', 'render']

/** 地址栏 → 筛选条件。来源默认「我上传的」，`source=all` 表示全部；认不出的值按默认处理。 */
export function parseAssetFilters(params: URLSearchParams): AssetFilters {
  const kindRaw = params.get('kind') || ''
  const sourceRaw = params.get('source')
  const kind = (KIND_VALUES as string[]).includes(kindRaw) ? (kindRaw as AssetKindFilter) : ''
  let source: AssetSourceFilter = 'upload'
  if (sourceRaw === 'all') source = ''
  else if (sourceRaw && (SOURCE_VALUES as string[]).includes(sourceRaw)) source = sourceRaw as AssetSourceFilter
  return { kind, source, q: (params.get('q') || '').trim().slice(0, 60) }
}

/** 筛选条件 → 地址栏。默认值不写进地址栏，保留其他无关参数。 */
export function writeAssetFilters(base: URLSearchParams, filters: AssetFilters): URLSearchParams {
  const next = new URLSearchParams(base)
  if (filters.kind) next.set('kind', filters.kind)
  else next.delete('kind')
  if (filters.source === 'upload') next.delete('source')
  else next.set('source', filters.source || 'all')
  if (filters.q.trim()) next.set('q', filters.q.trim())
  else next.delete('q')
  return next
}

/** 刚传好的素材是否符合当前筛选（符合才立刻插到列表最前面）。 */
export function matchesAssetFilters(asset: Pick<Asset, 'kind' | 'source'>, filters: AssetFilters): boolean {
  if (filters.q) return false
  if (filters.kind && asset.kind !== filters.kind) return false
  if (filters.source && asset.source !== filters.source) return false
  return true
}

/** 合并刚传好的和接口返回的：刚传好的排最前；同一条以接口返回的为准（状态、标签会更新）。 */
export function mergeAssets(fresh: Asset[], server: Asset[]): Asset[] {
  const byId = new Map(server.map((asset) => [asset.id, asset]))
  const head = fresh.map((asset) => byId.get(asset.id) ?? asset)
  const headIds = new Set(head.map((asset) => asset.id))
  return [...head, ...server.filter((asset) => !headIds.has(asset.id))]
}

/** 从已加载的素材里数出最常见的标签，给筛选用。 */
export function topTags(assets: Pick<Asset, 'tags'>[], limit = 8): string[] {
  const counts = new Map<string, number>()
  for (const asset of assets) {
    for (const tag of asset.tags) counts.set(tag, (counts.get(tag) ?? 0) + 1)
  }
  return Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-CN'))
    .slice(0, limit)
    .map(([tag]) => tag)
}
