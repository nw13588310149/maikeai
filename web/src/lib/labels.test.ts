import { describe, expect, it } from 'vitest'

import {
  accountStateMeta,
  actionKindLabel,
  actionStateMeta,
  campaignStatusMeta,
  capabilityName,
  friendlyError,
  friendlyLiveText,
  friendlyText,
  hitExplanation,
  intentMeta,
  leadStatusMeta,
  platformName,
  splitTextByHits,
  translateErrorCode,
} from './labels'
import type { AccountState, ActionState, CampaignStatus, LeadStatus, TextCheckHit } from './types'

const FORBIDDEN_INTERNAL_WORDS = /\b(risk_paused|uncertain|runner|lease|need_login|rate_limited|captcha)\b/i

describe('状态与错误码文案映射', () => {
  it('所有账号状态都有人话标签，需要处理的状态给出具体指引且不暴露内部术语', () => {
    const states: AccountState[] = ['new', 'login_pending', 'active', 'need_login', 'paused', 'risk_paused', 'removed']
    for (const s of states) {
      const m = accountStateMeta(s)
      expect(m.label.length).toBeGreaterThan(0)
      expect(m.label).not.toMatch(FORBIDDEN_INTERNAL_WORDS)
      if (m.guide) expect(m.guide).not.toMatch(FORBIDDEN_INTERNAL_WORDS)
    }

    const captcha = accountStateMeta('risk_paused', 'captcha')
    expect(captcha.label).toBe('需要验证')
    expect(captcha.needsAction).toBe(true)
    expect(captcha.guide).toContain('去处理')

    const rate = accountStateMeta('risk_paused', 'rate_limited')
    expect(rate.label).toBe('触发限频')
    expect(rate.needsAction).toBe(true)
  })

  it('触达动作的 uncertain 翻译为“需要核对”并解释为何不自动重发', () => {
    const states: ActionState[] = ['draft', 'approved', 'queued', 'sending', 'sent', 'failed', 'uncertain', 'rejected', 'cancelled']
    for (const s of states) {
      const m = actionStateMeta(s)
      expect(m.label).not.toMatch(FORBIDDEN_INTERNAL_WORDS)
    }
    const u = actionStateMeta('uncertain')
    expect(u.label).toBe('需要核对')
    expect(u.needsAction).toBe(true)
    expect(u.guide).toContain('不会重发')
    expect(u.guide).toContain('原帖')
  })

  it('线索状态、意向分级、任务状态与平台名都能正确映射', () => {
    const leadStates: LeadStatus[] = ['new', 'qualified', 'unqualified', 'drafted', 'queued', 'contacted', 'replied', 'won', 'lost', 'ignored', 'duplicate']
    for (const st of leadStates) {
      expect(leadStatusMeta(st).label).not.toBe(st)
    }

    expect(intentMeta(null, 85).label).toBe('高意向')
    expect(intentMeta(null, 65).label).toBe('中意向')
    expect(intentMeta(null, 40).label).toBe('低意向')
    expect(intentMeta(null, 10).label).toBe('无意向')
    expect(intentMeta(null, null).label).toBe('未评估')

    const campStates: CampaignStatus[] = ['draft', 'active', 'paused', 'archived']
    for (const cs of campStates) expect(campaignStatusMeta(cs).label).not.toBe(cs)

    expect(platformName('xhs')).toBe('小红书')
    expect(platformName('douyin')).toBe('抖音')
    expect(platformName(null)).toBe('全部平台')
    expect(actionKindLabel('reply')).toBe('回复评论')
    expect(actionKindLabel('dm')).toBe('发送私信')
    expect(capabilityName('publish')).toBe('发布')
  })

  it('错误码翻译覆盖契约全部业务与执行端错误码', () => {
    const codes = [
      'need_login',
      'captcha',
      'rate_limited',
      'account_restricted',
      'target_gone',
      'not_allowed',
      'selector_broken',
      'timeout',
      'network',
      'browser_crashed',
      'unsupported',
      'subscription_required',
      'ai_quota_exceeded',
      'seat_limit',
      'plan_downgrade',
      'pair_code_invalid',
    ]
    for (const c of codes) {
      const msg = translateErrorCode(c)
      expect(msg.length).toBeGreaterThan(4)
      expect(msg).not.toMatch(FORBIDDEN_INTERNAL_WORDS)
    }
    expect(translateErrorCode('unknown_code', '自定义兜底')).toBe('自定义兜底')
  })

  it('面向商家的报错与实时日志自动清洗选择器键名、英文异常和内部术语', () => {
    const pubErr = friendlyError('selector_broken', '页面上没有 publish.video_input')
    expect(pubErr).not.toContain('publish.video_input')
    expect(pubErr).toContain('平台页面刚有调整')

    // 即使没有错误码（例如活动记录里的历史原文），也能拦截选择器键名和英文异常
    expect(friendlyError(null, '页面上没有 publish.video_input')).not.toContain('publish.video_input')
    expect(friendlyError(null, 'TargetClosedError: page closed')).not.toContain('TargetClosedError')
    expect(friendlyError('rejected', '视频时长不能超过 15 分钟')).toBe('视频时长不能超过 15 分钟')

    // 实时动作日志保留前缀，把括号里的技术报错换成人话
    const live = friendlyLiveText('没有成功：发布作品（页面上没有 publish.video_input）')
    expect(live).toContain('没有成功：发布作品')
    expect(live).not.toContain('publish.video_input')

    // 站内信把「执行端」统一成「脉客助手」
    expect(friendlyText('执行端没有确认这条内容是否已发出')).toBe('脉客助手没有确认这条内容是否已发出')
  })
})

