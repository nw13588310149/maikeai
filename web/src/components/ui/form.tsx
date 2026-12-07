import * as RSelect from '@radix-ui/react-select'
import { Check, ChevronDown, Eye, EyeOff, X } from 'lucide-react'
import {
  forwardRef,
  useId,
  useRef,
  useState,
  type InputHTMLAttributes,
  type KeyboardEvent,
  type ReactNode,
  type TextareaHTMLAttributes,
} from 'react'

import { cn } from '@/lib/cn'

/**
 * 输入框的样子（DESIGN.md 第 5 节）：高 40、12 圆角、mist-3 的边、白底；
 * 聚焦时边变品牌蓝，外面一圈很淡的蓝光；出错时边变红。
 * 手机上字号用 16，免得 iOS 一聚焦就把页面放大。
 */
export const inputClass = cn(
  'h-10 w-full rounded-xl border border-mist-3 bg-white px-3.5 text-[16px] text-navy sm:text-[14px]',
  'placeholder:text-navy-3 transition-[border-color,box-shadow] duration-150',
  'focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/12',
  'aria-[invalid=true]:border-danger aria-[invalid=true]:focus:border-danger aria-[invalid=true]:focus:ring-danger/12',
  'disabled:cursor-not-allowed disabled:border-mist-2 disabled:bg-ground disabled:text-navy-3',
)

export interface FieldProps {
  label?: ReactNode
  hint?: ReactNode
  error?: string | null
  required?: boolean
  children: (id: string, describedBy?: string) => ReactNode
  className?: string
  extra?: ReactNode
}

/** 一个表单项：标签在上，输入框在中间，下面一行说明或错误。 */
export function Field({ label, hint, error, required, children, className, extra }: FieldProps) {
  const id = useId()
  const descId = error || hint ? `${id}-desc` : undefined
  return (
    <div className={cn('space-y-1.5', className)}>
      {label && (
        <div className="flex items-center justify-between gap-3">
          <label htmlFor={id} className="text-[13px] font-medium leading-5 text-navy">
            {label}
            {required && <span className="ml-0.5 text-danger" aria-hidden>*</span>}
          </label>
          {extra && <div className="shrink-0 text-[12px] leading-5 text-navy-3">{extra}</div>}
        </div>
      )}
      {children(id, descId)}
      {error ? (
        <p id={descId} role="alert" className="text-[12px] leading-[18px] text-danger-deep">{error}</p>
      ) : hint ? (
        <p id={descId} className="text-[12px] leading-[18px] text-navy-3">{hint}</p>
      ) : null}
    </div>
  )
}

const iconSlot =
  'pointer-events-none absolute left-3.5 top-0 flex h-10 w-4 items-center justify-center text-navy-3 transition-colors peer-focus:text-brand peer-aria-[invalid=true]:text-danger'

export const Input = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean; icon?: ReactNode; wrapperClassName?: string }
>(function Input({ className, invalid, icon, wrapperClassName, ...rest }, ref) {
  if (!icon) {
    return <input ref={ref} aria-invalid={invalid || undefined} className={cn(inputClass, className)} {...rest} />
  }
  return (
    <div className={cn('relative', wrapperClassName)}>
      <input ref={ref} aria-invalid={invalid || undefined} className={cn(inputClass, 'peer pl-10', className)} {...rest} />
      <span className={iconSlot} aria-hidden>{icon}</span>
    </div>
  )
})

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement> & { invalid?: boolean }>(
  function Textarea({ className, invalid, ...rest }, ref) {
    return (
      <textarea
        ref={ref}
        aria-invalid={invalid || undefined}
        className={cn(inputClass, 'block h-auto min-h-[96px] py-2.5 leading-[22px]', className)}
        {...rest}
      />
    )
  },
)

