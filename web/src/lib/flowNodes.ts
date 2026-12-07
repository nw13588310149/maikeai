/**
 * 岗位的工作节点（高级模式），契约第 26 节；自己加的员工在链条上怎么排，第 26.3 节。
 * 这份文件前端和演示层（src/demo/workflow.ts）共用：类型、21 个系统节点的定义表、排顺序的几个函数。
 * 对商家只在团队页的高级模式里说「节点」「画布」。
 *
 * 契约没写、这里定下来的一条规矩（前端和演示层都按它排，真实后端要保持一致）：
 * 好几个自定义节点（或好几个员工）的 `after` 指向同一位时，**后放的紧跟在那一位后面**，
 * 也就是数组里靠后的排在前面。这样「加在这里」「挪到它后面」的结果总是紧挨着锚点。
 */

import { ROLE_ORDER, type Profile, type RoleKey, type StaffDef, type WorkflowDefinition } from './studio'

export type FlowNodeType = 'context' | 'ai' | 'media' | 'guard' | 'human' | 'rule' | 'browser' | 'evidence' | 'custom'
export type FlowNodeState = 'idle' | 'running' | 'waiting' | 'blocked' | 'off'
export type NodeParamKind = 'int' | 'enum' | 'multi' | 'tags' | 'times' | 'accounts' | 'text' | 'bool' | 'benchmarks' | 'image'

/**
 * 节点上的一个参数。`path` 一律是契约第 14.2 节白名单里的 path：
 * 当前值从 Workflow.definition 和 Profile 里读（用下面的 paramValue），保存走 POST /workflow/ops。
 * `min` / `max` 对 int 是取值范围，对 tags / times / multi 是个数范围。
 */
export interface NodeParam {
  path: string
  label: string
  kind: NodeParamKind
  min?: number
  max?: number
  step?: number
  unit?: string
  options?: { value: string; label: string }[]
  help?: string
  readonly?: boolean
  /** 只对 int：还可以取 0，表示「读完全部」「不限」，这里是那个勾选的说法 */
  zero_label?: string
}

/**
 * 开关对应的白名单字段：开 = 把 path 设成 on，关 = 设成 off。
 * 后三项是界面上的说法，契约里没有、后端可以不给：没有时开关旁边写节点的名称。
 */
export interface NodeToggle {
  path: string
  on: string | boolean
  off: string | boolean
  label?: string
  hint_on?: string
  hint_off?: string
}

export interface FlowNode {
  id: string
  name: string
  description: string
  type: FlowNodeType
  system: boolean
  enabled: boolean
  locked: boolean
  lock_reason: string | null
  /** 为空且未锁定 = 自定义节点自己的开关 */
  toggle: NodeToggle | null
  params: NodeParam[]
  /** 只有自定义节点有 */
  instruction: string | null
  state: FlowNodeState
  state_line: string | null
}

/** nodes 已按执行顺序排好。`role` 是岗位 key，或自己加的员工的 id（契约第 26.3 节） */
export interface RoleFlow {
  role: string
  nodes: FlowNode[]
}

/**
 * 商家自己加的节点在工作流定义里的存法（契约第 26.2 节）。`after` 是它排在哪个节点后面（系统节点或另一个自定义节点的 id）。
 * 员工没有系统节点，它排第一的节点 `after` 是空串。
 */
export interface CustomNodeDef {
  id: string
  name: string
  instruction: string
  enabled: boolean
  after: string
}

/** `definition.flows`：键是岗位 key 或员工 id；缺省等于没有自定义节点。 */
export type DefinitionFlows = Partial<Record<string, { custom: CustomNodeDef[] }>>

/** 每个岗位最多几个自定义节点 */
export const MAX_CUSTOM_NODES = 8
export const CUSTOM_NAME_MAX = 20
export const CUSTOM_INSTRUCTION_MAX = 300

/** 系统节点的固定部分；enabled、state、state_line 由后端（演示层）按当前数据填。 */
export interface SystemNodeDef {
  id: string
  name: string
  description: string
  type: Exclude<FlowNodeType, 'custom'>
  locked: boolean
  lock_reason: string | null
  toggle: NodeToggle | null
  params: NodeParam[]
}

// ───────── 参数（范围和选项取契约第 14.2 节白名单） ─────────

