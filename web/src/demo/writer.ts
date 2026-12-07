/**
 * 演示用的「AI」：访谈追问、定位卡、选题、文案、改写，全部用模板和用户自己说的话拼出来。
 * 对应 docs/契约.md 第 16 节 fake=True 的行为：同样的输入得到同样的输出，不同的输入结果不同。
 */

import type { BrandCard, BrandPillar, Profile } from '../lib/studio'
import type { TextCheck, TextCheckHit } from '../lib/types'
import type { IndustryKind, SlotKey, Slots } from './model'

interface KindSpec {
  label: string
  match: RegExp | null
  offeringQ: string
  audienceQ: string
  pillars: (BrandPillar & { more: string[] })[]
  portraits: string[]
  toneWords: string[]
  hooks: string[]
  tagline: (brand: string, region: string) => string
  closing: string
  tags: string[]
}

const KINDS: Record<IndustryKind, KindSpec> = {
  bakery: {
    label: '烘焙',
    match: /烘焙|面包|蛋糕|甜品|欧包|吐司|可颂|西点|贝果/,
    offeringQ: '面包店好呀。店里卖得最好的是哪几样？比如欧包、吐司、生日蛋糕，说两三样就行。',
    audienceQ: '来买的主要是什么人？比如附近小区的上班族、带孩子的家长，还是周末来打卡的年轻人？',
    pillars: [
      { name: '今日出炉', why: '让街坊知道今天有什么、几点来最新鲜', examples: ['早上7点的第一炉欧包', '周末限定肉桂卷又来了'], more: ['可颂的层次是怎么来的', '一条吐司从揉面到出炉', '这周新品：黑芝麻麻薯包'] },
      { name: '烘焙小知识', why: '回答大家最常问的问题，显得专业又实在', examples: ['面包买回家怎么存不变硬', '天然酵种和普通酵母差在哪'], more: ['吐司怎么烤最好吃', '少糖面包为什么也好吃', '欧包配什么吃不腻'] },
      { name: '街坊故事', why: '真实的客人和日常，让小店有人情味', examples: ['每天来买吐司的王阿姨', '给女儿订的第一个生日蛋糕'], more: ['下班路上的一只可颂', '老客人推荐的隐藏吃法', '凌晨四点的烘焙间'] },
    ],
    portraits: ['住在附近、赶时间吃早饭的上班族', '在意少糖少油、给孩子挑面包的家长', '周末出门找好吃面包店的年轻人'],
    toneWords: ['亲切', '实在', '有烟火气'],
    hooks: ['每天早上 7 点，第一炉准时出炉', '面包买回家第二天就硬？多半是存错了', '开店两年，有位阿姨几乎每天都来'],
    tagline: (_b, r) => `${r ? `${r}街坊` : '街坊'}的每日现烤面包`.slice(0, 20),
    closing: '每天早上 7 点开门，出炉的第一批最软，路过可以进来闻闻香',
    tags: ['社区面包店', '早餐吃什么', '面包推荐'],
  },
  coffee: {
    label: '咖啡饮品',
    match: /咖啡|奶茶|茶饮|饮品|果茶|手冲/,
    offeringQ: '做饮品的。招牌是哪几款？比如手冲、拿铁，还是季节限定？',
    audienceQ: '来店里的多是哪些人？比如写字楼白领、附近学生，还是专门来拍照的？',
    pillars: [
      { name: '招牌饮品', why: '把最拿得出手的几杯讲清楚', examples: ['第一次来点什么不踩雷', '这杯季节限定只卖一个月'], more: ['同一支豆子，手冲和美式差在哪', '冰饮少冰还是去冰'] },
      { name: '咖啡知识', why: '用懂行的小知识建立信任', examples: ['浅烘和深烘怎么选', '在家喝咖啡的三个小办法'], more: ['燕麦奶为什么更顺', '咖啡因敏感怎么点'] },
      { name: '店里日常', why: '让人想来坐一坐', examples: ['工作日下午三点的店里', '常来的那位设计师'], more: ['雨天店里的样子', '打烊前的最后一杯'] },
    ],
    portraits: ['附近写字楼里要提神的上班族', '周末找地方坐坐的年轻人', '对口味有讲究、愿意尝新的咖啡爱好者'],
    toneWords: ['轻松', '懂行', '有温度'],
    hooks: ['第一次来，点这杯不会错', '同一支豆子，换个做法完全两种味道', '工作日下午三点，店里最安静'],
    tagline: (_b, r) => `${r || '街角'}一杯认真做的咖啡`.slice(0, 20),
    closing: '工作日下午人少，想安静坐一会儿可以那个时候来',
    tags: ['咖啡店推荐', '探店', '咖啡日常'],
  },
  food: {
    label: '餐饮',
    match: /餐饮|饭|菜|面馆|火锅|烧烤|小吃|餐厅|饭店|食堂|外卖|卤|米粉|麻辣烫|饺子|包子/,
    offeringQ: '明白，做餐饮的。店里的招牌菜或者卖得最好的是什么？是堂食为主还是外卖也做？',
    audienceQ: '吃饭的主要是什么人？比如附近上班的午餐客、家庭聚餐，还是夜宵党？',
    pillars: [
      { name: '招牌菜', why: '把回头客最常点的几样讲透', examples: ['第一次来必点的三道菜', '这道菜每天限量的原因'], more: ['一锅汤底要熬多久', '本周新菜试吃'] },
      { name: '后厨故事', why: '让人看到用心和干净', examples: ['早上六点的备菜间', '我们为什么坚持现炒'], more: ['选菜的那家老摊位', '厨师长的一天'] },
      { name: '吃饭攻略', why: '帮客人省心，提高到店', examples: ['几点来不用排队', '两个人怎么点刚好'], more: ['带孩子来怎么点', '外卖怎么点不踩雷'] },
    ],
    portraits: ['附近上班、中午要吃顿好饭的人', '周末带家人出来吃饭的家庭', '下班后想吃口热乎的年轻人'],
    toneWords: ['热乎', '实在', '接地气'],
    hooks: ['第一次来，这三道闭眼点', '早上六点，后厨已经忙起来了', '想不排队？记住这个时间'],
    tagline: (_b, r) => `${r || '附近'}吃得放心的一顿热饭`.slice(0, 20),
    closing: '中午十一点半前到基本不用排队',
    tags: ['本地美食', '吃饭推荐', '探店'],
  },
  beauty: {
    label: '美业',
    match: /美甲|美睫|美容|美发|理发|发型|护肤|皮肤管理|spa|SPA|纹绣|美业|头疗/,
    offeringQ: '美业，明白。主要做哪些项目？比如美甲美睫、皮肤管理，还是做头发？',
    audienceQ: '来做项目的多是什么样的客人？比如 20 多岁的上班族、宝妈，还是学生？',
    pillars: [
      { name: '项目效果', why: '用真实的前后对比说话', examples: ['这款通勤美甲能保持多久', '换季皮肤干怎么护理'], more: ['短发女生的三种剪法', '第一次做睫毛要注意什么'] },
      { name: '变美知识', why: '先给有用的建议，再谈项目', examples: ['在家护理和到店护理的区别', '选款式不后悔的小办法'], more: ['敏感肌能不能做', '做完怎么保持更久'] },
      { name: '顾客日常', why: '真实客人的故事更有说服力', examples: ['婚礼前一周来找我们的她', '每月固定来的老顾客'], more: ['第一次来时很紧张的女孩', '妈妈和女儿一起来'] },
    ],
    portraits: ['在意形象、时间不多的上班族', '想给自己留点时间的宝妈', '预算有限但想变好看的学生'],
    toneWords: ['温柔', '专业', '不推销'],
    hooks: ['做完能保持多久？说实话', '换季皮肤干，先别急着买东西', '婚礼前一周，她来找我们'],
    tagline: (_b, r) => `${r || '身边'}不推销的变美小店`.slice(0, 20),
    closing: '项目和价格都写在店里，不办卡也能做',
    tags: ['变美日常', '美甲', '护肤'],
  },
  edu: {
    label: '教育培训',
    match: /培训|教育|课程|辅导|英语|钢琴|美术|舞蹈|编程|早教|教培|托管|书法|口才|围棋/,
    offeringQ: '做教育的。主要教什么、教多大的孩子（或者成人）？比如少儿美术、英语启蒙、成人考证。',
    audienceQ: '一般是谁来报名、谁做决定？比如孩子家长、准备考试的大学生，还是想提升的上班族？',
    pillars: [
      { name: '课堂实录', why: '让家长看到孩子在课上真实的样子', examples: ['一节课 45 分钟都在做什么', '孩子的第一幅完整作品'], more: ['期末汇报课', '小班课的好处'] },
      { name: '学习方法', why: '先给家长有用的建议', examples: ['几岁开始学最合适', '在家怎么陪练不吵架'], more: ['孩子不想学了怎么办', '怎么判断学得好不好'] },
      { name: '老师和学员', why: '人是选机构最重要的理由', examples: ['教了八年书的王老师', '从坐不住到能专注一小时'], more: ['毕业学员回来看我们', '老师的备课本'] },
    ],
    portraits: ['重视孩子兴趣和习惯的家长', '离家近、接送方便的周边家庭', '想先试一节课再决定的谨慎型家长'],
    toneWords: ['耐心', '专业', '不制造焦虑'],
    hooks: ['几岁开始学？说点实在的', '一节课 45 分钟，孩子都在做什么', '从坐不住到专注一小时，她用了三个月'],
    tagline: (_b, r) => `${r || '家门口'}让孩子愿意去上的课`.slice(0, 20),
    closing: '可以先约一节体验课，看看孩子喜不喜欢',
    tags: ['育儿', '兴趣班', '学习方法'],
  },
  apparel: {
    label: '服装',
    match: /服装|女装|男装|童装|衣服|穿搭|鞋|包包|饰品|买手店|内衣/,
    offeringQ: '卖衣服的。主要是什么风格、什么价位？比如通勤女装、两三百一件。线下店还是网店？',
    audienceQ: '买的人大多是什么样的？比如 25–35 岁的上班族女生、学生，还是妈妈们？',
    pillars: [
      { name: '每日穿搭', why: '让人看到穿在身上的样子', examples: ['一件白衬衫的三种穿法', '小个子通勤这样穿'], more: ['周一到周五不重样', '降温了怎么叠穿'] },
      { name: '选衣知识', why: '帮客人少踩坑', examples: ['面料标签怎么看', '梨形身材选裤子'], more: ['洗了不变形的小办法', '基础款怎么挑'] },
      { name: '上新和店里', why: '新品和店里的日常', examples: ['这周上新的五件', '店里最受欢迎的一条裙子'], more: ['老顾客的返图', '换季整理'] },
    ],
    portraits: ['每天要上班、想穿得体面又省心的女生', '身材有小烦恼、需要搭配建议的人', '喜欢逛小店、不爱撞衫的年轻人'],
    toneWords: ['真诚', '会搭配', '不夸张'],
    hooks: ['一件白衬衫，三种穿法', '小个子通勤，记住这两点', '这周上新，先看这五件'],
    tagline: (_b, r) => `${r || '身边'}会帮你搭配的小店`.slice(0, 20),
    closing: '尺码拿不准可以留言问，我们按你的身高体重给建议',
    tags: ['穿搭', '通勤穿搭', '小个子穿搭'],
  },
  local: {
    label: '本地生活',
    match: /健身|瑜伽|宠物|摄影|家政|民宿|洗车|花店|剧本杀|亲子|酒店|维修|搬家|养生|足疗|按摩|自习室/,
    offeringQ: '了解。具体是哪类服务？说一下最主推的那一项，比如私教课、宠物洗护、写真套餐。',
    audienceQ: '你的客人主要是哪些人？比如附近住户、年轻情侣，还是有娃的家庭？',
    pillars: [
      { name: '服务实拍', why: '真实的过程最让人放心', examples: ['一次完整的服务是什么样', '客人最满意的一次'], more: ['新来的伙伴', '工具和环境'] },
      { name: '实用攻略', why: '先帮人解决问题', examples: ['第一次来要准备什么', '怎么选不花冤枉钱'], more: ['常见的三个误区', '什么时候来最合适'] },
      { name: '客人故事', why: '口碑来自真实的人', examples: ['坚持了半年的她', '一家人一起来的周末'], more: ['老客人的推荐', '一封感谢信'] },
    ],
    portraits: ['住在附近、看重方便的人', '第一次尝试、需要被打消顾虑的新客', '愿意为好体验多花一点的回头客'],
    toneWords: ['靠谱', '热心', '说人话'],
    hooks: ['第一次来，准备这三样就够了', '怎么选不花冤枉钱', '坚持了半年，她变化很大'],
    tagline: (_b, r) => `${r || '附近'}靠得住的那一家`.slice(0, 20),
    closing: '想了解细节可以在评论区问，看到都会回',
    tags: ['同城', '生活服务', '本地推荐'],
  },
  generic: {
    label: '',
    match: null,
    offeringQ: '明白了。能再具体说说你主要卖什么吗？比如最主推的产品或服务、大概什么价位。',
    audienceQ: '你的客人主要是哪些人？说说年龄、在哪儿、平时为什么会找到你。',
    pillars: [
      { name: '产品种草', why: '把最主推的东西讲清楚', examples: ['第一次买选哪款', '我们最常被夸的一点'], more: ['新品上架', '一件产品的诞生'] },
      { name: '客户案例', why: '真实的人和结果最有说服力', examples: ['一位老客户的故事', '用了一个月之后'], more: ['客户最常问的问题', '一次难忘的服务'] },
      { name: '行业知识', why: '用专业帮客人做选择', examples: ['怎么判断好不好', '三个常见误区'], more: ['行内人才知道的细节', '选购清单'] },
    ],
    portraits: ['已经有需要、正在比较的人', '看重口碑和真实评价的人', '附近方便到店或下单的人'],
    toneWords: ['真诚', '专业', '不夸大'],
    hooks: ['第一次买，选这款不会错', '用了一个月，说说真实感受', '行内人才知道的三个细节'],
    tagline: (_b, r) => `${r || ''}认真做好一件事`.slice(0, 20),
    closing: '有想问的可以在评论区留言，看到都会回',
    tags: ['好物分享', '经验分享'],
  },
}

