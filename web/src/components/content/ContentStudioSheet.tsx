/**
 * 做一条内容的弹窗：选形式、写主题、挑素材，提交后进入制作队列。
 *
 * 生成工作台会带着 `preset` 打开它（契约第 27 节）：
 * - 带图片：这些图预先选好，按图文提交（`asset_ids` 里可以有 AI 生成的图）；
 * - 带视频：直接用这段视频做一条内容（`POST /contents` 的 `video_asset_id`），团队只写文案、做封面。
 * 不带 `preset` 时和原来一样。
 */

import { ChevronDown, Film, ImageIcon, SlidersHorizontal, Sparkles, X } from 'lucide-react'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { NativeSelect, Field, Input, Textarea } from '@/components/ui/form'
import { Segmented, Stepper } from '@/components/ui/controls'
import { Sheet } from '@/components/ui/overlay'
import { toast } from '@/components/ui/feedback'
import { ApiError, api, mediaUrl } from '@/lib/api'
import { studioPath } from '@/lib/gen'
import { showApiError, usePlatforms } from '@/lib/queries'
import type { AssetRef, Content, ContentFormat } from '@/lib/studio'
import { useAssets } from '@/lib/studioQueries'

import { AssetGrid } from './AssetPick'
import { saveComposeDraft, type ComposeDraft } from './composeDraft'

export const CONTENT_FORMAT_OPTIONS: { value: ContentFormat; label: string }[] = [
  { value: 'image_text', label: '图文' },
  { value: 'mix_cut', label: '真实素材混剪' },
  { value: 'ai_video', label: 'AI 视频' },
]

/** 打开弹窗时预先带上的东西（从生成工作台来） */
export interface ContentPreset {
  /** 预填的主题，可以改 */
  topic?: string
  /** 预先选好的图片（多半是 AI 生成的，可能还没存进素材库） */
  images?: AssetRef[]
  /** 直接用这段视频做一条内容 */
  video?: AssetRef | null
  /** 从素材库多选来的、图片和视频都有：做成混剪 */
  mix?: AssetRef[]
  /** 预先选好的目标平台 */
  platforms?: string[]
}

/** 做内容时能选的目标平台；演示平台只在后端返回它时出现 */
const TARGET_PLATFORMS: { code: string; name: string; hint: string; format: ContentFormat }[] = [
  { code: 'xhs', name: '小红书', hint: '图文笔记为主，3:4 竖图', format: 'image_text' },
  { code: 'douyin', name: '抖音', hint: '竖屏短视频为主', format: 'mix_cut' },
]

/** 选了平台之后默认做成什么：只选抖音做视频，其余做图文 */
export function formatForPlatforms(codes: string[], hasVideoAssets: boolean): ContentFormat {
  if (codes.length === 1 && codes[0] === 'douyin') return hasVideoAssets ? 'mix_cut' : 'ai_video'
  return 'image_text'
}

const MAX_PICKED = 9

type AspectRatio = '3:4' | '9:16' | '1:1'
type LibrarySource = 'upload' | 'ai'

const MODE_COPY: Record<ContentFormat, { description: string; icon: ReactNode }> = {
  image_text: { description: '标题、正文和配图', icon: <ImageIcon className="h-5 w-5" aria-hidden /> },
  mix_cut: { description: '用你上传的照片和视频剪辑', icon: <Film className="h-5 w-5" aria-hidden /> },
  ai_video: { description: '按画面提示词生成视频', icon: <Sparkles className="h-5 w-5" aria-hidden /> },
}

const ASPECT_OPTIONS: { value: AspectRatio; label: string }[] = [
  { value: '3:4', label: '3:4 · 图文竖版' },
  { value: '9:16', label: '9:16 · 视频竖屏' },
  { value: '1:1', label: '1:1 · 方形' },
]

