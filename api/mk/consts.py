"""营销域的状态、错误码与任务种类（契约第 0、3、6 节）。代码里统一引用这里的常量。"""

from __future__ import annotations

# ───────────────────────── 平台 ─────────────────────────
PLATFORM_NAMES: dict[str, str] = {
    "xhs": "小红书",
    "douyin": "抖音",
    "kuaishou": "快手",
    "weibo": "微博",
    "tieba": "贴吧",
    "zhihu": "知乎",
    "bilibili": "B站",
    "fake": "假平台",      # 仅 APP_ENV != prod
}

# 能力：search 搜索内容 / comments 取评论 / reply 回复评论 / comment 发一级评论 / dm 私信 / inbox 同步回复与私信
CAPABILITIES = ("search", "user_posts", "comments", "reply", "comment", "dm", "inbox", "publish", "browse", "like", "favorite", "follow")
CAPABILITY_PUBLISH = "publish"

# 各平台当前已支持的能力，必须与执行端里对应适配器的 capabilities 一致。
# 空元组 = 还没有适配器，GET /platforms 里 enabled=false，界面置灰显示「即将支持」。
PLATFORM_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "xhs": ("search", "user_posts", "comments", "reply", "comment", "inbox", "publish", "browse", "like", "favorite", "follow"),
    # 没有 dm：执行端的抖音适配器没有实现私信和收件箱（runner/mkrunner/adapters/douyin），这里声明了网页就会让人授权一件做不了的事
    "douyin": ("search", "user_posts", "comments", "reply", "comment", "publish", "browse", "like", "favorite", "follow"),
    "kuaishou": (),
    "weibo": (),
    "tieba": (),
    "zhihu": (),
    "bilibili": (),
    "fake": tuple(cap for cap in CAPABILITIES if cap != "user_posts"),
}

# 给商家看的平台说明
PLATFORM_NOTES: dict[str, str] = {
    "xhs": "小红书网页端不能主动私信陌生人，只做评论区触达。",
    "douyin": "抖音对未互相关注的人私信条数有限制，私信只适合做开场白。",
    "fake": "仅用于本地联调和演示。",
}

# ───────────────────────── 平台账号 ─────────────────────────
ACCOUNT_NEW = "new"                         # 刚添加，还没登录
ACCOUNT_LOGIN_PENDING = "login_pending"     # 等用户扫码
ACCOUNT_ACTIVE = "active"                   # 正常，可调度
ACCOUNT_NEED_LOGIN = "need_login"           # 登录失效
ACCOUNT_PAUSED = "paused"                   # 用户手动暂停
ACCOUNT_RISK_PAUSED = "risk_paused"         # 风控暂停
ACCOUNT_REMOVED = "removed"                 # 已移除

# 账号用途（契约第 30.1 节）：运营号只发内容 / 获客号只找潜在客户 / 养号去和潜在客户互动 / 三样都做
PURPOSE_PUBLISH = "publish"
PURPOSE_ACQUIRE = "acquire"
PURPOSE_NURTURE = "nurture"
PURPOSE_BOTH = "both"
PURPOSES = (PURPOSE_PUBLISH, PURPOSE_ACQUIRE, PURPOSE_NURTURE, PURPOSE_BOTH)
# 找潜在客户用的账号、和潜在客户互动用的账号
SCOUT_PURPOSES = (PURPOSE_ACQUIRE, PURPOSE_BOTH)
NURTURE_PURPOSES = (PURPOSE_NURTURE, PURPOSE_BOTH)
# 每种用途登录哪个面：creator 是平台的创作者后台（只有发内容用得上），web 是普通用户看的网页版
PURPOSE_SURFACES: dict[str, tuple[str, ...]] = {
    PURPOSE_PUBLISH: ("creator",),
    PURPOSE_ACQUIRE: ("web",),
    PURPOSE_NURTURE: ("web",),
    PURPOSE_BOTH: ("creator", "web"),
}

RUNTIME_LOCAL = "local"
RUNTIME_CLOUD = "cloud"

MODE_REVIEW = "review"                      # 先确认再发
MODE_AUTO = "auto"                          # 自动发送

RUNNER_ONLINE_SECONDS = 90                  # last_seen_at 在这个时间内算在线