describe('文本检查命中的高亮切分（splitTextByHits）', () => {
  it('空文本或无命中时原样返回', () => {
    expect(splitTextByHits('', [])).toEqual([])
    expect(splitTextByHits('正常合规的一段回复内容', [])).toEqual([{ text: '正常合规的一段回复内容' }])
    expect(splitTextByHits('超长内容', [{ word: '', kind: 'length', level: 'warn' }])).toEqual([{ text: '超长内容' }])
  })

  it('单个与多个不同位置命中词准确切分，并保留重复出现的所有位置', () => {
    const hits: TextCheckHit[] = [
      { word: '加我微信', kind: 'diversion', level: 'warn' },
      { word: '13800138000', kind: 'contact', level: 'block' },
    ]
    const segs = splitTextByHits('可以加我微信聊，电话13800138000，或者再加我微信。', hits)
    expect(segs.map((s) => ({ text: s.text, level: s.hit?.level }))).toEqual([
      { text: '可以', level: undefined },
      { text: '加我微信', level: 'warn' },
      { text: '聊，电话', level: undefined },
      { text: '13800138000', level: 'block' },
      { text: '，或者再', level: undefined },
      { text: '加我微信', level: 'warn' },
      { text: '。', level: undefined },
    ])
  })

  it('重叠命中时 block 级优先覆盖 warn 级', () => {
    const hits: TextCheckHit[] = [
      { word: '私信我微信号', kind: 'diversion', level: 'warn' },
      { word: '微信号', kind: 'contact', level: 'block' },
    ]
    const segs = splitTextByHits('欢迎私信我微信号咨询', hits)
    expect(segs.map((s) => ({ text: s.text, level: s.hit?.level }))).toEqual([
      { text: '欢迎', level: undefined },
      { text: '私信我', level: 'warn' },
      { text: '微信号', level: 'block' },
      { text: '咨询', level: undefined },
    ])
  })

  it('命中解释清晰区分拦截级与提醒级', () => {
    expect(hitExplanation({ word: 'wx123', kind: 'contact', level: 'block' })).toContain('修改后才能通过')
    expect(hitExplanation({ word: '私信我', kind: 'diversion', level: 'warn' })).toContain('勾选确认')
    expect(hitExplanation({ word: '', kind: 'length', level: 'warn' })).toContain('精简')
  })
})
