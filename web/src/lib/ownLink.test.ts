import { describe, expect, it } from 'vitest'

import { ctaLink, ctaLinkRisk } from './ownLink'

describe('引导话里的网址', () => {
  it('认得出带不带 http 的网址', () => {
    expect(ctaLink('注册送1天，到 jinhangyun.cn 就能试')).toBe('jinhangyun.cn')
    expect(ctaLink('到jinhangyun.cn就能试')).toBe('jinhangyun.cn')
    expect(ctaLink('详情见 https://jinhangyun.cn/start。')).toBe('https://jinhangyun.cn/start')
    expect(ctaLink('全角也算：ｊｉｎｈａｎｇｙｕｎ．ｃｎ')).toBe('jinhangyun.cn')
  })

  it('没有网址时返回 null，小数、日期、版本号不算', () => {
    expect(ctaLink('注册送1天，扫图里的码就能试')).toBeNull()
    expect(ctaLink('只要 19.90，2026.12.01 前有效，v2.10 版')).toBeNull()
    expect(ctaLink('')).toBeNull()
    expect(ctaLink(null)).toBeNull()
  })

  it('风险说明里写明是哪个网址、会怎样', () => {
    const text = ctaLinkRisk('jinhangyun.cn')
    expect(text).toContain('jinhangyun.cn')
    expect(text).toContain('限制账号')
  })
})