# ───────────────────────── 线索 ─────────────────────────
LEAD_NEW = "new"                            # 已采集未评估
LEAD_QUALIFIED = "qualified"                # 分数达到任务阈值
LEAD_UNQUALIFIED = "unqualified"
LEAD_DRAFTED = "drafted"                    # 有待确认的草稿
LEAD_QUEUED = "queued"                      # 已确认，等发送
LEAD_CONTACTED = "contacted"                # 已发出（结果不确定也算）
LEAD_REPLIED = "replied"                    # 对方有回应
LEAD_WON = "won"
LEAD_LOST = "lost"
LEAD_IGNORED = "ignored"                    # 人工忽略
LEAD_DUPLICATE = "duplicate"                # 这个人已经触达过或已在处理中
# 算「初级潜在客户」的状态：过了关键词（和可选的 AI）筛选，可以交给养号去互动
LEAD_PROSPECT_STATES = (LEAD_QUALIFIED, LEAD_DRAFTED, LEAD_QUEUED, LEAD_CONTACTED, LEAD_REPLIED)

# 养号互动的进度（契约第 30.2 节），记在线索上；空 = 还没安排
NURTURE_VISITING = "visiting"               # 已安排养号进对方主页
NURTURE_ENGAGING = "engaging"               # 进过主页了，点赞 / 评论在路上
NURTURE_DONE = "done"                       # 互动做完了
NURTURE_SKIPPED = "skipped"                 # 没做成：主页没有作品、这个人已经互动过等
NURTURE_ACTIONS = ("like", "comment", "follow")
NURTURE_POSTS = 6                           # 进主页时看最近几条作品
LIVE_WATCH_SECONDS = 20                     # 网页每次来看，往后续这么久的「有人在看」
LIVE_KEEP_DAYS = 3                          # 实时查看的记录留几天
LIVE_FRAME_MAX_BYTES = 400 * 1024
LIVE_FRAME_FRESH_SECONDS = 30               # 画面比这个旧就不算「实时」了

# ───────────────────────── 触达动作 ─────────────────────────
ACTION_DRAFT = "draft"
ACTION_APPROVED = "approved"
ACTION_QUEUED = "queued"                    # 已生成任务
ACTION_SENDING = "sending"                  # 执行端已领取
ACTION_SENT = "sent"
ACTION_FAILED = "failed"
ACTION_UNCERTAIN = "uncertain"              # 没能确认是否发出，等人工核对
ACTION_REJECTED = "rejected"
ACTION_CANCELLED = "cancelled"

# uq_action_once 的条件：这些状态下的首次触达占着「同一人同一种触达只做一次」的名额
ACTION_ONCE_STATES = (ACTION_DRAFT, ACTION_APPROVED, ACTION_QUEUED, ACTION_SENDING, ACTION_SENT, ACTION_UNCERTAIN)

ACTION_KIND_REPLY = "reply"                 # 回复评论
ACTION_KIND_COMMENT = "comment"             # 在内容下发一级评论
ACTION_KIND_DM = "dm"                       # 私信
# 评论/回复可带附图：从素材库选图片；私信不带图
ACTION_IMAGE_KINDS = (ACTION_KIND_REPLY, ACTION_KIND_COMMENT)
MAX_COMMENT_IMAGES = 1
# 从这个版本起脉客助手会在评论框里传图（传不上就整条失败）；更老的版本会只发文字
RUNNER_IMAGES_VERSION = "0.4.0"

ORIGIN_OUTREACH = "outreach"                # 首次触达
ORIGIN_FOLLOWUP = "followup"                # 收件箱跟进

# 自动回复我作品下的评论：多久看一次通知、第一次往回看多久、每次和上一次重叠多久（重叠的靠去重挡掉）
INBOX_INTERVAL_MIN = 10
INBOX_FIRST_LOOKBACK_HOURS = 24
INBOX_OVERLAP_MIN = 30

# ───────────────────────── 任务 ─────────────────────────
JOB_QUEUED = "queued"
JOB_LEASED = "leased"
JOB_DONE = "done"
JOB_FAILED = "failed"
JOB_UNCERTAIN = "uncertain"
JOB_CANCELLED = "cancelled"
JOB_EXPIRED = "expired"

