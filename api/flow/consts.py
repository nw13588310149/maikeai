"""对话与工作流的状态、岗位和额度单价（契约第 13.4、14 节）。代码里统一引用这里的常量。"""

from __future__ import annotations

# ───────────────────────── 会话 ─────────────────────────
SESSION_GUEST = "guest"                     # 未注册会话
SESSION_MAIN = "main"                       # 工作区的主会话
SESSION_THREAD = "thread"                   # 团队搭好之后另开的对话（契约第 25.2 节）
WORKSPACE_KINDS: tuple[str, ...] = (SESSION_MAIN, SESSION_THREAD)

THREAD_LIMIT = 50                           # 每个工作区最多几条对话（含主对话）
THREAD_TITLE_MAX = 30                       # 手动改的标题最长几个字
AUTO_TITLE_CHARS = 16                       # 没手动改过时，标题取第一条用户消息的前几个字
MAIN_TITLE = "主对话"                        # 主对话没起名时显示的标题
NEW_TITLE = "新对话"                         # 另开的对话还没说话时显示的标题
LAST_TEXT_CHARS = 60                        # 对话列表里最后一句话的摘要长度
THREAD_OPENING = "想调整什么、想做什么，直接说。比如「每天发 2 条」「帮我写一条关于周末新品的」，或者问我今天的战报。"
MAX_ATTACHMENTS = 4                         # 一句话最多带几张图
HISTORY_FETCH = 40                          # 取对话历史时最多读几条，交给模型前再按字数预算截断
FACTS_MAX_CHARS = 3500                      # 事实摘要序列化之后的字数上限

PHASE_INTERVIEW = "interview"               # 访谈中
PHASE_CARD = "card"                         # 定位卡已出，等用户点搭建
PHASE_BUILDING = "building"                 # 正在搭建
PHASE_READY = "ready"                       # 团队已搭好，日常对话

ROLE_USER = "user"
ROLE_ASSISTANT = "assistant"

MESSAGE_MAX_CHARS = 500                     # 用户一条消息的长度上限
HISTORY_TURNS = 12                          # 传给模型的最近对话条数
STATE_MESSAGES = 50                         # GET /assistant 返回的最近消息数

# ───────────────────────── 卡片 ─────────────────────────
CARD_BRAND = "brand_card"
CARD_TEAM = "team"
CARD_GIFT = "gift"
CARD_CHANGE = "change"
CARD_CONTENT = "content"
CARD_CHECKLIST = "checklist"
CARD_REPORT = "report"
CARD_GENERATION = "generation"

# ───────────────────────── 流式事件 ─────────────────────────
EVENT_STEP = "step"
EVENT_DELTA = "delta"
EVENT_CONTENT = "content"
EVENT_STATE = "state"
EVENT_MESSAGE = "message"
EVENT_ERROR = "error"
EVENT_DONE = "done"

STEP_RUNNING = "running"
STEP_DONE = "done"
STEP_FAILED = "failed"

# 搭建时的步骤（POST /assistant/start），顺序固定
BUILD_STEPS: tuple[tuple[str, str], ...] = (
    ("profile", "保存品牌定位"),
    ("workflow", "搭建团队"),
    ("topics", "策划本周选题"),
    ("write", "写 3 条成品图文"),
    ("images", "安排配图"),
)

# ───────────────────────── 工作流 ─────────────────────────
WORKFLOW_ACTIVE = "active"
WORKFLOW_PAUSED = "paused"

GIFT_NONE = "none"
GIFT_RUNNING = "running"
GIFT_DONE = "done"
GIFT_POSTS = 3                              # 见面礼的成品图文条数

STAGE_PLAN = "plan"
STAGE_CREATE = "create"
STAGE_REVIEW = "review"
STAGE_PUBLISH = "publish"
STAGE_ENGAGE = "engage"
STAGES: tuple[str, ...] = (STAGE_PLAN, STAGE_CREATE, STAGE_REVIEW, STAGE_PUBLISH, STAGE_ENGAGE)

REVIEW_MANUAL = "manual"                    # 先确认再发布
REVIEW_AUTO = "auto"

USE_ASSETS = ("prefer_upload", "ai_only", "upload_only")

