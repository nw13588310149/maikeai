import { describe, expect, it } from 'vitest'

import type { Grants, Routine } from '@/lib/automation'

import { routinePreview, topicSuggestions, windowName, windowsProblem } from './routine'

const routine: Routine = {
  enabled: true,
  topics: ['烘焙', '社区美食'],
  windows: [
    { start: '12:00', end: '13:00' },
    { start: '20:00', end: '22:00' },
  ],
  session_minutes: 10,
  sessions_per_day: 2,
}

const grant = (enabled: boolean, daily: number, mode: 'review' | 'auto' | null = null) => ({ enabled, daily, mode, granted_at: enabled ? '2026-12-01T00:00:00Z' : null })

describe('日常互动的预览', () => {
  it('和工单里的例句一致', () => {
    const grants: Grants = { browse: grant(true, 20), like: grant(true, 15), favorite: grant(false, 5) }
    expect(routinePreview(routine, grants)).toBe('每天 2 次，每次约 10 分钟，在午饭和晚上，看『烘焙』『社区美食』相关的内容；看到合适的会点赞（每天最多 15 个）。')
  })

  it('没开别的授权时说只看不动；没设话题时看平台推荐的', () => {
    expect(routinePreview({ ...routine, topics: [] }, { browse: grant(true, 20) })).toBe('每天 2 次，每次约 10 分钟，在午饭和晚上，看平台推荐给你的内容；只看不动，不点赞也不留言。')
  })

  it('评论按方式说清楚：先给你看 / 直接发', () => {
    const base: Grants = { browse: grant(true, 60), like: grant(true, 15), favorite: grant(true, 5) }
    expect(routinePreview(routine, { ...base, comment: grant(true, 5, 'review') })).toContain('看到合适的会点赞（每天最多 15 个）、收藏（每天最多 5 条）；想留的评论每条先给你看（每天最多 5 条）。')
    expect(routinePreview(routine, { ...base, comment: grant(true, 3, 'auto') })).toContain('还会留评论（每天最多 3 条，检查通过就直接发）')
  })

  it('次数乘时长超过浏览的每日上限时补一句', () => {
    const text = routinePreview({ ...routine, sessions_per_day: 4, session_minutes: 30 }, { browse: grant(true, 20) })
    expect(text.endsWith('浏览每天最多 20 分钟，到了就不再看。')).toBe(true)
  })

  it('话题多于三个时只列前三个', () => {
    expect(routinePreview({ ...routine, topics: ['一', '二', '三', '四'] }, {})).toContain('看『一』『二』『三』等 4 个话题相关的内容')
  })
})

describe('时段', () => {
  it('按开始时间叫出大概的时候', () => {
    expect(['07:30', '09:00', '12:00', '15:00', '18:00', '20:00'].map((start) => windowName({ start, end: '23:00' }))).toEqual(['早上', '上午', '午饭', '下午', '傍晚', '晚上'])
  })

  it('要落在活跃时段里，结束晚于开始，1 到 3 段', () => {
    expect(windowsProblem(routine.windows, '09:00', '22:30')).toBeNull()
    expect(windowsProblem([], '09:00', '22:30')).toBe('至少留一个时段。')
    expect(windowsProblem([{ start: '13:00', end: '12:00' }], '09:00', '22:30')).toContain('结束时间要晚于开始时间')
    expect(windowsProblem([{ start: '08:00', end: '09:30' }], '09:00', '22:30')).toContain('超出了团队的活跃时段（09:00–22:30）')
    expect(windowsProblem([{ start: '21:00', end: '23:00' }], '09:00', '22:30')).toContain('超出了团队的活跃时段')
    expect(windowsProblem([...routine.windows, ...routine.windows], '09:00', '22:30')).toBe('时段最多 3 段。')
    expect(windowsProblem([{ start: '', end: '12:00' }], '09:00', '22:30')).toBe('每个时段都要填上开始和结束时间。')
  })
})

describe('建议话题', () => {
  it('从行业和内容方向带出来，去掉已经加了的和太长的', () => {
    const out = topicSuggestions({ industry: '社区面包店', region: '杭州', pillars: ['每日出炉', '社区面包店', '一个超过二十个字的内容方向名字实在是太长了不能当话题'] }, ['每日出炉'])
    expect(out).toEqual(['社区面包店', '杭州社区面包店'])
  })
})