export const PasswordInput = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean; icon?: ReactNode }
>(function PasswordInput({ className, invalid, icon, ...rest }, ref) {
  const [show, setShow] = useState(false)
  return (
    <div className="relative">
      <input
        ref={ref}
        type={show ? 'text' : 'password'}
        aria-invalid={invalid || undefined}
        className={cn(inputClass, icon && 'peer pl-10', 'pr-11', className)}
        {...rest}
      />
      {icon && <span className={iconSlot} aria-hidden>{icon}</span>}
      <button
        type="button"
        onClick={() => setShow((v) => !v)}
        aria-label={show ? '隐藏密码' : '显示密码'}
        aria-pressed={show}
        className="hit absolute right-1 top-1 flex h-8 w-8 items-center justify-center rounded-full text-navy-3 transition-colors hover:bg-ground-2 hover:text-navy cursor-pointer"
      >
        {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
      </button>
    </div>
  )
})

/** 勾选框：没勾是白底 mist-3 的边，勾上是品牌蓝实底加白色对勾。整行（含文字）都能点，行高够 44。 */
export function Checkbox({
  checked,
  onChange,
  children,
  id,
  invalid,
  disabled,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  children?: ReactNode
  id?: string
  invalid?: boolean
  disabled?: boolean
}) {
  const auto = useId()
  const cid = id || auto
  return (
    <label
      htmlFor={cid}
      className={cn(
        'flex min-h-[44px] cursor-pointer items-start gap-2.5 py-[11px] text-[14px] leading-[22px] text-navy',
        disabled && 'cursor-not-allowed opacity-60',
      )}
    >
      <span className="relative mt-0.5 flex h-[18px] w-[18px] shrink-0">
        <input
          id={cid}
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
          aria-invalid={invalid || undefined}
          className={cn(
            'peer h-[18px] w-[18px] cursor-pointer appearance-none rounded-md border border-mist-3 bg-white transition-colors',
            'checked:border-brand checked:bg-brand hover:border-brand',
            'aria-[invalid=true]:border-danger disabled:cursor-not-allowed disabled:hover:border-mist-3',
          )}
        />
        <Check
          className="pointer-events-none absolute inset-0 m-auto h-3 w-3 text-white opacity-0 peer-checked:opacity-100"
          strokeWidth={3.5}
          aria-hidden
        />
      </span>
      {children && <span className="min-w-0">{children}</span>}
    </label>
  )
}

const EMPTY = '\u0000empty'
const toItem = (v: string | number) => (String(v) === '' ? EMPTY : String(v))

/** 下拉选择。触发器和输入框一个样子；面板是白底浮层，选中的那项是浅蓝底。 */
export function NativeSelect({
  value,
  onChange,
  options,
  className,
  id,
  disabled,
  placeholder = '请选择',
  ...rest
}: {
  value: string | number
  onChange: (v: string) => void
  options: { value: string | number; label: string; disabled?: boolean }[]
  className?: string
  id?: string
  disabled?: boolean
  placeholder?: string
  'aria-label'?: string
}) {
  const current = options.find((o) => String(o.value) === String(value))
  return (
    <RSelect.Root value={toItem(value)} onValueChange={(v) => onChange(v === EMPTY ? '' : v)} disabled={disabled}>
      <RSelect.Trigger
        id={id}
        aria-label={rest['aria-label']}
        className={cn(
          inputClass,
          'group flex items-center gap-2 pr-3 text-left cursor-pointer',
          'data-[state=open]:border-brand data-[state=open]:ring-4 data-[state=open]:ring-brand/12',
          className,
        )}
      >
        <span className="min-w-0 flex-1 truncate">
          <span className={cn(!current && 'text-navy-3')}>
            <RSelect.Value placeholder={placeholder}>{current?.label ?? placeholder}</RSelect.Value>
          </span>
        </span>
        <RSelect.Icon asChild>
          <ChevronDown
            className="h-4 w-4 shrink-0 text-navy-3 transition-transform duration-150 group-data-[state=open]:rotate-180 group-data-[state=open]:text-brand"
            aria-hidden
          />
        </RSelect.Icon>
      </RSelect.Trigger>
      <RSelect.Portal>
        <RSelect.Content
          position="popper"
          sideOffset={6}
          collisionPadding={8}
          className="z-modal max-h-[min(320px,var(--radix-select-content-available-height))] min-w-[var(--radix-select-trigger-width)] max-w-[calc(100vw-16px)] overflow-hidden rounded-2xl bg-white shadow-pop animate-fade-in"
        >
          <RSelect.Viewport className="p-1.5">
            {options.map((o) => (
              <RSelect.Item
                key={String(o.value)}
                value={toItem(o.value)}
                disabled={o.disabled}
                className={cn(
                  'relative flex min-h-[44px] cursor-pointer select-none items-center rounded-xl py-2 pl-3 pr-9 text-[14px] leading-5 text-navy outline-none sm:min-h-[36px] sm:py-1.5',
                  'data-[highlighted]:bg-ground',
                  'data-[state=checked]:bg-brand-tint data-[state=checked]:font-semibold data-[state=checked]:text-brand-deep',
                  'data-[state=checked]:data-[highlighted]:bg-brand-tint',
                  'data-[disabled]:pointer-events-none data-[disabled]:text-navy-3 data-[disabled]:opacity-60',
                )}
              >
                <RSelect.ItemText>{o.label}</RSelect.ItemText>
                <RSelect.ItemIndicator className="absolute right-3 flex items-center text-brand">
                  <Check className="h-4 w-4" strokeWidth={2.5} aria-hidden />
                </RSelect.ItemIndicator>
              </RSelect.Item>
            ))}
          </RSelect.Viewport>
        </RSelect.Content>
      </RSelect.Portal>
    </RSelect.Root>
  )
}

/** 标签输入框：回车、逗号或点击添加按钮加入标签，支持上限与单标签长度限制 */
export function TagInput({
  values,
  onChange,
  placeholder = '输入后按回车添加',
  maxItems = 30,
  maxLength = 30,
  id,
}: {
  values: string[]
  onChange: (next: string[]) => void
  placeholder?: string
  maxItems?: number
  maxLength?: number
  id?: string
}) {
  const [draft, setDraft] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)

  const add = (raw: string) => {
    const parts = raw
      .split(/[,，\n]/)
      .map((s) => s.trim().slice(0, maxLength))
      .filter(Boolean)
    if (!parts.length) return
    const next = [...values]
    for (const p of parts) {
      if (next.length >= maxItems) break
      if (!next.includes(p)) next.push(p)
    }
    onChange(next)
    setDraft('')
  }

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === '，') {
      e.preventDefault()
      add(draft)
    } else if (e.key === 'Backspace' && !draft && values.length > 0) {
      onChange(values.slice(0, -1))
    }
  }

  const full = values.length >= maxItems

  return (
    <div
      // 点到框里的空白处也算点到输入框
      onMouseDown={(e) => {
        if (e.target instanceof HTMLElement && !e.target.closest('input,button')) {
          e.preventDefault()
          inputRef.current?.focus()
        }
      }}
      className="min-h-10 cursor-text rounded-xl border border-mist-3 bg-white p-[5px] transition-[border-color,box-shadow] duration-150 focus-within:border-brand focus-within:ring-4 focus-within:ring-brand/12"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        {values.map((v) => (
          <span
            key={v}
            className="inline-flex h-7 max-w-full items-center rounded-full bg-brand-tint pl-3 text-[13px] font-medium leading-5 text-brand-deep"
          >
            <span className="min-w-0 truncate">{v}</span>
            <button
              type="button"
              aria-label={`移除 ${v}`}
              onClick={() => onChange(values.filter((x) => x !== v))}
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-brand-deep opacity-70 transition-opacity hover:opacity-100 cursor-pointer"
            >
              <X className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden />
            </button>
          </span>
        ))}
        <input
          ref={inputRef}
          id={id}
          value={draft}
          disabled={full}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          onBlur={() => { if (draft.trim()) add(draft) }}
          placeholder={full ? `最多 ${maxItems} 项` : placeholder}
          className="h-7 min-w-[120px] flex-1 bg-transparent px-2 text-[16px] text-navy placeholder:text-navy-3 focus:outline-none disabled:cursor-not-allowed sm:text-[14px]"
        />
      </div>
    </div>
  )
}
