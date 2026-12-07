import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { cn } from '@/lib/cn'
import { isRoleKey } from '@/lib/flowNodes'

/** 自己加的员工的头像：名字的第一个字。固定岗位有形象图，它们用字，一眼能分开。 */
export function StaffAvatar({ name, size = 40, className }: { name: string; size?: number; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn('inline-flex shrink-0 items-center justify-center rounded-full bg-brand-tint font-bold text-brand-deep', className)}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.42) }}
    >
      {Array.from(name.trim())[0] ?? '员'}
    </span>
  )
}

/** 链条上任意一位的头像：固定岗位用形象图，自己加的员工用名字的第一个字。 */
export function MemberAvatar({ id, name, size = 40, className }: { id: string; name: string; size?: number; className?: string }) {
  return isRoleKey(id) ? <RoleAvatar role={id} size={size} className={className} /> : <StaffAvatar name={name} size={size} className={className} />
}
