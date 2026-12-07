import { cn } from '@/lib/cn'

/**
 * 品牌标志：蓝色圆角方块里一条脉搏线，线的尽头是暖橙色的点（轮到你）。
 * `field` 用在蓝色底上：方块换成白色，脉搏线换成蓝色。
 */
export function BrandMark({
  size = 28,
  className,
  tone = 'paper',
}: {
  size?: number
  className?: string
  tone?: 'paper' | 'field'
}) {
  const field = tone === 'field'
  return (
    <svg width={size} height={size} viewBox="0 0 28 28" fill="none" aria-hidden className={cn('shrink-0', className)}>
      <rect width="28" height="28" rx="8" fill={field ? '#ffffff' : '#1f5eff'} />
      <path
        d="M5.4 15h3.3l2.2-5.2 3.1 8.6 2.5-5.8 1.4 2.4h1.5"
        stroke={field ? '#1f5eff' : '#ffffff'}
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="22.3" cy="15" r="2.1" fill="#ff7a1a" />
    </svg>
  )
}
