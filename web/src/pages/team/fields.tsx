/**
 * 调干法用的表单控件：数字、几选一、多选、标签、发布时段、发布账号。
 * 普通模式的弹窗（RoleEditors.tsx）和高级模式的属性面板（canvas/ParamControl.tsx）用的是同一套。
 */

import { Plus, X } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button, IconButton } from '@/components/ui/button'
import { Segmented, Slider, Stepper } from '@/components/ui/controls'
import { Checkbox, Field, Input, TagInput } from '@/components/ui/form'
import { benchmarkPlatform, type Benchmark } from '@/lib/studio'
import type { Account, PlatformInfo } from '@/lib/types'

import { accountName } from './shared'

/** 不是单个输入框的表单项（一组勾选、一组时段）：标题、内容、下面一行说明或错误。 */
export function Group({ label, hint, error, children }: { label: string; hint?: ReactNode; error?: string | null; children: ReactNode }) {
  const id = useId()
  return (
    <div role="group" aria-labelledby={id} className="space-y-1.5">
      <div id={id} className="text-[13px] font-medium leading-5 text-navy">
        {label}
      </div>
      {children}
      {error ? (
        <p role="alert" className="text-[12px] leading-[18px] text-danger-deep">
          {error}
        </p>
      ) : hint ? (
        <p className="text-[12px] leading-[18px] text-navy-3">{hint}</p>
      ) : null}
    </div>
  )
}

/** 一组勾选项：细线框住，一行一项。 */
export function CheckList({ children }: { children: ReactNode }) {
  return <div className="card-flat divide-y divide-mist px-4">{children}</div>
}

export function Option({ title, desc }: { title: ReactNode; desc?: ReactNode }) {
  return (
    <>
      <span className="font-medium">{title}</span>
      {desc && <span className="block text-[13px] leading-5 text-navy-3">{desc}</span>}
    </>
  )
}

/** 整数：范围小的用加减框，`slider` 时用滑块，右边带当前的数。 */
export function IntControl({
  label,
  hint,
  error,
  value,
  onChange,
  min,
  max,
  step = 1,
  unit,
  slider,
  ariaLabel,
  disabled,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  value: number
  onChange: (v: number) => void
  min: number
  max: number
  step?: number
  unit?: string
  slider?: boolean
  /** 读屏用的名字，默认同 label */
  ariaLabel?: string
  disabled?: boolean
}) {
  if (slider) {
    return (
      <Group label={label} hint={hint} error={error}>
        <div className="flex items-center gap-4">
          <Slider value={value} onChange={onChange} min={min} max={max} step={step} label={ariaLabel ?? label} disabled={disabled} />
          <span className="shrink-0 text-[13px] text-navy-3">
            <span className="sky-num mr-1 inline-block w-9 text-right text-[22px] leading-none text-navy">{value}</span>
            {unit}
          </span>
        </div>
      </Group>
    )
  }
  return (
    <Field label={label} hint={hint} error={error}>
      {(id) => (
        <div className="flex">
          <Stepper id={id} value={value} onChange={onChange} min={min} max={max} step={step} suffix={unit} label={ariaLabel ?? label} invalid={!!error} disabled={disabled} />
        </div>
      )}
    </Field>
  )
}

/** 整数，外加一个「读完全部」「不限」这样的勾选：勾上时值是 0、加减框变灰，取消勾选回到之前的数。 */
export function LimitControl({
  label,
  hint,
  error,
  value,
  onChange,
  min,
  max,
  step = 1,
  unit,
  zeroLabel,
  fallback,
  ariaLabel,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  value: number
  onChange: (v: number) => void
  min: number
  max: number
  step?: number
  unit?: string
  zeroLabel: string
  /** 一打开就是 0 时，取消勾选回到的数 */
  fallback: number
  ariaLabel?: string
}) {
  const unlimited = value === 0
  const [last, setLast] = useState(unlimited ? fallback : value)
  return (
    <Group label={label} hint={hint} error={error}>
      <div className="flex flex-wrap items-center gap-x-5">
        <Stepper
          value={unlimited ? last : value}
          onChange={(v) => {
            setLast(v)
            onChange(v)
          }}
          min={min}
          max={max}
          step={step}
          suffix={unit}
          label={ariaLabel ?? label}
          invalid={!!error}
          disabled={unlimited}
        />
        <Checkbox checked={unlimited} onChange={(on) => onChange(on ? 0 : last)}>
          {zeroLabel}
        </Checkbox>
      </div>
    </Group>
  )
}