# publish.per_day 大于时段个数时，从这里按顺序补
DEFAULT_SLOTS: tuple[str, ...] = ("12:00", "20:00", "18:30", "21:30", "08:00")

SOURCE_SYSTEM = "system"
SOURCE_AI = "ai"
SOURCE_USER = "user"
SOURCE_UNDO = "undo"

# 岗位：对外的叫法。key 与阶段一一对应
ROLE_PLANNER = "planner"
ROLE_CREATOR = "creator"
ROLE_REVIEWER = "reviewer"
ROLE_PUBLISHER = "publisher"
ROLE_ENGAGER = "engager"
ROLES: tuple[tuple[str, str, str], ...] = (
    (ROLE_PLANNER, "策划", STAGE_PLAN),
    (ROLE_CREATOR, "创作", STAGE_CREATE),
    (ROLE_REVIEWER, "你来拍板", STAGE_REVIEW),
    (ROLE_PUBLISHER, "发布", STAGE_PUBLISH),
    (ROLE_ENGAGER, "获客", STAGE_ENGAGE),
)

ROLE_WORKING = "working"                    # 正在做事
ROLE_IDLE = "idle"                          # 今天的事做完了
ROLE_WAITING = "waiting"                    # 等用户
ROLE_BLOCKED = "blocked"                    # 缺条件
ROLE_OFF = "off"                            # 没开启

# 日常对话里 AI 可以提出的动作
ACTION_CREATE_CONTENT = "create_content"
ACTION_PLAN_TOPICS = "plan_topics"
ACTION_PAUSE = "pause"
ACTION_RESUME = "resume"
ACTION_UNDO = "undo"                        # 「改回去」：撤销最近一次修改
ACTION_GENERATE = "generate"                # 单独生成一张图或一段视频（契约第 25.2、27 节）

# 日常对话里真实执行过的步骤（落在助手消息的 steps 上）。key 与前端演示用的一致，界面据此判断能不能重新回答
CHAT_STEP_APPLY = ("apply", "调整团队")
CHAT_STEP_UNDO = ("undo", "撤销上一次修改")
CHAT_STEP_PAUSE = ("pause", "暂停团队")
CHAT_STEP_RESUME = ("resume", "恢复团队")
CHAT_STEP_CREATE = ("create", "交给创作")
CHAT_STEP_TOPICS = ("topics", "策划选题")
CHAT_STEP_GENERATE_IMAGE = ("generate", "提交图片生成")
CHAT_STEP_GENERATE_VIDEO = ("generate", "提交视频生成")
# 丢掉这些步骤做完了的消息就等于重做一遍：改了设置的（撤销、暂停、恢复）和已经让团队做了事的（做内容、生成、补选题）
REWIND_SETTING_STEPS = ("undo", "pause", "resume")
REWIND_ACTED_STEPS = ("create", "generate", "topics")

# ───────────────────────── 选题 ─────────────────────────
TOPIC_PLANNED = "planned"
TOPIC_USED = "used"
TOPIC_SKIPPED = "skipped"

TOPIC_ORIGIN_AI = "ai"
TOPIC_ORIGIN_USER = "user"
TOPIC_ORIGIN_GIFT = "gift"

PLAN_WINDOW_DAYS = 7                        # 选题往后排几天

# ───────────────────────── 启动清单 ─────────────────────────
# （key，label，cta_label，cta_path）：写法以契约第 22.3 节的表为准，前端保证这些路径长期有效
CHECKLIST: tuple[tuple[str, str, str, str], ...] = (
    ("profile", "明确定位", "看定位", "/team"),
    ("team", "搭建团队", "看团队", "/team"),
    ("account", "连接发布账号", "去连接", "/accounts?connect=1"),
    ("approve", "确认第一条内容", "去看看", "/content?stage=review"),
    ("publish", "发出第一条内容", "看排期", "/content?view=calendar"),
)

# ───────────────────────── AI 额度（契约第 13.4 节） ─────────────────────────
AI_UNITS_CHAT = 1                           # 助手对话 1 轮
AI_UNITS_CHAT_IMAGE = 2                     # 对话带的图交给看图模型时每张另计（按「素材分析 1 个」）
AI_UNITS_CARD = 10                          # 生成或重新生成品牌定位卡
AI_UNITS_TOPICS = 10                        # 生成一批选题
