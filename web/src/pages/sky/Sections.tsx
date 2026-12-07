/**
 * 官网（晴空蓝方案）首屏以下的几段：手机里的成品、行业图片条、团队、每天的工作台、启动五步。
 * 这里出现的内容都是示例，页面上都有标注。
 */

import { Check, FileText, Image as ImageIcon, MessageSquare, Undo2, UserCheck, UserPlus, Users } from 'lucide-react'
import { useState } from 'react'

import { cn } from '@/lib/cn'

import { DAY_SAMPLE, ROLE_PORTRAITS, ROLES, START_STEPS, VIDEO_SAMPLE, type IndustrySample } from './samples'
import { NoteScreen, Phone, PlatformPill, SampleTag, VideoScreen } from './ui'

/** 首屏右侧：一台微微倾斜的手机，里面是所选行业的一条示例图文；旁边两张小卡说明后面会发生什么。 */
export function HeroStage({ sample }: { sample: IndustrySample }) {
  return (
    <div
      role="img"
      aria-label={`示例：手机里是为「${sample.shop}」做的一条小红书图文，标题是${sample.title}。旁边提示这条内容等你确认后发布，以及获客岗位在评论区找到了意向客户。`}
      className="relative mx-auto h-[600px] w-[340px] select-none sm:w-[420px] xl:mb-[72px] xl:origin-top xl:scale-[1.12]"
    >
      <div aria-hidden className="contents">
        <Phone className="absolute left-1/2 top-3 -ml-[136px] rotate-[4deg] sm:-ml-[120px]">
          <NoteScreen key={sample.key} sample={sample} />
        </Phone>

        <div className="absolute left-0 top-0 flex flex-col gap-2 sm:left-2 sm:top-6">
          <PlatformPill platform="xhs" />
          <PlatformPill platform="douyin" />
        </div>

        <div className="absolute right-0 top-[92px] w-[176px] rounded-2xl bg-white p-3 shadow-float">
          <div className="flex items-center gap-2">
            <img src={ROLE_PORTRAITS.engager} alt="" className="h-8 w-8 rounded-full bg-brand-tint object-cover" draggable={false} />
            <span className="text-[13px] font-bold leading-5 text-navy">获客</span>
            <SampleTag className="ml-auto" />
          </div>
          <p className="mt-2 text-[13px] leading-5 text-navy-2">评论区找到 2 位想到店的人，回复草稿写好了</p>
        </div>

        <div className="absolute bottom-7 left-0 w-[232px] rounded-2xl bg-white p-3.5 shadow-float">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-sun" />
            <span className="text-[12px] font-bold leading-5 text-sun-deep">等你拍板</span>
            <SampleTag className="ml-auto" />
          </div>
          <div key={sample.key} className="mt-2 flex animate-sky-swap gap-2.5">
            <img src={sample.image} alt="" className="h-11 w-11 shrink-0 rounded-lg object-cover" style={{ objectPosition: sample.focus }} draggable={false} />
            <div className="min-w-0">
              <div className="line-clamp-2 text-[13px] font-semibold leading-[18px] text-navy">{sample.title}</div>
              <div className="mt-0.5 text-[12px] leading-[18px] text-navy-2">定在 {sample.slot} 发</div>
            </div>
          </div>
          <div className="mt-3 flex gap-2">
            <span className="flex h-8 flex-1 items-center justify-center rounded-full text-[13px] font-semibold text-navy ring-1 ring-inset ring-mist-2">预览</span>
            <span className="flex h-8 flex-1 items-center justify-center rounded-full bg-brand text-[13px] font-semibold text-white">确认发布</span>
          </div>
        </div>
      </div>
    </div>
  )
}

