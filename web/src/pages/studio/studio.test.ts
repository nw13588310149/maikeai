/**
 * 生成工作台的演示接口（契约第 27 节）和面板的纯逻辑。
 * 基础的「选项、创建、推进到完成、错误码」在 src/demo/demo.test.ts 里，这里测其余的：
 * 取消、失败和重试、存进素材库、删除、扩写描述、视频每天的上限、用结果做内容，以及面板参数的收拢和提交前的检查。
 */

import { beforeEach, describe, expect, it, vi } from 'vitest'

import { hasComposeDraft, saveComposeDraft, takeComposeDraft, type ComposeDraft } from '../../components/content/composeDraft'

import { timing } from '../../demo/clock'
import '../../demo/handlers'
import { generationImage } from '../../demo/handlers/generations'
import { dispatch } from '../../demo/router'
import { buildStage } from '../../demo/seed'
import { db, wipeAll } from '../../demo/store'
import { GEN_PROMPT_UNITS, genCostText, studioPath, type GenOptions, type Generation } from '../../lib/gen'
import type { Asset, Content } from '../../lib/studio'
import { genExamples } from './examples'
import { BLANK_FORMS, buildBody, buildPromptHint, fitForm, formUnits, hasStyle, pickModel, STYLE_CHIPS, submitBlock, toggleStyle } from './form'

timing.scale = 0

async function call(method: string, path: string, body: Record<string, unknown> = {}) {
  const res = await dispatch({ method, url: new URL(`http://demo.local/api/v1${path}`), body, form: null, token: 'demo.test' })
  if (res.kind !== 'json') throw new Error('这里只测普通接口')
  return { status: res.status, data: res.data }
}

const errorCode = (data: unknown) => (data as { error: { code: string } }).error.code
const options = async () => (await call('GET', '/generations/options')).data as GenOptions
const get = async (id: number) => (await call('GET', `/generations/${id}`)).data as Generation
const create = async (body: Record<string, unknown>) => (await call('POST', '/generations', body)).data as Generation
/** 把用时改成 0：下一次请求进来时这条就到点了 */
const rush = (id: number) => {
  db().generations.find((g) => g.id === id)!.duration_ms = 0
}
const done = async (body: Record<string, unknown>) => {
  const g = await create(body)
  rush(g.id)
  return get(g.id)
}

beforeEach(async () => {
  wipeAll()
  await buildStage('review')
})

describe('演示数据', () => {
  it('已接账号的阶段有四条历史：两条图片、一条视频、一条没做出来；自带的历史不扣额度', async () => {
    const list = (await call('GET', '/generations?size=50')).data as { total: number; items: Generation[] }
    expect(list.total).toBe(4)
    const by = (kind: string, status: string) => list.items.filter((g) => g.kind === kind && g.status === status)
    expect(by('image', 'done')).toHaveLength(2)
    expect(new Set(by('image', 'done').map((g) => g.ratio)).size).toBe(2)
    expect(by('video', 'done')).toHaveLength(1)
    expect(by('image', 'failed')).toHaveLength(1)
    expect(list.items.find((g) => g.status === 'failed')!.error).toBeTruthy()
    expect(list.items.some((g) => g.results.some((r) => r.saved))).toBe(true)
    const o = await options()
    expect(o.units_left).toBe(db().subscription!.ai_units)
    // 视频放在昨天，不占今天的段数
    expect(o.video_today.used).toBe(0)
  })

  it('刚注册和没接账号的阶段是空的', async () => {
    for (const stage of ['fresh', 'built'] as const) {
      await buildStage(stage)
      expect(((await call('GET', '/generations')).data as { total: number }).total).toBe(0)
    }
  })

  it('模型名字是中性的，不带任何厂商的型号', async () => {
    const o = await options()
    for (const m of o.models) {
      expect(m.name).toMatch(/^[\u4e00-\u9fa5]+$/)
      expect(m.vendor).toBe('演示')
    }
  })
})

