/**
 * 账号用途（契约第 30.1 节）：运营号 / 获客号 / 养号 / 都做。接入向导和账号卡片共用。
 * 发布只挑「运营号」「都做」；找潜在客户只挑「获客号」「都做」；去和潜在客户互动只挑「养号」「都做」。
 * 用途还决定登录哪一面：运营号登创作者中心，获客号和养号登普通用户页，都做两面都登。
 */
import { cn } from '@/lib/cn'
import type { AccountPurpose, LoginSurface } from '@/lib/types'

export const PURPOSES: { value: AccountPurpose; label: string; hint: string }[] = [
  { value: 'both', label: '都做', hint: '发内容、找潜在客户、和他们互动都用它' },
  { value: 'publish', label: '运营号', hint: '只按排期发笔记和视频，不去评论区找人' },
  { value: 'acquire', label: '获客号', hint: '只去评论区把潜在客户找出来，不发内容' },
  { value: 'nurture', label: '养号', hint: '只去潜在客户的主页点赞、评论，和他们混个脸熟' },
]

export function purposeOf(value: AccountPurpose | undefined | null): AccountPurpose {
  return value === 'publish' || value === 'acquire' || value === 'nurture' ? value : 'both'
}

export function purposeLabel(value: AccountPurpose | undefined | null): string {
  return PURPOSES.find((p) => p.value === purposeOf(value))?.label ?? '都做'
}

/** 按用途要登录哪几面；后端没给 surfaces 时（旧后端）按同一套规则推 */
export function surfacesOf(purpose: AccountPurpose | undefined | null, given?: LoginSurface[] | null): LoginSurface[] {
  if (given && given.length) return given
  const p = purposeOf(purpose)
  if (p === 'publish') return ['creator']
  if (p === 'acquire' || p === 'nurture') return ['web']
  return ['creator', 'web']
}

const SURFACE_NAMES: Record<LoginSurface, string> = { creator: '创作者中心', web: '普通用户页' }

/** 一句话说清楚这个用途扫码时登的是哪里 */
export function surfaceHint(purpose: AccountPurpose | undefined | null, given?: LoginSurface[] | null): string {
  const list = surfacesOf(purpose, given)
  if (list.length > 1) return '登录时创作者中心和普通用户页都要登，一般要扫两次码'
  return `登录时只登${SURFACE_NAMES[list[0]]}，扫一次码`
}

export function PurposePicker({
  value,
  onChange,
  disabled,
  label = '这个账号用来',
  compact,
}: {
  value: AccountPurpose
  onChange: (value: AccountPurpose) => void
  disabled?: boolean
  label?: string
  /** 卡片里用：只显示按钮，说明放在 title 里 */
  compact?: boolean
}) {
  const current = PURPOSES.find((p) => p.value === value) ?? PURPOSES[0]
  return (
    <div>
      {!compact && <div className="mb-1.5 text-[13px] font-medium text-navy">{label}</div>}
      <div role="radiogroup" aria-label={label} className="inline-flex flex-wrap gap-1 rounded-xl bg-ground-2 p-1">
        {PURPOSES.map((p) => {
          const on = p.value === value
          return (
            <button
              key={p.value}
              type="button"
              role="radio"
              aria-checked={on}
              title={`${p.hint}。${surfaceHint(p.value)}。`}
              disabled={disabled}
              onClick={() => !on && onChange(p.value)}
              className={cn(
                'rounded-lg px-3 text-[13px] leading-none transition-colors disabled:cursor-not-allowed disabled:opacity-60',
                compact ? 'h-7' : 'h-8',
                on ? 'bg-white font-semibold text-brand-deep shadow-sm' : 'text-navy-2 hover:text-navy',
              )}
            >
              {p.label}
            </button>
          )
        })}
      </div>
      {!compact && (
        <p className="mt-1.5 text-[13px] leading-5 text-navy-3">
          {current.hint}。{surfaceHint(current.value)}。以后在账号卡片上随时能改。
        </p>
      )}
    </div>
  )
}
