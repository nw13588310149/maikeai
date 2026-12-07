import { describe, expect, it } from 'vitest'

import { provinceOf } from './province'

describe('评论属地收成省份', () => {
  it('省、城市、海外都能认', () => {
    expect(provinceOf('IP属地：广东')).toBe('广东')
    expect(provinceOf('杭州')).toBe('浙江')
    expect(provinceOf('吉林省')).toBe('吉林')
    expect(provinceOf('美国')).toBe('海外')
    expect(provinceOf('')).toBe('')
    expect(provinceOf('不知道哪')).toBe('')
  })
})
