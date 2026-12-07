/**
 * 做内容时点「AI 生成一张」会离开这一页去生成工作台。走之前把弹窗里已经填的存进 sessionStorage，
 * 回到内容页时取出来，重新打开弹窗、填回去，并切到「AI 生成的」那一栏（刚生成、存进素材库的图在那里）。
 * 只留一份，取一次就删；放久了（超过 2 小时）当作不要了。
 */

import type { AssetRef, ContentFormat } from '@/lib/studio'

const KEY = 'mk_compose_draft'
const TTL_MS = 2 * 3600_000

export interface ComposeDraft {
  format: ContentFormat
  topic: string
  brief: string
  aiPrompt: string
  picked: number[]
  carried: AssetRef[]
  advanced: boolean
  aspectRatio: '3:4' | '9:16' | '1:1'
  imageCount: number
  videoSeconds: number
  shotCount: number
}

function store(): Storage | null {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage : null
  } catch {
    return null
  }
}

export function saveComposeDraft(draft: ComposeDraft): void {
  try {
    store()?.setItem(KEY, JSON.stringify({ at: Date.now(), draft }))
  } catch {
    // 存不下（隐私模式、满了）就算了，最多回来要重填
  }
}

function read(): ComposeDraft | null {
  try {
    const raw = store()?.getItem(KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as { at?: number; draft?: ComposeDraft }
    if (!parsed.draft || typeof parsed.at !== 'number' || Date.now() - parsed.at > TTL_MS) return null
    return parsed.draft
  } catch {
    return null
  }
}

/** 有没有一份没写完的（工作台的返回链接用它决定怎么写） */
export function hasComposeDraft(): boolean {
  return read() !== null
}

/** 取出没写完的那份并删掉；没有或过期了返回 null */
export function takeComposeDraft(): ComposeDraft | null {
  const draft = read()
  try {
    store()?.removeItem(KEY)
  } catch {
    // 忽略
  }
  return draft
}