/** 行业图片条：点一个行业，首屏手机里的成品跟着换。 */
export function IndustryStrip({
  items,
  current,
  onPick,
  className,
}: {
  items: IndustrySample[]
  current: string
  onPick: (key: string) => void
  className?: string
}) {
  return (
    <section id="samples" aria-labelledby="samples-title" className={cn('scroll-mt-24', className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h2 id="samples-title" className="text-[20px] font-bold leading-8 text-navy sm:text-[22px]">
          看看脉客星球能为不同生意做的内容
        </h2>
        <p className="text-[13px] leading-6 text-navy-2">点一个行业，手机里的成品跟着换。都是示例内容。</p>
      </div>
      <div className="scrollbar-none -mx-5 mt-4 grid auto-cols-[42%] grid-flow-col gap-3 overflow-x-auto px-5 pb-2 pt-1 sm:mx-0 sm:auto-cols-[28%] sm:px-0 lg:grid-flow-row lg:grid-cols-5 lg:gap-4 lg:overflow-visible">
        {items.map((it) => {
          const on = it.key === current
          return (
            <button
              key={it.key}
              type="button"
              aria-pressed={on}
              onClick={() => onPick(it.key)}
              className="group rounded-2xl text-left cursor-pointer"
            >
              <span
                className={cn(
                  'block overflow-hidden rounded-2xl ring-offset-2 ring-offset-white transition-shadow duration-200',
                  on ? 'ring-2 ring-brand' : 'ring-0',
                )}
              >
                <img
                  src={it.image}
                  alt=""
                  loading="lazy"
                  draggable={false}
                  style={{ objectPosition: it.focus }}
                  className="aspect-[4/3] w-full object-cover transition-transform duration-500 ease-out group-hover:scale-[1.04]"
                />
              </span>
              <span className="mt-2.5 flex items-center gap-2 px-0.5">
                <span className={cn('text-[15px] font-semibold leading-6', on ? 'text-brand' : 'text-navy')}>{it.label}</span>
                {on && <span className="text-[12px] leading-6 text-navy-2">正在看</span>}
              </span>
            </button>
          )
        })}
      </div>
    </section>
  )
}

/** 团队：一条内容走过的五步。四个 AI 岗位在两边，中间拍板的是你。 */
export function TeamSection() {
  return (
    <section id="team" aria-labelledby="team-title" className="scroll-mt-24">
      <div className="max-w-[720px]">
        <h2 id="team-title" className="sky-display text-[30px] leading-[1.2] text-navy sm:text-[40px]">
          四个 AI 岗位替你干活，
          <br className="hidden sm:block" />
          你来拍板
        </h2>
        <p className="mt-4 max-w-[40em] text-[16px] leading-7 text-navy-2">
          说完你的生意，团队当场搭好。一条内容从想到发、再到有人来问，依次走过下面五步。
        </p>
      </div>

      <ol className="mt-10 grid gap-5 lg:mt-16 lg:grid-cols-[1fr_1fr_1.18fr_1fr_1fr] lg:items-end lg:gap-0">
        {ROLES.map((r, i) => {
          const you = r.key === 'you'
          return (
            <li key={r.key} className="flex gap-4 lg:block">
              <div className="w-[88px] shrink-0 lg:w-auto lg:pr-5">
                {you ? (
                  <div className="flex aspect-square flex-col items-center justify-center rounded-2xl bg-sun-tint lg:aspect-[4/5]">
                    <span className="sky-display text-[44px] leading-none text-sun-deep lg:text-[112px]">你</span>
                    <span className="mt-1 hidden text-[15px] font-semibold leading-6 text-sun-deep lg:block">只管拍板</span>
                  </div>
                ) : (
                  <img
                    src={r.portrait}
                    alt=""
                    loading="lazy"
                    draggable={false}
                    className="aspect-square w-full rounded-2xl bg-brand-tint object-cover object-top lg:aspect-[4/5]"
                  />
                )}
              </div>

              {/* 流程线：一个点接一条线，五列连成一条。暖橙的点是你 */}
              <div className="mt-5 hidden items-center lg:flex" aria-hidden>
                <span className={cn('h-3 w-3 shrink-0 rounded-full', you ? 'bg-sun' : 'bg-brand')} />
                {i < ROLES.length - 1 && <span className="h-0.5 flex-1 bg-mist-2" />}
              </div>

              <div className="min-w-0 lg:mt-4 lg:pr-6">
                <h3 className="flex items-baseline gap-2 text-[19px] font-bold leading-7 text-navy lg:text-[20px]">
                  <span className="sky-num text-[14px] text-navy-3">{i + 1}</span>
                  {r.name}
                </h3>
                <p className="mt-1 text-[14px] leading-6 text-navy-2">{r.does}</p>
                <p
                  className={cn(
                    'mt-2.5 inline-flex min-h-7 items-center rounded-full px-3 text-[13px] font-medium leading-5',
                    you ? 'bg-sun-tint text-sun-deep' : 'bg-brand-wash text-brand-ink',
                  )}
                >
                  {r.hands}
                </p>
              </div>
            </li>
          )
        })}
      </ol>
      <div className="mt-10 flex flex-col gap-4 rounded-2xl bg-brand-wash p-5 sm:flex-row sm:items-center sm:gap-6 sm:p-6">
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white text-brand" aria-hidden>
          <UserPlus className="h-6 w-6" />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-[17px] font-bold leading-7 text-navy">不够用，就往团队里加自己的员工</h3>
          <p className="mt-1 max-w-[46em] text-[15px] leading-7 text-navy-2">
            接在哪一位后面、照着什么要求做，你自己写。比如加一位「错别字检查」接在创作后面，写好的文案先让它过一遍。随时可以停用、撤掉，每次改动都能撤销。
          </p>
        </div>
        <SampleTag className="self-start sm:self-center" />
      </div>
      <p className="mt-6 text-[13px] leading-6 text-navy-2">岗位形象是示意画面。岗位做什么、怎么做，注册后都可以用一句话调整。</p>
    </section>
  )
}

const SIDE_ICONS = [MessageSquare, Users, FileText, ImageIcon, UserCheck]

/** 每天的工作台：先看战报，再点确认。待确认的两条可以点。 */
export function DaySection() {
  const [approved, setApproved] = useState<Record<string, boolean>>({})
  const waiting = DAY_SAMPLE.pending.filter((p) => !approved[p.id]).length

  return (
    <section id="product" aria-labelledby="product-title" className="scroll-mt-24">
      <div className="grid gap-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:items-center lg:gap-14">
        <div>
          <h2 id="product-title" className="sky-display text-[30px] leading-[1.2] text-navy sm:text-[40px]">
            每天打开，
            <br />
            先看战报，再点确认
          </h2>
          <dl className="mt-8 space-y-6">
            {[
              ['发之前，每一条都先过你的眼', '默认每条内容都等你点头才会发。看着不对，直接说哪里不对，它来改。'],
              ['数字都是真的', '做了几条、发了几条、找到几个意向客户，按实际发生的记。省下的工时怎么折算，口径摆在明面上。'],
              ['想改规矩，说一句话', '「每周多发一条视频」「周末不发」，对助手说就行。改得不对，一键撤销。'],
              ['要图、要视频，写一句话就能生成', '单独生成一张图或一段视频，可以拿你拍的照片当参考。满意的存进素材库，或者直接做成一条内容。发布时按平台要求声明是 AI 生成的。'],
              ['账号能做什么，你一项一项定', '发布、回复评论、点赞、评论、关注，每个账号单独授权，每项每天最多做几次也由你定，没授权的一件不做。AI 用账号做的每件事都留记录，随时能翻。'],
            ].map(([t, d]) => (
              <div key={t} className="flex gap-3.5">
                <span className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand-tint text-brand">
                  <Check className="h-3.5 w-3.5" strokeWidth={3} aria-hidden />
                </span>
                <div>
                  <dt className="text-[17px] font-bold leading-7 text-navy">{t}</dt>
                  <dd className="mt-1 max-w-[26em] text-[15px] leading-7 text-navy-2">{d}</dd>
                </div>
              </div>
            ))}
          </dl>
        </div>

        <div className="overflow-hidden rounded-2xl bg-white shadow-float-lg">
          <div className="flex h-11 items-center gap-2 border-b border-mist px-4">
            <span className="flex gap-1.5" aria-hidden>
              <span className="h-2.5 w-2.5 rounded-full bg-mist-2" />
              <span className="h-2.5 w-2.5 rounded-full bg-mist-2" />
              <span className="h-2.5 w-2.5 rounded-full bg-mist-2" />
            </span>
            <span className="ml-2 text-[13px] leading-5 text-navy-2">示例画面，数字是演示数据。「待你确认」可以点。</span>
          </div>
          <div className="grid sm:grid-cols-[56px_minmax(0,1fr)]">
            <div className="hidden flex-col items-center gap-2 border-r border-mist py-4 sm:flex" aria-hidden>
              {SIDE_ICONS.map((Icon, i) => (
                <span key={i} className={cn('flex h-9 w-9 items-center justify-center rounded-xl', i === 0 ? 'bg-brand text-white' : 'text-navy-3')}>
                  <Icon className="h-[18px] w-[18px]" />
                </span>
              ))}
            </div>
            <div className="bg-brand-wash p-4 sm:p-5">
              <div className="text-[18px] font-bold leading-7 text-navy">早上好，{DAY_SAMPLE.shop}</div>

              <div className="mt-3 rounded-2xl bg-brand p-5 text-white">
                <div className="text-[13px] font-semibold leading-5">今日战报</div>
                <p className="mt-2 text-[17px] font-medium leading-9">
                  <span className="inline-block">
                    做好 <b className="sky-num mx-0.5 text-[30px]">{DAY_SAMPLE.produced}</b> 条内容，发出{' '}
                    <b className="sky-num mx-0.5 text-[30px]">{DAY_SAMPLE.published}</b> 条，
                  </span>{' '}
                  <span className="inline-block">
                    回了 <b className="sky-num mx-0.5 text-[30px]">{DAY_SAMPLE.replies}</b> 条评论，找到{' '}
                    <b className="sky-num mx-0.5 text-[30px]">{DAY_SAMPLE.qualified}</b> 位意向客户。
                  </span>
                </p>
                <p className="mt-2 text-[14px] leading-6">今天替你省下{DAY_SAMPLE.savedLabel}。</p>
              </div>

              <div className="mt-4 grid gap-4 xl:grid-cols-2">
                <div className="rounded-2xl bg-white p-4">
                  <div className="text-[14px] font-bold leading-6 text-navy">团队动态</div>
                  <ul className="mt-2 space-y-3">
                    {DAY_SAMPLE.feed.map((f) => (
                      <li key={f.time} className="flex gap-2.5">
                        <img src={ROLE_PORTRAITS[f.role]} alt="" loading="lazy" className="mt-0.5 h-7 w-7 shrink-0 rounded-full bg-brand-tint object-cover object-top" draggable={false} />
                        <p className="min-w-0 text-[13px] leading-5 text-navy">
                          <span className="sky-num mr-1.5 font-medium text-navy-3">{f.time}</span>
                          {f.text}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="rounded-2xl bg-white p-4">
                  <div className="flex items-center gap-2">
                    <div className="text-[14px] font-bold leading-6 text-navy">待你确认</div>
                    {waiting > 0 ? (
                      <span className="sky-num flex h-5 min-w-5 items-center justify-center rounded-full bg-sun-tint px-1.5 text-[12px] text-sun-deep">{waiting}</span>
                    ) : (
                      <span className="text-[12px] leading-5 text-navy-2">都确认完了</span>
                    )}
                  </div>
                  <ul className="mt-2 space-y-3">
                    {DAY_SAMPLE.pending.map((p) => {
                      const ok = !!approved[p.id]
                      return (
                        <li key={p.id} className="flex gap-3">
                          <img src={p.image} alt="" loading="lazy" className="h-14 w-14 shrink-0 rounded-xl object-cover" draggable={false} />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[14px] font-semibold leading-5 text-navy">{p.title}</div>
                            <div className="text-[12px] leading-5 text-navy-2">
                              {p.meta}
                              {ok && ` · 已排期 ${p.slot}`}
                            </div>
                            <div className="mt-1.5 flex items-center gap-2">
                              {ok ? (
                                <button
                                  type="button"
                                  onClick={() => setApproved((s) => ({ ...s, [p.id]: false }))}
                                  className="pressable inline-flex h-8 items-center gap-1 rounded-full px-3 text-[13px] font-semibold text-navy ring-1 ring-inset ring-mist-2 hover:text-brand hover:ring-brand cursor-pointer"
                                >
                                  <Undo2 className="h-3.5 w-3.5" aria-hidden />
                                  撤销
                                </button>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => setApproved((s) => ({ ...s, [p.id]: true }))}
                                  className="pressable inline-flex h-8 items-center rounded-full bg-brand px-3.5 text-[13px] font-semibold text-white hover:bg-brand-deep cursor-pointer"
                                >
                                  确认发布
                                </button>
                              )}
                            </div>
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

/** 启动五步，右边两台手机是发出去之后的样子。 */
export function StartSection() {
  return (
    <section id="start" aria-labelledby="start-title" className="scroll-mt-24">
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,560px)] lg:items-center lg:gap-10">
        <div>
          <h2 id="start-title" className="sky-display text-[30px] leading-[1.2] text-navy sm:text-[40px]">
            从第一句话，
            <br />
            到第一条内容发出去
          </h2>
          <ol className="mt-8">
            {START_STEPS.map((s, i) => (
              <li key={s.title} className="relative flex gap-4 pb-6 last:pb-0">
                {i < START_STEPS.length - 1 && <span className="absolute bottom-0 left-[17px] top-9 w-0.5 bg-mist" aria-hidden />}
                <span className="sky-num relative flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-tint text-[16px] text-brand-ink">{i + 1}</span>
                <div className="pt-1">
                  <div className="text-[17px] font-bold leading-7 text-navy">{s.title}</div>
                  <p className="max-w-[26em] text-[15px] leading-7 text-navy-2">{s.note}</p>
                </div>
              </li>
            ))}
          </ol>
          <p className="mt-8 max-w-[34em] rounded-2xl bg-brand-wash px-5 py-4 text-[14px] leading-6 text-navy-2">
            <span className="font-semibold text-navy">先说清楚：</span>
            到点发布需要你的电脑开着、脉客助手在线。自动发布属于第三方工具行为，平台可能限流或限制账号，接账号时会再跟你讲一遍。
          </p>
        </div>

        <div
          role="img"
          aria-label={`示例：两台手机，一台是发到抖音的短视频「${VIDEO_SAMPLE.title}」，一台是发到小红书的图文。`}
          className="relative mx-auto h-[392px] w-[340px] select-none sm:h-[640px] sm:w-[540px]"
        >
          <div aria-hidden className="contents">
            <div className="absolute left-0 top-0 origin-top-left scale-[0.6] sm:scale-100">
              <Phone>
                <VideoScreen {...VIDEO_SAMPLE} />
              </Phone>
              <div className="absolute -left-2 top-16 flex items-center gap-1.5 sm:-left-5">
                <PlatformPill platform="douyin" />
              </div>
            </div>
            <div className="absolute left-[168px] top-[36px] origin-top-left scale-[0.6] sm:left-[262px] sm:top-[56px] sm:scale-100">
              <Phone>
                <NoteScreenStatic />
              </Phone>
              <div className="absolute -right-2 top-24 sm:-right-4">
                <PlatformPill platform="xhs" />
              </div>
            </div>
            <div className="absolute bottom-0 left-1/2 flex -translate-x-1/2 items-center gap-2 whitespace-nowrap rounded-full bg-white px-4 py-2 text-[13px] font-semibold leading-5 text-navy shadow-float">
              <span className="flex h-5 w-5 items-center justify-center rounded-full bg-brand text-white">
                <Check className="h-3 w-3" strokeWidth={3} />
              </span>
              已发布，截图留档
              <SampleTag />
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

/** 启动那一段里的小红书图文：和旁边那条短视频是同一家示例烘焙店。 */
function NoteScreenStatic() {
  return <NoteScreen sample={STATIC_NOTE} />
}

const STATIC_NOTE: IndustrySample = {
  key: 'bakery',
  label: '',
  image: VIDEO_SAMPLE.image,
  focus: '50% 50%',
  shop: VIDEO_SAMPLE.shop,
  title: '草莓奶油蛋糕，为什么只做到四月底',
  body: '草莓过季就不甜了，我们宁可停掉也不换冷冻果。想吃的这两周来，每天现做二十个。',
  tags: ['社区烘焙', '当季限定'],
  slot: '',
}