KIND_LOGIN = "login"
KIND_CHECK_SESSION = "check_session"
KIND_SEARCH = "search"
KIND_USER_POSTS = "user_posts"              # 读对标账号主页上的作品
KIND_FETCH_COMMENTS = "fetch_comments"
KIND_REPLY_COMMENT = "reply_comment"
KIND_COMMENT = "comment"
KIND_SEND_DM = "send_dm"
KIND_SYNC_INBOX = "sync_inbox"
KIND_PUBLISH = "publish"
KIND_BROWSE = "browse"
KIND_LIKE = "like"
KIND_FAVORITE = "favorite"
KIND_FOLLOW = "follow"

# 写任务：max_attempts=1，任何情况下都不自动重试；租约过期记 uncertain
WRITE_KINDS = (KIND_REPLY_COMMENT, KIND_COMMENT, KIND_SEND_DM, KIND_PUBLISH, KIND_LIKE, KIND_FAVORITE, KIND_FOLLOW)
READ_KINDS = (KIND_SEARCH, KIND_USER_POSTS, KIND_FETCH_COMMENTS, KIND_SYNC_INBOX, KIND_CHECK_SESSION)
# 受 read_per_hour 限速的读任务：找客户时搜索、看主页、读评论
SCAN_READ_KINDS = (KIND_SEARCH, KIND_USER_POSTS, KIND_FETCH_COMMENTS)
# 一个读任务跑了多久就按几次算：每满这么多秒算一次，不满也算一次（读完全部评论的长任务按时长多算）
READ_UNIT_SECONDS = 240
# 获客任务 max_comments = 0 时下发的 limit：执行端一页页翻到底，直到没有下一页、到时限或碰到验证码
COMMENTS_ALL_LIMIT = 100000
# 活跃时段里上一轮读完、又搜到了新内容时，歇这么久就接着下一轮，不等 scan_interval_min
SCAN_REST_MINUTES = 60
# 碰到验证码、频繁、受限之后，这个号多少小时内不再搜索、读评论（重新登录也一样）
RISK_COOLDOWN_HOURS = 4
# 同一条内容的评论读过之后，这么久以内再搜到不重读
COMMENTS_REREAD_HOURS = 24
# 搜索排序每轮轮换，搜到的内容才不总是同一批
SEARCH_SORTS = ("general", "latest")
# 同一轮里相邻两个搜索词至少隔这么久（秒，随机取），连着秒搜几个词会招来验证码
SEARCH_GAP_SECONDS = (60, 180)
# 读得多的任务按量放宽租约，最长这么久
READ_LEASE_MAX_SECONDS = 1800

# 契约第 28 节的动作，以及哪种任务算哪个动作（入队前按这个查授权）
ACTIONS = ("browse", "like", "favorite", "follow", "comment", "reply", "dm", "publish")
TEXT_ACTIONS = ("comment", "reply", "dm")
JOB_ACTION = {
    KIND_REPLY_COMMENT: "reply",
    KIND_COMMENT: "comment",
    KIND_SEND_DM: "dm",
    KIND_PUBLISH: "publish",
    KIND_BROWSE: "browse",
    KIND_LIKE: "like",
    KIND_FAVORITE: "favorite",
    KIND_FOLLOW: "follow",
}

ACTIVITY_DONE = "done"
ACTIVITY_FAILED = "failed"
ACTIVITY_UNCERTAIN = "uncertain"
ACTIVITY_SKIPPED = "skipped"
ACTIVITY_PENDING = "pending_review"

JUDGE_BATCH = 12                            # 一次 judge 最多几条
JUDGE_CALLS = 6                             # 一次浏览最多 judge 几次
AI_UNITS_JUDGE = 1
QR_MAX_BYTES = 512 * 1024
QR_TTL_SECONDS = 60
ACTIVITY_KEEP_DAYS = 90

# 触达动作的种类 → 写任务的种类
ACTION_JOB_KIND = {
    ACTION_KIND_REPLY: KIND_REPLY_COMMENT,
    ACTION_KIND_COMMENT: KIND_COMMENT,
    ACTION_KIND_DM: KIND_SEND_DM,
}

