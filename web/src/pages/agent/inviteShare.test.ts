import { describe, expect, it } from 'vitest'

import { inviteCopies, inviteLink } from './inviteShare'

const EMOJI_RE = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u

describe('邀请链接与推荐文案', () => {
  it('生成带邀请码的注册链接', () => {
    expect(inviteLink('MKQH8291', 'https://app.maike.example')).toBe('https://app.maike.example/register?invite=MKQH8291')
  })

  it('有赠送天数时写明赠送规则，无赠送时不承诺赠送，且不含 emoji 与旧产品词', () => {
    const link = inviteLink('MKQH8291', 'https://app.maike.example')
    const withGift = inviteCopies({ link, code: 'MKQH8291', giftDays: 3, brand: '脉客星球' })
    expect(withGift).toHaveLength(3)
    for (const c of withGift) {
      expect(c.text).toContain(link)
      expect(c.text).toContain('MKQH8291')
      expect(c.text).toContain('3 天')
      expect(c.text).not.toMatch(EMOJI_RE)
      expect(c.text).not.toMatch(/\u6c34\u4e16\u754c|\u6258\u7ba1|\u6e38\u620f\u53f7/)
    }

    const noGift = inviteCopies({ link, code: 'MKQH8291', giftDays: 0, brand: '脉客星球' })
    for (const c of noGift) {
      expect(c.text).not.toContain('0 天')
      expect(c.text).not.toContain('赠送')
      expect(c.text).not.toMatch(EMOJI_RE)
    }
  })
})
