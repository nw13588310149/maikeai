import { ChevronDown, Clock, Copy, MessageCircle, Users } from 'lucide-react'
import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Empty, toast } from '@/components/ui/feedback'
import { useAuth, useSite } from '@/lib/auth'

export async function copyText(text: string, okText = '已复制') {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  toast.success(okText)
}

/** 使用指南：按产品的五个入口加账号接入来写，只写界面上真实存在的东西。 */
const GUIDE_SECTIONS: { id: string; title: string; to: string; toLabel: string; points: string[] }[] = [
  {
    id: 'chat',
    title: '对话',
    to: '/',
    toLabel: '去找助手',
    points: [
      '首页就是助手。第一次来先聊几句你的生意，助手会整理出一张品牌定位卡；哪里说得不准，直接告诉它，改完再定。',
      '你点头之后，团队当场搭起来，并送你本周的选题和 3 条写好的图文。',
      '之后想调整什么，直接在对话里说，比如「发布时间改到晚上 8 点」「语气再活泼一点」「这周加一条视频」。也可以让它暂停或恢复整个团队。',
      '左边的今日页只写一件你现在最该做的事。日期数字是红的，表示有事等你拍板；是绿的，表示团队在照常干活。',
    ],
  },
  {
    id: 'team',
    title: '团队',
    to: '/team',
    toLabel: '看团队',
    points: [
      '四个 AI 岗位替你干活，你来拍板。按先后接力：策划排每周的选题，创作写图文、做视频，「你来拍板」决定内容发不发，发布按时间发到你的账号，获客在评论里找有意向的客户。',
      '每个岗位都写着它此刻在做什么；缺条件时（比如还没接发布账号）会写明缺什么，并给一个去处理的按钮。',
      '每个岗位的干法都能在这里改，也可以跟助手说。每次改动都记在「改动记录」里，可以撤销上一次改动。',
      '「战报」按天列出团队做了多少：做好几条内容、发出去几条、回复了多少评论、找到几个意向客户，以及按什么口径算出来替你省了多少时间。',
      '右上角可以暂停团队。暂停后不做新内容，排好的也不发，找客户也停，随时可以恢复。',
    ],
  },
  {
    id: 'content',
    title: '内容',
    to: '/content',
    toLabel: '看内容',
    points: [
      '看板按「制作中、等你拍板、已排期、已发布、要处理」分栏。点开一条可以改文案、说一句话让它重写、重新配图或重剪视频。',
      '「你来拍板」岗位设成「每条先给我看」时，每条内容都要你通过才会排期；设成「检查通过就直接发」时，文字检查通过的内容会直接排上。',
      '「日历」看哪天几点发什么，排好的时间可以改，也可以改成现在就发；「选题」看本周排了哪些选题。右上角「做一条」可以随时让团队多做一条。',
      '发出去之后，在这条内容里能看到脉客助手发完时截的图，有平台链接时可以点过去看。',
    ],
  },
  {
    id: 'assets',
    title: '素材',
    to: '/assets',
    toLabel: '看素材',
    points: [
      '把店里拍的照片和视频放进来，创作做内容时会优先用它们。',
      '图片支持 jpg、png、webp，单个不超过 20 MB；视频支持 mp4、mov，单个不超过 300 MB；音频支持 mp3、wav、m4a，单个不超过 20 MB。',
      '上传后 AI 会看一遍，写一句描述、打上标签，方便搜索。每个素材会显示被用过几次。',
    ],
  },
  {
    id: 'leads',
    title: '客户',
    to: '/leads',
    toLabel: '看客户',
    points: [
      '获客岗位开启后，先看你填的对标账号，再按对你生意的了解到平台上搜更多内容，从评论里挑出有意向的人。意向客户可以按省份筛。',
      '它替你起草的回复放在「等你确认」里，发不发由你定；发出去的记在「已发送」里。',
      '黑名单里的人和关键词不会被联系。想调整找客户的方式，去团队里的获客岗位改，或者跟助手说。',
    ],
  },
  {
    id: 'accounts',
    title: '账号接入',
    to: '/accounts?connect=1',
    toLabel: '开始接入',
    points: [
      '内容的策划和制作在云端完成；发布和回复评论靠装在你 Windows 或 Mac 上的「脉客助手」来做，账号的登录信息只留在你自己的电脑里。',
      '接入分三步：在电脑上装脉客助手（下载压缩包、解压、双击「安装」、在弹出的窗口点「连接」，配对码在网页上，10 分钟内有效）；在这台电脑弹出的浏览器窗口里扫码登录平台账号；完成。Mac 要按芯片选 Apple 芯片版或 Intel 版。',
      'Windows 可能会弹出一次安全确认，这是因为安装包还没有做数字签名，选择「仍要运行」即可。Mac 第一次打开如果提示无法验证开发者，按住 Control 再点「安装」，选择「打开」。',
      '到发布时间时，电脑要开着、脉客助手要在线，内容才发得出去。所有配对过的电脑都列在「账号与脉客助手」的「脉客助手」页签里。',
      '平台要求验证或登录失效时，系统会先停下这个账号。在账号页点「去处理」或「重新登录」，在弹出的浏览器里完成后会恢复。',
    ],
  },
]

