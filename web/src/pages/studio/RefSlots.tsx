/**
 * 参考图槽位：参考图生成最多 4 张；图片生成视频 1 张；首尾帧两个槽位（开头、结尾）。
 * 点槽位从素材库选或上传，能换、能删，也可以把图片文件直接拖进来。
 *
 * 槽位的三种状态（空、上传中、已有图）、拖拽的处理、首尾帧互换，改自
 * comfield（MIT，Copyright (c) 2026 Comfield contributors）的 web/src/components/ImageSlots.tsx。
 * 上传换成了本项目的素材接口和校验（lib/assets.ts），提示换成 toast，样式换成本项目的配色。
 */

import { ArrowLeftRight, ImagePlus, Loader2, Plus, Upload, X } from 'lucide-react'
import { useRef, useState, type DragEvent, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { AssetGrid } from '@/components/content/AssetPick'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { toast } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/overlay'
import { api, mediaUrl } from '@/lib/api'
import { assetKindForFile, uploadErrorMessage, validateAssetFile } from '@/lib/assets'
import { cn } from '@/lib/cn'
import { refLimit, type GenMode, type GenModel } from '@/lib/gen'
import type { Asset, AssetRef } from '@/lib/studio'
import { studioKeys, useAssets } from '@/lib/studioQueries'

function toRef(a: Asset): AssetRef {
  return { id: a.id, kind: a.kind, source: a.source, url: a.url, thumb_url: a.thumb_url, width: a.width, height: a.height, duration_ms: a.duration_ms }
}

/** 从拖拽的数据里取第一张图片（comfield 的 imageFromDataTransfer） */
function imageFromDataTransfer(dt: DataTransfer): File | null {
  for (const item of Array.from(dt.items)) {
    if (item.kind === 'file' && item.type.startsWith('image/')) return item.getAsFile()
  }
  return dt.files?.[0] ?? null
}

/** 校验并上传一张图片到素材库，返回它的引用。不合格或没传上时说明原因并返回 null */
async function uploadImage(file: File): Promise<AssetRef | null> {
  if (assetKindForFile(file) !== 'image') {
    toast.error('参考图要用图片：jpg、png 或 webp。')
    return null
  }
  const reason = validateAssetFile(file)
  if (reason) {
    toast.error(reason)
    return null
  }
  try {
    return toRef(await api.upload<Asset>('/assets', file))
  } catch (e) {
    toast.error(uploadErrorMessage(e))
    return null
  }
}

/** 一个槽位的选图和拖拽：选文件或拖进来就上传，传好了交给 onAsset */
function useImageDrop(onAsset: (a: AssetRef) => void) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)

  const handle = async (file: File | null) => {
    if (!file) return
    setBusy(true)
    try {
      const a = await uploadImage(file)
      if (a) {
        onAsset(a)
        void qc.invalidateQueries({ queryKey: studioKeys.assets })
      }
    } finally {
      setBusy(false)
    }
  }

  const dropProps = {
    onDragOver: (e: DragEvent) => {
      if (!Array.from(e.dataTransfer.types).includes('Files')) return
      e.preventDefault()
      setOver(true)
    },
    onDragLeave: () => setOver(false),
    onDrop: (e: DragEvent) => {
      if (!Array.from(e.dataTransfer.types).includes('Files')) return
      e.preventDefault()
      setOver(false)
      void handle(imageFromDataTransfer(e.dataTransfer))
    },
  }
  const picker = (
    <input
      ref={input}
      type="file"
      accept=".jpg,.jpeg,.png,.webp"
      className="sr-only"
      tabIndex={-1}
      aria-hidden
      onChange={(e) => {
        const f = e.target.files?.[0] ?? null
        e.target.value = ''
        void handle(f)
      }}
    />
  )
  return { busy, over, dropProps, picker, pick: () => input.current?.click() }
}

/**
 * 选图的弹窗：上面是「从电脑上传」，下面是素材库里的图片（我上传的 / AI 生成的）。
 * `max` 为 1 时点一张就选定；大于 1 时可以多选，选好点底部的按钮。
 */