const P = {
  audience: { path: 'profile.audience', label: '卖给谁', kind: 'text', readonly: true, help: '这是品牌定位里的内容，这里只能看。想改，跟助手说一句就行。' },
  sellingPoints: { path: 'profile.selling_points', label: '卖点', kind: 'text', readonly: true, help: '这是品牌定位里的内容，这里只能看。想改，跟助手说一句就行。' },
  pillars: { path: 'plan.pillars', label: '内容方向', kind: 'tags', min: 1, max: 6, help: '1 到 6 个，每个不超过 20 字。选题在这几个方向里轮着出。' },
  topicsPerWeek: { path: 'plan.topics_per_week', label: '每周出几个选题', kind: 'int', min: 1, max: 14, step: 1, unit: '个', help: '1 到 14 个。出多少，创作就照着做多少。' },
  formats: {
    path: 'create.formats',
    label: '做哪几种内容',
    kind: 'multi',
    min: 1,
    options: [
      { value: 'image_text', label: '图文' },
      { value: 'mix_cut', label: '混剪视频' },
      { value: 'ai_video', label: 'AI 视频' },
    ],
    help: '至少选一种。',
  },
  tone: { path: 'profile.tone', label: '说话的语气', kind: 'text', max: 40, help: '比如「亲切自然」「专业一点」。写文案和起草回复用的是同一个语气。' },
  useAssets: {
    path: 'create.use_assets',
    label: '画面从哪来',
    kind: 'enum',
    options: [
      { value: 'prefer_upload', label: '优先用我上传的' },
      { value: 'ai_only', label: '全部用 AI 生成' },
      { value: 'upload_only', label: '只用我上传的' },
    ],
  },
  imagesPerPost: { path: 'create.images_per_post', label: '每条图文配几张图', kind: 'int', min: 1, max: 9, step: 1, unit: '张' },
  videoSeconds: { path: 'create.video_seconds', label: '视频多长', kind: 'int', min: 10, max: 60, step: 5, unit: '秒' },
  voice: { path: 'create.voice', label: '配音', kind: 'text', max: 40, help: '不填就用默认的配音。' },
  aiVideoPerWeek: { path: 'create.ai_video_per_week', label: '每周做几条 AI 视频', kind: 'int', min: 0, max: 7, step: 1, unit: '条' },
  accountIds: { path: 'publish.account_ids', label: '发到哪些账号', kind: 'accounts', help: '一个都不选 = 用所有可用的发布账号。' },
  slots: { path: 'publish.slots', label: '几点发', kind: 'times', min: 1, max: 6, help: '1 到 6 个时段。时段比每天的条数少时，会自动补上常用的时段。' },
  perDay: { path: 'publish.per_day', label: '每天发几条', kind: 'int', min: 1, max: 5, step: 1, unit: '条' },
  keywords: { path: 'engage.keywords', label: '搜哪些词', kind: 'tags', max: 20, help: '最多 20 个，每个不超过 30 字。写客人会搜的说法。' },
  benchmarks: { path: 'engage.benchmarks', label: '对标账号', kind: 'benchmarks', max: 20, help: '贴同行或同类账号的主页链接（小红书、抖音都行），会去看他们最近的作品，在评论区找有需要的人。最多 20 个。' },
  commentKeywords: { path: 'engage.comment_keywords', label: '评论里出现这些词才留下', kind: 'tags', max: 30, help: '最多 30 个，每个不超过 20 字。比如「多少钱」「怎么买」「求链接」。评论里带任意一个词就留下；一个都不填 = 不按词筛，读到的评论都往下走。' },
  maxItems: { path: 'engage.max_items', label: '每个词每轮看几条内容', kind: 'int', min: 1, max: 1000, step: 10, unit: '条', help: '1 到 1000 条，每个搜索词、每个对标账号都按这个数取。每条内容都要单独读一次评论，数越大一轮跑得越久，仍受每小时读取次数的限制。' },
  maxComments: { path: 'engage.max_comments', label: '每条内容最多读几条评论', kind: 'int', min: 20, max: 1000, step: 10, unit: '条', zero_label: '读完全部', help: '20 到 1000 条，或者勾上「读完全部」一页页翻到底。读得越多找到的人越多，每条内容花的时间也越长；碰到验证码会立刻停下。' },
  commentMaxAgeDays: { path: 'engage.comment_max_age_days', label: '只读最近几天的评论', kind: 'int', min: 1, max: 365, step: 1, unit: '天', zero_label: '不限', help: '1 到 365 天，或者勾上「不限」。更早的评论直接跳过。' },
  replyCta: { path: 'engage.reply_cta', label: '回复结尾引导话', kind: 'text', max: 30, help: '每条回复的最后都会接上这句，比如「注册送1天，扫图里的码就能试」。正文加这句一共不超过 60 字。不填就用「欢迎把你的情况发来，一起看看是否合适」。' },
  replyImageId: { path: 'engage.reply_image_id', label: '回复默认附图', kind: 'image', help: '从素材库选 1 张图，获客号起草的每条回复都自动带上它（比如邀请码图）。不选就只发文字。' },
  minScore: { path: 'engage.min_score', label: '意向分到多少才算潜在客户', kind: 'int', min: 0, max: 100, step: 5, unit: '分', help: 'AI 给每条评论打一个 0 到 100 的意向分。分数线越高越挑，留下的人越少。' },
  nurtureActions: {
    path: 'engage.nurture_actions',
    label: '养号进主页之后做什么',
    kind: 'multi',
    min: 1,
    options: [
      { value: 'like', label: '点赞' },
      { value: 'comment', label: '评论' },
      { value: 'follow', label: '关注' },
    ],
    help: '至少选一种。每个动作还要在养号的 AI 授权里打开，每天做几次也在那里定。',
  },
  actions: {
    path: 'engage.actions',
    label: '找到之后做什么',
    kind: 'multi',
    min: 1,
    options: [
      { value: 'reply', label: '回复评论' },
      { value: 'dm', label: '发私信' },
    ],
    help: '至少选一种。',
  },
} satisfies Record<string, NodeParam>