/** 常见问题里固定的几条，都是产品当前的真实规则。站点配置的问答接在后面。 */
const BUILTIN_FAQ: { q: string; a: string }[] = [
  {
    q: '内容会不会没经过我就发出去？',
    a: '看「你来拍板」岗位的设置。设成「每条先给我看」时，每条都要你通过才会排期；设成「检查通过就直接发」时，文字检查通过的会直接排上。可以在团队页随时改。',
  },
  {
    q: '电脑关机了会怎样？',
    a: '策划和制作在云端，不受影响。发布和回复要靠电脑上的脉客助手，电脑关机或脉客助手离线时，这些事做不了；到点没发的内容会留在排期里，等脉客助手重新在线后再发。',
  },
  {
    q: '套餐到期后会怎样？',
    a: '团队会停下来：不再做新内容，排好的不再发出去，回复也不再发。你仍然可以查看所有内容和记录、删除素材、驳回或删除内容、取消发布、暂停团队。续费后团队接着干活。',
  },
  {
    q: '怎么知道内容真的发出去了？',
    a: '每条发出去的内容，都会留下脉客助手发完时截的图；平台返回了链接的，可以直接点过去看。',
  },
]

export default function Help() {
  const { user } = useAuth()
  const { data: site } = useSite()
  const c = site?.contact
  const rows = [
    c?.wechat && { icon: MessageCircle, label: '客服微信', value: c.wechat },
    c?.qq && { icon: Users, label: '客服 QQ / 交流群', value: c.qq },
  ].filter(Boolean) as { icon: typeof Clock; label: string; value: string }[]
  const faq = [...BUILTIN_FAQ, ...(site?.faq ?? []).filter((f) => !BUILTIN_FAQ.some((b) => b.q === f.q))]

  return (
    <div className="space-y-8">
      <PageHeader
        title="帮助与客服"
        subtitle="脉客星球怎么用：对话、团队、内容、素材、客户，以及怎么接入发布账号。"
        back={!user ? '/login' : undefined}
      />

      <nav aria-label="帮助目录" className="flex flex-wrap gap-x-5 gap-y-2 border-b border-mist pb-3 text-[14px]">
        {GUIDE_SECTIONS.map((sec) => (
          <a key={sec.id} href={`#help-${sec.id}`} className="text-navy-2 hover:text-navy hover:underline">
            {sec.title}
          </a>
        ))}
        <a href="#help-faq" className="text-navy-2 hover:text-navy hover:underline">
          常见问题
        </a>
      </nav>

      <div className="divide-y divide-mist border-y border-mist">
        {GUIDE_SECTIONS.map((sec) => (
          <section
            key={sec.id}
            id={`help-${sec.id}`}
            aria-labelledby={`help-${sec.id}-title`}
            className="grid scroll-mt-20 gap-x-8 gap-y-3 py-6 md:grid-cols-[180px_minmax(0,1fr)]"
          >
            <div>
              <h2 id={`help-${sec.id}-title`} className="sky-display text-[22px] leading-7 text-navy">
                {sec.title}
              </h2>
              {user && (
                <Link to={sec.to} className="mt-1.5 inline-block text-[14px] text-navy-2 underline hover:text-navy">
                  {sec.toLabel}
                </Link>
              )}
            </div>
            <ul className="max-w-[72ch] space-y-2.5 text-[14px] leading-6 text-navy">
              {sec.points.map((pt) => (
                <li key={pt} className="flex items-start gap-2.5">
                  <span className="mt-[9px] h-1.5 w-1.5 shrink-0 bg-brand" aria-hidden />
                  <span>{pt}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

      <div className="grid gap-8 lg:grid-cols-[1fr_360px] lg:items-start">
        <section id="help-faq" aria-label="常见问题" className="scroll-mt-20">
          <h2 className="mb-3 text-[16px] font-semibold text-navy">常见问题</h2>
          {faq.length ? (
            <div className="card divide-y divide-mist">
              {faq.map((f) => (
                <details key={f.q} className="group px-4">
                  <summary className="flex min-h-[48px] cursor-pointer list-none items-center justify-between gap-3 py-3 text-[14px] font-medium text-navy">
                    <span>{f.q}</span>
                    <ChevronDown className="h-4 w-4 shrink-0 text-navy-2 transition-transform group-open:rotate-180" aria-hidden />
                  </summary>
                  <p className="pb-4 text-[14px] leading-6 text-navy-2">{f.a}</p>
                </details>
              ))}
            </div>
          ) : (
            <Empty title="暂无常见问题" desc="有疑问可以直接通过右边的方式联系客服。" />
          )}
        </section>

        <section aria-label="联系客服">
          <h2 className="mb-3 text-[16px] font-semibold text-navy">联系客服</h2>
          <div className="card divide-y divide-mist overflow-hidden">
            {rows.length === 0 && (
              <div className="p-4">
                <Empty title="客服方式还没配置" desc="运营方还没有填写联系方式。" />
              </div>
            )}
            {rows.map((r) => (
              <button
                key={r.label}
                type="button"
                onClick={() => void copyText(r.value, `${r.label}已复制`)}
                className="pressable flex min-h-[56px] w-full items-center gap-3 px-4 py-3 text-left hover:bg-ground cursor-pointer"
              >
                <r.icon className="h-4 w-4 shrink-0 text-navy-2" aria-hidden />
                <span className="min-w-0 flex-1">
                  <span className="block text-[12px] text-navy-2">{r.label}</span>
                  <span className="block truncate text-[14px] font-medium text-navy num">{r.value}</span>
                </span>
                <Copy className="h-4 w-4 shrink-0 text-navy-2" aria-label="复制" />
              </button>
            ))}
            {c?.hours && (
              <div className="flex min-h-[48px] items-center gap-3 px-4 py-3 text-[13px] text-navy-2">
                <Clock className="h-4 w-4 shrink-0" aria-hidden />
                <span>服务时间：{c.hours}</span>
              </div>
            )}
          </div>
          {c?.note && <p className="mt-2.5 text-[13px] leading-5 text-navy-2">{c.note}</p>}
          <div className="mt-4 flex flex-wrap gap-3 text-[13px] text-navy-2">
            <Link to="/agreement/user" className="hover:text-navy hover:underline">
              用户协议
            </Link>
            <Link to="/agreement/privacy" className="hover:text-navy hover:underline">
              隐私政策
            </Link>
          </div>
        </section>
      </div>
    </div>
  )
}