function RefPickerSheet({
  open,
  onOpenChange,
  title,
  max,
  exclude,
  onPicked,
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  title: string
  max: number
  exclude: number[]
  onPicked: (refs: AssetRef[]) => void
}) {
  const [source, setSource] = useState<'upload' | 'ai'>('upload')
  const [picked, setPicked] = useState<number[]>([])
  const { data, isLoading } = useAssets({ kind: 'image', source, size: 40 }, open)
  const upload = useImageDrop((a) => {
    onPicked([a])
    close()
  })
  const items = (data?.items ?? []).filter((a) => a.status !== 'failed' && !exclude.includes(a.id))
  const multi = max > 1

  function close() {
    setPicked([])
    onOpenChange(false)
  }

  const toggle = (id: number) => {
    const asset = items.find((a) => a.id === id)
    if (!asset) return
    if (!multi) {
      onPicked([toRef(asset)])
      close()
      return
    }
    if (picked.includes(id)) setPicked((cur) => cur.filter((x) => x !== id))
    else if (picked.length >= max) toast(`这里最多还能放 ${max} 张`)
    else setPicked((cur) => [...cur, id])
  }

  const confirm = () => {
    const refs = picked.map((id) => items.find((a) => a.id === id)).filter((a): a is Asset => !!a).map(toRef)
    if (refs.length) onPicked(refs)
    close()
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(v) => (v ? onOpenChange(true) : close())}
      title={title}
      description={multi ? `从素材库里选，或者从电脑上传。最多 ${max} 张。` : '从素材库里选一张，或者从电脑上传。'}
      className="sm:w-[640px]"
      footer={
        multi ? (
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={close}>
              取消
            </Button>
            <Button disabled={!picked.length} onClick={confirm}>
              {picked.length ? `用这 ${picked.length} 张` : '选好了'}
            </Button>
          </div>
        ) : undefined
      }
    >
      <div {...upload.dropProps} className={cn('space-y-3 rounded-xl', upload.over && 'outline-dashed outline-2 outline-offset-4 outline-brand')}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Segmented
            value={source}
            onChange={setSource}
            options={[
              { value: 'upload', label: '我上传的' },
              { value: 'ai', label: 'AI 生成的' },
            ]}
          />
          <Button variant="outline" size="sm" icon={<Upload className="h-3.5 w-3.5" />} loading={upload.busy} onClick={upload.pick}>
            从电脑上传
          </Button>
        </div>
        <AssetGrid
          assets={items}
          loading={isLoading}
          picked={picked}
          numbered={multi}
          onToggle={toggle}
          className="sm:grid-cols-4"
          empty={source === 'ai' ? '素材库里还没有 AI 生成的图。在结果上点「存进素材库」之后会出现在这里。' : '素材库里还没有图片。点右上角「从电脑上传」，或者把图片拖到这里。'}
        />
        <p className="text-[12px] leading-[18px] text-navy-3">支持 jpg、png、webp，单张不超过 20 MB。上传的图会留在素材库里。</p>
        {upload.picker}
      </div>
    </Sheet>
  )
}

const SLOT_BASE = 'relative overflow-hidden rounded-xl transition-colors duration-150'
const SLOT_EMPTY = 'border border-dashed border-mist-3 bg-ground text-navy-2 hover:border-brand hover:bg-brand-wash hover:text-brand-deep cursor-pointer'

/** 首帧、尾帧这种单张的大槽位 */
function FrameSlot({
  label,
  value,
  onChange,
  exclude,
  className,
}: {
  label: string
  value: AssetRef | null
  onChange: (a: AssetRef | null) => void
  exclude: number[]
  className?: string
}) {
  const [picking, setPicking] = useState(false)
  const { busy, over, dropProps, picker } = useImageDrop((a) => onChange(a))
  return (
    <div className={cn('min-w-0', className)}>
      <div {...dropProps} className={cn(SLOT_BASE, 'aspect-[4/3]', !value && SLOT_EMPTY, over && 'border-brand bg-brand-wash')}>
        {value ? (
          <>
            <button type="button" aria-label={`换一张${label}`} title="点一下换一张" onClick={() => setPicking(true)} className="block h-full w-full cursor-pointer">
              <img src={mediaUrl(value.thumb_url ?? value.url)} alt={label} className="h-full w-full object-cover" />
            </button>
            <span className="pointer-events-none absolute bottom-1.5 left-1.5 rounded-full bg-navy/75 px-2 text-[12px] leading-5 text-white">{label}</span>
            <button
              type="button"
              aria-label={`去掉${label}`}
              title="去掉"
              onClick={() => onChange(null)}
              className="hit absolute right-1.5 top-1.5 flex h-6 w-6 items-center justify-center rounded-full bg-navy/75 text-white hover:bg-navy cursor-pointer"
            >
              <X className="h-3.5 w-3.5" aria-hidden />
            </button>
          </>
        ) : (
          <button type="button" aria-label={`选${label}`} onClick={() => setPicking(true)} className="flex h-full w-full flex-col items-center justify-center gap-1 text-[13px] leading-5 cursor-pointer">
            {busy ? <Loader2 className="h-5 w-5 animate-spin" aria-hidden /> : <ImagePlus className="h-5 w-5" aria-hidden />}
            {busy ? '正在上传' : label}
          </button>
        )}
        {picker}
      </div>
      <RefPickerSheet open={picking} onOpenChange={setPicking} title={`选${label}`} max={1} exclude={exclude} onPicked={(refs) => onChange(refs[0] ?? null)} />
    </div>
  )
}

