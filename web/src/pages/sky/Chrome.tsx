/** 官网（首页、行业页）共用的页头、页脚和客服联系方式。 */

import { Check, Copy } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { INDUSTRY_PAGES } from '@/seo/pages'

import { SkyMark, skyBtn } from './ui'

export interface NavItem {
  href: string
  label: string
}

export function SkyHeader({ brand, authed, cta, nav }: { brand: string; authed: boolean; cta: string; nav: NavItem[] }) {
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
          {nav.map((n) => (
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

/** 客服微信 / QQ，站点设置里填了才显示。微信号可以一键复制。 */
export function ContactLine({ className, tone = 'plain' }: { className?: string; tone?: 'plain' | 'card' }) {
  const { data: site } = useSite()
  const [copied, setCopied] = useState(false)
  const c = site?.contact
  if (!c?.wechat && !c?.qq) return null

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(c.wechat)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      /* 浏览器不让写剪贴板，就让访客自己长按复制 */
    }
  }

  return (
    <div className={cn(tone === 'card' && 'rounded-2xl bg-brand-wash px-5 py-4 sm:px-6', className)}>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[15px] leading-7 text-navy">
        {c.wechat && (
          <span className="inline-flex items-center gap-1.5">
            加客服微信
            <span className="select-all font-semibold">{c.wechat}</span>
            <button
              type="button"
              onClick={() => void copy()}
              aria-label={copied ? '已复制微信号' : '复制微信号'}
              className="hit inline-flex h-7 items-center gap-1 rounded-full px-2 text-[13px] font-medium text-brand hover:bg-brand-tint cursor-pointer"
            >
              {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
              {copied ? '已复制' : '复制'}
            </button>
          </span>
        )}
        {c.qq && (
          <span>
            QQ <span className="select-all font-semibold">{c.qq}</span>
          </span>
        )}
        {c.hours && <span className="text-[14px] text-navy-2">{c.hours}</span>}
      </p>
      {c.note && <p className="mt-1 text-[14px] leading-6 text-navy-2">{c.note}</p>}
    </div>
  )
}

export function SkyFooter({ brand }: { brand: string }) {
  return (
    <footer className="bg-white">
      <div className="mx-auto max-w-[1240px] px-5 py-8 sm:px-8">
        <nav aria-label="行业" className="flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-mist pb-5 text-[14px] text-navy-2">
          <span className="font-semibold text-navy">按行业看</span>
          {INDUSTRY_PAGES.map((p) => (
            <Link key={p.key} to={`/for/${p.key}`} className="hover:text-brand">
              {p.label}
            </Link>
          ))}
        </nav>
        <ContactLine className="mt-5" />
        <div className="mt-5 flex flex-wrap items-center justify-between gap-4 text-[14px] text-navy-2">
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
      </div>
    </footer>
  )
}

/** 单页应用里换页时，同步改标题和描述（预渲染的 HTML 里已经有一份，爬虫看那份）。 */
export function usePageMeta(title: string, description: string) {
  useEffect(() => {
    const prev = document.title
    document.title = title
    const tag = document.querySelector<HTMLMetaElement>('meta[name="description"]')
    const prevDesc = tag?.content
    if (tag) tag.content = description
    return () => {
      document.title = prev
      if (tag && prevDesc !== undefined) tag.content = prevDesc
    }
  }, [title, description])
}
