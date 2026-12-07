/**
 * 生成工作台 `/content/studio`（契约第 27 节）：左边写要求、调参数，右边看结果，结果可以接着用。
 *
 * 地址参数（契约第 25.1 节）：`?kind=image|video`（默认图片）、`&ref={素材 id}`（预填参考图）、`&prompt=`（预填描述）。
 * `ref` 和 `prompt` 用过就从地址里去掉，免得刷新时把已经改过的内容又盖回去。
 *
 * 这个页面在统一的页面容器外面：外壳给的是一个固定高度的框（见 AppShell 的 FULL_HEIGHT_PATHS），
 * 所以根节点是 `flex min-h-0 flex-1 flex-col`，内边距和滚动都由页面自己管。
 * 宽屏：左边参数栏自己滚，右边结果区自己滚。手机：单栏一起滚，生成按钮吸在底部导航上面。
 *
 * 整页的状态流转（切换图片 / 视频各记各的参数 → 提交 → 结果进队列 → 结果再用回左边）参考
 * open-generative-ai（MIT，Copyright (c) 2026 Open Generative AI Contributors）的
 * packages/studio/src/components/ImageStudio.jsx、VideoStudio.jsx，包括把上次的参数存在本地的做法。
 * 它绑定的生成服务、密钥和模型清单都没有搬：这里的模型来自 GET /generations/options，提交走 POST /generations。
 */

import { useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, Sparkles } from 'lucide-react'
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { hasComposeDraft } from '@/components/content/composeDraft'
import type { ContentPreset } from '@/components/content/ContentStudioSheet'
import { LinkButton } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { Empty, ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { isNotOpen, NOT_OPEN_TEXT } from '@/lib/api'
import { assetRefFromId, GEN_PROMPT_MAX, GEN_PROMPT_UNITS, genErrorText, genKeys, useCreateGeneration, useGenOptions, type Generation, type GenKind, type GenResult } from '@/lib/gen'
import { useWorkspace } from '@/lib/queries'
import { formatCount } from '@/lib/format'

import { genExamples, promptPlaceholder, type GenExample } from './examples'
import { Feed } from './Feed'
import { buildBody, fitForm, formFromGeneration, formUnits, loadForms, pickModel, saveForms, submitBlock, type GenForm, type GenForms } from './form'
import { resultName, type GenCardHandlers } from './GenerationCard'
import { ParamPanel, SubmitBar } from './ParamPanel'

// 放大查看、做内容的弹窗、内容详情都是点了才用得上的，按需加载
const Lightbox = lazy(() => import('./Lightbox'))
const ContentStudioSheet = lazy(() => import('@/components/content/ContentStudioSheet'))
const ContentDrawer = lazy(() => import('@/components/studio/ContentDrawer').then((m) => ({ default: m.ContentDrawer })))

const KIND_OPTIONS: { value: GenKind; label: string }[] = [
  { value: 'image', label: '图片' },
  { value: 'video', label: '视频' },
]

export default function Studio() {
  const [params, setParams] = useSearchParams()
  const kind: GenKind = params.get('kind') === 'video' ? 'video' : 'image'
  const { data: ws } = useWorkspace()
  const optionsQ = useGenOptions()
  const options = optionsQ.data
  const create = useCreateGeneration()
  const qc = useQueryClient()

  const [forms, setForms] = useState<GenForms>(() => loadForms().forms)
  const [error, setError] = useState<{ text: string; toPlan: boolean } | null>(null)
  const [zoom, setZoom] = useState<{ g: Generation; index: number } | null>(null)
  const [making, setMaking] = useState<ContentPreset | null>(null)
  const [madeId, setMadeId] = useState<number | null>(null)
  const panelRef = useRef<HTMLElement>(null)
  const feedTop = useRef<HTMLDivElement>(null)

  // 面板上显示和提交的，都是收拢到所选模型支持范围之后的参数
  const form = useMemo(() => fitForm(forms[kind], kind, options), [forms, kind, options])
  const model = pickModel(options, kind, form.model)
  const units = formUnits(form, model)
  // 工作区还没读到时先当作套餐有效，免得按钮上闪一下「到期了」；读到了以接口为准
  const subscriptionActive = ws ? !!ws.subscription?.active : true
  const block = submitBlock(kind, form, options, model, subscriptionActive)
  const examples = useMemo(() => genExamples(ws?.industry), [ws?.industry])

  const setKind = useCallback(
    (next: GenKind) => {
      setError(null)
      setParams(
        (prev) => {
          const q = new URLSearchParams(prev)
          q.set('kind', next)
          return q
        },
        { replace: true },
      )
    },
    [setParams],
  )

  /** 改某一类（默认当前这一类）的参数。先收拢再改，免得在一份过期的参数上打补丁 */
  const patch = useCallback(
    (change: Partial<GenForm> | ((f: GenForm) => Partial<GenForm>), target: GenKind = kind) => {
      setError(null)
      setForms((prev) => {
        const base = fitForm(prev[target], target, options)
        return { ...prev, [target]: { ...base, ...(typeof change === 'function' ? change(base) : change) } }
      })
    },
    [kind, options],
  )

  // 地址里带来的参考图和描述：填进当前这一类，然后从地址里去掉
  useEffect(() => {
    const ref = Number(params.get('ref')) || 0
    const prompt = params.get('prompt')
    if (!ref && prompt === null) return
    patch((f) => ({
      ...(prompt ? { prompt: prompt.slice(0, GEN_PROMPT_MAX) } : {}),
      ...(ref ? { mode: kind === 'image' ? 'i2i' : 'i2v', refs: [assetRefFromId(ref), ...f.refs.filter((r) => r.id !== ref)].slice(0, kind === 'image' ? 4 : 1), lastFrame: null } : {}),
    }))
    const rest = new URLSearchParams(params)
    rest.delete('ref')
    rest.delete('prompt')
    setParams(rest, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params])

  // 上次用的参数存在本地（稍等一下再存，打字时不用每个字都写一次）
  useEffect(() => {
    const timer = window.setTimeout(() => saveForms(kind, forms), 400)
    return () => window.clearTimeout(timer)
  }, [kind, forms])

  const toPanel = () => {
    // 手机上参数在结果上面，填回去之后把面板滚到眼前；宽屏上面板一直在，不用动
    if (window.matchMedia('(max-width: 1023.98px)').matches) panelRef.current?.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }

  const submit = async () => {
    if (block || create.isPending) return
    setError(null)
    try {
      await create.mutateAsync(buildBody(kind, form))
      // 新任务排在结果区最前面，滚回顶部就能看到它的状态
      feedTop.current?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    } catch (e) {
      setError(genErrorText(e))
    }
  }

  const fillExample = (e: GenExample) => {
    setKind(e.kind)
    patch({ prompt: e.prompt, ratio: e.ratio, mode: e.mode, refs: [], lastFrame: null }, e.kind)
    toast('例子填到左边了，改一改再点生成')
    toPanel()
  }

  const handlers: GenCardHandlers = {
    onZoom: (g, index) => setZoom({ g, index }),
    onReuse: (g) => {
      setKind(g.kind)
      patch(formFromGeneration(g), g.kind)
      toast('这条的设置填回左边了')
      toPanel()
    },
    onContinue: (g: Generation, result: GenResult, as) => {
      setZoom(null)
      if (as === 'video') {
        setKind('video')
        patch((f) => ({ mode: 'i2v', refs: [result], lastFrame: null, prompt: f.prompt || g.prompt }), 'video')
        toast('切到视频了，这张图做开头的画面')
      } else {
        setKind('image')
        patch((f) => ({ mode: 'i2i', refs: [result, ...f.refs.filter((r) => r.id !== result.id)].slice(0, 4), prompt: f.prompt || g.prompt }), 'image')
        toast('这张图放进参考图了')
      }
      toPanel()
    },
    onMakeContent: (g, results) => {
      setZoom(null)
      const video = results.find((r) => r.kind === 'video') ?? null
      setMaking({ topic: resultName(g, 0).replace(/-\d+$/, ''), video, images: video ? [] : results.filter((r) => r.kind === 'image') })
    },
  }

  const notOpen = isNotOpen(optionsQ.error)
  // 从「做一条内容」的弹窗过来的：那边填了一半，回去会自动填回
  const [resumable] = useState(hasComposeDraft)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="shrink-0 px-4 pb-4 pt-4 lg:px-8 lg:pt-6">
        <Link to="/content" className="hit -ml-1 mb-1 inline-flex items-center gap-0.5 rounded-full pr-2 text-[13px] text-navy-2 hover:text-brand">
          <ChevronLeft className="h-4 w-4" aria-hidden />
          <span>{resumable ? '回去接着写刚才那条内容' : '内容'}</span>
        </Link>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
          <h1 className="sky-display text-[22px] leading-8 text-navy lg:text-[26px] lg:leading-9">生成工作台</h1>
          {!notOpen && <Segmented value={kind} onChange={setKind} options={KIND_OPTIONS} />}
          {options && (
            <p className="tech-mono ml-auto flex flex-wrap items-center justify-end gap-x-3">
              <span>
                本月 AI 额度还剩 <span className="font-semibold text-navy">{formatCount(options.units_left)}</span> 点
              </span>
              {kind === 'video' && options.video_today.limit > 0 && (
                <span>
                  今天视频 <span className="font-semibold text-navy">{options.video_today.used}</span>/{options.video_today.limit} 段
                </span>
              )}
            </p>
          )}
        </div>
      </header>

      {optionsQ.error && !options ? (
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-8 lg:px-8">
          <div className="card mx-auto max-w-[640px]">
            {notOpen ? (
              <Empty
                icon={<Sparkles />}
                title={NOT_OPEN_TEXT}
                desc="开放之后，可以在这里单独生成一张图或一段视频。现在要图和视频，可以在「内容」里做一条，团队会一并做出来。"
                action={
                  <LinkButton to="/content" variant="secondary">
                    回到内容
                  </LinkButton>
                }
              />
            ) : (
              <ErrorState error={optionsQ.error} onRetry={() => void optionsQ.refetch()} />
            )}
          </div>
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-40 lg:flex lg:gap-5 lg:overflow-hidden lg:px-8 lg:pb-6">
          <aside ref={panelRef} aria-label="生成参数" className="tech-panel scroll-mt-2 lg:flex lg:min-h-0 lg:w-[340px] lg:shrink-0 lg:flex-col xl:w-[380px]">
            <div className="p-4 lg:min-h-0 lg:flex-1 lg:overflow-y-auto">
              {options ? (
                <ParamPanel
                  key={kind}
                  kind={kind}
                  form={form}
                  options={options}
                  model={model}
                  placeholder={promptPlaceholder(ws?.industry, kind)}
                  expandBlock={!subscriptionActive ? '套餐到期了，续费后才能用' : options.units_left < GEN_PROMPT_UNITS ? `额度不够了：帮你写一次要用 ${GEN_PROMPT_UNITS} 点` : null}
                  onPatch={patch}
                />
              ) : (
                <div className="space-y-4" role="status" aria-label="正在读取可以用的模型">
                  <Skeleton className="h-8 w-full rounded-full" />
                  <Skeleton className="h-[124px] w-full rounded-xl" />
                  <Skeleton className="h-14 w-full rounded-xl" />
                  <Skeleton className="h-8 w-full rounded-full" />
                </div>
              )}
            </div>
            <SubmitBar
              units={units}
              block={block}
              error={error}
              submitting={create.isPending}
              onSubmit={() => void submit()}
              className="fixed inset-x-0 bottom-[calc(var(--tabbar-h)+var(--safe-bottom))] z-sticky border-t border-mist bg-white px-4 py-3 lg:static lg:z-auto lg:shrink-0 lg:rounded-b-2xl lg:p-4"
            />
          </aside>

          <section aria-label="生成结果" className="tech-grid relative mt-5 min-w-0 lg:mt-0 lg:flex-1">
            <div className="lg:absolute lg:inset-0 lg:overflow-y-auto lg:pb-4 lg:pr-1">
              <Feed examples={examples} shop={ws?.name ?? ''} onExample={fillExample} handlers={handlers} topRef={feedTop} />
            </div>
          </section>
        </div>
      )}

      {zoom && (
        <Suspense fallback={null}>
          <Lightbox generation={zoom.g} index={zoom.index} onIndex={(index) => setZoom((z) => (z ? { ...z, index } : z))} onClose={() => setZoom(null)} handlers={handlers} />
        </Suspense>
      )}
      {making && (
        <Suspense fallback={null}>
          <ContentStudioSheet
            open
            preset={making}
            onOpenChange={(v) => !v && setMaking(null)}
            onCreated={(c) => {
              // 做内容时用上的结果会被存进素材库，列表里的「已存」和额度要跟着变
              void qc.invalidateQueries({ queryKey: genKeys.all })
              void qc.invalidateQueries({ queryKey: ['workspace'] })
              setMadeId(c.id)
            }}
          />
        </Suspense>
      )}
      {madeId !== null && (
        <Suspense fallback={null}>
          <ContentDrawer id={madeId} onClose={() => setMadeId(null)} />
        </Suspense>
      )}
    </div>
  )
}