describe('取消、失败、重试', () => {
  it('取消后额度退回，今天的视频段数也让出来；已经结束的不能再取消', async () => {
    const before = await options()
    const g = await create({ kind: 'video', prompt: '清晨开门的一个镜头' })
    expect((await options()).units_left).toBe(before.units_left - g.units)
    expect((await options()).video_today.used).toBe(1)
    const r = await call('POST', `/generations/${g.id}/cancel`)
    expect((r.data as Generation).status).toBe('cancelled')
    const after = await options()
    expect(after.units_left).toBe(before.units_left)
    expect(after.video_today.used).toBe(0)
    const again = await call('POST', `/generations/${g.id}/cancel`)
    expect([again.status, errorCode(again.data)]).toEqual([400, 'invalid_state'])
    // 取消之后到点也不会出结果
    rush(g.id)
    expect((await get(g.id)).results).toHaveLength(0)
  })

  it('描述里带「失败」的任务会失败，额度退回；再试一次的那条会成功', async () => {
    const before = await options()
    const failed = await done({ kind: 'image', prompt: '故意失败的一张图', count: 2 })
    expect(failed.status).toBe('failed')
    expect(failed.error).toContain('失败')
    expect(failed.results).toHaveLength(0)
    expect((await options()).units_left).toBe(before.units_left)

    const retry = await call('POST', `/generations/${failed.id}/retry`)
    expect(retry.status).toBe(200)
    const next = retry.data as Generation
    expect(next.id).not.toBe(failed.id)
    expect(next).toMatchObject({ prompt: failed.prompt, count: 2, ratio: failed.ratio, model: failed.model })
    rush(next.id)
    const ok = await get(next.id)
    expect(ok.status).toBe('done')
    expect(ok.results).toHaveLength(2)
    expect((await options()).units_left).toBe(before.units_left - ok.units)
    // 原来那条还在
    expect((await get(failed.id)).status).toBe('failed')
  })

  it('做好的任务不能重试', async () => {
    const g = await done({ kind: 'image', prompt: '一盘可颂' })
    const r = await call('POST', `/generations/${g.id}/retry`)
    expect([r.status, errorCode(r.data)]).toEqual([400, 'invalid_state'])
  })
})

describe('存进素材库和删除', () => {
  it('可以只存其中一张；存了的进素材列表，没存的还是草稿', async () => {
    const g = await done({ kind: 'image', prompt: '一盘可颂', count: 3 })
    const [first, second, third] = g.results.map((r) => r.id)
    const saved = (await call('POST', `/generations/${g.id}/save`, { asset_ids: [second] })).data as Generation
    expect(saved.results.map((r) => r.saved)).toEqual([false, true, false])
    const library = ((await call('GET', '/assets?source=ai&size=100')).data as { items: Asset[] }).items.map((a) => a.id)
    expect(library).toContain(second)
    expect(library).not.toContain(first)
    const drafts = ((await call('GET', '/assets?draft=1&size=100')).data as { items: Asset[] }).items.map((a) => a.id)
    expect(drafts).toEqual(expect.arrayContaining([first, third]))
    expect(drafts).not.toContain(second)

    const all = (await call('POST', `/generations/${g.id}/save`)).data as Generation
    expect(all.results.every((r) => r.saved)).toBe(true)
  })

  it('别的任务的结果存不进来；没做好的不能存', async () => {
    const a = await done({ kind: 'image', prompt: '一盘可颂' })
    const b = await done({ kind: 'image', prompt: '一杯拿铁' })
    const wrong = await call('POST', `/generations/${a.id}/save`, { asset_ids: [b.results[0].id] })
    expect([wrong.status, errorCode(wrong.data)]).toEqual([400, 'bad_params'])
    const pending = await create({ kind: 'image', prompt: '还在做的一张' })
    const early = await call('POST', `/generations/${pending.id}/save`)
    expect([early.status, errorCode(early.data)]).toEqual([400, 'invalid_state'])
  })

  it('删除任务时，没存的结果一起删，存过的留在素材库；还在做的退回额度', async () => {
    const g = await done({ kind: 'image', prompt: '一盘可颂', count: 2 })
    const [kept, dropped] = g.results.map((r) => r.id)
    await call('POST', `/generations/${g.id}/save`, { asset_ids: [kept] })
    expect((await call('DELETE', `/generations/${g.id}`)).status).toBe(200)
    expect((await call('GET', `/generations/${g.id}`)).status).toBe(404)
    const library = ((await call('GET', '/assets?source=ai&size=100')).data as { items: Asset[] }).items.map((a) => a.id)
    expect(library).toContain(kept)
    const drafts = ((await call('GET', '/assets?draft=1&size=100')).data as { items: Asset[] }).items.map((a) => a.id)
    expect(drafts).not.toContain(dropped)

    const before = await options()
    const running = await create({ kind: 'image', prompt: '还在做的一张', count: 4 })
    await call('DELETE', `/generations/${running.id}`)
    expect((await options()).units_left).toBe(before.units_left)
  })
})

