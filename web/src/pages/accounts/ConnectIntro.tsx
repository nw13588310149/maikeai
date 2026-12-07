/**
 * 一个账号都没有时的空状态：直接摆出能登录的平台，点哪个就开始登录哪个，不用再找按钮。
 * 「账号」和「脉客助手」两个页签共用。下面三小步说明整个过程，已经做完的打绿勾（比如脉客助手已经装好）。
 */
import { ArrowRight, Check, ShieldCheck } from 'lucide-react'

import { cn } from '@/lib/cn'
import type { PlatformInfo } from '@/lib/types'

import { PlatformMark } from './bits'

/** 选平台的大卡片：整张都能点。空状态和接入向导第一步共用。 */
export function PlatformCard({ platform, count = 0, onPick, className }: { platform: PlatformInfo; count?: number; onPick: () => void; className?: string }) {
  return (
    <button
      type="button"
      onClick={onPick}
      className={cn(
        'pressable group flex w-full cursor-pointer items-start gap-3.5 rounded-2xl bg-white p-4 text-left ring-1 ring-inset ring-mist-2 hover:ring-2 hover:ring-brand',
        className,
      )}
    >
      <PlatformMark code={platform.code} />
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5 text-[16px] font-bold leading-6 text-navy">
          登录{platform.name}
          <ArrowRight className="h-4 w-4 text-navy-3 transition-transform group-hover:translate-x-0.5 group-hover:text-brand" aria-hidden />
        </span>
        <span className="mt-0.5 block text-[13px] leading-5 text-navy-2">扫码登录，登录在你自己的电脑上完成</span>
        {count > 0 && (
          <span className="mt-1 block text-[12px] leading-[18px] text-navy-3">
            已经接了 {count} 个{platform.name}账号
          </span>
        )}
      </span>
    </button>
  )
}

export function ConnectIntro({
  platforms,
  runnerOnline,
  onStart,
  className,
}: {
  platforms: PlatformInfo[]
  /** 已经有在线的脉客助手：第二小步打绿勾 */
  runnerOnline: boolean
  onStart: (platform?: string) => void
  className?: string
}) {
  const open = platforms.filter((p) => p.enabled)
  const soon = platforms.filter((p) => !p.enabled)
  const steps = [
    { title: '选平台', note: '点上面要登录的平台。', done: false },
    { title: '在电脑上装脉客助手', note: runnerOnline ? '已经装好，并且在线。' : '一个小程序，装在店里平时开着的 Windows 或 Mac 上。', done: runnerOnline },
    { title: '用手机扫码', note: '二维码直接显示在这个页面上。', done: false },
  ]

  return (
    <section className={cn('card p-5 lg:p-8', className)} aria-labelledby="connect-intro-title">
      <h2 id="connect-intro-title" className="sky-display text-[22px] leading-8 text-navy lg:text-[26px] lg:leading-9">
        先登录一个平台账号
      </h2>
      <p className="mt-2 max-w-[40em] text-[14px] leading-[22px] text-navy-2">
        接上账号，AI 才能替你把内容发出去、回评论区的留言。它能用账号做什么由你一项一项授权，做过的每件事都有记录。
      </p>

      <div className="mt-5 grid max-w-[720px] gap-3 sm:grid-cols-2">
        {open.map((p) => (
          <PlatformCard key={p.code} platform={p} onPick={() => onStart(p.code)} />
        ))}
      </div>
      {open.length === 0 && <p className="mt-4 text-[14px] leading-[22px] text-navy-2">现在还没有开放的平台。开放之后这里就能登录。</p>}
      {soon.length > 0 && <p className="mt-3 text-[13px] leading-5 text-navy-3">{soon.map((p) => p.name).join('、')}即将支持。</p>}

      <ol className="mt-6 grid gap-3 border-t border-mist pt-5 md:grid-cols-3">
        {steps.map((s, i) => (
          <li key={s.title} className="flex gap-3">
            {s.done ? (
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-ok-tint text-ok">
                <Check className="h-3.5 w-3.5" strokeWidth={3} aria-label="已完成" />
              </span>
            ) : (
              <span className="sky-num flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-tint text-[14px] text-brand-ink" aria-hidden>
                {i + 1}
              </span>
            )}
            <div className="min-w-0">
              <div className="text-[14px] font-semibold leading-[22px] text-navy">{s.title}</div>
              <p className="mt-0.5 text-[13px] leading-5 text-navy-2">{s.note}</p>
            </div>
          </li>
        ))}
      </ol>

      <p className="mt-5 flex items-start gap-2 text-[13px] leading-5 text-navy-2">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-brand" aria-hidden />
        <span>登录在你自己的电脑上完成，登录状态只存在那台电脑上。脉客星球不保存你的密码，也不需要你把密码告诉任何人。</span>
      </p>
    </section>
  )
}