const locked = (reason: string) => ({ locked: true, lock_reason: reason, toggle: null })

/**
 * 契约第 26.1 节那张表的系统节点（获客岗位按第 30.2 节多了「按关键词筛评论」「养号去互动」两步），顺序就是执行顺序，`id` 在岗位内唯一。
 * 表里只写了「锁定」没给原因的节点，lock_reason 是按这一步的作用补的一句话。
 */
export const SYSTEM_NODES: Record<RoleKey, SystemNodeDef[]> = {
  planner: [
    { id: 'brief', name: '读取品牌定位', description: '先看你的店卖什么、卖给谁，后面的选题都围着它来。', type: 'context', ...locked('没有定位就没法选题'), params: [P.audience, P.sellingPoints] },
    { id: 'research', name: '整理客户问题', description: '按内容方向，整理客人常问、常搜的问题。', type: 'ai', ...locked('选题从这里来'), params: [P.pillars] },
    { id: 'topics', name: '生成选题', description: '把问题变成一周的题目，排到每一天。', type: 'ai', ...locked('这一步不做，创作就没有题目可写'), params: [P.topicsPerWeek] },
    { id: 'quality', name: '检查重复和事实', description: '去掉和之前重复的题目，不让题目里出现编出来的东西。', type: 'guard', ...locked('不编造价格、案例、资质'), params: [] },
  ],
  creator: [
    { id: 'brief', name: '读取选题', description: '拿到策划排好的题目和角度。', type: 'context', ...locked('没有选题就不知道写什么'), params: [] },
    { id: 'copy', name: '写文案', description: '按选题写标题、正文和话题标签。', type: 'ai', ...locked('每条内容都要有文案'), params: [P.formats, P.tone] },
    { id: 'media', name: '生成或选择素材', description: '从你上传的素材里挑，不够的由 AI 生成；视频在这一步配音、剪辑。', type: 'media', ...locked('每条内容都要有画面'), params: [P.useAssets, P.imagesPerPost, P.videoSeconds, P.voice, P.aiVideoPerWeek] },
    { id: 'quality', name: '内容检查', description: '检查敏感词和联系方式，用了 AI 画面的加上 AI 声明。', type: 'guard', ...locked('敏感词、联系方式、AI 声明'), params: [] },
  ],
  reviewer: [
    { id: 'check', name: '检查事实和风险', description: '给你看之前，先把可能出错、可能违规的地方标出来。', type: 'guard', ...locked('有风险的内容不能直接发'), params: [] },
    {
      id: 'approval',
      name: '等你确认',
      description: '做好的内容先给你看，你点通过才会发。关掉后检查通过就直接排期。',
      type: 'human',
      locked: false,
      lock_reason: null,
      toggle: {
        path: 'review.mode',
        on: 'manual',
        off: 'auto',
        label: '先让我确认',
        hint_on: '开着：每条内容都等你点头才会排期发布。',
        hint_off: '关着：检查没问题的内容直接排期发出去，不再等你。发出去之后撤不回来，想清楚再关。',
      },
      params: [],
    },
  ],
  publisher: [
    { id: 'account', name: '检查账号和脉客助手', description: '发之前确认账号还登录着、脉客助手在线。', type: 'guard', ...locked('账号掉线时不发'), params: [P.accountIds] },
    { id: 'schedule', name: '安排发布时间', description: '按你定的时段和每天条数，把确认过的内容排上日程。', type: 'rule', ...locked('内容要按时段排好才发'), params: [P.slots, P.perDay] },
    { id: 'publish', name: '在平台页面发布', description: '到点后，脉客助手在你的电脑上打开平台页面，把内容发出去。', type: 'browser', ...locked('发布岗位就是做这一步'), params: [] },
    { id: 'evidence', name: '保存截图和结果', description: '发完截一张图，连同链接和结果一起留下来。', type: 'evidence', ...locked('每次发布都留证'), params: [] },
  ],
  engager: [
    {
      id: 'scan',
      name: '找相关内容',
      description: '先看对标账号最近的作品，看完再按对你生意的了解到全网搜更多潜在客户。关掉就等于停掉整个获客岗位。',
      type: 'browser',
      locked: false,
      lock_reason: null,
      toggle: {
        path: 'engage.enabled',
        on: true,
        off: false,
        label: '找客户',
        hint_on: '开着：先看对标账号的作品，在评论区找人；看完再按你的生意（卖什么、卖给谁、在哪）到全网搜更多潜在客户。',
        hint_off: '关着：整个获客岗位停下来，不搜、不回复。下面的设置会留着。',
      },
      params: [P.keywords, P.benchmarks, P.maxItems],
    },
    { id: 'filter', name: '按关键词筛评论', description: '获客号把评论读回来，带关键词的留下，其余的不要。', type: 'rule', ...locked('评论读回来都先过这一步；不填词就是全留'), params: [P.commentKeywords, P.maxComments, P.commentMaxAgeDays] },
    {
      id: 'score',
      name: 'AI 再筛一遍',
      description: '让 AI 看一遍留下来的评论，过了分数线的才算潜在客户。',
      type: 'ai',
      locked: false,
      lock_reason: null,
      toggle: {
        path: 'engage.ai_filter',
        on: true,
        off: false,
        label: 'AI 再筛一遍',
        hint_on: '开着：AI 给每条评论打意向分，过了分数线的才算潜在客户。每条评论花 1 个 AI 额度。',
        hint_off: '关着：带关键词的评论直接算潜在客户，不花 AI 额度。没填关键词时，读到的每个人都会算进来。',
      },
      params: [P.minScore],
    },
    {
      id: 'draft',
      name: '获客号回复评论',
      description: '获客号在对方的评论下面回一句。关着的话获客号只找人，不说话。',
      type: 'ai',
      locked: false,
      lock_reason: null,
      toggle: {
        path: 'engage.scout_reply',
        on: true,
        off: false,
        label: '获客号回复评论',
        hint_on: '开着：获客号给每位潜在客户起草一句回复，发不发、要不要先给你看，按账号的 AI 授权来。',
        hint_off: '关着：获客号只负责找人，不回复、不互动，互动交给养号。',
      },
      params: [P.tone, P.replyCta, P.replyImageId],
    },
    { id: 'approval', name: '等你确认', description: '回复发出去之前给不给你看，按账号定。', type: 'human', ...locked('要不要先给你看，在账号的 AI 授权里按账号设'), params: [] },
    { id: 'send', name: '发出回复并留证', description: '用你的账号发出去，并截图留证。', type: 'browser', ...locked('回复发出去都要留证'), params: [P.actions] },
    {
      id: 'nurture',
      name: '养号去互动',
      description: '把潜在客户交给养号：进对方主页，给最近的作品点赞、留一句评论。',
      type: 'browser',
      locked: false,
      lock_reason: null,
      toggle: {
        path: 'engage.nurture_enabled',
        on: true,
        off: false,
        label: '养号去互动',
        hint_on: '开着：每位潜在客户安排一个养号去互动一次。需要至少一个用途是「养号」或「都做」的账号。',
        hint_off: '关着：只把潜在客户列出来，不去互动。',
      },
      params: [P.nurtureActions],
    },
  ],
}