describe('帮我写好', () => {
  it('把一句话扩写得更具体，保留原话，计 2 额度；视频会加上镜头怎么动', async () => {
    const before = await options()
    const image = (await call('POST', '/generations/prompt', { kind: 'image', text: '周末限定的肉桂卷' })).data as { text: string }
    expect(image.text.startsWith('周末限定的肉桂卷')).toBe(true)
    expect(image.text.length).toBeGreaterThan(30)
    expect(image.text.length).toBeLessThanOrEqual(800)
    expect((await options()).units_left).toBe(before.units_left - GEN_PROMPT_UNITS)
    const video = (await call('POST', '/generations/prompt', { kind: 'video', text: '周末限定的肉桂卷' })).data as { text: string }
    expect(video.text).toMatch(/镜头|机位/)
    // 同一句话每次扩写出来的一样（按规则写的，不是随机的）
    const again = (await call('POST', '/generations/prompt', { kind: 'image', text: '周末限定的肉桂卷' })).data as { text: string }
    expect(again.text).toBe(image.text)
  })

  it('带上面板的设置：有参考图时先交代图怎么用，不替图里补场景', async () => {
    const o = await options()
    const ref = { id: 7, kind: 'image' as const, source: 'upload', url: '', thumb_url: null, width: null, height: null, duration_ms: null }
    const last = { ...ref, id: 9 }
    // 文字生成：只带生成方式、模型和时长
    const plain = fitForm({ ...BLANK_FORMS.video, prompt: '清晨开门', seconds: 10 }, 'video', o)
    expect(buildPromptHint('video', plain)).toEqual({ mode: 't2v', model: plain.model, seconds: 10 })
    expect(buildPromptHint('image', { ...BLANK_FORMS.image })).toEqual({ mode: 't2i' })
    // 参考图生成带全部参考图；图片生成视频只带第一张；首尾帧依次是开头、结尾
    expect(buildPromptHint('image', { ...BLANK_FORMS.image, mode: 'i2i', refs: [ref, last] }).ref_ids).toEqual([7, 9])
    expect(buildPromptHint('video', { ...BLANK_FORMS.video, mode: 'i2v', refs: [ref, last] }).ref_ids).toEqual([7])
    expect(buildPromptHint('video', { ...BLANK_FORMS.video, mode: 'frames', refs: [ref], lastFrame: last }).ref_ids).toEqual([7, 9])

    const hint = buildPromptHint('video', { ...BLANK_FORMS.video, mode: 'i2v', refs: [ref] })
    const moved = (await call('POST', '/generations/prompt', { kind: 'video', text: '让它动起来', ...hint })).data as { text: string }
    expect(moved.text.startsWith('以图片的画面作为开头')).toBe(true)
    expect(moved.text).toContain('让它动起来')
    expect(moved.text).not.toMatch(/放在|旁边有/)
    const swapped = (await call('POST', '/generations/prompt', { kind: 'image', text: '换成吧台背景', mode: 'i2i', ref_ids: [7] })).data as { text: string }
    expect(swapped.text.startsWith('参考图一')).toBe(true)
  })

  it('没写话、额度不够，各有各的错误码', async () => {
    const empty = await call('POST', '/generations/prompt', { kind: 'image', text: '  ' })
    expect([empty.status, errorCode(empty.data)]).toEqual([400, 'bad_params'])
    db().subscription!.ai_used = db().subscription!.ai_units - 1
    const poor = await call('POST', '/generations/prompt', { kind: 'image', text: '一盘可颂' })
    expect([poor.status, errorCode(poor.data)]).toEqual([402, 'ai_quota_exceeded'])
  })
})

