/**
 * 官网（晴空蓝方案）首屏的对话：消息列表、输入框、品牌定位卡。
 * 数据和行为都来自 useGuestChat，这里只管长相。
 */

import { ArrowRight, ArrowUp, Check, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import { dayParts } from '@/lib/calendar'
import type { ChatController } from '@/lib/chat'
import { cn } from '@/lib/cn'
import { PLATFORM_NAMES } from '@/lib/labels'
import type { BrandCard, Profile, StreamStep } from '@/lib/studio'

import { SkyMark } from './ui'

function Steps({ steps }: { steps: StreamStep[] }) {
  if (!steps.length) return null
  return (
    <ol className="space-y-1.5">
      {steps.map((s) => (
        <li key={s.key} className="flex items-center gap-2.5 text-[14px] leading-6">
          {s.state === 'done' ? (
            <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-brand text-white">
              <Check className="h-3 w-3" strokeWidth={3} aria-hidden />
            </span>
          ) : s.state === 'failed' ? (
            <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full bg-[#d92d20] text-white">
              <X className="h-3 w-3" strokeWidth={3} aria-hidden />
            </span>
          ) : (
            <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full ring-[1.5px] ring-inset ring-brand">
              <span className="h-1.5 w-1.5 animate-caret-blink rounded-full bg-brand" aria-hidden />
            </span>
          )}
          <span className={cn(s.state === 'running' ? 'font-semibold text-navy' : s.state === 'failed' ? 'text-[#b42318]' : 'text-navy-2')}>
            {s.label}
            {s.state === 'running' && <span className="sr-only">，进行中</span>}
            {s.state === 'failed' && <span>，没完成</span>}
          </span>
        </li>
      ))}
    </ol>
  )
}

function AssistantRow({ children, busy }: { children: ReactNode; busy?: boolean }) {
  return (
    <article className="flex gap-2.5" aria-busy={busy || undefined}>
      <SkyMark size={28} className="mt-[3px]" />
      <div className="min-w-0 flex-1 space-y-2.5">{children}</div>
    </article>
  )
}

const BUBBLE = 'w-fit max-w-[34em] whitespace-pre-wrap break-words rounded-2xl rounded-tl-md bg-brand-wash px-4 py-2.5 text-[15px] leading-[26px] text-navy'

export function SkyMessages({ chat, className }: { chat: ChatController; className?: string }) {
  const messages = chat.state?.messages ?? []
  const boxRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)

  // 访客往上翻看时不强行拉回底部
  const onScroll = () => {
    const box = boxRef.current
    if (!box) return
    stickRef.current = box.scrollHeight - box.scrollTop - box.clientHeight < 120
  }

  useLayoutEffect(() => {
    const box = boxRef.current
    if (box && stickRef.current) box.scrollTop = box.scrollHeight
  }, [messages.length, chat.streamText, chat.steps, chat.busy, chat.streamError])

  return (
    <div ref={boxRef} onScroll={onScroll} className={cn('min-h-0 overflow-y-auto overscroll-contain', className)}>
      <div className="space-y-4" role="log" aria-live="polite" aria-relevant="additions">
        {messages.map((m) =>
          m.role === 'user' ? (
            <div key={m.id} className="flex justify-end">
              <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-tr-md bg-brand px-4 py-2.5 text-[15px] leading-[26px] text-white">
                {m.text}
              </p>
            </div>
          ) : (
            m.text && (
              <AssistantRow key={m.id}>
                <p className={BUBBLE}>{m.text}</p>
              </AssistantRow>
            )
          ),
        )}

        {chat.busy && (
          <AssistantRow busy>
            {chat.streamText ? (
              <p className={BUBBLE}>
                {chat.streamText}
                <span className="ml-0.5 inline-block h-[1em] w-[2px] translate-y-[2px] animate-caret-blink bg-brand" aria-hidden />
              </p>
            ) : !chat.steps.length ? (
              <p className={cn(BUBBLE, 'text-navy-2')}>正在想</p>
            ) : null}
            <Steps steps={chat.steps} />
          </AssistantRow>
        )}

        {chat.streamError && chat.streamError.code !== 'guest_disabled' && (
          <div role="alert" className="flex items-start gap-3 rounded-xl bg-[#fef3f2] px-4 py-2.5 text-[14px] leading-6 text-[#b42318]">
            <p className="min-w-0 flex-1">{chat.streamError.message}</p>
            <button
              type="button"
              aria-label="关闭提示"
              onClick={chat.dismissError}
              className="hit mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full hover:bg-[#fee4e2] cursor-pointer"
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

export function SkyComposer({
  onSend,
  disabled,
  busy,
  placeholder,
  suggestions,
  cta,
  maxLength = 500,
}: {
  onSend: (text: string) => Promise<boolean>
  disabled?: boolean
  busy?: boolean
  placeholder: string
  suggestions?: string[]
  /** 还没开口时，发送按钮上写的字；开口之后只留箭头 */
  cta?: string
  maxLength?: number
}) {
  const [text, setText] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)

  // 输入框跟着内容长高，最多五行；窗口变宽变窄时重新量一次
  useEffect(() => {
    const fit = () => {
      const el = ref.current
      if (!el) return
      el.style.height = 'auto'
      el.style.height = `${Math.min(el.scrollHeight, 136)}px`
    }
    fit()
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [text, placeholder])

  const submit = async (value: string) => {
    const clean = value.trim()
    if (!clean || disabled || busy) return
    setText('')
    const ok = await onSend(clean.slice(0, maxLength))
    if (!ok) setText(clean)
    ref.current?.focus({ preventScroll: true })
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // 输入法选字时的回车不发送
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void submit(text)
    }
  }

  const canSend = !!text.trim() && !disabled && !busy

  return (
    <div>
      {!!suggestions?.length && !busy && (
        <div className="mb-3 flex flex-wrap gap-2">
          {suggestions.map((s) => (
            <button
              key={s}
              type="button"
              disabled={disabled}
              onClick={() => void submit(s)}
              className="pressable h-9 rounded-full bg-brand-wash px-3.5 text-[14px] font-medium text-brand-ink hover:bg-brand-tint disabled:opacity-50 cursor-pointer"
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <div
        className={cn(
          'flex items-end gap-2 rounded-2xl bg-white p-1.5 pl-4 ring-1 ring-inset ring-mist-2 transition-shadow duration-150',
          'focus-within:ring-2 focus-within:ring-brand',
          disabled && 'bg-brand-wash',
        )}
      >
        <textarea
          ref={ref}
          rows={1}
          value={text}
          disabled={disabled}
          maxLength={maxLength}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          aria-label="输入消息"
          className="min-h-[44px] flex-1 resize-none bg-transparent py-[10px] text-[16px] leading-6 text-navy placeholder:text-navy-3 focus:outline-none disabled:cursor-not-allowed"
        />
        {/* 还没开口时按钮一直是可点的主操作：没写字就把光标放进输入框 */}
        <button
          type="button"
          aria-label={cta ? undefined : '发送'}
          disabled={cta ? disabled || busy : !canSend}
          onClick={() => (text.trim() ? void submit(text) : ref.current?.focus())}
          className={cn(
            'pressable flex h-11 shrink-0 items-center justify-center gap-1.5 rounded-full bg-brand text-[15px] font-semibold text-white hover:bg-brand-deep cursor-pointer',
            'disabled:cursor-not-allowed disabled:bg-brand-tint disabled:text-brand-ink',
            cta ? 'px-5 shadow-cta disabled:shadow-none' : 'w-11',
          )}
        >
          {cta ? (
            <>
              {cta}
              <ArrowRight className="h-[18px] w-[18px]" strokeWidth={2.4} aria-hidden />
            </>
          ) : (
            <ArrowUp className="h-5 w-5" strokeWidth={2.4} aria-hidden />
          )}
        </button>
      </div>
    </div>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-x-5 gap-y-1 border-b border-mist py-4 last:border-b-0 sm:grid-cols-[76px_minmax(0,1fr)]">
      <dt className="text-[13px] font-semibold leading-[26px] text-navy-3">{label}</dt>
      <dd className="min-w-0 text-[15px] leading-[26px] text-navy">{children}</dd>
    </div>
  )
}

/** 品牌定位卡：访谈问完后升起来，是全页唯一的入场动作。 */
export function SkyBrandCard({
  profile,
  card,
  footer,
}: {
  profile: Pick<Profile, 'brand_name' | 'industry' | 'platforms' | 'region'>
  card: BrandCard
  footer?: ReactNode
}) {
  const today = dayParts()
  const title = profile.brand_name || profile.industry || '我的品牌'
  return (
    <section aria-label="品牌定位卡" className="animate-sky-rise overflow-hidden rounded-2xl bg-white shadow-float-lg">
      <div className="bg-brand px-6 pb-6 pt-7 text-white sm:px-8">
        <h2 className="sky-display break-words text-[30px] leading-[1.16] sm:text-[38px]">{title}</h2>
        {card.tagline && <p className="mt-2 text-[17px] font-medium leading-7">{card.tagline}</p>}
        <p className="mt-4 flex items-center gap-2 text-[13px] leading-5">
          <span className="rounded-full bg-white px-2.5 font-semibold leading-[22px] text-brand-ink">品牌定位卡</span>
          <span className="sky-num font-medium">
            {today.year}.{String(today.month).padStart(2, '0')}.{String(today.day).padStart(2, '0')}
          </span>
        </p>
      </div>
      <dl className="px-6 py-1 sm:px-8">
        {card.positioning && <Row label="定位">{card.positioning}</Row>}
        {!!card.audience_portrait?.length && (
          <Row label="卖给谁">
            <ul className="space-y-1">
              {card.audience_portrait.map((line, i) => (
                <li key={i} className="flex gap-2.5">
                  <span className="mt-[11px] h-1.5 w-1.5 shrink-0 rounded-full bg-brand" aria-hidden />
                  <span>{line}</span>
                </li>
              ))}
            </ul>
          </Row>
        )}
        {!!card.pillars?.length && (
          <Row label="内容方向">
            <ul className="space-y-3">
              {card.pillars.map((p) => (
                <li key={p.name}>
                  <div className="font-semibold">{p.name}</div>
                  {p.why && <div className="text-navy-2">{p.why}</div>}
                  {!!p.examples?.length && <div className="text-[13px] leading-6 text-navy-2">比如：{p.examples.join('；')}</div>}
                </li>
              ))}
            </ul>
          </Row>
        )}
        {!!card.tone_words?.length && (
          <Row label="语气">
            <span className="flex flex-wrap gap-1.5">
              {card.tone_words.map((w) => (
                <span key={w} className="rounded-full bg-brand-wash px-3 text-[14px] font-medium leading-7 text-brand-ink">
                  {w}
                </span>
              ))}
            </span>
          </Row>
        )}
        {!!card.hooks?.length && (
          <Row label="开场钩子">
            <ul className="space-y-1">
              {card.hooks.map((h, i) => (
                <li key={i}>「{h}」</li>
              ))}
            </ul>
          </Row>
        )}
        {!!profile.platforms?.length && (
          <Row label="主阵地">
            {profile.platforms.map((p) => PLATFORM_NAMES[p] || p).join('、')}
            {profile.region ? ` · ${profile.region}` : ''}
          </Row>
        )}
      </dl>
      {footer && <div className="bg-brand-wash px-6 py-5 sm:px-8">{footer}</div>}
    </section>
  )
}