/** 参考图生成：一排小方块，最多 max 张，带序号 */
function ReferenceStrip({ items, max, onChange }: { items: AssetRef[]; max: number; onChange: (items: AssetRef[]) => void }) {
  const [picking, setPicking] = useState(false)
  const add = (refs: AssetRef[]) => {
    const merged = [...items]
    for (const r of refs) if (!merged.some((x) => x.id === r.id)) merged.push(r)
    onChange(merged.slice(0, max))
  }
  const { busy, over, dropProps, picker } = useImageDrop((a) => add([a]))
  return (
    <div {...dropProps} className={cn('flex flex-wrap gap-2 rounded-xl', over && 'outline-dashed outline-2 outline-offset-4 outline-brand')}>
      {items.map((u, i) => (
        <div key={u.id} className="relative h-[72px] w-[72px] overflow-hidden rounded-xl bg-ground-2">
          <img src={mediaUrl(u.thumb_url ?? u.url)} alt={`参考图 ${i + 1}`} className="h-full w-full object-cover" />
          <span className="sky-num pointer-events-none absolute bottom-1 left-1 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-navy/75 px-1 text-[11px] leading-none text-white">{i + 1}</span>
          <button
            type="button"
            aria-label={`去掉参考图 ${i + 1}`}
            title="去掉"
            onClick={() => onChange(items.filter((x) => x.id !== u.id))}
            className="hit absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full bg-navy/75 text-white hover:bg-navy cursor-pointer"
          >
            <X className="h-3 w-3" aria-hidden />
          </button>
        </div>
      ))}
      {items.length < max && (
        <button type="button" aria-label="加一张参考图" onClick={() => setPicking(true)} className={cn(SLOT_BASE, SLOT_EMPTY, 'flex h-[72px] w-[72px] flex-col items-center justify-center gap-0.5 text-[12px] leading-[18px]')}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : <Plus className="h-4 w-4" aria-hidden />}
          {busy ? '上传中' : items.length ? '再加' : '选图'}
        </button>
      )}
      {picker}
      <RefPickerSheet open={picking} onOpenChange={setPicking} title="选参考图" max={max - items.length} exclude={items.map((x) => x.id)} onPicked={add} />
    </div>
  )
}

function SlotLabel({ children, hint }: { children: ReactNode; hint?: ReactNode }) {
  return (
    <div className="mb-2 flex items-baseline justify-between gap-3">
      <span className="text-[13px] font-medium leading-5 text-navy">{children}</span>
      {hint && <span className="tech-mono">{hint}</span>}
    </div>
  )
}

/** 按生成方式显示对应的槽位；文字生成不显示 */
export function RefSlots({
  mode,
  model,
  refs,
  lastFrame,
  onRefs,
  onLastFrame,
}: {
  mode: GenMode
  model: GenModel | null
  refs: AssetRef[]
  lastFrame: AssetRef | null
  onRefs: (refs: AssetRef[]) => void
  onLastFrame: (a: AssetRef | null) => void
}) {
  const max = refLimit(mode, model)
  if (mode === 'i2i') {
    return (
      <section aria-label="参考图">
        <SlotLabel hint={`${refs.length}/${max}`}>参考图</SlotLabel>
        <ReferenceStrip items={refs} max={max} onChange={onRefs} />
        <p className="mt-2 text-[12px] leading-[18px] text-navy-3">新图会照着参考图的样子和色调来画。可以点选，也可以把图片拖进来。</p>
      </section>
    )
  }
  if (mode === 'i2v') {
    return (
      <section aria-label="开头的画面">
        <SlotLabel>开头的画面</SlotLabel>
        <div className="flex items-center gap-3">
          <FrameSlot className="w-[156px] shrink-0" label="开头" value={refs[0] ?? null} onChange={(a) => onRefs(a ? [a] : [])} exclude={[]} />
          <p className="min-w-0 flex-1 text-[12px] leading-[18px] text-navy-3">视频从这张图开始动起来。可以点选，也可以把图片拖进来。</p>
        </div>
      </section>
    )
  }
  if (mode === 'frames') {
    const first = refs[0] ?? null
    return (
      <section aria-label="开头和结尾的画面">
        <SlotLabel>开头和结尾的画面</SlotLabel>
        <div className="flex items-center gap-1.5">
          <FrameSlot className="flex-1" label="开头" value={first} onChange={(a) => onRefs(a ? [a] : [])} exclude={lastFrame ? [lastFrame.id] : []} />
          <button
            type="button"
            aria-label="开头和结尾对调"
            title="开头和结尾对调"
            disabled={!first && !lastFrame}
            onClick={() => {
              onRefs(lastFrame ? [lastFrame] : [])
              onLastFrame(first)
            }}
            className="pressable hit flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-navy-2 hover:bg-ground-2 hover:text-navy disabled:pointer-events-none disabled:opacity-40 cursor-pointer"
          >
            <ArrowLeftRight className="h-3.5 w-3.5" aria-hidden />
          </button>
          <FrameSlot className="flex-1" label="结尾" value={lastFrame} onChange={onLastFrame} exclude={first ? [first.id] : []} />
        </div>
        <p className="mt-2 text-[12px] leading-[18px] text-navy-3">视频从开头的画面过渡到结尾的画面。</p>
      </section>
    )
  }
  return null
}