describe('视频', () => {
  it('每天最多三段，第四段被拒绝并说明上限；取消一段之后又能提', async () => {
    db().subscription!.ai_units = 100_000
    const made: Generation[] = []
    for (let i = 0; i < 3; i++) made.push(await create({ kind: 'video', prompt: `第 ${i + 1} 段` }))
    const fourth = await call('POST', '/generations', { kind: 'video', prompt: '第 4 段' })
    expect([fourth.status, errorCode(fourth.data)]).toEqual([400, 'video_daily_limit'])
    expect((fourth.data as { error: { message: string } }).error.message).toContain('3')
    // 图片不受影响
    expect((await call('POST', '/generations', { kind: 'image', prompt: '一张图' })).status).toBe(200)
    await call('POST', `/generations/${made[0].id}/cancel`)
    expect((await call('POST', '/generations', { kind: 'video', prompt: '第 4 段' })).status).toBe(200)
  })

  it('图片生成要一张开头的画面，首尾帧还要一张结尾的；结果带着这些图', async () => {
    const images = ((await call('GET', '/assets?kind=image&size=10')).data as { items: Asset[] }).items
    const noRef = await call('POST', '/generations', { kind: 'video', mode: 'i2v', prompt: '动起来' })
    expect([noRef.status, errorCode(noRef.data)]).toEqual([400, 'bad_params'])
    const noLast = await call('POST', '/generations', { kind: 'video', mode: 'frames', prompt: '动起来', ref_ids: [images[0].id] })
    expect([noLast.status, errorCode(noLast.data)]).toEqual([400, 'bad_params'])
    const g = await done({ kind: 'video', mode: 'frames', prompt: '从出炉到上架', ref_ids: [images[0].id], last_frame_id: images[1].id })
    expect(g.status).toBe('done')
    expect(g.refs.map((r) => r.id)).toEqual([images[0].id])
    expect(g.last_frame?.id).toBe(images[1].id)
    expect(g.results).toHaveLength(1)
    expect(g.results[0]).toMatchObject({ kind: 'video', duration_ms: 5000 })
  })
})

describe('示意图', () => {
  it('工作台的结果按任务参数现画，同一任务的几张不一样；别的素材不归它画', async () => {
    const g = await done({ kind: 'image', prompt: '俯拍一桌面包', count: 4, ratio: '1:1' })
    const pictures = g.results.map((r) => generationImage(db().assets.find((a) => a.id === r.id)!))
    expect(pictures.every((p) => p?.startsWith('data:image/svg+xml'))).toBe(true)
    expect(new Set(pictures).size).toBe(4)
    const upload = db().assets.find((a) => a.source === 'upload')!
    expect(generationImage(upload)).toBeNull()
  })
})