// ───────── 读取参数的当前值 ─────────

/** 岗位和工作流阶段的对应关系（path 的第一段是阶段名）。 */
export const ROLE_STAGE: Record<RoleKey, 'plan' | 'create' | 'review' | 'publish' | 'engage'> = {
  planner: 'plan',
  creator: 'create',
  reviewer: 'review',
  publisher: 'publish',
  engager: 'engage',
}

/** 按白名单 path 取当前值：`profile.<键>` 读品牌定位，其余读对应阶段的配置。取不到返回 undefined。 */
export function paramValue(path: string, definition: WorkflowDefinition | null | undefined, profile: Profile | null | undefined): unknown {
  const dot = path.indexOf('.')
  if (dot < 0) return undefined
  const scope = path.slice(0, dot)
  const key = path.slice(dot + 1)
  if (scope === 'profile') return profile ? (profile as unknown as Record<string, unknown>)[key] : undefined
  const stage = definition?.stages?.find((s) => s.type === scope)
  return stage ? (stage as unknown as Record<string, unknown>)[key] : undefined
}

export function isRoleKey(v: string | null | undefined): v is RoleKey {
  return !!v && (ROLE_ORDER as string[]).includes(v)
}

/** 一个岗位（或一个自己加的员工）的自定义节点（定义里没有就是空）。 */
export function customNodesOf(definition: WorkflowDefinition | null | undefined, owner: string): CustomNodeDef[] {
  return definition?.flows?.[owner]?.custom ?? []
}

