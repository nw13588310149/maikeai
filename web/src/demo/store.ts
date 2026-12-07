/** 演示数据的内存库，持久化到 localStorage（键 mk_demo_store），刷新页面不丢。 */

import { emptyDB, type DemoDB } from './model'

export const STORE_KEY = 'mk_demo_store'
const FILES_KEY = 'mk_demo_files'

/** 重置演示时一并清掉的前端自己的键 */
export const APP_KEYS = ['mk_token', 'mk_guest_token', STORE_KEY, FILES_KEY]

let cache: DemoDB | null = null
/** 用户上传的图片缩成小图后存这里；视频只在本次打开期间用 blob 地址 */
let files: Record<string, string> | null = null
const blobs = new Map<number, string>()

function storage(): Storage | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null
  } catch {
    return null
  }
}

/**
 * 浏览器里存着的旧数据可能是上一版结构。版本号不动（提升版本号会让演示数据整个重建，正在看的进度就没了），改成读出来时补齐：
 * - 顶层缺的表（threads、generations、activities、browseSessions、automation……）用空库的默认值填上；
 * - 工作流定义里上一轮的 `employees` 作废，读到就丢（契约第 26.2 节），版本快照里的也一样；
 * - 获客阶段缺的筛选词、AI 再筛、获客号回复、养号互动这几项（契约第 30.2 节）补上默认值；
 * - 账号缺的 `grants`、`routine` 不在这里补，由 handlers/automation.ts 的 ensureAutomation 在用到时补默认值。
 */
export function migrate(data: DemoDB): DemoDB {
  const d: DemoDB = { ...emptyDB(), ...data }
  for (const key of ['threads', 'generations', 'activities', 'browseSessions'] as const) {
    if (!Array.isArray(d[key])) (d as unknown as Record<string, unknown>)[key] = []
  }
  if (!d.automation || typeof d.automation !== 'object') d.automation = { paused: false, paused_at: null }
  // 上一版演示里起草过回复的，获客号回复评论按「开着」算，免得已经在等确认的回复对不上
  const replied = Array.isArray(d.actions) && d.actions.some((a) => a.kind === 'reply' && a.lead_id)
  const drop = (def: unknown) => {
    if (!def || typeof def !== 'object') return
    delete (def as { employees?: unknown }).employees
    // 获客阶段在契约第 30.2 节加的几项，旧数据里没有：补上默认值
    const stages = (def as { stages?: { type?: string }[] }).stages
    const engage = Array.isArray(stages) ? (stages.find((s) => s?.type === 'engage') as Record<string, unknown> | undefined) : undefined
    if (!engage) return
    if (!Array.isArray(engage.comment_keywords)) engage.comment_keywords = []
    if (typeof engage.max_comments !== 'number') engage.max_comments = 100
    if (typeof engage.max_items !== 'number') engage.max_items = 30
    if (typeof engage.comment_max_age_days !== 'number') engage.comment_max_age_days = 30
    if (typeof engage.ai_filter !== 'boolean') engage.ai_filter = true
    if (typeof engage.scout_reply !== 'boolean') engage.scout_reply = replied
    if (typeof engage.nurture_enabled !== 'boolean') engage.nurture_enabled = false
    if (!Array.isArray(engage.nurture_actions)) engage.nurture_actions = ['like', 'comment']
  }
  drop(d.workflow?.definition)
  for (const r of d.revisions ?? []) drop(r.snapshot?.definition)
  return d
}

function load(): DemoDB | null {
  const raw = storage()?.getItem(STORE_KEY)
  if (!raw) return null
  try {
    const data = JSON.parse(raw) as DemoDB
    return data && data.version === 1 ? migrate(data) : null
  } catch {
    return null
  }
}

export function db(): DemoDB {
  if (!cache) cache = load() ?? emptyDB()
  return cache
}

export function save(): void {
  if (!cache) return
  try {
    storage()?.setItem(STORE_KEY, JSON.stringify(cache))
  } catch {
    console.warn('[演示] 保存演示数据失败（浏览器存储已满），本次改动只在内存里')
  }
}

export function replaceDB(next: DemoDB): void {
  cache = next
  save()
}

export function nextId(table: string): number {
  const d = db()
  const n = (d.seq[table] ?? 0) + 1
  d.seq[table] = n
  return n
}

/** 清空演示数据和前端的登录状态 */
export function wipeAll(): void {
  const s = storage()
  APP_KEYS.forEach((k) => s?.removeItem(k))
  cache = emptyDB()
  files = {}
  blobs.clear()
}

function loadFiles(): Record<string, string> {
  if (!files) {
    try {
      files = JSON.parse(storage()?.getItem(FILES_KEY) || '{}') as Record<string, string>
    } catch {
      files = {}
    }
  }
  return files
}

export function getFile(assetId: number): string | null {
  return blobs.get(assetId) ?? loadFiles()[String(assetId)] ?? null
}

export function putFile(assetId: number, dataUrl: string): void {
  const map = loadFiles()
  map[String(assetId)] = dataUrl
  try {
    storage()?.setItem(FILES_KEY, JSON.stringify(map))
  } catch {
    delete map[String(assetId)]
  }
}

export function putBlob(assetId: number, url: string): void {
  blobs.set(assetId, url)
}
