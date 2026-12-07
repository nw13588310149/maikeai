/** 邀请好友：邀请链接与三种发给同行的推荐文案（不含 emoji，不含游戏概念）。 */

export const inviteLink = (code: string, origin = typeof window !== 'undefined' ? window.location.origin : '') =>
  `${origin}/register?invite=${code}`

export type InviteCopyId = 'gift' | 'scene' | 'short'
export interface InviteCopy {
  id: InviteCopyId
  name: string
  text: string
}

/**
 * 生成发给同行的三种推荐文案：
 * - 赠送天数为 0 时不承诺赠送；
 * - 链接单独占一行方便聊天软件识别点击；
 * - 不出现夸张效果承诺或 emoji。
 */
export function inviteCopies({
  link,
  code,
  giftDays,
  brand = '脉客星球',
}: {
  link: string
  code: string
  giftDays: number
  brand?: string
}): InviteCopy[] {
  const gift = giftDays > 0
  const tail = `邀请码：${code}（点开链接会自动填入）`
  return [
    {
      id: 'gift',
      name: gift ? '送试用' : '直接介绍',
      text: [
        gift ? `【${brand}·社媒获客工作台】送你 ${giftDays} 天额外试用时长` : `【${brand}·社媒获客工作台】推荐一个社媒线索筛选工具`,
        '按关键词自动采集小红书、抖音评论区，AI 给意向打分并起草自然回复，人工审核通过后再按保守间隔发送。',
        gift ? `通过我的链接注册，双方各顺延 ${giftDays} 天套餐时长：` : '通过我的链接即可注册体验：',
        link,
        tail,
      ].join('\n'),
    },
    {
      id: 'scene',
      name: '聊场景',
      text: [
        '每天手动翻帖子找意向客户太耗时，最近在用这款工作台。',
        '本地电脑运行执行端，账号登录态留在自己电脑里，AI 负责挑出高意向评论和写初稿，自己批量确认后排队发出，每条都有截图留证。',
        gift ? `用我的链接注册，你我各得 ${giftDays} 天时长：` : '想试试可以从这里注册：',
        link,
        tail,
      ].join('\n'),
    },
    {
      id: 'short',
      name: '一句话',
      text: [
        gift
          ? `${brand}社媒获客工作台：关键词采评、AI 评分起草、本地安全限速发送。点链接注册各得 ${giftDays} 天时长：`
          : `${brand}社媒获客工作台：关键词采评、AI 评分起草、本地安全限速发送。点链接体验：`,
        link,
        `邀请码：${code}`,
      ].join('\n'),
    },
  ]
}
