import roleCreator from '@/assets/sky/role-creator.jpg'
import roleEngager from '@/assets/sky/role-engager.jpg'
import rolePlanner from '@/assets/sky/role-planner.jpg'
import rolePublisher from '@/assets/sky/role-publisher.jpg'
import { cn } from '@/lib/cn'
import type { RoleKey } from '@/lib/studio'

const PORTRAITS: Partial<Record<RoleKey, string>> = {
  planner: rolePlanner,
  creator: roleCreator,
  publisher: rolePublisher,
  engager: roleEngager,
}

/**
 * 岗位头像：四个 AI 岗位各有一张形象图；「你来拍板」这一岗是用户自己，用暖橙底的「你」字。
 * 全站凡是出现岗位的地方（团队页、助手页的团队动态、弹窗）都用它，别各画各的。
 */
export function RoleAvatar({ role, size = 40, className }: { role: RoleKey; size?: number; className?: string }) {
  const src = PORTRAITS[role]
  if (!src) {
    return (
      <span
        aria-hidden
        className={cn('inline-flex shrink-0 items-center justify-center rounded-full bg-sun-tint font-bold text-sun-deep', className)}
        style={{ width: size, height: size, fontSize: Math.round(size * 0.42) }}
      >
        你
      </span>
    )
  }
  return (
    <img
      src={src}
      alt=""
      width={size}
      height={size}
      loading="lazy"
      className={cn('shrink-0 rounded-full bg-brand-tint object-cover', className)}
      style={{ width: size, height: size }}
    />
  )
}
