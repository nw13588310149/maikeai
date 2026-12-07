/** 官网（晴空蓝方案）的小零件：标志、按钮、示例标签、手机样机。 */

import { Heart, MessageCircle, Send, Star } from 'lucide-react'
import type { ReactNode } from 'react'

import { cn } from '@/lib/cn'

import type { IndustrySample } from './samples'

/** 标志：全站共用一个，见 components/brand/BrandMark。 */
export { BrandMark as SkyMark } from '@/components/brand/BrandMark'

type BtnVariant = 'primary' | 'white' | 'outline' | 'ghost'
type BtnSize = 'sm' | 'md' | 'lg'

const BTN_VARIANTS: Record<BtnVariant, string> = {
  primary: 'bg-brand text-white shadow-cta hover:bg-brand-deep',
  white: 'bg-white text-navy shadow-float-sm hover:bg-brand-wash',
  outline: 'bg-white text-navy ring-1 ring-inset ring-mist-2 hover:text-brand hover:ring-brand',
  ghost: 'text-navy hover:bg-brand-tint',
}

const BTN_SIZES: Record<BtnSize, string> = {
  sm: 'h-9 px-4 text-[14px]',
  md: 'h-10 px-5 text-[14px]',
  lg: 'h-12 px-6 text-[15px]',
}

export function skyBtn(variant: BtnVariant = 'primary', size: BtnSize = 'md', extra?: string) {
  return cn(
    'pressable inline-flex shrink-0 select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-full font-semibold cursor-pointer',
    'disabled:pointer-events-none disabled:opacity-50',
    BTN_VARIANTS[variant],
    BTN_SIZES[size],
    extra,
  )
}

/** 示例标签：页面上凡是为说明写的内容都带这个。`tone="photo"` 用在图片上。 */
export function SampleTag({ children = '示例', tone = 'plain', className }: { children?: ReactNode; tone?: 'plain' | 'photo'; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex h-5 shrink-0 items-center rounded-full px-2 text-[11px] font-medium leading-none',
        tone === 'photo' ? 'bg-navy/75 text-white' : 'bg-brand-tint text-brand-ink',
        className,
      )}
    >
      {children}
    </span>
  )
}

/** 手机样机。里面的屏幕宽 256px，内容按这个宽度排。 */
export function Phone({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn('relative w-[272px] shrink-0 rounded-[42px] bg-navy p-2 shadow-float-lg', className)}>
      <div className="relative aspect-[9/19.6] overflow-hidden rounded-[34px] bg-white">
        {children}
        <span className="absolute left-1/2 top-2.5 h-[22px] w-[82px] -translate-x-1/2 rounded-full bg-navy" />
      </div>
    </div>
  )
}

/** 手机里的一条图文笔记（小红书的样子）。换行业时由外面用 key 整屏换一遍。 */
export function NoteScreen({ sample }: { sample: IndustrySample }) {
  return (
    <div className="flex h-full animate-sky-swap flex-col bg-white text-navy">
      <div className="flex items-center gap-2 px-3 pb-2 pt-10">
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-tint text-[11px] font-bold text-brand-ink">
          {sample.shop.slice(0, 1)}
        </span>
        <span className="min-w-0 flex-1 truncate text-[12px] font-semibold leading-5">{sample.shop}</span>
        <span className="rounded-full px-2.5 text-[11px] font-semibold leading-[22px] text-brand ring-1 ring-inset ring-brand">关注</span>
      </div>
      <div className="relative">
        <img src={sample.image} alt="" className="aspect-[4/5] w-full object-cover" draggable={false} />
        <SampleTag tone="photo" className="absolute left-2.5 top-2.5">
          示例内容
        </SampleTag>
      </div>
      <div className="min-h-0 flex-1 px-3 pt-2.5">
        <div className="line-clamp-2 text-[14px] font-bold leading-5">{sample.title}</div>
        <p className="mt-1.5 line-clamp-2 text-[12px] leading-[18px] text-navy-2">{sample.body}</p>
        <p className="mt-1 truncate text-[12px] leading-[18px] text-brand">
          {sample.tags.map((t) => (
            <span key={t} className="mr-1.5">
              #{t}
            </span>
          ))}
        </p>
      </div>
      <div className="flex h-11 items-center gap-3 border-t border-mist px-3 text-navy-3">
        <span className="h-7 flex-1 rounded-full bg-brand-wash px-3 text-[11px] leading-7">说点什么</span>
        <Heart className="h-[18px] w-[18px]" />
        <Star className="h-[18px] w-[18px]" />
        <MessageCircle className="h-[18px] w-[18px]" />
      </div>
    </div>
  )
}

/** 手机里的一条短视频（抖音的样子）：整屏画面，底部压一层暗色让字看得清。 */
export function VideoScreen({ image, shop, title, tags }: { image: string; shop: string; title: string; tags: string[] }) {
  return (
    <div className="relative h-full bg-navy text-white">
      <img src={image} alt="" className="absolute inset-0 h-full w-full object-cover" draggable={false} />
      <div className="absolute inset-x-0 bottom-0 h-[58%] bg-gradient-to-t from-[rgba(8,14,30,0.88)] via-[rgba(8,14,30,0.42)] to-transparent" />
      <SampleTag tone="photo" className="absolute left-3 top-11">
        示例内容
      </SampleTag>
      <div className="absolute bottom-16 right-2.5 flex flex-col items-center gap-4">
        <Heart className="h-6 w-6" />
        <MessageCircle className="h-6 w-6" />
        <Star className="h-6 w-6" />
        <Send className="h-6 w-6" />
      </div>
      <div className="absolute inset-x-0 bottom-0 px-3 pb-4 pr-12">
        <div className="text-[13px] font-bold leading-5">@{shop}</div>
        <p className="mt-1 text-[13px] leading-5">{title}</p>
        <p className="mt-1 truncate text-[12px] leading-[18px]">
          {tags.map((t) => (
            <span key={t} className="mr-1.5">
              #{t}
            </span>
          ))}
        </p>
      </div>
    </div>
  )
}

/** 平台小标：只写名字和一个色点，不用平台的官方标志。 */
export function PlatformPill({ platform, className }: { platform: 'xhs' | 'douyin'; className?: string }) {
  const name = platform === 'xhs' ? '小红书' : '抖音'
  return (
    <span className={cn('inline-flex h-7 items-center gap-1.5 rounded-full bg-white px-3 text-[12px] font-semibold leading-none text-navy shadow-float-sm', className)}>
      <span className={cn('h-2 w-2 rounded-full', platform === 'xhs' ? 'bg-[#ff2442]' : 'bg-navy')} />
      {name}
    </span>
  )
}
