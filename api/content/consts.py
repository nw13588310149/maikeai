"""素材、内容、发布的状态与额度单价（契约第 13.4、14、18 节）。代码里统一引用这里的常量。"""

from __future__ import annotations

# ───────────────────────── 内容形式 ─────────────────────────
FORMAT_IMAGE_TEXT = "image_text"            # 图文笔记
FORMAT_MIX_CUT = "mix_cut"                  # 真实素材混剪短视频
FORMAT_AI_VIDEO = "ai_video"                # 纯 AI 生成视频
FORMATS: tuple[str, ...] = (FORMAT_IMAGE_TEXT, FORMAT_MIX_CUT, FORMAT_AI_VIDEO)
VIDEO_FORMATS: tuple[str, ...] = (FORMAT_MIX_CUT, FORMAT_AI_VIDEO)

FORMAT_NAMES: dict[str, str] = {
    FORMAT_IMAGE_TEXT: "图文笔记",
    FORMAT_MIX_CUT: "混剪视频",
    FORMAT_AI_VIDEO: "AI 视频",
}

# 发给执行端的发布形式：图文 / 视频
POST_IMAGE_TEXT = "image_text"
POST_VIDEO = "video"

# ───────────────────────── 内容 ─────────────────────────
CONTENT_GENERATING = "generating"           # 制作中
CONTENT_DRAFT = "draft"                     # 待确认
CONTENT_APPROVED = "approved"               # 已确认
CONTENT_REJECTED = "rejected"
CONTENT_FAILED = "failed"                   # 制作失败，可重新生成
CONTENT_ARCHIVED = "archived"               # 已删除

ORIGIN_GIFT = "gift"                        # 见面礼，不计额度
ORIGIN_PLAN = "plan"                        # 按选题自动做的
ORIGIN_CHAT = "chat"                        # 对话里让做的
ORIGIN_MANUAL = "manual"                    # 用户手动新建

# 看板栏位
STAGE_PRODUCING = "producing"
STAGE_REVIEW = "review"
STAGE_SCHEDULED = "scheduled"
STAGE_PUBLISHED = "published"
STAGE_PROBLEM = "problem"
BOARD_STAGES: tuple[str, ...] = (STAGE_PRODUCING, STAGE_REVIEW, STAGE_SCHEDULED, STAGE_PUBLISHED, STAGE_PROBLEM)

# 制作步骤
STEP_WRITE = "write"
STEP_SCRIPT = "script"
STEP_IMAGES = "images"
STEP_CLIPS = "clips"
STEP_VOICE = "voice"
STEP_COMPOSE = "compose"
STEP_COVER = "cover"

STEP_LABELS: dict[str, str] = {
    STEP_WRITE: "写文案",
    STEP_SCRIPT: "写脚本",
    STEP_IMAGES: "配图",
    STEP_CLIPS: "生成画面",
    STEP_VOICE: "配音",
    STEP_COMPOSE: "剪辑合成",
    STEP_COVER: "做封面",
}

# 各形式的步骤顺序
FORMAT_STEPS: dict[str, tuple[str, ...]] = {
    FORMAT_IMAGE_TEXT: (STEP_WRITE, STEP_IMAGES, STEP_COVER),
    FORMAT_MIX_CUT: (STEP_SCRIPT, STEP_VOICE, STEP_COMPOSE, STEP_COVER),
    FORMAT_AI_VIDEO: (STEP_SCRIPT, STEP_CLIPS, STEP_VOICE, STEP_COMPOSE, STEP_COVER),
}
# 直接用现成视频素材做内容时的步骤（不写分镜、不重剪、不重新生成视频）
FIXED_VIDEO_STEPS: tuple[str, ...] = (STEP_WRITE, STEP_COVER)

PROGRESS_PENDING = "pending"
PROGRESS_RUNNING = "running"
PROGRESS_DONE = "done"
PROGRESS_FAILED = "failed"
PROGRESS_SKIPPED = "skipped"

# 重新生成的范围（POST /contents/{id}/regenerate）
PART_TEXT = "text"
PART_IMAGES = "images"
PART_VIDEO = "video"
PART_ALL = "all"

TITLE_MAX = 20                              # 标题字数（按最严的平台）
BODY_MAX = 1000
MAX_IMAGES = 9
MAX_PRODUCING = 3                           # 每个工作区同时在做的内容条数（自动制作时）

# ───────────────────────── 发布记录 ─────────────────────────
PUB_SCHEDULED = "scheduled"                 # 已排期
PUB_QUEUED = "queued"                       # 已生成任务
PUB_PUBLISHING = "publishing"               # 执行端已领取
PUB_PUBLISHED = "published"
PUB_FAILED = "failed"
PUB_UNCERTAIN = "uncertain"                 # 没能确认是否发出，等人工核对
PUB_CANCELLED = "cancelled"

# uq_publication_once 的条件：这些状态占着「同一条内容在同一个账号只发一次」的名额
PUB_ONCE_STATES = (PUB_SCHEDULED, PUB_QUEUED, PUB_PUBLISHING, PUB_PUBLISHED, PUB_UNCERTAIN)
PUB_PENDING_STATES = (PUB_SCHEDULED, PUB_QUEUED, PUB_PUBLISHING)
PUB_PROBLEM_STATES = (PUB_FAILED, PUB_UNCERTAIN)
# 到点后这么多分钟还没发出去（额度满了、执行端离线等）：顺延到下一个时段，不在随便哪个钟点补发。
# 要比两条之间的发布间隔（publish_gap_s，默认 30 分钟）长，正常排队等间隔的不能被顺延
PUB_MISSED_GRACE_MINUTES = 90

