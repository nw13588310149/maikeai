import type { RoleKey } from '@/lib/studio'

export interface RoleCapability {
  title: string
  brief: string
  actions: string[]
  quality: string
}

/**
 * 岗位的专业工作法。这里写的是可检查的职责和质量门禁，具体参数仍由工作流和接口返回。
 * 设计参考公开的多智能体社媒工作流、提示注入防护和人机协作实践，未复制第三方提示词。
 */
export const ROLE_CAPABILITIES: Record<RoleKey, RoleCapability> = {
  planner: {
    title: '研究与选题',
    brief: '把商家的定位拆成客户听得懂、团队做得出的内容方向。',
    actions: ['按客户问题拆内容方向', '去重已有标题，安排一周节奏', '把每个选题写成可执行的切入角度'],
    quality: '不编造价格、案例、资质和结果。',
  },
  creator: {
    title: '内容与素材',
    brief: '先用商家真实素材，再按平台生成图文、混剪和 AI 视频。',
    actions: ['把选题变成标题、正文、话题和封面字', '为每个镜头生成画面、字幕和旁白说明', '生成后检查敏感词、联系方式和 AI 声明'],
    quality: '缺素材时明确告诉你，不用假图冒充实拍。',
  },
  reviewer: {
    title: '质量与拍板',
    brief: '把平台风险和商家判断留在发布前，给每条内容一个清楚的决定点。',
    actions: ['检查文案和素材是否符合品牌定位', '标出必须修改和建议修改的地方', '记录通过、拒绝、撤销和不确定结果'],
    quality: '默认先确认再发布，自动模式也保留记录。',
  },
  publisher: {
    title: '账号与发布',
    brief: '在商家自己的浏览器和账号里，按排期、上限和间隔执行。',
    actions: ['检查账号登录和脉客助手在线状态', '按平台能力选择账号、时间和发布形式', '发布后保存截图，无法确认时交给人工核对'],
    quality: '写操作失败不自动重试，避免重复发布。',
  },
  engager: {
    title: '发现与沟通',
    brief: '从公开内容和评论里找真实需求，低频、分层、可追溯地沟通。',
    actions: ['按关键词找相关内容并过滤黑名单', '结合商家意向信号给线索评分', '先起草回复，商家确认后再执行'],
    quality: '遇到验证码、限流或平台限制立即停下并提醒。',
  },
}