/** 几选一 */
export function EnumControl<T extends string>({
  label,
  hint,
  error,
  value,
  onChange,
  options,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  value: T
  onChange: (v: T) => void
  options: { value: T; label: string }[]
}) {
  return (
    <Group label={label} hint={hint} error={error}>
      <Segmented<T> value={value} onChange={onChange} options={options} className="flex-wrap" />
    </Group>
  )
}

/** 多选：勾选列表。勾出来的结果按 options 的先后排，不按点的先后。 */
export function MultiControl<T extends string>({
  label,
  hint,
  error,
  values,
  onChange,
  options,
  disabled,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  values: T[]
  onChange: (v: T[]) => void
  options: { value: T; label: string; desc?: string }[]
  disabled?: boolean
}) {
  const toggle = (v: T, on: boolean) => onChange(options.map((o) => o.value).filter((x) => (x === v ? on : values.includes(x))))
  return (
    <Group label={label} hint={hint} error={error}>
      <CheckList>
        {options.map((o) => (
          <Checkbox key={o.value} checked={values.includes(o.value)} onChange={(on) => toggle(o.value, on)} disabled={disabled}>
            <Option title={o.label} desc={o.desc} />
          </Checkbox>
        ))}
      </CheckList>
    </Group>
  )
}

/** 一组标签 */
export function TagsControl({
  label,
  hint,
  error,
  values,
  onChange,
  maxItems,
  maxLength,
  placeholder,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  values: string[]
  onChange: (v: string[]) => void
  maxItems?: number
  maxLength?: number
  placeholder?: string
}) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(id) => <TagInput id={id} values={values} onChange={onChange} maxItems={maxItems} maxLength={maxLength} placeholder={placeholder} />}
    </Field>
  )
}

/** 写成 HH:MM 的才算数；去重、排好。 */
export function cleanSlots(slots: string[]): string[] {
  return Array.from(new Set(slots.filter((s) => /^\d{2}:\d{2}$/.test(s)))).sort()
}

/** 发布时段：一排时间框，可以增减。 */
export function TimesControl({
  label,
  hint,
  error,
  values,
  onChange,
  max = 6,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  values: string[]
  onChange: (v: string[]) => void
  max?: number
}) {
  return (
    <Group label={label} hint={hint} error={error}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {values.map((s, i) => (
          <span key={i} className="inline-flex items-center gap-0.5">
            <Input
              type="time"
              value={s}
              aria-label={`第 ${i + 1} 个发布时段`}
              onChange={(e) => onChange(values.map((x, j) => (j === i ? e.target.value : x)))}
              className="num w-[116px]"
            />
            <IconButton
              label={`删除时段 ${s}`}
              disabled={values.length <= 1}
              onClick={() => onChange(values.filter((_, j) => j !== i))}
              className="h-8 w-8 disabled:pointer-events-none disabled:opacity-40"
            >
              <X className="h-4 w-4" aria-hidden />
            </IconButton>
          </span>
        ))}
        {values.length < max && (
          <Button variant="outline" size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => onChange([...values, '18:30'])}>
            加一个时段
          </Button>
        )}
      </div>
    </Group>
  )
}

/** 填了链接但认不出平台的那几行的序号；全是空行也算没问题（保存时会丢掉）。 */
export function badBenchmarks(values: Benchmark[]): number[] {
  return values.flatMap((b, i) => (b.url.trim() && !benchmarkPlatform(b.url) ? [i] : []))
}

/** 保存前收一下：去掉空行和重复链接，备注名截到 30 字。 */
export function cleanBenchmarks(values: Benchmark[]): Benchmark[] {
  const seen = new Set<string>()
  const out: Benchmark[] = []
  for (const b of values) {
    const url = b.url.trim()
    if (!url || seen.has(url)) continue
    seen.add(url)
    out.push({ url, name: b.name.trim().slice(0, 30) })
  }
  return out
}