const KIND_ORDER: IndustryKind[] = ['bakery', 'coffee', 'beauty', 'edu', 'apparel', 'local', 'food']

export function detectKind(text: string): IndustryKind | null {
  for (const k of KIND_ORDER) if (KINDS[k].match?.test(text)) return k
  return null
}

export function kindLabel(kind: IndustryKind): string {
  return KINDS[kind].label
}

const PLATFORM_WORDS: [RegExp, string][] = [
  [/小红书|红书|xhs/i, 'xhs'],
  [/抖音|douyin/i, 'douyin'],
  [/快手/, 'kuaishou'],
  [/微博/, 'weibo'],
  [/视频号/, 'channels'],
]

export const PLATFORM_NAMES: Record<string, string> = {
  xhs: '小红书',
  douyin: '抖音',
  kuaishou: '快手',
  weibo: '微博',
  channels: '视频号',
}

export function detectPlatforms(text: string): string[] {
  if (/都要|都做|两个都|全都/.test(text)) return ['xhs', 'douyin']
  return PLATFORM_WORDS.filter(([re]) => re.test(text)).map(([, code]) => code).filter((c) => c !== 'channels')
}

const CITIES = /(北京|上海|广州|深圳|杭州|成都|武汉|南京|苏州|西安|重庆|天津|长沙|郑州|青岛|厦门|宁波|合肥|昆明|福州|济南|沈阳|大连|无锡|佛山|东莞|南昌|贵阳|南宁|石家庄|太原|哈尔滨|长春|温州|绍兴|嘉兴|珠海|中山|惠州|泉州|常州|徐州|烟台|兰州|海口|三亚)/