PUBLICATION_RANGE_DAYS = 62                 # GET /publications 最长的日期范围

# ───────────────────────── 素材 ─────────────────────────
ASSET_IMAGE = "image"
ASSET_VIDEO = "video"
ASSET_AUDIO = "audio"

SOURCE_UPLOAD = "upload"                    # 用户上传
SOURCE_AI = "ai"                            # 模型生成
SOURCE_COVER = "cover"                      # 封面
SOURCE_RENDER = "render"                    # 合成成品
SOURCE_VOICE = "voice"                      # 配音

ASSET_PROCESSING = "processing"
ASSET_READY = "ready"
ASSET_FAILED = "failed"

# 上传限制：种类 → （允许的 mime，大小上限）
UPLOAD_LIMITS: dict[str, tuple[tuple[str, ...], int]] = {
    ASSET_IMAGE: (("image/jpeg", "image/png", "image/webp"), 20 * 1024 * 1024),
    ASSET_VIDEO: (("video/mp4", "video/quicktime"), 300 * 1024 * 1024),
    ASSET_AUDIO: (("audio/mpeg", "audio/wav", "audio/x-wav", "audio/mp4", "audio/x-m4a"), 20 * 1024 * 1024),
}

# ───────────────────────── 生成任务 ─────────────────────────
RENDER_PRODUCE = "produce"                  # 制作一条内容
RENDER_TAG = "tag"                          # 分析一个素材

RENDER_QUEUED = "queued"
RENDER_RUNNING = "running"
RENDER_DONE = "done"
RENDER_FAILED = "failed"
RENDER_CANCELLED = "cancelled"

RENDER_LOCK_SECONDS = 1800                  # 锁了超过这么久还没结束的任务放回队列
RENDER_MAX_ATTEMPTS = 2

VIDEO_POLL_SECONDS = 10                     # AI 视频还在生成时，隔这么久再去服务商那边查一次
VIDEO_TASK_TIMEOUT_SECONDS = 900            # 一段 AI 视频等了这么久还没好就算超时

# ───────────────────────── 生成工作台（契约第 27 节） ─────────────────────────
GEN_IMAGE = "image"
GEN_VIDEO = "video"
GEN_KINDS: tuple[str, ...] = (GEN_IMAGE, GEN_VIDEO)
GEN_MODES: dict[str, tuple[str, ...]] = {GEN_IMAGE: ("t2i", "i2i"), GEN_VIDEO: ("t2v", "i2v", "frames")}
GEN_REF_MODES = ("i2i", "i2v", "frames")    # 要参考图（或开头的画面）的方式

GEN_QUEUED = "queued"
GEN_RUNNING = "running"
GEN_DONE = "done"
GEN_FAILED = "failed"
GEN_CANCELLED = "cancelled"
GEN_STATUSES: tuple[str, ...] = (GEN_QUEUED, GEN_RUNNING, GEN_DONE, GEN_FAILED, GEN_CANCELLED)
GEN_ACTIVE: tuple[str, ...] = (GEN_QUEUED, GEN_RUNNING)

GEN_PROMPT_MAX = 800
GEN_MAX_COUNT = 4
GEN_SECONDS_PER_UNIT = 5                    # 视频每 5 秒算一段
GEN_MAX_ATTEMPTS = 3                        # 服务商一时出错时最多试几次
GEN_LEASE_SECONDS = 900                     # 媒体进程领走一条任务后多久没放手算它崩了，别的进程可以接着做
GEN_POLL_SECONDS = 10                       # 视频交给服务商后隔多久查一次
GEN_RETRY_SECONDS = 30                      # 服务商一时出错后隔多久再试
GEN_VIDEO_TIMEOUT_SECONDS = 1800            # 一段视频交给服务商这么久还没好就算超时
DRAFT_KEEP_DAYS = 30                        # 工作台没存进素材库的结果保留多少天
REF_HOLD_GENERATION = "generation"          # quota_holds.ref_type

# ───────────────────────── 执行端任务 ─────────────────────────
KIND_PUBLISH = "publish"
PUBLISH_LEASE_SECONDS = 900
PUBLISH_PRIORITY = 3
CAPABILITY_PUBLISH = "publish"
REF_PUBLICATION = "publication"             # jobs.ref_type

# ───────────────────────── AI 额度（契约第 13.4 节） ─────────────────────────
AI_UNITS_WRITE = 10                         # 写一条图文 / 一条视频脚本
AI_UNITS_REWRITE = 5                        # 一句话改写 / 重剪
AI_UNITS_IMAGE = 20                         # AI 配图 1 张
AI_UNITS_VOICE = 10                         # 一条视频的配音
AI_UNITS_VIDEO_CLIP = 300                   # AI 视频 1 段
AI_UNITS_TAG = 2                            # 素材分析 1 个
AI_UNITS_GEN_PROMPT = 2                     # 生成工作台「帮我写好」扩写一次描述
