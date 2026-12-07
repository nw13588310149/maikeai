/** 邀请卡片（邀请码、邀请链接、二维码、发给好友的话），和一张可以截图转发的分享卡片。 */
import { Check, Copy, Gift, Link2, Send, Share2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { BrandMark } from '@/components/brand/BrandMark'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { Sheet } from '@/components/ui/overlay'
import { QR } from '@/components/ui/qr'
import { useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { copyText } from '@/pages/me/Help'

import { inviteCopies, inviteLink, type InviteCopyId } from './inviteShare'

export interface InviteInfo {
  invite_code: string | null
  /** 通过邀请码注册时，双方各顺延的套餐天数；0 表示关闭赠送 */
  invite_gift_days: number
  direct_users: number
  direct_agents: number
  is_agent: boolean
  can_apply: boolean
}

const canNativeShare = () => typeof navigator !== 'undefined' && typeof navigator.share === 'function'

/** 复制之后，按钮上的字换成「已复制」，两秒后换回来。 */
function useCopied() {
  const [done, setDone] = useState<string | null>(null)
  const timer = useRef<number>()
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const copy = async (key: string, text: string, okText: string) => {
    await copyText(text, okText)
    setDone(key)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setDone(null), 2000)
  }
  return { done, copy }
}

const copyIcon = (done: boolean) => (done ? <Check className="h-4 w-4" aria-hidden /> : <Copy className="h-4 w-4" aria-hidden />)

/**
 * 分享卡片：品牌标志、一句话、邀请码、二维码。蓝底白字，截图就能发给朋友。
 * 赠送天数为 0 时不提赠送。
 */
export function InvitePoster({
  code,
  link,
  giftDays,
  brand = '脉客星球',
  className,
}: {
  code: string
  link: string
  giftDays: number
  brand?: string
  className?: string
}) {
  return (
    <div
      className={cn('relative w-full max-w-[340px] overflow-hidden rounded-[28px] bg-brand p-6 text-white shadow-float-lg', className)}
      style={{
        backgroundImage:
          'radial-gradient(340px 240px at 100% 0%, rgba(255,255,255,0.22) 0%, rgba(255,255,255,0) 72%), linear-gradient(180deg, #1f5eff 0%, #1647d6 100%)',
      }}
    >
      <div className="flex items-center gap-2.5">
        <BrandMark size={32} tone="field" />
        <span className="sky-display text-[20px] leading-none">{brand}</span>
      </div>

      <p className="sky-display mt-7 text-[28px] leading-[1.25]">
        给小商家的
        <br />
        AI 营销团队
      </p>
      <p className="mt-2.5 text-[14px] leading-[22px]">
        策划、创作、发布、获客，四个 AI 岗位替你干活
        <br />
        你来拍板
      </p>

      <div className="mt-6 flex items-center gap-4 rounded-2xl bg-white p-3.5 text-navy">
        <div className="h-[112px] w-[112px] shrink-0">
          <QR value={link} size={112} label="邀请注册二维码" className="rounded-lg border-0 p-0" />
        </div>
        <div className="min-w-0">
          <div className="text-[12px] leading-[18px] text-navy-3">邀请码</div>
          <div className="sky-num mt-1 break-all text-[24px] leading-7 tracking-[0.04em] text-navy">{code}</div>
          <div className="mt-1.5 text-[12px] leading-[18px] text-navy-2">
            扫码注册
            <br />
            邀请码自动填好
          </div>
        </div>
      </div>

      {giftDays > 0 && (
        <p className="mt-4 flex items-start gap-2 text-[13px] leading-5">
          <Gift className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          <span>用这个邀请码注册，你我的套餐各顺延 {giftDays} 天</span>
        </p>
      )}
    </div>
  )
}

export function Invite({ s, origin, onShowRules }: { s: InviteInfo; origin?: string; onShowRules?: () => void }) {
  const { data: site } = useSite()
  const [posterOpen, setPosterOpen] = useState(false)
  const [style, setStyle] = useState<InviteCopyId>('gift')
  const { done, copy } = useCopied()

  if (!s.invite_code) return null
  const code = s.invite_code
  const gift = s.invite_gift_days
  const brand = site?.brand?.name || '脉客星球'
  const link = inviteLink(code, origin)
  const copies = inviteCopies({ link, code, giftDays: gift, brand })
  const text = (copies.find((c) => c.id === style) ?? copies[0]).text

  const send = async () => {
    try {
      await navigator.share({ text })
    } catch (e) {
      if ((e as Error).name !== 'AbortError') void copy('text', text, '这段话已复制')
    }
  }

  const rulesLink = onShowRules && (
    <button
      type="button"
      onClick={onShowRules}
      className="hit ml-1 whitespace-nowrap text-[13px] font-medium text-brand hover:text-brand-deep cursor-pointer"
    >
      完整规则
    </button>
  )

  return (
    <section aria-labelledby="invite-title" className="card p-5 lg:p-6">
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_auto] lg:gap-8">
        <div className="min-w-0">
          <h2 id="invite-title" className="text-[16px] font-bold leading-6 text-navy">
            我的邀请码
          </h2>
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2.5">
            <span className="sky-num select-all break-all text-[40px] leading-none tracking-[0.06em] text-navy">{code}</span>
            <Button
              variant="secondary"
              size="sm"
              icon={copyIcon(done === 'code')}
              onClick={() => void copy('code', code, '邀请码已复制')}
            >
              {done === 'code' ? '已复制' : '复制'}
            </Button>
          </div>

          {gift > 0 ? (
            <div className="mt-4 flex items-start gap-3 rounded-xl bg-brand-wash p-3.5">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-tint text-brand">
                <Gift className="h-[18px] w-[18px]" aria-hidden />
              </span>
              <p className="min-w-0 self-center text-[14px] leading-[22px] text-navy">
                好友注册时填这个邀请码，你和好友的套餐各顺延 <span className="sky-num text-brand-deep">{gift}</span> 天。邀请几位，
                <span className="whitespace-nowrap">就顺延几次。</span>
                {rulesLink}
              </p>
            </div>
          ) : (
            <p className="mt-4 max-w-[40em] text-[14px] leading-[22px] text-navy-2">
              好友注册时填这个邀请码，或者直接点你的链接注册，就会记在你的邀请记录里。
              {rulesLink}
            </p>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-2.5">
            <div className="flex h-10 min-w-0 flex-1 basis-[168px] items-center gap-2 rounded-xl bg-ground px-3.5">
              <Link2 className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
              <span className="min-w-0 flex-1 truncate text-[13px] text-navy-2" title={link}>
                {link}
              </span>
            </div>
            <Button icon={copyIcon(done === 'link')} onClick={() => void copy('link', link, '邀请链接已复制')}>
              {done === 'link' ? '已复制' : '复制链接'}
            </Button>
          </div>
        </div>

        {/* 二维码：电脑上放在右边，手机上横着排一行 */}
        <div className="flex items-center gap-4 rounded-xl bg-ground p-4 lg:w-[200px] lg:flex-col lg:gap-3 lg:text-center">
          <div className="h-[104px] w-[104px] shrink-0 lg:h-[140px] lg:w-[140px]">
            <QR value={link} size={140} label="邀请注册二维码" className="!h-full !w-full rounded-xl border-0 p-1.5" />
          </div>
          <div className="min-w-0">
            <p className="text-[13px] leading-5 text-navy-2">手机扫码，直接注册</p>
            <Button
              variant="outline"
              size="sm"
              className="mt-2.5"
              icon={<Share2 className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => setPosterOpen(true)}
            >
              分享卡片
            </Button>
          </div>
        </div>
      </div>

      {/* 发给好友的话：三种说法，复制了直接粘到聊天里 */}
      <div className="mt-5 border-t border-mist pt-5">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2.5">
          <h3 className="text-[14px] font-semibold leading-6 text-navy">发给好友的话</h3>
          <Segmented<InviteCopyId> value={style} onChange={setStyle} options={copies.map((c) => ({ value: c.id, label: c.name }))} />
        </div>
        <p className="mt-3 whitespace-pre-line rounded-xl bg-ground p-4 text-[14px] leading-[22px] text-navy [overflow-wrap:anywhere]">{text}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="outline" size="sm" icon={copyIcon(done === 'text')} onClick={() => void copy('text', text, '这段话已复制')}>
            {done === 'text' ? '已复制' : '复制这段话'}
          </Button>
          {canNativeShare() && (
            <Button variant="outline" size="sm" icon={<Send className="h-3.5 w-3.5" aria-hidden />} onClick={() => void send()}>
              分享给好友
            </Button>
          )}
        </div>
      </div>

      <Sheet
        open={posterOpen}
        onOpenChange={setPosterOpen}
        title="分享卡片"
        description="截图发给朋友，或者让对方当面扫码。"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setPosterOpen(false)}>
              关闭
            </Button>
            <Button icon={copyIcon(done === 'poster')} onClick={() => void copy('poster', link, '邀请链接已复制')}>
              {done === 'poster' ? '已复制' : '复制邀请链接'}
            </Button>
          </div>
        }
      >
        <div className="flex justify-center py-2">
          <InvitePoster code={code} link={link} giftDays={gift} brand={brand} />
        </div>
      </Sheet>
    </section>
  )
}