function detectRegion(text: string): string {
  const m = text.match(CITIES)
  if (m) return m[1]
  const m2 = text.match(/在([\u4e00-\u9fa5]{2,4})(?:市|区|县)/)
  return m2 ? m2[1] : ''
}

function detectBrand(text: string): string {
  const m = text.match(/(?:店名叫|店名是|名字叫|名字是|店叫|叫做|叫)[「“"']?([\u4e00-\u9fa5A-Za-z0-9·&]{2,12})/)
  if (!m) return ''
  return m[1].replace(/(在|开在|位于).*$/, '').replace(/[，。,.]$/, '')
}

function clip(s: string, n: number): string {
  const t = s.trim().replace(/\s+/g, ' ')
  return t.length > n ? t.slice(0, n) : t
}

function firstPiece(s: string, n = 16): string {
  return clip(s.split(/[，。,；;！!？?\n]/)[0] || s, n)
}

// ───────── 访谈 ─────────

export interface InterviewStep {
  reply: string
  ready: boolean
}

function nextMissing(s: Slots, asked: SlotKey | null): SlotKey | null {
  if (!s.industry) return 'industry'
  if (!s.offering) return 'offering'
  if (!s.audience) return 'audience'
  if (!s.platforms.length) return 'platforms'
  if (asked !== 'extras' && !(s.brand_name && s.region)) return 'extras'
  return null
}

function question(slot: SlotKey, s: Slots): string {
  switch (slot) {
    case 'industry':
      return '先说说你是做什么生意的？比如开了一家面包店、做美甲，或者教少儿美术。'
    case 'offering':
      return KINDS[s.kind].offeringQ
    case 'audience':
      return KINDS[s.kind].audienceQ
    case 'platforms':
      return '想先在哪儿做内容？小红书、抖音，还是两个都要？没做过也没关系。'
    default:
      return '最后一个：店叫什么名字、开在哪个城市？想重点突出的卖点也可以一起说。不想说可以回「跳过」。'
  }
}

/**
 * 处理用户的一句话：按上一句问的槽位记下，再顺带识别平台、城市、店名。
 * 必填项齐了并且问过补充项，或者用户已经说了 6 句，就算问完。
 */
export function interviewTurn(s: Slots, asked: SlotKey | null, turns: number, text: string): { slots: Slots; asked: SlotKey | null; step: InterviewStep } {
  const t = text.trim()
  const next: Slots = { ...s, platforms: [...s.platforms] }
  const slot = asked ?? 'industry'
  const skip = /^(跳过|没有|不知道|没想好|先不说|无)$/.test(t)
  let ack = ''

  if (slot === 'industry' || !next.industry) {
    const kind = detectKind(t) ?? 'generic'
    next.kind = kind
    next.industry = KINDS[kind].label || firstPiece(t, 12)
  }
  if (slot === 'offering' && !skip) {
    next.offering = clip(t, 200)
    ack = '记下了。'
  }
  if (slot === 'audience' && !skip) {
    next.audience = clip(t, 200)
    ack = '好，这群人很清楚。'
  }
  if (slot === 'platforms') {
    const found = detectPlatforms(t)
    next.platforms = found.length ? found : ['xhs']
    ack = found.length ? `那就先做${next.platforms.map((p) => PLATFORM_NAMES[p] || p).join('和')}。` : '那先从小红书开始，后面随时能加。'
  }
  if (slot === 'extras' && !skip) {
    const sp = t.match(/(?:卖点|特色|优势|不一样)[是：:，,]?(.{2,60})/)
    if (sp) next.selling_points = clip(sp[1], 120)
    ack = '收到。'
  }
  // 一句话里说了多项的，一次记下
  const plats = detectPlatforms(t)
  if (plats.length && !next.platforms.length) next.platforms = plats
  next.region = next.region || detectRegion(t)
  next.brand_name = next.brand_name || detectBrand(t)

  const missing = nextMissing(next, slot)
  const ready = turns + 1 >= 6 || missing === null
  if (ready) {
    if (!next.platforms.length) next.platforms = ['xhs']
    if (!next.offering) next.offering = next.industry
    if (!next.audience) next.audience = KINDS[next.kind].portraits.join('、')
    return { slots: next, asked: null, step: { reply: `${ack}好，信息差不多够了。我把你说的整理成一张定位卡，你看看哪里不对，直接告诉我改。`, ready: true } }
  }
  const q = question(missing!, next)
  return { slots: next, asked: missing, step: { reply: ack ? `${ack}${q}` : q, ready: false } }
}

// ───────── 定位卡 ─────────

export function buildCard(s: Slots): BrandCard {
  const spec = KINDS[s.kind]
  const brand = s.brand_name || '你的店'
  const portraits = s.audience
    ? s.audience.split(/[、，,；;和]|还有|以及/).map((x) => x.trim()).filter((x) => x.length >= 2).slice(0, 3)
    : []
  while (portraits.length < 3) portraits.push(spec.portraits[portraits.length])
  const offering = firstPiece(s.offering || s.industry, 30)
  const selling = s.selling_points ? `，${firstPiece(s.selling_points, 30)}` : ''
  const where = s.region ? `开在${s.region}的` : ''
  return {
    tagline: spec.tagline(s.brand_name, s.region) || `${brand}，认真做好一件事`.slice(0, 20),
    positioning: `${brand}是一家${where}${s.industry || spec.label}小店，主要做${offering}${selling}。内容不靠夸张，靠真实的日常和有用的经验，让${firstPiece(portraits[0], 20)}愿意来、愿意再来。`,
    audience_portrait: portraits.map((p) => clip(p, 40)),
    pillars: spec.pillars.map(({ name, why, examples }) => ({ name, why, examples })),
    tone_words: s.tone ? [s.tone, ...spec.toneWords.filter((w) => w !== s.tone)].slice(0, 3) : spec.toneWords,
    hooks: spec.hooks,
  }
}

export function profileFromSlots(s: Slots, card: BrandCard | null, updatedAt: string | null): Profile {
  return {
    brand_name: s.brand_name,
    industry: s.industry,
    offering: s.offering,
    audience: s.audience,
    selling_points: s.selling_points,
    tone: s.tone || KINDS[s.kind].toneWords[0],
    goal: s.goal || '让附近更多人知道这家店，带来到店和咨询',
    platforms: s.platforms.length ? s.platforms : ['xhs'],
    region: s.region,
    card,
    updated_at: updatedAt,
  }
}

export function kindOfProfile(p: Profile | null): IndustryKind {
  if (!p) return 'generic'
  return detectKind(`${p.industry} ${p.offering}`) ?? 'generic'
}

export function suggestKeywords(p: Profile | null): string[] {
  const kind = kindOfProfile(p)
  const region = p?.region || ''
  const base = KINDS[kind].tags
  const extra = kind === 'bakery' ? ['少糖面包', '生日蛋糕预订', '欧包推荐'] : []
  return Array.from(new Set([...(region ? [`${region}${KINDS[kind].label || '探店'}`] : []), ...extra, ...base])).slice(0, 6)
}

// ───────── 选题 ─────────

export interface TopicIdea {
  pillar: string
  title: string
  angle: string
}

/** 按支柱轮流取题，跳过已经用过的标题 */
export function topicIdeas(p: Profile | null, pillars: string[], n: number, avoid: string[]): TopicIdea[] {
  const spec = KINDS[kindOfProfile(p)]
  const pool = new Map<string, string[]>()
  for (const name of pillars) {
    const found = spec.pillars.find((x) => x.name === name)
    pool.set(name, found ? [...found.examples, ...found.more] : [`${name}：${firstPiece(p?.offering || '我们的日常', 10)}`, `${name}｜最常被问到的问题`, `${name}｜这周的新变化`])
  }
  const used = new Set(avoid)
  const out: TopicIdea[] = []
  let round = 0
  while (out.length < n && round < 12) {
    for (const name of pillars) {
      if (out.length >= n) break
      const list = pool.get(name) ?? []
      const title = list[round] ?? `${name}｜第 ${round + 1} 篇`
      if (used.has(title)) continue
      used.add(title)
      out.push({ pillar: name, title, angle: angleFor(name, title) })
    }
    round++
  }
  return out
}

function angleFor(pillar: string, title: string): string {
  if (/知识|方法|攻略|技巧|小知识/.test(pillar)) return `用大白话把「${title}」讲清楚，给出能马上用上的做法`
  if (/故事|日常|客人|顾客|学员|案例/.test(pillar)) return `讲一个真实的人或场景，不煽情，结尾自然带出店里`
  return `拍清楚产品本身，说说它好在哪、适合谁、什么时候来`
}

// ───────── 文案 ─────────

export interface PostDraft {
  title: string
  body: string
  hashtags: string[]
  cover_text: string
}

/** 麦田小作见面礼的三篇，写成真人口吻 */
const HANDWRITTEN: Record<string, { body: string; tags: string[] }> = {
  '早上7点的第一炉欧包': {
    body: '每天早上 7 点，店里的第一炉欧包准时出炉。\n\n很多街坊问我们为什么非要这么早。原因其实很简单：天然酵种的面团要慢慢发酵十几个小时，前一天晚上揉好、冷藏，第二天一早进炉，刚好是它最香的时候。\n\n这一炉通常有三款：核桃全麦、蔓越莓乳酪和原味乡村。核桃全麦是上班族的心头好，切两片配杯咖啡就是一顿早饭；蔓越莓乳酪酸甜口，小朋友很爱；原味乡村适合配汤、做三明治，外壳脆，里面软。\n\n我们的糖和油都比常见配方少一些，吃起来没有负担，放到第二天也不会发干。\n\n如果你住在附近，上班路上可以绕过来看看。刚出炉的欧包切开那一下的声音，真的很治愈。',
    tags: ['社区面包店', '欧包', '天然酵种', '早餐吃什么', '杭州探店'],
  },
  '面包买回家怎么存不变硬': {
    body: '常有客人问：「面包买回去第二天就硬了，是不是不新鲜？」其实大多不是面包的问题，是存的方法不太对。\n\n分享几个我们自己在用的办法：\n\n1. 当天吃不完的，装进密封袋，挤掉空气，常温放就行。别放冷藏，冷藏反而让面包更快变干变硬。\n\n2. 两天以上吃不完的，切片后冷冻。想吃的时候不用解冻，烤箱 180 度烤 5 分钟，外脆里软，跟刚出炉差不多。\n\n3. 欧包外壳硬是正常的，表面喷一点点水再烤，口感马上回来。\n\n4. 吐司有点干了，可以做法式吐司：蛋液加牛奶泡一下，平底锅小火煎，周末早餐就有了。\n\n我们的面包是少糖少油的配方，没有加改良剂，保质期会比超市的短一些。按上面的办法存，放心吃三四天没问题。\n\n先收藏，下次买面包就用得上。',
    tags: ['面包保存', '烘焙小知识', '生活小技巧', '社区面包店'],
  },
  '每天来买吐司的王阿姨': {
    body: '店开了快两年，王阿姨几乎每天早上都来。\n\n她总是 7 点半到，要一条原味吐司，切厚片。我们问过她为什么天天买，她说孙子只吃我们家的吐司，「别家的太甜，他不爱吃」。\n\n后来才知道，她孙子对甜的东西有点挑，家里试了好几家才找到能接受的。我们的吐司本来就用糖少，加上天然酵种，吃起来是淡淡的麦香。\n\n有一次吐司卖得早，王阿姨来的时候已经没了。从第二天开始，我们每天早上给她留一条。她不好意思，每次都多买两个小餐包，说给孙子当零食。\n\n做社区小店，最开心的就是这样的时刻：有人把你做的东西，当成每天生活的一部分。\n\n家里也有挑嘴的小朋友的话，可以来试试我们的原味吐司。早上 7 点开门，第一批最软。',
    tags: ['街坊故事', '社区小店', '吐司', '杭州面包店'],
  },
}

export function writePost(p: Profile | null, topic: string, pillar: string, instruction = ''): PostDraft {
  const title = clip(topic, 20)
  const kind = kindOfProfile(p)
  const spec = KINDS[kind]
  const brand = p?.brand_name || '我们店'
  const region = p?.region || ''
  const hand = HANDWRITTEN[topic]
  if (hand && kind === 'bakery') {
    return { title, body: hand.body, hashtags: hand.tags, cover_text: clip(topic, 14) }
  }
  const offering = firstPiece(p?.offering || spec.label || '我们的产品', 30)
  const selling = p?.selling_points ? firstPiece(p.selling_points, 40) : ''
  const audience = firstPiece(p?.audience || spec.portraits[0], 20)
  const isTips = /知识|方法|攻略|技巧/.test(pillar)
  const isStory = /故事|日常|客人|顾客|学员|案例/.test(pillar)
  const paras: string[] = []
  if (isStory) {
    paras.push(`想跟你分享一件店里的小事，关于「${topic}」。`)
    paras.push(`${brand}${region ? `在${region}` : ''}开了有一段时间了，来的多是${audience}。日子久了，很多客人从陌生人变成了熟面孔，每个人都有自己的小习惯。`)
    paras.push(`这件事让我们记了很久。说不上多特别，但它提醒我们：做${offering}，最重要的是让人每次来都觉得踏实。`)
  } else if (isTips) {
    paras.push(`「${topic}」，几乎每周都有人问。今天一次说清楚。`)
    paras.push(`先说结论：别着急下决定，先弄清楚自己真正需要什么。我们做${offering}这么久，见过太多因为信息不对称多花钱、走弯路的情况。`)
    paras.push(`具体可以这样做：第一，先看清楚自己的情况；第二，问清楚细节，比如时间、价格、适不适合自己；第三，有条件的话先体验一次再决定。`)
  } else {
    paras.push(`说说「${topic}」。`)
    paras.push(`${brand}主要做${offering}。${selling ? `跟别家不太一样的地方是：${selling}。` : '每一样都是自己认真做的，不追噱头。'}`)
    paras.push(`很多${audience}第一次来，都会问从哪个开始。我们的建议是先挑一样招牌的试试，喜欢了再慢慢尝别的，不用一次买很多。`)
  }
  if (instruction) paras.push(`另外想特别说一下：${clip(instruction.replace(/^(帮我|请|给我)?(写|做)(一条|一篇|个)?(关于)?/, ''), 60)}。`)
  paras.push(`${brand}${region ? `在${region}` : ''}，${spec.closing}。`)
  const tags = Array.from(new Set([...(p?.brand_name ? [p.brand_name] : []), ...(region ? [`${region}${spec.label || '探店'}`] : []), pillar, ...spec.tags])).slice(0, 6)
  return { title, body: paras.join('\n\n'), hashtags: tags, cover_text: clip(topic, 14) }
}

/** 一句话改写：认几种常见说法，其他的换一个开头 */
export function rewritePost(draft: { title: string; body: string; hashtags: string[] }, instruction: string): { title: string; body: string; hashtags: string[] } {
  let { title, body } = draft
  const paras = body.split(/\n\n+/)
  if (/短|精简|简洁|少点字/.test(instruction)) {
    body = paras.slice(0, Math.max(2, Math.ceil(paras.length / 2))).join('\n\n')
  } else if (/活泼|轻松|可爱|俏皮|有趣/.test(instruction)) {
    body = paras.map((p, i) => (i === 0 ? `家人们！${p}` : p.replace(/。$/, '～'))).join('\n\n')
    if (!/！/.test(title)) title = clip(`${title}！`, 20)
  } else if (/正式|专业|稳重/.test(instruction)) {
    body = paras.map((p) => p.replace(/[～！]/g, '。').replace(/家人们。?/g, '')).join('\n\n')
  } else if (/标题/.test(instruction)) {
    title = clip(`${title.replace(/[！!]$/, '')}，看完就懂`, 20)
  } else {
    const extra = instruction.replace(/^(帮我|请|再)?(改|改成|改得|写得)?/, '').trim()
    body = [paras[0], `${extra ? `（${clip(extra, 30)}）` : ''}${paras.slice(1).join('\n\n')}`].filter(Boolean).join('\n\n')
  }
  return { title, body, hashtags: draft.hashtags }
}

// ───────── 文本检查（契约 16 节 check_post 的本地规则） ─────────

const ABSOLUTE = ['最', '第一', '国家级', '100%', '绝对', '顶级', '唯一', '全网']

export function checkPost(title: string, body: string): TextCheck {
  const hits: TextCheckHit[] = []
  const all = `${title}\n${body}`
  if (/1[3-9]\d{9}|微信号|vx[:：]|VX[:：]|加微/.test(all)) hits.push({ word: '联系方式', kind: 'contact', level: 'block' })
  for (const w of ABSOLUTE) if (all.includes(w)) hits.push({ word: w, kind: 'absolute', level: 'warn' })
  if (title.length > 20) hits.push({ word: '标题超过 20 字', kind: 'length', level: 'warn' })
  if (body.length > 1000) hits.push({ word: '正文超过 1000 字', kind: 'length', level: 'warn' })
  return { ok: !hits.some((h) => h.level === 'block'), hits }
}

export function checkText(text: string): TextCheck {
  return checkPost('', text)
}

// ───────── 日常对话里要听懂的几种说法（演示里没有模型，靠规则） ─────────

/** 正则里用的「一个数」：阿拉伯数字或中文数字 */
export const NUM = '(\\d{1,3}|[零一二两三四五六七八九十]{1,3})'

const CN_DIGIT: Record<string, number> = { 零: 0, 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 }

/** 「12」「三」「十二」「二十」「两」→ 数字；认不出来返回 NaN */
export function cnNumber(s: string): number {
  const t = s.trim()
  if (/^\d+$/.test(t)) return Number(t)
  if (!/^[零一二两三四五六七八九十]+$/.test(t)) return NaN
  const ten = t.indexOf('十')
  if (ten < 0) return t.length === 1 ? CN_DIGIT[t] : NaN
  const head = t.slice(0, ten)
  const tail = t.slice(ten + 1)
  if (head.length > 1 || tail.length > 1) return NaN
  return (head ? CN_DIGIT[head] : 1) * 10 + (tail ? CN_DIGIT[tail] : 0)
}

/** 没说具体几点时，各个时段按哪个点算 */
const VAGUE_TIMES: [RegExp, string][] = [
  [/早上|早晨|一早/, '08:00'],
  [/上午/, '10:00'],
  [/中午/, '12:00'],
  [/下午/, '15:00'],
  [/傍晚/, '18:30'],
  [/晚上|晚间|夜里/, '20:00'],
]

const pad2 = (n: number) => String(n).padStart(2, '0')

/**
 * 从一句话里找出所有发布时间，返回去重、升序的 HH:MM。
 * 认「20:00」「8 点」「8 点半」「晚上 8 点」「下午三点一刻」；一个具体的点都没有时，认「早上」「中午」「晚上」这类说法。
 * 「下午、晚上」加 12 小时；「中午 1 点」算 13:00；没说上下午的按字面算（8 点就是 08:00）。
 */
export function parseTimes(text: string): string[] {
  const out = new Set<string>()
  const re = new RegExp(`(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚间|夜里)?\\s*${NUM}\\s*(?:[:：]\\s*(\\d{2})|点\\s*(半|一刻|三刻|(\\d{1,2})\\s*分?)?)`, 'g')
  for (const m of text.matchAll(re)) {
    let hour = cnNumber(m[2])
    if (!Number.isInteger(hour) || hour > 24) continue
    // 「活泼一点」「早一点」里的「一点」不是时间：没带上下午、后面也没有分钟的中文「一点」不算
    if (m[2] === '一' && !m[1] && !m[3] && !m[4]) continue
    let minute = 0
    if (m[3]) minute = Number(m[3])
    else if (m[4] === '半') minute = 30
    else if (m[4] === '一刻') minute = 15
    else if (m[4] === '三刻') minute = 45
    else if (m[5]) minute = Number(m[5])
    const period = m[1] ?? ''
    if (/下午|傍晚|晚上|晚间|夜里/.test(period) && hour < 12) hour += 12
    if (period === '中午' && hour < 11) hour += 12
    if (hour === 24) hour = 0
    if (minute > 59) continue
    out.add(`${pad2(hour)}:${pad2(minute)}`)
  }
  if (!out.size) for (const [word, time] of VAGUE_TIMES) if (word.test(text)) out.add(time)
  return Array.from(out).sort()
}

/** 像不像一个问题：带问号，或者以「怎么、为什么、能不能、多少」这类词开头，或者以「吗、呢」结尾 */
export function looksLikeQuestion(text: string): boolean {
  const t = text.trim()
  return /[?？]/.test(t) || /^(?:请问)?(?:怎么|怎样|如何|为什么|为啥|能不能|可不可以|可以|会不会|是不是|有没有|多少|什么|哪|几)/.test(t) || /(?:吗|呢|么)[。.！!~～]*$/.test(t)
}

export interface Faq {
  key: string
  text: string
  suggestions: string[]
}

/**
 * 不看数据就能回答的产品问题。说法以 PRODUCT.md 为准：风险如实说，不报价格，不承诺效果。
 * 路径是契约第 22.3、25.1 节的写法，界面会把它们渲染成站内链接。
 */
const FAQS: { key: string; match: RegExp; text: string; suggestions: string[] }[] = [
  {
    key: 'risk',
    match: /封号|限流|被封|安全吗|安不安全|有风险|风险大|会被平台/,
    text: [
      '有这个风险，这个得跟你说实话。',
      '自动发布和自动互动都可能被平台限流，严重的会封号。脉客星球做的是把风险压低，不是保证没事：',
      '- 发布和回复都在**你自己的电脑上**、用你自己登录的账号做，不是云端代发\n- 默认**先给你确认**再发，回复也是先起草、你点了才发\n- 每个账号每天能做多少次有上限，默认定得比较保守\n- 做过的每件事都有记录，随时能暂停',
      '想再稳一点，可以在[账号](/accounts)里把每天的上限调低。',
    ].join('\n\n'),
    suggestions: ['能不能自动发', '账号现在什么状态'],
  },
  {
    key: 'price',
    match: /收费|多少钱|价格|价钱|怎么卖|贵不贵|怎么付|续费|升级套餐/,
    text: '价格和每个套餐里有什么，都写在[套餐与用量](/plan)里，以那一页为准。我这里不报数字，免得说错。',
    suggestions: ['AI 额度还剩多少'],
  },
  {
    key: 'connect',
    match: /(?:怎么|怎样|如何|在哪|哪里|去哪).{0,6}(?:接|连|绑|登录|登陆|加|添加).{0,4}(?:账号|小红书|抖音)|接账号|(?:登录|登陆)(?:小红书|抖音)/,
    text: [
      '在[账号](/accounts?connect=1)里接，三步：',
      '1. 点「接入账号」，选小红书或抖音\n2. 第一次用要先在电脑上装脉客助手，页面会带着你装\n3. 用手机扫码登录，不用输密码',
      '登录是在你自己的电脑上完成的。接上之后，确认过的内容就会按时发出去。',
    ].join('\n\n'),
    suggestions: ['怎么装脉客助手', '会不会封号'],
  },
  {
    key: 'runner',
    match: /(?:怎么|怎样|如何|在哪|哪里).{0,4}(?:装|安装|下载).{0,6}助手|脉客助手(?:是什么|是啥|怎么装|怎么用|干什么|有什么用)/,
    text: [
      '脉客助手是装在你电脑上的一个小程序。发布、回复这些要在平台页面上点的事，都由它在你的电脑上做。',
      '1. 打开[账号页的脉客助手](/accounts?tab=runners)\n2. 下载安装包，照页面上的步骤装好\n3. 装好后它会自己连上来，页面上显示在线就行',
      '电脑关着、或者它没开着的时候，内容发不出去。',
    ].join('\n\n'),
    suggestions: ['怎么接账号'],
  },
  {
    key: 'abilities',
    match: /你(?:能|会|可以)(?:帮我)?(?:做|干)(?:些|点)?(?:什么|啥)|你(?:是谁|有什么用)|怎么用你|有什么功能|能干嘛|^(?:帮助|功能|说明)$/,
    text: [
      '我是你这支团队的传话人。你说一句，我去改、去安排、去查。主要是四类事：',
      '- **改团队的安排**：每天发几条、几点发、语气、先确认还是自动发、要不要找客户\n- **做东西**：让创作写一条内容，或者单独生成一张图、一段视频\n- **加人加规矩**：加一个你自己的员工，或者给某个岗位加一条要求\n- **汇报**：今天做了什么、有什么等你、账号和额度的情况',
      '每次改动我都会说清改了什么，不合适可以撤销。',
    ].join('\n\n'),
    suggestions: ['今天的战报', '团队现在怎么设置的', '每天多发一条'],
  },
  {
    key: 'hello',
    match: /^(?:你好|您好|hi|hello|哈喽|嗨|在吗|在不在|有人吗)[呀啊吗。.！!~～ ]*$/i,
    text: '在。想改团队的安排、做一条内容，或者问问今天的情况，直接说就行。',
    suggestions: ['今天的战报', '有什么等我处理'],
  },
  {
    key: 'thanks',
    match: /^(?:谢谢|多谢|谢了|辛苦了|好的|好|行|可以|ok|嗯|知道了|明白了)[你您啦了呀。.！!~～ ]*$/i,
    text: '好的，有事随时叫我。',
    suggestions: [],
  },
]

export function faqAnswer(text: string): Faq | null {
  const hit = FAQS.find((f) => f.match.test(text.trim()))
  return hit ? { key: hit.key, text: hit.text, suggestions: hit.suggestions } : null
}

/** 把 Markdown 压成一行纯文字（对话列表里的摘要用） */
export function plainText(markdown: string): string {
  return markdown
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/^\s*\|?[\s:|-]+\|[\s:|-]*$/gm, ' ')
    .replace(/[*_`#>|]/g, ' ')
    .replace(/^\s*(?:[-+]|\d+\.)\s+/gm, '')
    .replace(/\s+/g, ' ')
    .trim()
}