function ModeSwitch({ value, onChange }: { value: ContentFormat; onChange: (value: ContentFormat) => void }) {
  return (
    <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="内容形式">
      {CONTENT_FORMAT_OPTIONS.map((option) => {
        const selected = option.value === value
        const copy = MODE_COPY[option.value]
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(option.value)}
            className={
              selected
                ? 'pressable min-h-[82px] rounded-xl bg-brand-tint p-3 text-left ring-2 ring-brand cursor-pointer'
                : 'pressable min-h-[82px] rounded-xl bg-ground p-3 text-left hover:bg-ground-2 cursor-pointer'
            }
          >
            <span className={selected ? 'flex h-8 w-8 items-center justify-center rounded-lg bg-brand text-white' : 'flex h-8 w-8 items-center justify-center rounded-lg bg-white text-navy-2'}>
              {copy.icon}
            </span>
            <span className="mt-2 block text-[14px] font-semibold leading-5 text-navy">{option.label}</span>
            <span className="mt-0.5 block text-[13px] leading-5 text-navy-2">{copy.description}</span>
          </button>
        )
      })}
    </div>
  )
}

function buildBrief({
  brief,
  aiPrompt,
  format,
  advanced,
  aspectRatio,
  imageCount,
  videoSeconds,
  shotCount,
}: {
  brief: string
  aiPrompt: string
  format: ContentFormat
  advanced: boolean
  aspectRatio: AspectRatio
  imageCount: number
  videoSeconds: number
  shotCount: number
}): string | undefined {
  const parts = [brief.trim()]
  if (format === 'ai_video' && aiPrompt.trim()) parts.push(`AI 画面提示词：${aiPrompt.trim()}`)
  if (advanced) {
    const details = format === 'image_text'
      ? `画幅 ${aspectRatio}，图片数量 ${imageCount} 张`
      : `画幅 ${aspectRatio}，时长 ${videoSeconds} 秒，镜头数量 ${shotCount} 个`
    parts.push(`本次创作参数：${details}`)
  }
  const value = parts.filter(Boolean).join('\n')
  return value || undefined
}

