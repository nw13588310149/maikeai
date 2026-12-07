/**
 * 从素材库里挑素材的小格子：做内容的弹窗（ContentStudioSheet）和生成工作台选参考图都用它。
 * 原来是 ContentStudioSheet 里私有的 AssetPick / AssetGrid，抽出来共用，样子没变。
 */

import { Check, Film, ImageIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { Skeleton } from '@/components/ui/feedback'
import { mediaUrl } from '@/lib/api'
import { cn } from '@/lib/cn'
import type { Asset } from '@/lib/studio'

/** 角标只标需要分辨的：视频（带时长）和 AI 生成的图。普通照片不标，免得挡画面 */
function assetKindLabel(asset: Pick<Asset, 'kind' | 'duration_ms' | 'source'>): string {
  if (asset.kind === 'video') return asset.duration_ms ? `视频 · ${Math.round(asset.duration_ms / 1000)} 秒` : '视频'
  return asset.source === 'upload' ? '' : 'AI 生成'
}

export function AssetPick({ asset, picked, onToggle, order }: { asset: Asset; picked: boolean; onToggle: () => void; order?: number }) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={picked}
      aria-label={`选择${asset.name}`}
      onClick={onToggle}
      className="pressable min-w-0 overflow-hidden rounded-xl bg-ground text-left hover:bg-ground-2 cursor-pointer"
    >
      <span className="relative block aspect-[4/3] overflow-hidden bg-ground-2">
        {asset.thumb_url ? (
          <img src={mediaUrl(asset.thumb_url)} alt="" loading="lazy" className="h-full w-full object-cover" />
        ) : (
          <span className="flex h-full w-full items-center justify-center text-navy-3">
            {asset.kind === 'video' ? <Film className="h-5 w-5" aria-hidden /> : <ImageIcon className="h-5 w-5" aria-hidden />}
          </span>
        )}
        {assetKindLabel(asset) && <span className="absolute left-1.5 top-1.5 rounded-full bg-navy/75 px-2 text-[12px] leading-5 text-white">{assetKindLabel(asset)}</span>}
        {picked && (
          <>
            <span className="absolute inset-0 rounded-t-xl ring-2 ring-inset ring-brand" aria-hidden />
            <span className="sky-num absolute right-1.5 top-1.5 flex h-6 min-w-6 items-center justify-center rounded-full bg-brand px-1 text-[12px] text-white" aria-hidden>
              {order ? order : <Check className="h-3.5 w-3.5" strokeWidth={3.5} />}
            </span>
          </>
        )}
      </span>
      <span className="block truncate px-2.5 pb-2.5 pt-2 text-[13px] leading-5 text-navy" title={asset.name}>
        {asset.name}
      </span>
    </button>
  )
}

/**
 * 一组可选的素材。`empty` 是一个都没有时显示的内容；`columns` 默认手机两列、宽屏四列。
 * `numbered` 时选中的格子上显示它是第几个选的（参考图的顺序有意义）。
 */
export function AssetGrid({
  assets,
  loading,
  picked,
  onToggle,
  empty,
  numbered,
  className,
}: {
  assets: Asset[]
  loading: boolean
  picked: number[]
  onToggle: (id: number) => void
  empty?: ReactNode
  numbered?: boolean
  className?: string
}) {
  const grid = cn('grid grid-cols-2 gap-2 sm:grid-cols-4', className)
  if (loading) {
    return (
      <div className={grid} role="status" aria-label="素材加载中">
        {Array.from({ length: 4 }).map((_, index) => (
          <div key={index} className="overflow-hidden rounded-xl bg-ground">
            <Skeleton className="aspect-[4/3] w-full rounded-none" />
            <Skeleton className="mx-2.5 my-2.5 h-4 w-3/4" />
          </div>
        ))}
      </div>
    )
  }

  if (!assets.length) return <div className="rounded-xl bg-ground p-4 text-[14px] leading-[22px] text-navy-2">{empty ?? '这里还没有可以选的素材。'}</div>

  return (
    <div className={grid}>
      {assets.map((asset) => {
        const at = picked.indexOf(asset.id)
        return <AssetPick key={asset.id} asset={asset} picked={at >= 0} order={numbered && at >= 0 ? at + 1 : undefined} onToggle={() => onToggle(asset.id)} />
      })}
    </div>
  )
}