describe('用生成的结果做内容', () => {
  /** 把制作计划的开始时间往前挪，下一次请求进来时各步都到点了 */
  const finishContent = async (id: number) => {
    const c = db().contents.find((x) => x.id === id)!
    if (c.gen) c.gen.start -= 10 * 60_000
    return (await call('GET', `/contents/${id}`)).data as Content
  }

  it('用一段视频直接做：步骤只有写文案和做封面，视频原样用上，草稿转正', async () => {
    const g = await done({ kind: 'video', prompt: '清晨开门的一个镜头' })
    const videoId = g.results[0].id
    const r = await call('POST', '/contents', { format: 'ai_video', topic: '清晨开门', video_asset_id: videoId })
    expect(r.status).toBe(200)
    const c = r.data as Content
    expect(c.status).toBe('generating')
    expect(c.progress.map((p) => p.key)).toEqual(['write', 'cover'])
    const made = await finishContent(c.id)
    expect(made.status).toBe('draft')
    expect(made.video?.id).toBe(videoId)
    expect(made.format).toBe('ai_video')
    expect(made.declare_ai).toBe(true)
    expect(made.title).toBeTruthy()
    expect(made.cover).toBeTruthy()
    expect((await get(g.id)).results[0].saved).toBe(true)
    // 现成的视频没有可以重做的画面
    const redo = await call('POST', `/contents/${c.id}/regenerate`, { part: 'video' })
    expect(redo.status).toBe(400)
  })

  it('视频素材不存在时拒绝', async () => {
    const r = await call('POST', '/contents', { format: 'ai_video', topic: '清晨开门', video_asset_id: 999_999 })
    expect(r.status).toBe(400)
    const image = ((await call('GET', '/assets?kind=image&size=1')).data as { items: Asset[] }).items[0]
    expect((await call('POST', '/contents', { format: 'ai_video', topic: '清晨开门', video_asset_id: image.id })).status).toBe(400)
  })

  it('图文里指定 AI 生成的图：做好之后这张图排在最前面，草稿转正', async () => {
    const g = await done({ kind: 'image', prompt: '一盘可颂', count: 2 })
    const picked = g.results[1].id
    const c = (await call('POST', '/contents', { format: 'image_text', topic: '周末的可颂', asset_ids: [picked] })).data as Content
    const made = await finishContent(c.id)
    expect(made.status).toBe('draft')
    expect(made.images[0].id).toBe(picked)
    expect(made.declare_ai).toBe(true)
    const after = await get(g.id)
    expect(after.results.map((r) => r.saved)).toEqual([false, true])
  })

  it('不带这两样时和原来一样：图文按上传的素材配图', async () => {
    const upload = ((await call('GET', '/assets?kind=image&size=1')).data as { items: Asset[] }).items[0]
    const c = (await call('POST', '/contents', { format: 'image_text', topic: '今天的第一炉', asset_ids: [upload.id] })).data as Content
    expect(c.progress.map((p) => p.key)).toEqual(['write', 'images', 'cover'])
    const made = await finishContent(c.id)
    expect(made.images[0].id).toBe(upload.id)
  })
})

