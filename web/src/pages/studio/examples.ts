/**
 * 结果区的例子：按这家店的行业给三四个可以直接点的描述。点了只是把描述和参数填进左边，不直接生成。
 * 行业来自工作区的 industry（接口给的），认不出来就用通用的那一组。这些只是起个头的例句，不是案例。
 */

import type { GenKind, GenMode } from '@/lib/gen'

export interface GenExample {
  kind: GenKind
  mode: GenMode
  title: string
  prompt: string
  ratio: string
}

type ShopKind = 'bakery' | 'coffee' | 'food' | 'beauty' | 'edu' | 'apparel' | 'generic'

function shopKind(industry: string | null | undefined): ShopKind {
  const text = industry || ''
  if (/面包|烘焙|蛋糕|甜品|糕点/.test(text)) return 'bakery'
  if (/咖啡|茶饮|奶茶|饮品/.test(text)) return 'coffee'
  if (/餐|饭|菜|火锅|小吃|烧烤|面馆|食/.test(text)) return 'food'
  if (/美甲|美容|美发|美睫|护肤|理发|造型/.test(text)) return 'beauty'
  if (/教育|培训|课程|辅导|画室|琴行/.test(text)) return 'edu'
  if (/服装|女装|男装|童装|饰品|鞋|包/.test(text)) return 'apparel'
  return 'generic'
}

const img = (title: string, prompt: string, ratio = '3:4'): GenExample => ({ kind: 'image', mode: 't2i', title, prompt, ratio })
const vid = (title: string, prompt: string, ratio = '9:16'): GenExample => ({ kind: 'video', mode: 't2v', title, prompt, ratio })

const EXAMPLES: Record<ShopKind, GenExample[]> = {
  bakery: [
    img('刚出炉的特写', '刚出炉的肉桂卷摆在原木托盘上，表面刷着糖霜，暖色的晨光从侧面照进来，近景特写'),
    img('一桌面包的俯拍', '俯拍一桌刚出炉的欧包和吐司，原木桌面，旁边一杯热拿铁，留白多一点', '1:1'),
    img('橱窗的样子', '面包店的玻璃橱窗，分层摆着各式面包，傍晚暖黄色的灯光，从店外往里看', '4:3'),
    vid('出炉的那一下', '烘焙师把一盘刚出炉的面包从烤箱里端出来，热气慢慢升起，镜头缓慢推近'),
  ],
  coffee: [
    img('一杯拿铁的特写', '一杯刚做好的热拿铁放在木质吧台上，奶泡上有拉花，午后的阳光照进来，近景特写'),
    img('靠窗的位置', '咖啡店靠窗的小圆桌，一杯咖啡和一本摊开的书，窗外是街道，光线柔和', '4:3'),
    img('今日豆子', '俯拍一小碟咖啡豆和一只手冲壶，浅色桌面，极简构图', '1:1'),
    vid('拉花的过程', '咖啡师往杯子里倒入奶泡做拉花，镜头从侧面缓慢推近到杯口'),
  ],
  food: [
    img('招牌菜特写', '一盘刚出锅的招牌菜放在粗陶盘里，热气腾腾，暖色的顶灯，近景特写'),
    img('一桌菜的俯拍', '俯拍一桌家常菜，木质餐桌，四副碗筷，画面丰盛', '1:1'),
    img('店里的晚上', '餐馆里坐满客人的晚上，暖黄色的灯光，从门口往里看的全景', '4:3'),
    vid('出锅的那一下', '厨师把炒好的菜从锅里盛到盘子里，热气升起，镜头缓慢推近'),
  ],
  beauty: [
    img('成品特写', '一双做好的通勤款美甲，手放在浅色的毛巾上，柔和均匀的光，近景特写'),
    img('店里的一角', '店里干净的操作台，工具摆放整齐，旁边一小盆绿植，光线明亮', '4:3'),
    img('款式合集', '俯拍一排不同颜色的甲油样板，白色桌面，极简构图', '1:1'),
    vid('做的过程', '美甲师给客人涂上最后一层亮油，镜头从侧面缓慢推近到指尖'),
  ],
  edu: [
    img('上课的样子', '明亮的教室里，老师在白板前讲课，几位学员认真听，白天的自然光', '4:3'),
    img('学员的作品', '俯拍一张书桌，摊开的笔记本和几支彩笔，一份刚完成的作业', '1:1'),
    img('教室的一角', '靠窗的书桌和一排书架，台灯亮着，安静的氛围'),
    vid('课堂片段', '学员在书桌前认真写字，窗外的光照在桌面上，镜头缓慢平移'),
  ],
  apparel: [
    img('新款特写', '一件新到的外套挂在木质衣架上，柔和的侧光，背景是浅色的墙，近景特写'),
    img('一身搭配', '俯拍一套叠放整齐的搭配：上衣、裤子、一双鞋和一只帆布包，浅色地面', '1:1'),
    img('店里的陈列', '店里的陈列架上挂着一排当季新款，橱窗透进来自然光', '4:3'),
    vid('上身的样子', '模特穿着新款外套在店里转身，镜头从全身缓慢推近到细节'),
  ],
  generic: [
    img('产品特写', '店里的招牌产品放在干净的桌面上，柔和的自然光，背景虚化，近景特写'),
    img('一组产品的俯拍', '俯拍几件摆放整齐的产品，浅色桌布，旁边一小盆绿植，极简构图', '1:1'),
    img('门店的样子', '店门口的全景，招牌亮着暖色的灯，傍晚的光线', '4:3'),
    vid('店里的一天', '清晨开门，镜头从店门口缓慢推进到店里，光线一点点亮起来'),
  ],
}

export function genExamples(industry: string | null | undefined): GenExample[] {
  return EXAMPLES[shopKind(industry)]
}

/** 描述框的占位符：这一类（图片或视频）的第一个例子 */
export function promptPlaceholder(industry: string | null | undefined, kind: GenKind): string {
  const hit = genExamples(industry).find((e) => e.kind === kind)
  return hit ? `比如：${hit.prompt}` : '说说想要什么样的画面'
}
