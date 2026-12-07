/**
 * 官网首页 · 晴空蓝方案（按用户给的参考图做的新版，待确认风格）。
 * 首屏左边是当场能用的对话：访谈问完，对话卡换成访客自己的品牌定位卡。
 * 右边手机里是所选行业的一条示例成品。旧的「手撕日历」版在 /welcome/calendar。
 */

import { ArrowUp, Check, Plus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { useAuth, useSite } from '@/lib/auth'
import { useGuestChat, type ChatController } from '@/lib/chat'
import { cn } from '@/lib/cn'
import { yuan } from '@/lib/format'
import { usePlans } from '@/lib/queries'

import { INDUSTRIES } from './samples'
import { DaySection, HeroStage, IndustryStrip, StartSection, TeamSection } from './Sections'
import { SkyBrandCard, SkyComposer, SkyMessages } from './SkyChat'
import { SkyMark, skyBtn } from './ui'

const QUICK_REPLIES = ['我开咖啡店', '我做美甲美睫', '我开服装店', '我做健身私教', '我做家政保洁']

const PROMISES = ['几句话搞定定位', '自动产出内容', '在抖音和小红书获客']

const FAQ: { q: string; a: string }[] = [
  {
    q: '要一直开着电脑吗？',
    a: '策划和制作内容在云端完成，不占你的电脑。发布和回复评论靠装在你电脑上的「脉客助手」来做，到点时电脑开着、脉客助手在线才发得出去。',
  },
  {
    q: '我的平台账号安全吗？',
    a: '你在自己电脑弹出的浏览器里扫码登录，登录状态只存在这台电脑上，我们拿不到密码。每个账号能让 AI 做哪些事、每天做几次，由你一项一项打开，做过的每件事都有记录。但要说清楚：自动发布和自动回复属于第三方工具行为，平台可能限流或限制账号，这个风险需要你知情并自己判断。',
  },
  {
    q: 'AI 做出来的内容会不会很假？',
    a: '每条内容默认先给你看，哪里不对说一句就改。你传上来的真实照片和视频会优先用上。AI 生成的画面在发布时会按平台要求打上声明。',
  },
  {
    q: '现在支持哪些平台？',
    a: '小红书和抖音。',
  },
  {
    q: '试用结束会怎样？',
    a: '团队停工，排好的内容不会再发。你的定位、内容和素材都保留着，续上就接着干。试用不需要付款，也不会自动扣费。',
  },
]

const NAV = [
  { href: '#product', label: '产品' },
  { href: '#team', label: '团队' },
  { href: '#samples', label: '行业示例' },
  { href: '#pricing', label: '价格' },
]

/** 标题里那道蓝色笔触：左粗右细的一笔。 */
function Swoosh() {
  return (
    <svg
      aria-hidden
      viewBox="0 0 300 18"
      preserveAspectRatio="none"
      className="pointer-events-none absolute -bottom-[0.15em] left-0 h-[0.2em] w-full"
    >
      <path d="M2 12C70 4 180 1 298 5v2.5C190 5.5 90 9 4 17c-2 .2-3.4-4.4-2-5Z" fill="currentColor" />
    </svg>
  )
}

function Header({ brand, authed, cta }: { brand: string; authed: boolean; cta: string }) {
  const [scrolled, setScrolled] = useState(false)
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  return (
    <header
      className={cn(
        'sticky top-0 z-sticky h-[68px] border-b transition-colors duration-200',
        scrolled ? 'border-mist bg-white' : 'border-transparent bg-transparent',
      )}
    >
      <div className="mx-auto flex h-full max-w-[1240px] items-center gap-6 px-5 sm:px-8">
        <Link to="/" className="flex items-center gap-2.5 rounded-lg">
          <SkyMark size={30} />
          <span className="sky-display text-[21px] leading-none text-navy">{brand}</span>
        </Link>
        <nav className="ml-4 hidden items-center gap-1 md:flex" aria-label="页面导航">
          {NAV.map((n) => (
            <a key={n.href} href={n.href} className="inline-flex h-10 items-center rounded-full px-3.5 text-[15px] font-medium text-navy-2 hover:text-brand">
              {n.label}
            </a>
          ))}
          <Link to="/help" className="inline-flex h-10 items-center rounded-full px-3.5 text-[15px] font-medium text-navy-2 hover:text-brand">
            帮助
          </Link>
        </nav>
        <div className="ml-auto flex items-center gap-2">
          {authed ? (
            <Link to="/" className={skyBtn('primary', 'md')}>
              进入工作台
            </Link>
          ) : (
            <>
              <Link to="/login" className={skyBtn('ghost', 'md', 'px-4')}>
                登录
              </Link>
              <Link to="/register" className={skyBtn('primary', 'md')}>
                {cta}
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  )
}

/** 首屏左侧：标题、对话卡；访谈问完后对话卡换成品牌定位卡。 */
function HeroTalk({ chat, trialDays }: { chat: ChatController; trialDays: number }) {
  const messages = chat.state?.messages ?? []
  const started = messages.some((m) => m.role === 'user') || chat.busy
  const profile = chat.state?.profile
  const cardReady = !!profile?.card && chat.state?.phase !== 'interview' && !chat.busy
  const compact = started || cardReady
  const guestDisabled = chat.streamError?.code === 'guest_disabled'
  const guestLimited = chat.streamError?.code === 'guest_limit'

  return (
    <div className="min-w-0">
      <h1
        className={cn(
          'sky-display text-navy transition-[font-size,line-height] duration-300 ease-out',
          compact ? 'text-[26px] leading-[1.3] sm:text-[32px]' : 'text-[clamp(40px,5.6vw,76px)] leading-[1.12]',
        )}
      >
        {cardReady ? (
          '定位有了，团队可以开工了'
        ) : (
          <>
            给小商家的{compact ? ' ' : <br />}
            <span className="relative inline-block whitespace-nowrap text-brand">
              AI 营销团队
              <Swoosh />
            </span>
          </>
        )}
      </h1>

      <div
        aria-hidden={compact}
        className={cn('grid transition-[grid-template-rows,opacity] duration-300 ease-out', compact ? 'grid-rows-[0fr] opacity-0' : 'grid-rows-[1fr] opacity-100')}
      >
        <div className="overflow-hidden">
          <p className="pt-6 text-[17px] leading-8 text-navy-2 sm:text-[18px]">
            选题、写文案、做图、剪视频、发布、找客户，一支团队替你做完。
            <span className="block font-semibold text-navy">你只管拍板。</span>
          </p>
        </div>
      </div>

      {cardReady && profile?.card ? (
        <div className="mt-6">
          <SkyBrandCard
            profile={profile}
            card={profile.card}
            footer={
              <div>
                <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
                  <Link to="/register" className={skyBtn('primary', 'lg')}>
                    注册，让团队开工
                  </Link>
                  <Link to="/login" className="text-[14px] font-medium text-navy underline">
                    已有账号，登录
                  </Link>
                </div>
                <p className="mt-3 text-[14px] leading-6 text-navy-2">
                  注册后马上送你本周的选题和 3 条可以直接发的图文。
                  {trialDays > 0 && `试用 ${trialDays} 天，不用付款。`}
                </p>
              </div>
            }
          />
          {chat.reset && (
            <button type="button" onClick={chat.reset} className="mt-4 rounded text-[14px] text-navy-2 underline hover:text-brand cursor-pointer">
              说得不准？重新聊一次
            </button>
          )}
        </div>
      ) : (
        <>
          <div id="sky-chat" className="mt-7 rounded-2xl bg-white shadow-float-lg">
            <SkyMessages chat={chat} className={cn('px-4 pt-4 sm:px-5 sm:pt-5', started && 'h-[min(46vh,420px)]')} />
            <div className="p-3 pt-4 sm:p-4 sm:pt-4">
              {guestDisabled ? (
                <div className="rounded-xl bg-brand-wash px-4 py-3.5">
                  <p className="text-[15px] leading-6 text-navy">访谈暂时只对注册用户开放。</p>
                  <Link to="/register" className={skyBtn('primary', 'md', 'mt-3')}>
                    注册后开始
                  </Link>
                </div>
              ) : (
                <SkyComposer
                  onSend={chat.send}
                  busy={chat.busy}
                  disabled={chat.loading}
                  suggestions={started ? undefined : QUICK_REPLIES}
                  placeholder={started ? '接着说' : '比如：我在小区门口开花店'}
                  cta={started ? undefined : '开始聊'}
                />
              )}
              {guestLimited && (
                <Link to="/register" className={skyBtn('outline', 'md', 'mt-3')}>
                  注册继续聊
                </Link>
              )}
            </div>
          </div>
          <p className="mt-4 text-[14px] leading-6 text-navy-2">不用注册就能聊。聊完你会拿到一张自己的品牌定位卡。</p>
        </>
      )}

      <div
        aria-hidden={compact}
        className={cn('grid transition-[grid-template-rows,opacity] duration-300 ease-out', compact ? 'grid-rows-[0fr] opacity-0' : 'grid-rows-[1fr] opacity-100')}
      >
        <ul className="flex flex-wrap gap-x-7 gap-y-2 overflow-hidden">
          {PROMISES.map((p) => (
            <li key={p} className="flex items-center gap-2 pt-4 text-[15px] font-medium leading-6 text-navy">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-brand text-white">
                <Check className="h-3 w-3" strokeWidth={3.2} aria-hidden />
              </span>
              {p}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

function Pricing({ trialDays, authed }: { trialDays: number; authed: boolean }) {
  const { data: plans } = usePlans()
  if (!plans?.length) return null
  // 周期最短的一组（通常是按月）做成卡片；更长周期的排成下面的紧凑列表
  const baseDays = Math.min(...plans.map((p) => p.days))
  const main = plans.filter((p) => p.days === baseDays)
  const longer = plans.filter((p) => p.days !== baseDays)
  const to = authed ? '/plan' : '/register'
  const ctaLabel = authed ? '去开通' : trialDays > 0 ? '先免费试用' : '先注册'
  return (
    <section id="pricing" aria-labelledby="pricing-title" className="scroll-mt-24">
      <h2 id="pricing-title" className="sky-display text-[30px] leading-[1.2] text-navy sm:text-[40px]">
        价格
      </h2>
      <p className="mt-4 max-w-[40em] text-[16px] leading-7 text-navy-2">
        {trialDays > 0 ? `注册先试用 ${trialDays} 天，不用付款。` : ''}觉得团队干得不错，再选一个套餐接着用。
      </p>
      <ul className="mt-9 grid grid-cols-[repeat(auto-fit,minmax(260px,1fr))] gap-5">
        {main.map((p) => {
          const hot = !!p.badge
          const facts = [`每月 AI 额度 ${p.ai_units.toLocaleString('zh-CN')}`, '平台账号不限数量', ...(p.features ?? []).filter((f) => !/\d+\s*个(平台)?账号/.test(f))]
          return (
            <li key={p.id} className={cn('flex flex-col rounded-2xl bg-white p-6 ring-inset', hot ? 'ring-2 ring-brand' : 'ring-1 ring-mist-2')}>
              <div className="flex items-center gap-2.5">
                <h3 className="text-[19px] font-bold leading-7 text-navy">{p.name}</h3>
                {p.badge && <span className="rounded-full bg-brand px-2.5 text-[12px] font-semibold leading-[22px] text-white">{p.badge}</span>}
              </div>
              <div className="text-[14px] leading-6 text-navy-2">{p.days} 天</div>
              <div className="mt-5 flex items-baseline gap-1 text-navy">
                <span className="text-[17px] font-semibold">¥</span>
                <span className="sky-num text-[46px] leading-none">{yuan(p.price_cents)}</span>
                {!!p.original_cents && p.original_cents > p.price_cents && (
                  <span className="sky-num ml-2 text-[15px] font-medium text-navy-3 line-through">¥{yuan(p.original_cents)}</span>
                )}
              </div>
              <div className="mt-1.5 min-h-6 text-[14px] leading-6 text-navy-2">{p.per_day_cents > 0 && `合每天 ¥${yuan(p.per_day_cents)}`}</div>
              {p.description && <p className="mt-4 text-[15px] leading-7 text-navy">{p.description}</p>}
              <ul className="mb-6 mt-4 space-y-2">
                {facts.map((f) => (
                  <li key={f} className="flex gap-2.5 text-[14px] leading-6 text-navy-2">
                    <Check className="mt-1 h-4 w-4 shrink-0 text-brand" strokeWidth={2.6} aria-hidden />
                    {f}
                  </li>
                ))}
              </ul>
              <Link to={to} className={skyBtn(hot ? 'primary' : 'outline', 'lg', 'mt-auto w-full')}>
                {ctaLabel}
              </Link>
            </li>
          )
        })}
      </ul>

      {!!longer.length && (
        <div className="mt-5 rounded-2xl bg-brand-wash px-5 py-2 sm:px-6">
          <ul>
            {longer.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-mist py-4 last:border-b-0">
                <div className="min-w-[9em] flex-1">
                  <div className="flex items-center gap-2.5">
                    <h3 className="text-[17px] font-bold leading-7 text-navy">{p.name}</h3>
                    {p.badge && <span className="rounded-full bg-brand px-2.5 text-[12px] font-semibold leading-[22px] text-white">{p.badge}</span>}
                  </div>
                  <div className="text-[14px] leading-6 text-navy-2">
                    {p.days} 天{p.description ? ` · ${p.description}` : ''}
                  </div>
                </div>
                <div className="text-navy sm:text-right">
                  <div className="flex items-baseline gap-1 sm:justify-end">
                    <span className="text-[15px] font-semibold">¥</span>
                    <span className="sky-num text-[30px] leading-none">{yuan(p.price_cents)}</span>
                    {!!p.original_cents && p.original_cents > p.price_cents && (
                      <span className="sky-num ml-1.5 text-[14px] font-medium text-navy-3 line-through">¥{yuan(p.original_cents)}</span>
                    )}
                  </div>
                  {p.per_day_cents > 0 && <div className="mt-1 text-[13px] leading-5 text-navy-2">合每天 ¥{yuan(p.per_day_cents)}</div>}
                </div>
                <Link to={to} className={skyBtn('outline', 'md')}>
                  {ctaLabel}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

export default function SkyLanding() {
  const { user } = useAuth()
  const { data: site } = useSite()
  const brand = site?.brand?.name || '脉客星球'
  const trialDays = site?.register?.trial_days ?? 0
  const chat = useGuestChat()
  const [industry, setIndustry] = useState(INDUSTRIES[0].key)
  const sample = INDUSTRIES.find((i) => i.key === industry) ?? INDUSTRIES[0]

  // 这一页挂着的时候，页面底色和滚动条换成蓝调；离开时还原
  useEffect(() => {
    const root = document.documentElement
    root.classList.add('sky-root')
    return () => root.classList.remove('sky-root')
  }, [])

  // 换行业时，如果手机不在视口里，把它滚进来，不然点了看不到变化
  const stageRef = useRef<HTMLDivElement>(null)
  const pickIndustry = (key: string) => {
    setIndustry(key)
    const el = stageRef.current
    if (!el) return
    const r = el.getBoundingClientRect()
    const visible = Math.min(r.bottom, window.innerHeight) - Math.max(r.top, 68)
    if (visible < Math.min(r.height, window.innerHeight - 68) * 0.6) el.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }

  const backToChat = () => {
    window.scrollTo({ top: 0, behavior: 'smooth' })
    window.setTimeout(() => document.querySelector<HTMLTextAreaElement>('#sky-chat textarea')?.focus({ preventScroll: true }), 500)
  }

  return (
    <div className="sky min-h-screen">
      <Header brand={brand} authed={!!user} cta={trialDays > 0 ? '免费试用' : '注册'} />

      <main>
        <div className="sky-ground -mt-[68px] pt-[68px]">
          <div className="mx-auto grid max-w-[1240px] gap-x-10 gap-y-10 px-5 pb-14 pt-8 sm:px-8 lg:grid-cols-[minmax(0,1fr)_420px] lg:pb-16 lg:pt-10 xl:grid-cols-[minmax(0,1fr)_500px] xl:gap-x-14">
            <div className="order-1 min-w-0 lg:self-center">
              <HeroTalk chat={chat} trialDays={trialDays} />
            </div>
            {/* 左边变高（对话、定位卡）时，手机跟着滚动停在视口里 */}
            <div ref={stageRef} className="order-3 min-w-0 scroll-mt-24 lg:sticky lg:top-[84px] lg:order-2 lg:self-start">
              <HeroStage sample={sample} />
            </div>
            <IndustryStrip className="order-2 min-w-0 lg:order-3 lg:col-span-2" items={INDUSTRIES} current={industry} onPick={pickIndustry} />
          </div>
        </div>

        <div className="mx-auto max-w-[1240px] space-y-24 px-5 pb-24 pt-16 sm:px-8 lg:space-y-36 lg:pb-32 lg:pt-24">
          <TeamSection />
          <DaySection />
          <StartSection />
          <Pricing trialDays={trialDays} authed={!!user} />

          <section aria-labelledby="faq-title" className="grid gap-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,8fr)] lg:gap-14">
            <h2 id="faq-title" className="sky-display text-[30px] leading-[1.2] text-navy sm:text-[40px]">
              先把话
              <br className="hidden lg:block" />
              说在前面
            </h2>
            <div className="space-y-3">
              {FAQ.map((f) => (
                <details key={f.q} className="group rounded-2xl bg-brand-wash px-5 open:bg-brand-tint sm:px-6">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-4 rounded-xl py-4 text-[17px] font-bold leading-7 text-navy [&::-webkit-details-marker]:hidden">
                    {f.q}
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-white text-brand transition-transform duration-200 ease-out group-open:rotate-45" aria-hidden>
                      <Plus className="h-4 w-4" strokeWidth={2.6} />
                    </span>
                  </summary>
                  <p className="max-w-[40em] pb-5 text-[15px] leading-7 text-navy-2">{f.a}</p>
                </details>
              ))}
            </div>
          </section>
        </div>
      </main>

      <section className="bg-brand text-white">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center justify-between gap-x-10 gap-y-7 px-5 py-14 sm:px-8 lg:py-20">
          <p className="sky-display text-[30px] leading-[1.25] sm:text-[42px]">
            说说你的生意，
            <br />
            团队今天就能开工
          </p>
          <button type="button" onClick={backToChat} className={skyBtn('white', 'lg', 'text-brand-ink')}>
            <ArrowUp className="h-[18px] w-[18px]" strokeWidth={2.4} aria-hidden />
            回到顶部，开始聊
          </button>
        </div>
      </section>

      <footer className="bg-white">
        <div className="mx-auto flex max-w-[1240px] flex-wrap items-center justify-between gap-4 px-5 py-7 text-[14px] text-navy-2 sm:px-8">
          <div className="flex items-center gap-2.5">
            <SkyMark size={22} />
            <span className="font-semibold text-navy">{brand}</span>
            <span>你的 AI 营销团队</span>
          </div>
          <div className="flex items-center gap-6">
            <Link to="/agreement/user" className="hover:text-brand">
              用户协议
            </Link>
            <Link to="/agreement/privacy" className="hover:text-brand">
              隐私政策
            </Link>
            <Link to="/help" className="hover:text-brand">
              帮助与客服
            </Link>
          </div>
        </div>
      </footer>
    </div>
  )
}