describe('面板的参数', () => {
  it('切换模型后把不支持的取值收拢到它支持的；文字生成不带参考图', async () => {
    const o = await options()
    const ref = { id: 1, kind: 'image' as const, source: 'upload', url: '', thumb_url: null, width: null, height: null, duration_ms: null }
    const image = fitForm({ ...BLANK_FORMS.image, ratio: '2:1', count: 9, resolution: '8K', refs: [ref] }, 'image', o)
    expect(image).toMatchObject({ model: o.defaults.image.model, ratio: o.defaults.image.ratio, count: 4, resolution: o.defaults.image.resolution, refs: [] })
    const video = fitForm({ ...BLANK_FORMS.video, model: 'video-hd', mode: 'frames', seconds: 7 }, 'video', o)
    // 选了还没开通的模型：退回默认的那个
    expect(video.model).toBe(o.defaults.video.model)
    expect(video.seconds).toBe(o.defaults.video.seconds)
    expect(pickModel(o, 'video', 'video-hd')?.available).toBe(true)
    // 已经合法的参数原样返回，不产生新对象
    expect(fitForm(image, 'image', o)).toBe(image)
  })

  it('按钮上的额度和实际扣的一样', async () => {
    const o = await options()
    const form = fitForm({ ...BLANK_FORMS.image, prompt: '一盘可颂', count: 3 }, 'image', o)
    const g = await create(buildBody('image', form) as unknown as Record<string, unknown>)
    expect(g.units).toBe(formUnits(form, pickModel(o, 'image', form.model)))
    const vform = fitForm({ ...BLANK_FORMS.video, prompt: '清晨开门', seconds: 10 }, 'video', o)
    const v = await create(buildBody('video', vform) as unknown as Record<string, unknown>)
    expect(v.units).toBe(formUnits(vform, pickModel(o, 'video', vform.model)))
    expect(v.units).toBe(600)
  })

  it('套餐页的额度说明按接口里能选的模型算生成花多少，不写死', async () => {
    const o = await options()
    const image = o.models.filter((m) => m.kind === 'image' && m.available).map((m) => m.units_each)
    const video = o.models.filter((m) => m.kind === 'video' && m.available).map((m) => m.units_each)
    const text = genCostText(o.models)
    expect(text).toContain(`生成一张图 ${Math.min(...image)}`)
    expect(text).toContain(`视频每 5 秒 ${Math.min(...video)}`)
    const one = o.models.filter((m) => m.kind === 'image').map((m) => ({ ...m, units_each: 30 }))
    expect(genCostText(one)).toBe('生成一张图 30 点')
    const two = [{ ...one[0], id: 'a', units_each: 20 }, { ...one[0], id: 'b', units_each: 40 }, { ...one[0], id: 'c', units_each: 99, available: false }]
    expect(genCostText(two)).toBe('生成一张图 20–40 点（看用哪个模型）')
    expect(genCostText([])).toBe('')
  })

  it('不能提交时说明原因：没写描述、缺图、额度不够、视频到上限、套餐到期', async () => {
    const o = await options()
    const model = pickModel(o, 'image', '')
    const base = fitForm({ ...BLANK_FORMS.image }, 'image', o)
    expect(submitBlock('image', base, undefined, null, true)?.code).toBe('loading')
    expect(submitBlock('image', base, o, model, true)?.code).toBe('prompt')
    const written = { ...base, prompt: '一盘可颂' }
    expect(submitBlock('image', written, o, model, true)).toBeNull()
    expect(submitBlock('image', { ...written, mode: 'i2i' }, o, model, true)?.code).toBe('refs')
    expect(submitBlock('image', written, { ...o, units_left: 10 }, model, true)).toMatchObject({ code: 'quota', toPlan: true })
    expect(submitBlock('image', written, o, model, false)).toMatchObject({ code: 'expired', toPlan: true })
    const vmodel = pickModel(o, 'video', '')
    const vform = { ...fitForm({ ...BLANK_FORMS.video }, 'video', o), prompt: '清晨开门' }
    const full = submitBlock('video', vform, { ...o, video_today: { used: 3, limit: 3 } }, vmodel, true)
    expect(full?.code).toBe('video_limit')
    expect(full?.text).toContain('3')
    expect(submitBlock('video', { ...vform, mode: 'frames' }, o, vmodel, true)?.code).toBe('refs')
  })

  it('做内容时去工作台出图：走之前填的存下来，回来取一次就删，放太久不要', () => {
    const mem = new Map<string, string>()
    vi.stubGlobal('sessionStorage', { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v), removeItem: (k: string) => void mem.delete(k) })
    try {
      const draft: ComposeDraft = { format: 'image_text', topic: '周末限定肉桂卷', brief: '语气轻松', aiPrompt: '', picked: [3, 5], carried: [], advanced: true, aspectRatio: '3:4', imageCount: 4, videoSeconds: 30, shotCount: 6 }
      expect(hasComposeDraft()).toBe(false)
      saveComposeDraft(draft)
      expect(hasComposeDraft()).toBe(true)
      expect(takeComposeDraft()).toEqual(draft)
      expect(takeComposeDraft()).toBeNull()
      saveComposeDraft(draft)
      const now = Date.now()
      vi.spyOn(Date, 'now').mockReturnValue(now + 3 * 3600_000)
      expect(takeComposeDraft()).toBeNull()
    } finally {
      vi.restoreAllMocks()
      vi.unstubAllGlobals()
    }
  })

  it('风格胶囊往描述末尾加词，再点一次去掉', () => {
    const [chip] = STYLE_CHIPS
    const on = toggleStyle('一盘可颂', chip.words)
    expect(on).toBe(`一盘可颂，${chip.words}`)
    expect(hasStyle(on, chip.words)).toBe(true)
    expect(toggleStyle(on, chip.words)).toBe('一盘可颂')
    expect(toggleStyle('', chip.words)).toBe(chip.words)
    expect(toggleStyle(chip.words, chip.words)).toBe('')
  })

  it('工作台的地址和例子', () => {
    expect(studioPath()).toBe('/content/studio')
    expect(studioPath({ kind: 'video', ref: 12, prompt: ' 一盘可颂 ' })).toBe(`/content/studio?kind=video&ref=12&prompt=${encodeURIComponent('一盘可颂')}`)
    const bakery = genExamples('社区烘焙')
    expect(bakery.length).toBeGreaterThanOrEqual(3)
    expect(bakery.some((e) => e.kind === 'video')).toBe(true)
    expect(genExamples(null).length).toBeGreaterThanOrEqual(3)
  })
})
