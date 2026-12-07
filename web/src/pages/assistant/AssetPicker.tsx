/** 从素材库里挑图片和视频带进对话：不列音频，最多挑到这条消息还能带的个数。 */

import { Check, Film, ImageIcon, Play } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button, LinkButton } from '@/components/ui/button'
import { Empty, ErrorState, Skeleton } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/overlay'
import { mediaUrl } from '@/lib/api'
import { durationLabel } from '@/lib/assets'
import { cn } from '@/lib/cn'
import type { Asset, AssetRef } from '@/lib/studio'
import { useAssets } from '@/lib/studioQueries'

export function toAssetRef(a: Asset): AssetRef {
  return { id: a.id, kind: a.kind, source: a.source, url: a.url, thumb_url: a.thumb_url, width: a.width, height: a.height, duration_ms: a.duration_ms }
}

/** 图片或视频的方形缩略图；视频叠一个播放标记和时长，还没有封面时显示占位。 */
export function AttachmentThumb({ item }: { item: Pick<AssetRef, 'kind' | 'url' | 'thumb_url' | 'duration_ms'> }) {
  const video = item.kind === 'video'
  const src = video ? item.thumb_url : (item.thumb_url ?? item.url)
  const length = video ? durationLabel(item.duration_ms) : ''
  return (
    <>
      {src ? (
        <img src={mediaUrl(src)} alt="" loading="lazy" className="h-full w-full object-cover" />
      ) : (
        <span className="flex h-full w-full items-center justify-center text-navy-3">
          <Film className="h-5 w-5" aria-hidden />
        </span>
      )}
      {video && (
        <span className="pointer-events-none absolute bottom-1 left-1 flex items-center gap-0.5 rounded-md bg-navy/70 px-1 text-[10px] leading-4 text-white">
          <Play className="h-2.5 w-2.5 fill-current" aria-hidden />
          {length}
        </span>
      )}
    </>
  )
}

export function AssetPicker({
  open,
  onOpenChange,
  room,
  taken,
  onPick,
  kinds = ['image', 'video'],
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  /** 还能再带几个 */
  room: number
  /** 已经选进输入框的素材 id，列表里标成已选、不能再点 */
  taken: number[]
  onPick: (items: AssetRef[]) => void
  /** 可选的素材种类；评论附图只收图片 */
  kinds?: Array<'image' | 'video'>
}) {
  const { data, isLoading, error, refetch } = useAssets({ page: 1, size: 48 }, open)
  const [picked, setPicked] = useState<Asset[]>([])
  useEffect(() => {
    if (open) setPicked([])
  }, [open])

  const allowed = new Set(kinds)
  const onlyImage = kinds.length === 1 && kinds[0] === 'image'
  const items = (data?.items ?? []).filter((a) => a.status === 'ready' && allowed.has(a.kind as 'image' | 'video'))
  const toggle = (a: Asset) =>
    setPicked((list) => (list.some((x) => x.id === a.id) ? list.filter((x) => x.id !== a.id) : list.length >= room ? list : [...list, a]))

  return (
    <Sheet
      open={open}
      onOpenChange={onOpenChange}
      title="从素材库选"
      description={onlyImage ? `还能再选 ${room} 张图片。` : `这句话还能带 ${room} 个图片或视频。`}
      className="sm:w-[640px]"
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button
            disabled={!picked.length}
            onClick={() => {
              onPick(picked.map(toAssetRef))
              onOpenChange(false)
            }}
          >
            {picked.length ? `带上这 ${picked.length} 个` : '带上'}
          </Button>
        </div>
      }
    >
      {isLoading ? (
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-4" role="status" aria-label="加载中">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="aspect-square rounded-xl" />
          ))}
        </div>
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : !items.length ? (
        <Empty
          icon={<ImageIcon />}
          title={onlyImage ? '素材库里还没有图片' : '素材库里还没有图片或视频'}
          desc={onlyImage ? '先传几张店里的照片，之后就能当作评论附图。' : '先传几张店里的照片或一段视频，之后在对话里就能直接带上。'}
          action={
            <LinkButton to="/assets" variant="secondary">
              去素材库
            </LinkButton>
          }
        />
      ) : (
        <ul className="grid grid-cols-3 gap-2 sm:grid-cols-4">
          {items.map((a) => {
            const on = picked.some((x) => x.id === a.id)
            const used = taken.includes(a.id)
            const full = !on && picked.length >= room
            return (
              <li key={a.id}>
                <button
                  type="button"
                  role="checkbox"
                  aria-checked={on}
                  aria-label={a.name}
                  title={used ? '已经带上了' : full ? '带不下了' : a.name}
                  disabled={used || full}
                  onClick={() => toggle(a)}
                  className={cn(
                    'pressable relative block aspect-square w-full overflow-hidden rounded-xl bg-ground-2 disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed',
                    on && 'ring-2 ring-brand ring-offset-2',
                  )}
                >
                  <AttachmentThumb item={a} />
                  {on && (
                    <span className="absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-brand text-white" aria-hidden>
                      <Check className="h-3 w-3" strokeWidth={3.5} />
                    </span>
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </Sheet>
  )
}
