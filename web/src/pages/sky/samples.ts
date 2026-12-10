/**
 * 官网（晴空蓝方案）上的示例内容。
 * 都是为了说明产品形态写的例子，页面上一律标「示例」，不是任何真实商家的数据。
 * 图片是生成的占位图；接入真实模型之后，换成产品实际跑出来的成品。
 */

import catBeauty from '@/assets/sky/cat-beauty.jpg'
import catCafe from '@/assets/sky/cat-cafe.jpg'
import catEdu from '@/assets/sky/cat-edu.jpg'
import catLocal from '@/assets/sky/cat-local.jpg'
import catRetail from '@/assets/sky/cat-retail.jpg'
import postCake from '@/assets/sky/post-cake.jpg'
import postPourover from '@/assets/sky/post-pourover.jpg'
import roleCreator from '@/assets/sky/role-creator.jpg'
import roleEngager from '@/assets/sky/role-engager.jpg'
import rolePlanner from '@/assets/sky/role-planner.jpg'
import rolePublisher from '@/assets/sky/role-publisher.jpg'
import { INDUSTRY_PAGES } from '@/seo/pages'

export interface IndustrySample {
  key: string
  /** 行业图片条上的名字 */
  label: string
  image: string
  /** 图片条缩略图的取景位置 */
  focus: string
  shop: string
  title: string
  body: string
  tags: string[]
  /** 等你拍板小卡上的发布时间 */
  slot: string
}

const INDUSTRY_IMAGES: Record<string, string> = { cafe: catCafe, beauty: catBeauty, edu: catEdu, local: catLocal, retail: catRetail }

/** 文字在 seo/pages.ts（行业页的预渲染也用它），这里配上图片。 */
export const INDUSTRIES: IndustrySample[] = INDUSTRY_PAGES.map((p) => ({
  key: p.key,
  label: p.label,
  image: INDUSTRY_IMAGES[p.key],
  focus: p.focus,
  shop: p.shop,
  title: p.title,
  body: p.body,
  tags: p.tags,
  slot: p.slot,
}))

/** 「发出第一条」那一段：抖音上的一条示例视频 */
export const VIDEO_SAMPLE = {
  image: postCake,
  shop: '麦田小作',
  title: '草莓季最后两周，奶油蛋糕每天现做二十个',
  tags: ['社区烘焙', '草莓蛋糕'],
}

export type SkyRoleKey = 'planner' | 'creator' | 'you' | 'publisher' | 'engager'

export interface SkyRole {
  key: SkyRoleKey
  name: string
  /** 一句话：每天做什么 */
  does: string
  /** 交出来的东西 */
  hands: string
  portrait?: string
}

/** 团队：四个 AI 岗位，加上中间拍板的你。顺序就是一条内容走过的路。 */
export const ROLES: SkyRole[] = [
  { key: 'planner', name: '策划', does: '按你的定位，排好这一周每天发什么', hands: '一周选题', portrait: rolePlanner },
  { key: 'creator', name: '创作', does: '写文案、配图、剪视频，优先用你传的真实素材', hands: '图文 · 混剪 · AI 视频', portrait: roleCreator },
  { key: 'you', name: '你', does: '每条发之前先过你的眼。不对就说一句，它来改', hands: '通过，或者让它改' },
  { key: 'publisher', name: '发布', does: '到点用你自己的账号发出去，每条留截图', hands: '抖音 · 小红书', portrait: rolePublisher },
  { key: 'engager', name: '获客', does: '看评论区，找出想买的人，替你起草回复', hands: '意向客户和回复草稿', portrait: roleEngager },
]

export const ROLE_PORTRAITS = { planner: rolePlanner, creator: roleCreator, publisher: rolePublisher, engager: roleEngager }

/** 产品画面示例里用的数字：和后台默认的工时折算口径一致（做一条图文 40 分钟、发一条 5 分钟、回一条评论 2 分钟、看一条评论半分钟）。 */
export const DAY_SAMPLE = {
  shop: '街角咖啡',
  produced: 3,
  published: 2,
  replies: 5,
  qualified: 2,
  savedLabel: '约 2 小时 40 分钟',
  feed: [
    { role: 'planner' as const, time: '07:30', text: '排好了下周的 7 个选题' },
    { role: 'creator' as const, time: '08:10', text: '做好 3 条图文，其中 2 条用了你传的照片' },
    { role: 'publisher' as const, time: '12:00', text: '「店里卖得最好的三款」已发到小红书' },
    { role: 'engager' as const, time: '14:20', text: '评论区找到 2 位想到店的人，回复草稿写好了' },
  ],
  pending: [
    { id: 'p1', title: '我家不放糖浆，真不是为了省钱', meta: '图文 · 小红书', slot: '今晚 20:00', image: catCafe },
    { id: 'p2', title: '一杯手冲，从磨豆到出杯', meta: '混剪视频 · 抖音', slot: '明天 12:00', image: postPourover },
  ],
}

/** 启动清单的五步，和应用内的启动清单一致。 */
export const START_STEPS = [
  { title: '聊清定位', note: '几句话，拿到你的品牌定位卡' },
  { title: '团队搭好', note: '注册后，团队按定位自动搭好，当场送你一周选题和 3 条图文' },
  { title: '接上账号', note: '在自己电脑上装「脉客助手」，扫码登录抖音或小红书' },
  { title: '确认内容', note: '看一眼，点通过；不对就说一句' },
  { title: '发出第一条', note: '到点自动发出去，截图留档' },
]