export default function ContentStudioSheet({
  open,
  onOpenChange,
  onCreated,
  preset,
  restore,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreated: (content: Content) => void
  preset?: ContentPreset | null
  /** 从生成工作台回来时，填回走之前已经填的 */
  restore?: ComposeDraft | null
}) {
  const navigate = useNavigate()
  const [format, setFormat] = useState<ContentFormat>('image_text')
  const [topic, setTopic] = useState('')
  const [brief, setBrief] = useState('')
  const [aiPrompt, setAiPrompt] = useState('')
  const [picked, setPicked] = useState<number[]>([])
  /** 预先带进来的图：可能还是草稿，不在素材库的列表里，所以单独留一份用来显示 */
  const [carried, setCarried] = useState<AssetRef[]>([])
  const [video, setVideo] = useState<AssetRef | null>(null)
  const [source, setSource] = useState<LibrarySource>('upload')
  const [topicError, setTopicError] = useState('')
  const [busy, setBusy] = useState(false)
  const [advanced, setAdvanced] = useState(false)
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>('3:4')
  const [imageCount, setImageCount] = useState(3)
  const [videoSeconds, setVideoSeconds] = useState(30)
  const [shotCount, setShotCount] = useState(6)
  const [targets, setTargets] = useState<string[]>([])
  /** 商家自己点过「做成什么样」之后，换平台不再自动改形式 */
  const [formatTouched, setFormatTouched] = useState(false)
  const { data: platformList } = usePlatforms()
  const { data: assets, isLoading: assetsLoading } = useAssets({ source, size: 30 }, open && !video)
  const targetOptions = useMemo(() => {
    const list = [...TARGET_PLATFORMS]
    const fake = platformList?.find((p) => p.code === 'fake')
    if (fake) list.push({ code: 'fake', name: fake.name || '演示平台', hint: '演示用，不会真的发出去', format: 'image_text' })
    return list
  }, [platformList])
  const hasVideoAssets = (assets?.items ?? []).some((a) => a.kind === 'video' && a.status === 'ready')

  const toggleTarget = (code: string) => {
    const next = targets.includes(code) ? targets.filter((c) => c !== code) : [...targets, code]
    setTargets(next)
    if (!formatTouched && !video && next.length) {
      const f = formatForPlatforms(next, hasVideoAssets)
      if (f !== format) {
        setFormat(f)
        setPicked((cur) => (f === 'image_text' ? cur.filter((id) => (assets?.items ?? []).find((a) => a.id === id)?.kind !== 'video') : cur))
        setAspectRatio(f === 'image_text' ? '3:4' : '9:16')
      }
    }
  }

  const usableAssets = useMemo(
    () =>
      (assets?.items ?? []).filter(
        (asset) => asset.status === 'ready' && (format === 'image_text' ? asset.kind === 'image' : asset.kind === 'image' || asset.kind === 'video'),
      ),
    [assets?.items, format],
  )

  // 每次打开时按带进来的东西预填：带视频就定成视频形式，带图片就定成图文并把图选上
  useEffect(() => {
    if (!open) return
    const images = (preset?.images ?? []).slice(0, MAX_PICKED)
    const mix = (preset?.mix ?? []).slice(0, MAX_PICKED)
    setVideo(preset?.video ?? null)
    setCarried(mix.length ? mix : images)
    setTargets(preset?.platforms ?? [])
    setFormatTouched(!!(preset?.video || mix.length))
    if (preset?.video) {
      setFormat(preset.video.source === 'ai' ? 'ai_video' : 'mix_cut')
      setPicked([])
    } else if (mix.length) {
      setFormat('mix_cut')
      setAspectRatio('9:16')
      setPicked(mix.map((a) => a.id))
      setSource('upload')
    } else if (images.length) {
      setFormat('image_text')
      setAspectRatio('3:4')
      setPicked(images.map((a) => a.id))
      // 从素材页勾来的多半是自己上传的，从生成工作台来的是 AI 生成的：切到这些图所在的那一栏
      setSource(images.every((a) => a.source === 'upload') ? 'upload' : 'ai')
    }
    if (preset?.topic) setTopic((current) => current || preset.topic!.slice(0, 120))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, preset?.video?.id, (preset?.images ?? []).map((a) => a.id).join(','), (preset?.mix ?? []).map((a) => a.id).join(',')])

  // 从生成工作台回来：填回走之前的内容，素材切到「AI 生成的」，刚存进素材库的图在那里
  useEffect(() => {
    if (!open || !restore) return
    setFormat(restore.format)
    setTopic(restore.topic)
    setBrief(restore.brief)
    setAiPrompt(restore.aiPrompt)
    setPicked(restore.picked.slice(0, MAX_PICKED))
    setCarried(restore.carried)
    setVideo(null)
    setAdvanced(restore.advanced)
    setAspectRatio(restore.aspectRatio)
    setImageCount(restore.imageCount)
    setVideoSeconds(restore.videoSeconds)
    setShotCount(restore.shotCount)
    setSource('ai')
  }, [open, restore])

  const changeFormat = (next: ContentFormat) => {
    if (next === format) return
    setFormatTouched(true)
    setFormat(next)
    // 换了形式，之前挑的素材不一定还合适，清掉重新挑
    setPicked([])
    setCarried([])
    setAspectRatio(next === 'image_text' ? '3:4' : '9:16')
  }

  const toggleAsset = (id: number) => {
    if (picked.includes(id)) {
      setPicked((current) => current.filter((item) => item !== id))
      return
    }
    if (picked.length >= MAX_PICKED) {
      toast(`最多选择 ${MAX_PICKED} 个素材`)
      return
    }
    setPicked((current) => [...current, id])
  }

  const reset = () => {
    setTopic('')
    setBrief('')
    setAiPrompt('')
    setPicked([])
    setCarried([])
    setVideo(null)
    setTopicError('')
    setAdvanced(false)
    setTargets([])
    setFormatTouched(false)
  }

  const create = async () => {
    const title = topic.trim()
    if (!title) {
      setTopicError('先写上这一条想讲什么。')
      return
    }
    setBusy(true)
    try {
      const res = await api.post<Content>(
        '/contents',
        video
          ? { format, topic: title, brief: brief.trim() || undefined, video_asset_id: video.id, platforms: targets.length ? targets : undefined }
          : {
              format,
              topic: title,
              brief: buildBrief({ brief, aiPrompt, format, advanced, aspectRatio, imageCount, videoSeconds, shotCount }),
              asset_ids: picked.length ? picked : undefined,
              platforms: targets.length ? targets : undefined,
            },
      )
      if (res.status === 'generating') toast.success('正在生成，做好会放进「等你拍板」')
      else if (res.status === 'failed') toast.error(res.error || '内容没有生成成功，请打开详情查看原因')
      else toast.success('内容已提交，状态以接口返回为准')
      onCreated(res)
      onOpenChange(false)
      reset()
    } catch (error) {
      if (error instanceof ApiError && error.fields?.topic) setTopicError(error.fields.topic)
      showApiError(error)
    } finally {
      setBusy(false)
    }
  }

  const assetLabel = format === 'mix_cut' ? '选择真实素材' : '指定用哪些图片'
  const assetHint = format === 'mix_cut' ? '选择你上传的照片或视频，最多 9 个。' : '可以不选，最多 9 张。不选的话，制作会按当前创作设置选择或生成。'
  // 带进来的图里，不在当前列表中的那些（比如还没存进素材库的 AI 图），单独排在上面
  const carriedShown = carried.filter((a) => picked.includes(a.id) && !usableAssets.some((x) => x.id === a.id))
  const studioLink = studioPath({ kind: 'image', prompt: topic.trim() || brief.trim() || undefined })

  // 去生成工作台之前把已经填的存下来，回到内容页时会自动填回去（composeDraft.ts）
  const toStudio = () => {
    saveComposeDraft({ format, topic, brief, aiPrompt, picked, carried, advanced, aspectRatio, imageCount, videoSeconds, shotCount })
    navigate(studioLink)
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(value) => !busy && onOpenChange(value)}
      title={video ? '用这段视频做一条内容' : '做一条内容'}
      description={video ? '选好发到哪、写上主题，团队来写文案、做封面。' : '选好发到哪、写一句想讲什么，剩下的交给团队。做好后先给你看，你点了才发。'}
      className="sm:w-[720px]"
      footer={
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[13px] leading-5 text-navy-2" role={busy ? 'status' : undefined}>
            {busy ? '正在提交…' : targets.length ? `按${targets.map((c) => targetOptions.find((t) => t.code === c)?.name ?? c).join('、')}的习惯来写` : '没选平台也能做，发的时候再选'}
          </p>
          <div className="flex gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
              取消
            </Button>
            <Button loading={busy} onClick={() => void create()}>
              {busy ? '正在提交' : '开始做'}
            </Button>
          </div>
        </div>
      }
    >
      <div className="space-y-5">
        <section aria-labelledby="content-studio-platform">
          <h2 id="content-studio-platform" className="text-[16px] font-bold leading-6 text-navy">
            发到哪
            <span className="ml-2 text-[13px] font-normal text-navy-3">可以多选</span>
          </h2>
          <div className="mt-3 grid gap-2 sm:grid-cols-3" role="group" aria-label="目标平台">
            {targetOptions.map((p) => {
              const on = targets.includes(p.code)
              return (
                <button
                  key={p.code}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggleTarget(p.code)}
                  className={
                    on
                      ? 'pressable rounded-xl bg-brand-tint p-3 text-left ring-2 ring-brand cursor-pointer'
                      : 'pressable rounded-xl bg-ground p-3 text-left hover:bg-ground-2 cursor-pointer'
                  }
                >
                  <span className="block text-[14px] font-semibold leading-5 text-navy">{p.name}</span>
                  <span className="mt-0.5 block text-[13px] leading-5 text-navy-2">{p.hint}</span>
                </button>
              )
            })}
          </div>
        </section>

        {video ? (
          <section className="flex items-center gap-3.5 rounded-xl bg-brand-wash p-3.5" aria-label="要用的视频">
            <span className="relative block h-[84px] w-[63px] shrink-0 overflow-hidden rounded-lg bg-ground-2">
              {video.thumb_url && <img src={mediaUrl(video.thumb_url)} alt="" className="h-full w-full object-cover" />}
              <span className="absolute bottom-1 left-1 rounded-full bg-navy/75 px-1.5 text-[11px] leading-4 text-white">视频</span>
            </span>
            <p className="min-w-0 flex-1 text-[14px] leading-[22px] text-navy">
              这段视频会原样用上，不会再剪、再改。
              {video.source === 'ai' && <span className="text-navy-2"> 它是 AI 生成的，发布时会按平台要求声明。</span>}
            </p>
          </section>
        ) : (
          <section aria-labelledby="content-studio-mode">
            <h2 id="content-studio-mode" className="text-[16px] font-bold leading-6 text-navy">
              做成什么样
            </h2>
            <p className="mt-1 text-[14px] leading-[22px] text-navy-2">{targets.length && !formatTouched ? '已经按你选的平台挑好了，想换可以再点。' : '按你手里的素材和想要的成品来选。'}</p>
            <div className="mt-3">
              <ModeSwitch value={format} onChange={changeFormat} />
            </div>
          </section>
        )}

        <div className="space-y-4">
          <Field label="主题" required error={topicError || undefined} hint="一句话说清这条内容要讲什么。">
            {(id, describedBy) => (
              <Input
                id={id}
                aria-describedby={describedBy}
                invalid={!!topicError}
                value={topic}
                onChange={(event) => {
                  setTopic(event.target.value)
                  if (topicError) setTopicError('')
                }}
                maxLength={120}
                placeholder="比如：周末来店里的三个理由"
              />
            )}
          </Field>

          <Field label="补充要求" extra="可以不填" hint="可以写重点卖点、语气、必须出现的信息或不要出现的内容。">
            {(id, describedBy) => (
              <Textarea
                id={id}
                aria-describedby={describedBy}
                value={brief}
                onChange={(event) => setBrief(event.target.value)}
                rows={3}
                maxLength={500}
                placeholder="比如：语气轻松一点，结尾提醒可以到店自取"
              />
            )}
          </Field>

          {format === 'ai_video' && !video && (
            <Field label="AI 画面提示词" extra="可以不填" hint="描述主体、动作、环境、光线和镜头运动，生成时会随补充要求提交。">
              {(id, describedBy) => (
                <Textarea
                  id={id}
                  aria-describedby={describedBy}
                  value={aiPrompt}
                  onChange={(event) => setAiPrompt(event.target.value)}
                  rows={4}
                  maxLength={800}
                  placeholder="比如：清晨面包店开门，暖光照在刚出炉的可颂上，镜头从门口缓慢推进"
                />
              )}
            </Field>
          )}
        </div>

        {!video && (format === 'image_text' || format === 'mix_cut') && (
          <section aria-labelledby="content-studio-assets">
            <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
              <div className="min-w-0 flex-1 basis-[240px]">
                <h2 id="content-studio-assets" className="text-[16px] font-bold leading-6 text-navy">
                  {assetLabel}
                  {picked.length > 0 && <span className="sky-num ml-2 text-[14px] text-brand-deep">已选 {picked.length}</span>}
                </h2>
                <p className="mt-1 text-[14px] leading-[22px] text-navy-2">{assetHint}</p>
              </div>
              <Button variant="outline" size="sm" icon={<Sparkles className="h-3.5 w-3.5" />} title="去生成工作台出一张图，存进素材库后回来就能选。这里已经填的会留着" onClick={toStudio}>
                AI 生成一张
              </Button>
            </div>

            {carriedShown.length > 0 && (
              <ul className="mt-3 flex flex-wrap gap-2" aria-label="带过来的素材">
                {carriedShown.map((a) => (
                  <li key={a.id} className="relative h-[84px] w-[63px] overflow-hidden rounded-lg bg-ground-2 ring-2 ring-brand">
                    <img src={mediaUrl(a.thumb_url ?? a.url)} alt="选好的素材" className="h-full w-full object-cover" />
                    <button
                      type="button"
                      aria-label="不用这张"
                      title="不用这张"
                      onClick={() => setPicked((current) => current.filter((id) => id !== a.id))}
                      className="hit absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full bg-navy/75 text-white hover:bg-navy cursor-pointer"
                    >
                      <X className="h-3 w-3" aria-hidden />
                    </button>
                  </li>
                ))}
              </ul>
            )}

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <Segmented
                value={source}
                onChange={setSource}
                options={[
                  { value: 'upload', label: '我上传的' },
                  { value: 'ai', label: 'AI 生成的' },
                ]}
              />
              <Link to="/assets" className="shrink-0 text-[13px] font-medium leading-6 text-brand hover:text-brand-deep">
                去素材库
              </Link>
            </div>
            <div className="mt-2.5">
              <AssetGrid
                assets={usableAssets}
                loading={assetsLoading}
                picked={picked}
                onToggle={toggleAsset}
                empty={
                  source === 'ai' ? (
                    <>
                      素材库里还没有 AI 生成的图。点上面的「AI 生成一张」去工作台出图，存进素材库后回来就能选。
                    </>
                  ) : (
                    <>
                      素材库里还没有可以选择的素材。你可以先去
                      <Link to="/assets" className="font-medium text-brand hover:text-brand-deep">
                        上传素材
                      </Link>
                      ，也可以先提交，让制作流程按实际素材情况处理。
                    </>
                  )
                }
              />
            </div>
            {format === 'mix_cut' && <p className="mt-2 text-[13px] leading-5 text-navy-3">混剪会使用接口实际接收到的素材，制作结果以内容详情里的真实分镜为准。</p>}
          </section>
        )}

        {format === 'ai_video' && !video && (
          <div className="rounded-xl bg-brand-wash p-4 text-[14px] leading-[22px] text-navy-2">
            AI 视频的画面由提示词生成。素材库里的真实素材不会被当作成片结果，提交后请以内容详情里的实际生成进度为准。
          </div>
        )}

        {!video && (
          <section>
            <button
              type="button"
              aria-expanded={advanced}
              onClick={() => setAdvanced((current) => !current)}
              className="pressable flex min-h-[44px] w-full items-center justify-between rounded-xl bg-ground px-4 text-left hover:bg-ground-2 cursor-pointer"
            >
              <span className="flex items-center gap-2 text-[14px] font-semibold text-navy">
                <SlidersHorizontal className="h-4 w-4 text-brand" aria-hidden />
                高级设置
              </span>
              <span className="flex items-center gap-1.5 text-[13px] text-navy-2">
                {advanced ? '收起' : '展开'}
                <ChevronDown className={`h-4 w-4 transition-transform duration-150 ${advanced ? 'rotate-180' : ''}`} aria-hidden />
              </span>
            </button>
            {advanced && (
              <div className="mt-3 rounded-2xl bg-ground p-4">
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="画幅" hint="会作为本次创作要求提交。">
                    {(id) => (
                      <NativeSelect
                        id={id}
                        value={aspectRatio}
                        onChange={(value) => {
                          setAspectRatio(value as AspectRatio)
                        }}
                        options={ASPECT_OPTIONS}
                      />
                    )}
                  </Field>
                  {format === 'image_text' ? (
                    <Field label="图片数量" hint="1 到 9 张。">
                      {(id) => (
                        <Stepper
                          id={id}
                          value={imageCount}
                          onChange={(value) => {
                            setImageCount(value)
                          }}
                          min={1}
                          max={9}
                          suffix="张"
                          label="图片数量"
                        />
                      )}
                    </Field>
                  ) : (
                    <Field label="视频时长" hint="10 到 60 秒。">
                      {(id) => (
                        <Stepper
                          id={id}
                          value={videoSeconds}
                          onChange={(value) => {
                            setVideoSeconds(value)
                          }}
                          min={10}
                          max={60}
                          step={5}
                          suffix="秒"
                          label="视频时长"
                        />
                      )}
                    </Field>
                  )}
                  {format !== 'image_text' && (
                    <Field label="镜头数量" hint="3 到 12 个镜头。">
                      {(id) => (
                        <Stepper
                          id={id}
                          value={shotCount}
                          onChange={(value) => {
                            setShotCount(value)
                          }}
                          min={3}
                          max={12}
                          suffix="个"
                          label="镜头数量"
                        />
                      )}
                    </Field>
                  )}
                </div>
                <p className="mt-3 text-[13px] leading-5 text-navy-3">这些参数会并入现有接口的补充要求，最终以服务端返回的真实制作结果为准。</p>
              </div>
            )}
          </section>
        )}
      </div>
    </Sheet>
  )
}
