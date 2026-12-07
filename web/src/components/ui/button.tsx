import { Loader2 } from 'lucide-react'
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { Link, type LinkProps } from 'react-router-dom'

import { cn } from '@/lib/cn'

type Variant = 'primary' | 'accent' | 'outline' | 'ghost' | 'destructive' | 'soft' | 'secondary'
type Size = 'sm' | 'md' | 'lg' | 'icon'

/**
 * 按钮都是全圆角。一个区域里只放一个 primary：
 * - primary     品牌蓝实底：这一屏最要紧的那一步
 * - secondary   浅蓝底：同一区域里第二要紧的操作
 * - outline     白底细边：普通操作（取消、预览、调整）
 * - ghost       无底：工具条、行内的次要操作
 * - soft        浅灰底：不想抢眼的操作
 * - accent      白底带投影：放在深色或蓝色底上
 * - destructive 红实底：删除这类不可撤销的操作，只出现在确认弹窗里
 */
const variants: Record<Variant, string> = {
  primary: 'bg-brand text-white hover:bg-brand-deep',
  secondary: 'bg-brand-tint text-brand-deep hover:bg-[#d3e0ff]',
  outline: 'bg-white text-navy ring-1 ring-inset ring-mist-2 hover:text-brand hover:ring-brand',
  ghost: 'bg-transparent text-navy-2 hover:bg-ground-2 hover:text-navy',
  soft: 'bg-ground-2 text-navy hover:bg-mist',
  accent: 'bg-white text-navy shadow-float-sm hover:bg-brand-wash hover:text-brand-deep',
  destructive: 'bg-danger text-white hover:bg-danger-deep',
}

const sizes: Record<Size, string> = {
  sm: 'hit h-8 min-w-[36px] px-3.5 text-[13px]',
  md: 'hit h-9 px-4 text-[14px]',
  lg: 'h-11 px-6 text-[15px]',
  icon: 'hit h-9 w-9',
}

export function buttonClass(variant: Variant = 'primary', size: Size = 'md', extra?: string) {
  return cn(
    'pressable inline-flex shrink-0 select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-full font-semibold cursor-pointer',
    'disabled:pointer-events-none disabled:opacity-50',
    variants[variant],
    // 主按钮的蓝色投影只给中号和大号，小按钮排在表格和列表里，带投影会显得吵
    variant === 'primary' && (size === 'md' || size === 'lg') && 'shadow-cta',
    sizes[size],
    extra,
  )
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  size?: Size
  loading?: boolean
  block?: boolean
  icon?: ReactNode
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'primary', size = 'md', loading, block, icon, className, children, disabled, type = 'button', ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={buttonClass(variant, size, cn(block && 'w-full shrink', className))}
      {...rest}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  )
})

export function LinkButton({
  variant = 'primary',
  size = 'md',
  block,
  className,
  icon,
  children,
  ...rest
}: LinkProps & { variant?: Variant; size?: Size; block?: boolean; icon?: ReactNode }) {
  return (
    <Link className={buttonClass(variant, size, cn(block && 'w-full shrink', className))} {...rest}>
      {icon}
      {children}
    </Link>
  )
}

export function IconButton({
  label,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={cn(
        'pressable hit inline-flex h-9 w-9 items-center justify-center rounded-full text-navy-2 hover:bg-ground-2 hover:text-navy cursor-pointer',
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  )
}