/** 这个岗位的系统节点；自己加的员工没有系统节点。 */
export function systemNodesOf(owner: string): SystemNodeDef[] {
  return isRoleKey(owner) ? SYSTEM_NODES[owner] : []
}

/**
 * 把一串「排在谁后面」的东西排出先后：固定的那些（系统节点、固定岗位）先后不变，
 * 其余的紧跟在它 `after` 指向的那一位后面；指向同一位的，数组里靠后的（后放的）排在前面；
 * `after` 是空串的排在最前面；`after` 指向的那一位不存在时排到最后。
 */
function orderByAfter(fixed: readonly string[], items: readonly { id: string; after: string }[]): string[] {
  const out: string[] = []
  const used = new Set<string>()
  const place = (id: string) => {
    out.push(id)
    used.add(id)
    for (let i = items.length - 1; i >= 0; i--) if (items[i].after === id && !used.has(items[i].id)) place(items[i].id)
  }
  for (let i = items.length - 1; i >= 0; i--) if (items[i].after === '' && !used.has(items[i].id)) place(items[i].id)
  for (const id of fixed) place(id)
  for (const it of items) if (!used.has(it.id)) place(it.id)
  return out
}

/**
 * 把系统节点和自定义节点按执行顺序排好。`owner` 是岗位 key 或员工 id（员工没有系统节点，全是自定义节点）。
 */
export function orderNodeIds(owner: string, custom: CustomNodeDef[]): string[] {
  return orderByAfter(
    systemNodesOf(owner).map((n) => n.id),
    custom,
  )
}

// ───────── 自己加的员工在链条上的位置（契约第 26.3 节） ─────────

/** 链条上的一位：固定岗位，或自己加的员工。 */
export interface ChainMember {
  kind: 'role' | 'staff'
  id: string
}

/** 整条链的先后：五个固定岗位按固定顺序，自己加的员工紧跟在它 `after` 指向的那一位后面。 */
export function chainOrder(staff: readonly StaffDef[] | null | undefined): ChainMember[] {
  return orderByAfter(ROLE_ORDER, staff ?? []).map((id) => ({ kind: isRoleKey(id) ? ('role' as const) : ('staff' as const), id }))
}

/**
 * 员工的要求交给谁的 AI 执行：它前面最近的那个固定岗位。
 * 员工只能接在某一位后面，所以前面一定有固定岗位；数据不对时退回到策划。
 */
export function hostRoleOf(staffId: string, staff: readonly StaffDef[] | null | undefined): RoleKey {
  let host: RoleKey = 'planner'
  for (const m of chainOrder(staff)) {
    if (m.kind === 'role') host = m.id as RoleKey
    else if (m.id === staffId) return host
  }
  return host
}

/**
 * 一条补充要求交给某个固定岗位之后会影响什么（契约第 26.2、26.3 节的「作用」）。
 * 发布岗位不改内容，所以接在它后面的只做备注。
 */
export const HOST_EFFECT: Record<RoleKey, { does: string; note_only: boolean }> = {
  planner: { does: '出选题的时候照着做', note_only: false },
  creator: { does: '写稿和分镜的时候照着做', note_only: false },
  reviewer: { does: '看稿的时候多查这一项，只提示、不拦截', note_only: false },
  publisher: { does: '只做备注，不影响发布', note_only: true },
  engager: { does: '起草回复的时候照着做', note_only: false },
}

/** 节点类型写给商家看的叫法（契约第 26.1 节的 type）。 */
export const NODE_TYPE_NAMES: Record<FlowNodeType, string> = {
  context: '读资料',
  ai: 'AI 处理',
  media: '做素材',
  guard: '检查',
  human: '等你拍板',
  rule: '按规则安排',
  browser: '平台操作',
  evidence: '留证',
  custom: '你加的要求',
}
