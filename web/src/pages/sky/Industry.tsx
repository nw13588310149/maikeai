/**
 * 行业页 /for/<行业>：给从搜索引擎、分享链接进来的人看「这个行业能做什么」。
 * 文字在 seo/pages.ts，构建时按同一份文字预渲染成静态 HTML（见 vite.config.ts），这里是浏览器里跑起来之后的样子。
 * 页面上的示例图文都标了「示例」。
 */

import { ArrowRight, Check } from 'lucide-react'
import { useEffect } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'

import { useAuth, useSite } from '@/lib/auth'
import { track } from '@/lib/track'
import { HOME_META, INDUSTRY_PAGES, industryPage } from '@/seo/pages'

import { ContactLine, SkyFooter, SkyHeader, usePageMeta } from './Chrome'
import { INDUSTRIES } from './samples'
import { HeroStage, StartSection } from './Sections'
import { SampleTag, skyBtn } from './ui'

const NAV = [
  { href: '/#team', label: '团队' },
  { href: '/#samples', label: '行业示例' },
  { href: '/#pricing', label: '价格' },
]

export default function IndustryLanding() {
  const { key } = useParams()
  const { user } = useAuth()
  const { data: site } = useSite()
  const page = industryPage(key)
  const sample = INDUSTRIES.find((i) => i.key === page?.key)
  const brand = site?.brand?.name || '脉客星球'
  const trialDays = site?.register?.trial_days ?? 0

  usePageMeta(page?.seoTitle ?? HOME_META.title, page?.seoDescription ?? HOME_META.description)

  useEffect(() => {
    const root = document.documentElement
    root.classList.add('sky-root')
    return () => root.classList.remove('sky-root')
  }, [])

  useEffect(() => {
    if (page) track('visit')
  }, [page])

  if (!page || !sample) return <Navigate to="/" replace />

  const chatHref = `/?industry=${page.key}`
  const others = INDUSTRY_PAGES.filter((p) => p.key !== page.key)

  return (
    <div className="sky min-h-screen">
      <SkyHeader brand={brand} authed={!!user} cta={trialDays > 0 ? '免费试用' : '注册'} nav={NAV} />

      <main>
        <div className="sky-ground -mt-[68px] pt-[68px]">
          <div className="mx-auto grid max-w-[1240px] gap-x-10 gap-y-10 px-5 pb-14 pt-8 sm:px-8 lg:grid-cols-[minmax(0,1fr)_420px] lg:pb-16 lg:pt-10 xl:grid-cols-[minmax(0,1fr)_500px] xl:gap-x-14">
            <div className="min-w-0 lg:self-center">
              <p className="text-[15px] font-semibold leading-6 text-brand">{page.label}</p>
              <h1 className="sky-display mt-3 text-[clamp(34px,4.6vw,60px)] leading-[1.15] text-navy">{page.headline}</h1>
              <p className="mt-6 max-w-[34em] text-[17px] leading-8 text-navy-2">{page.intro}</p>
              <div className="mt-8 flex flex-wrap items-center gap-3">
                <Link to={chatHref} className={skyBtn('primary', 'lg')}>
                  先聊几句，拿定位卡
                  <ArrowRight className="h-[18px] w-[18px]" strokeWidth={2.4} aria-hidden />
                </Link>
                {!user && (
                  <Link to="/register" className={skyBtn('outline', 'lg')}>
                    {trialDays > 0 ? `免费试用 ${trialDays} 天` : '注册'}
                  </Link>
                )}
              </div>
              <p className="mt-4 text-[14px] leading-6 text-navy-2">不用注册就能聊。聊完你会拿到一张自己的品牌定位卡。</p>
            </div>
            <div className="min-w-0 lg:self-start">
              <HeroStage sample={sample} />
            </div>
          </div>
        </div>

        <div className="mx-auto max-w-[1240px] space-y-24 px-5 pb-24 pt-16 sm:px-8 lg:space-y-32 lg:pb-28 lg:pt-24">
          <section aria-labelledby="does-title" className="grid gap-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,8fr)] lg:gap-14">
            <h2 id="does-title" className="sky-display text-[30px] leading-[1.2] text-navy sm:text-[40px]">
              团队替你做的事
            </h2>
            <div>
              <ul className="space-y-4">
                {page.points.map((p) => (
                  <li key={p} className="flex gap-3 text-[17px] leading-8 text-navy">
                    <span className="mt-1.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand text-white">
                      <Check className="h-3 w-3" strokeWidth={3.2} aria-hidden />
                    </span>
                    {p}
                  </li>
                ))}
              </ul>
              <div className="mt-8 rounded-2xl bg-brand-wash p-5 sm:p-6">
                <div className="flex items-center gap-2">
                  <span className="text-[14px] font-semibold text-navy-2">{page.shop}</span>
                  <SampleTag />
                </div>
                <p className="mt-2 text-[19px] font-bold leading-8 text-navy">{page.title}</p>
                <p className="mt-1.5 text-[15px] leading-7 text-navy-2">{page.body}</p>
                <p className="mt-3 text-[14px] text-brand-ink">{page.tags.map((t) => `#${t}`).join(' ')}</p>
              </div>
            </div>
          </section>

          <StartSection />

          <section aria-labelledby="others-title">
            <h2 id="others-title" className="text-[20px] font-bold leading-8 text-navy sm:text-[22px]">
              别的行业
            </h2>
            <ul className="mt-4 flex flex-wrap gap-3">
              {others.map((p) => (
                <li key={p.key}>
                  <Link to={`/for/${p.key}`} className={skyBtn('outline', 'md')}>
                    {p.headline}
                  </Link>
                </li>
              ))}
            </ul>
            <ContactLine tone="card" className="mt-8" />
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
          <Link to={chatHref} className={skyBtn('white', 'lg', 'text-brand-ink')}>
            开始聊
            <ArrowRight className="h-[18px] w-[18px]" strokeWidth={2.4} aria-hidden />
          </Link>
        </div>
      </section>

      <SkyFooter brand={brand} />
    </div>
  )
}