/** 对标账号：一行一个，备注名 + 主页链接，可以增减。 */
export function BenchmarksControl({
  label,
  hint,
  values,
  onChange,
  max = 20,
}: {
  label: string
  hint?: ReactNode
  values: Benchmark[]
  onChange: (v: Benchmark[]) => void
  max?: number
}) {
  const bad = badBenchmarks(values)
  const set = (i: number, patch: Partial<Benchmark>) => onChange(values.map((b, j) => (j === i ? { ...b, ...patch } : b)))
  return (
    <Group label={label} hint={hint} error={bad.length ? `第 ${bad.map((i) => i + 1).join('、')} 个链接认不出来，要贴小红书或抖音的主页链接。` : null}>
      <div className="space-y-2">
        {values.map((b, i) => {
          const platform = benchmarkPlatform(b.url)
          return (
            <div key={i} className="flex items-center gap-2">
              <Input value={b.name} maxLength={30} placeholder="备注名" aria-label={`第 ${i + 1} 个对标账号的备注名`} onChange={(e) => set(i, { name: e.target.value })} className="w-[112px] shrink-0" />
              <Input
                value={b.url}
                maxLength={500}
                placeholder="主页链接，比如 https://www.xiaohongshu.com/user/profile/..."
                aria-label={`第 ${i + 1} 个对标账号的主页链接`}
                aria-invalid={bad.includes(i) || undefined}
                onChange={(e) => set(i, { url: e.target.value })}
                className="min-w-0 flex-1"
              />
              <span className="w-[44px] shrink-0 text-[12px] leading-[18px] text-navy-3">{platform === 'xhs' ? '小红书' : platform === 'douyin' ? '抖音' : ''}</span>
              <IconButton label={`删除第 ${i + 1} 个对标账号`} onClick={() => onChange(values.filter((_, j) => j !== i))} className="h-8 w-8 shrink-0">
                <X className="h-4 w-4" aria-hidden />
              </IconButton>
            </div>
          )
        })}
        {values.length < max && (
          <Button variant="outline" size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => onChange([...values, { url: '', name: '' }])}>
            加一个对标账号
          </Button>
        )}
      </div>
    </Group>
  )
}

/**
 * 发到哪些账号：勾选列表。`checked` 是勾上的账号 id。
 * `keepOne`：只剩一个勾着的时候不让再取消（属性面板用：一个都不勾会被当成「所有账号」，意思就反了）。
 */
export function AccountsControl({
  label,
  hint,
  error,
  accounts,
  platforms,
  checked,
  onChange,
  keepOne,
}: {
  label: string
  hint?: ReactNode
  error?: string | null
  /** 能用来发内容的账号 */
  accounts: Account[]
  platforms: PlatformInfo[] | undefined
  checked: number[]
  onChange: (ids: number[]) => void
  keepOne?: boolean
}) {
  const platformName = (code: string) => platforms?.find((p) => p.code === code)?.name || code
  return (
    <Group label={label} hint={hint} error={error}>
      {accounts.length ? (
        <CheckList>
          {accounts.map((a) => {
            const on = checked.includes(a.id)
            return (
              <Checkbox
                key={a.id}
                checked={on}
                disabled={keepOne && on && checked.length === 1}
                onChange={(v) => onChange(v ? [...checked.filter((x) => x !== a.id), a.id] : checked.filter((x) => x !== a.id))}
              >
                <Option
                  title={accountName(a)}
                  desc={
                    <>
                      {platformName(a.platform)}
                      {a.state !== 'active' && <span className="text-sun-deep"> · 要重新登录才能发</span>}
                    </>
                  }
                />
              </Checkbox>
            )
          })}
        </CheckList>
      ) : (
        <p className="rounded-xl bg-ground p-4 text-[14px] leading-[22px] text-navy-2">
          还没有可以发内容的账号。
          <Link to="/accounts?connect=1" className="ml-1 font-medium text-brand hover:text-brand-deep">
            去连接账号
          </Link>
        </p>
      )}
    </Group>
  )
}