# 优先级，越小越先
JOB_PRIORITY = {
    KIND_LOGIN: 1,
    KIND_REPLY_COMMENT: 3,
    KIND_COMMENT: 3,
    KIND_SEND_DM: 3,
    KIND_PUBLISH: 3,
    KIND_CHECK_SESSION: 5,
    KIND_SYNC_INBOX: 5,
    KIND_SEARCH: 7,
    KIND_USER_POSTS: 7,
    # 搜完一个词先把搜到的内容挨个看完评论，再搜下一个词
    KIND_FETCH_COMMENTS: 6,
    KIND_LIKE: 4,
    KIND_FAVORITE: 4,
    KIND_FOLLOW: 4,
    KIND_BROWSE: 8,
}

# 租约秒数；login 为 payload.timeout_s + 60
JOB_LEASE_SECONDS = {
    KIND_CHECK_SESSION: 120,
    KIND_SEARCH: 180,
    KIND_USER_POSTS: 180,
    KIND_FETCH_COMMENTS: 240,
    KIND_REPLY_COMMENT: 180,
    KIND_COMMENT: 180,
    KIND_SEND_DM: 180,
    KIND_PUBLISH: 900,
    KIND_SYNC_INBOX: 300,
    KIND_LIKE: 120,
    KIND_FAVORITE: 120,
    KIND_FOLLOW: 120,
}
LOGIN_TIMEOUT_SECONDS = 300
LOGIN_LEASE_EXTRA_SECONDS = 60
# 执行端碰到平台验证（验证码、短信验证）时停在当前页面等人处理（最多 10 分钟），网页弹窗提醒。扫码登录有自己的流程，不走这个
VERIFY_STAGES = ("verify", "verified", "verify_timeout")
VERIFY_WAIT_SECONDS = 660
# 「账号 X 在___时，平台弹出了验证」
VERIFY_DOING = {
    KIND_SEARCH: "搜索",
    KIND_FETCH_COMMENTS: "读评论",
    KIND_USER_POSTS: "看主页",
    KIND_REPLY_COMMENT: "回复评论",
    KIND_COMMENT: "发评论",
    KIND_SEND_DM: "发私信",
    KIND_PUBLISH: "发布内容",
    KIND_CHECK_SESSION: "检查登录",
    KIND_SYNC_INBOX: "看消息",
    KIND_LIKE: "点赞",
    KIND_FAVORITE: "收藏",
    KIND_FOLLOW: "关注",
    KIND_BROWSE: "浏览",
}

# 读任务遇到这些错误可以重试一次（max_attempts=2）
RETRYABLE_ERRORS = ("timeout", "network", "browser_crashed")

# ───────────────────────── 执行端上报的错误码 ─────────────────────────
ERR_NEED_LOGIN = "need_login"
ERR_CAPTCHA = "captcha"
ERR_RATE_LIMITED = "rate_limited"
ERR_ACCOUNT_RESTRICTED = "account_restricted"
ERR_TARGET_GONE = "target_gone"             # 内容或评论已删除
ERR_NOT_ALLOWED = "not_allowed"             # 对方关闭了评论或私信
ERR_REJECTED = "rejected"                   # 平台明确拒绝了这条内容（含违规词、发送失败提示等）
ERR_SELECTOR_BROKEN = "selector_broken"     # 页面结构变了
ERR_TIMEOUT = "timeout"
ERR_NETWORK = "network"
ERR_BROWSER_CRASHED = "browser_crashed"
ERR_UNSUPPORTED = "unsupported"
ERR_CANCELLED = "cancelled"
ERR_INTERNAL = "internal"

# 这些错误让账号进入风控暂停
RISK_ERRORS = (ERR_CAPTCHA, ERR_RATE_LIMITED, ERR_ACCOUNT_RESTRICTED)
# 这些错误说明目标没法再触达，线索记为 lost
DEAD_TARGET_ERRORS = (ERR_TARGET_GONE, ERR_NOT_ALLOWED)

# ───────────────────────── AI 额度（契约第 1 节） ─────────────────────────
AI_UNITS_SCORE = 1                          # 评估 1 条评论
AI_UNITS_DRAFT = 5                          # 起草 1 条话术
AI_UNITS_REPLY = 5                          # 回复建议
AI_UNITS_PROFILE = 10                       # AI 填产品档案
AI_UNITS_KEYWORDS = 10                      # AI 推荐关键词
