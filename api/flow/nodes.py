"""岗位系统节点和自定义节点的公共定义（契约第 26 节）。"""

from __future__ import annotations

from typing import Any

MAX_CUSTOM_NODES = 8
CUSTOM_NAME_MAX = 20
CUSTOM_INSTRUCTION_MAX = 300
ROLE_ORDER = ("planner", "creator", "reviewer", "publisher", "engager")


def _locked(reason: str) -> dict[str, Any]:
    return {"locked": True, "lock_reason": reason, "toggle": None}


P: dict[str, dict[str, Any]] = {
    "audience": {"path": "profile.audience", "label": "卖给谁", "kind": "text", "readonly": True, "help": "这是品牌定位里的内容，这里只能看。想改，跟助手说一句就行。"},
    "selling_points": {"path": "profile.selling_points", "label": "卖点", "kind": "text", "readonly": True, "help": "这是品牌定位里的内容，这里只能看。想改，跟助手说一句就行。"},
    "pillars": {"path": "plan.pillars", "label": "内容方向", "kind": "tags", "min": 1, "max": 6, "help": "1 到 6 个，每个不超过 20 字。选题在这几个方向里轮着出。"},
    "ref_keywords": {"path": "plan.ref_keywords", "label": "参考笔记搜索词", "kind": "tags", "max": 10, "help": "最多 10 个，每个不超过 30 字。每天用这些词搜一遍同类热门笔记，策划参考它们的选题方向，用自己的话重写。"},
    "ref_accounts": {"path": "plan.ref_accounts", "label": "参考账号", "kind": "benchmarks", "max": 10, "help": "贴同类博主的主页链接，每天看一遍他们最近的笔记做选题参考。最多 10 个。"},
    "topics_per_week": {"path": "plan.topics_per_week", "label": "每周出几个选题", "kind": "int", "min": 1, "max": 14, "step": 1, "unit": "个", "help": "1 到 14 个。出多少，创作就照着做多少。"},
    "formats": {"path": "create.formats", "label": "做哪几种内容", "kind": "multi", "min": 1, "options": [{"value": "image_text", "label": "图文"}, {"value": "mix_cut", "label": "混剪视频"}, {"value": "ai_video", "label": "AI 视频"}], "help": "至少选一种。"},
    "tone": {"path": "profile.tone", "label": "说话的语气", "kind": "text", "max": 40, "help": "比如「亲切自然」「专业一点」。写文案和起草回复用的是同一个语气。"},
    "use_assets": {"path": "create.use_assets", "label": "画面从哪来", "kind": "enum", "options": [{"value": "prefer_upload", "label": "优先用我上传的"}, {"value": "ai_only", "label": "全部用 AI 生成"}, {"value": "upload_only", "label": "只用我上传的"}]},
    "images_per_post": {"path": "create.images_per_post", "label": "每条图文配几张图", "kind": "int", "min": 1, "max": 9, "step": 1, "unit": "张"},
    "video_seconds": {"path": "create.video_seconds", "label": "视频多长", "kind": "int", "min": 10, "max": 60, "step": 5, "unit": "秒"},
    "voice": {"path": "create.voice", "label": "配音", "kind": "text", "max": 40, "help": "不填就用默认的配音。"},
    "ai_video_per_week": {"path": "create.ai_video_per_week", "label": "每周做几条 AI 视频", "kind": "int", "min": 0, "max": 7, "step": 1, "unit": "条"},
    "account_ids": {"path": "publish.account_ids", "label": "发到哪些账号", "kind": "accounts", "help": "一个都不选 = 用所有可用的发布账号。"},
    "slots": {"path": "publish.slots", "label": "几点发", "kind": "times", "min": 1, "max": 6, "help": "1 到 6 个时段。时段比每天的条数少时，会自动补上常用的时段。"},
    "per_day": {"path": "publish.per_day", "label": "每天发几条", "kind": "int", "min": 1, "max": 5, "step": 1, "unit": "条"},
    "keywords": {"path": "engage.keywords", "label": "搜哪些词", "kind": "tags", "max": 20, "help": "最多 20 个，每个不超过 30 字。写客人会搜的说法。"},
    "benchmarks": {"path": "engage.benchmarks", "label": "对标账号", "kind": "benchmarks", "max": 20, "help": "贴同行或同类账号的主页链接（小红书、抖音都行），会去看他们最近的作品，在评论区找有需要的人。最多 20 个。"},
    "comment_keywords": {"path": "engage.comment_keywords", "label": "评论里出现这些词才留下", "kind": "tags", "max": 30, "help": "最多 30 个，每个不超过 20 字。比如「多少钱」「怎么买」「求链接」。评论里带任意一个词就留下；一个都不填 = 不按词筛，读到的评论都往下走。"},
    "max_items": {"path": "engage.max_items", "label": "每个词每轮看几条内容", "kind": "int", "min": 1, "max": 1000, "step": 10, "unit": "条", "help": "1 到 1000 条，每个搜索词、每个对标账号都按这个数取。每条内容都要单独读一次评论，数越大一轮跑得越久，仍受每小时读取次数的限制。"},
    "max_comments": {"path": "engage.max_comments", "label": "每条内容最多读几条评论", "kind": "int", "min": 20, "max": 1000, "step": 10, "unit": "条", "zero_label": "读完全部", "help": "20 到 1000 条，或者勾上「读完全部」一页页翻到底。读得越多找到的人越多，每条内容花的时间也越长；碰到验证码会立刻停下。"},
    "comment_max_age_days": {"path": "engage.comment_max_age_days", "label": "只读最近几天的评论", "kind": "int", "min": 1, "max": 365, "step": 1, "unit": "天", "zero_label": "不限", "help": "1 到 365 天，或者勾上「不限」。更早的评论直接跳过。"},
    "min_score": {"path": "engage.min_score", "label": "意向分到多少才算潜在客户", "kind": "int", "min": 0, "max": 100, "step": 5, "unit": "分", "help": "AI 给每条评论打一个 0 到 100 的意向分。分数线越高越挑，留下的人越少。"},
    "nurture_actions": {"path": "engage.nurture_actions", "label": "养号进主页之后做什么", "kind": "multi", "min": 1, "options": [{"value": "like", "label": "点赞"}, {"value": "comment", "label": "评论"}, {"value": "follow", "label": "关注"}], "help": "至少选一种。每个动作还要在养号的 AI 授权里打开，每天做几次也在那里定。"},
    "reply_cta": {"path": "engage.reply_cta", "label": "回复结尾引导话", "kind": "text", "max": 30, "help": "每条回复的最后都会接上这句，比如「注册送1天，扫图里的码就能试」。正文加这句一共不超过 60 字。不填就用「欢迎把你的情况发来，一起看看是否合适」。"},
    "reply_image_id": {"path": "engage.reply_image_id", "label": "回复默认附图", "kind": "image", "help": "从素材库选 1 张图，获客号起草的每条回复都自动带上它（比如邀请码图）。不选就只发文字。"},
    "actions": {"path": "engage.actions", "label": "找到之后做什么", "kind": "multi", "min": 1, "options": [{"value": "reply", "label": "回复评论"}, {"value": "dm", "label": "发私信"}], "help": "至少选一种。"},
}


def _node(id: str, name: str, description: str, type: str, *, params: tuple[str, ...] = (), lock: str | None = None, toggle: dict[str, Any] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"id": id, "name": name, "description": description, "type": type, "locked": lock is not None, "lock_reason": lock, "toggle": toggle, "params": [dict(P[key]) for key in params]}
    return result


SYSTEM_NODES: dict[str, list[dict[str, Any]]] = {
    "planner": [
        _node("brief", "读取品牌定位", "先看你的店卖什么、卖给谁，后面的选题都围着它来。", "context", params=("audience", "selling_points"), lock="没有定位就没法选题"),
        _node("research", "整理客户问题", "按内容方向，整理客人常问、常搜的问题；填了参考词或参考账号，还会参考同类热门笔记。", "ai", params=("pillars", "ref_keywords", "ref_accounts"), lock="选题从这里来"),
        _node("topics", "生成选题", "把问题变成一周的题目，排到每一天。", "ai", params=("topics_per_week",), lock="这一步不做，创作就没有题目可写"),
        _node("quality", "检查重复和事实", "去掉和之前重复的题目，不让题目里出现编出来的东西。", "guard", lock="不编造价格、案例、资质"),
    ],
    "creator": [
        _node("brief", "读取选题", "拿到策划排好的题目和角度。", "context", lock="没有选题就不知道写什么"),
        _node("copy", "写文案", "按选题写标题、正文和话题标签。", "ai", params=("formats", "tone"), lock="每条内容都要有文案"),
        _node("media", "生成或选择素材", "从你上传的素材里挑，不够的由 AI 生成；视频在这一步配音、剪辑。", "media", params=("use_assets", "images_per_post", "video_seconds", "voice", "ai_video_per_week"), lock="每条内容都要有画面"),
        _node("quality", "内容检查", "检查敏感词和联系方式，用了 AI 画面的加上 AI 声明。", "guard", lock="敏感词、联系方式、AI 声明"),
    ],
    "reviewer": [
        _node("check", "检查事实和风险", "给你看之前，先把可能出错、可能违规的地方标出来。", "guard", lock="有风险的内容不能直接发"),
        _node("approval", "等你确认", "做好的内容先给你看，你点通过才会发。关掉后检查通过就直接排期。", "human", toggle={"path": "review.mode", "on": "manual", "off": "auto", "label": "先让我确认", "hint_on": "开着：每条内容都等你点头才会排期发布。", "hint_off": "关着：检查没问题的内容直接排期发出去，不再等你。发出去之后撤不回来，想清楚再关。"}),
    ],
    "publisher": [
        _node("account", "检查账号和脉客助手", "发之前确认账号还登录着、脉客助手在线。", "guard", params=("account_ids",), lock="账号掉线时不发"),
        _node("schedule", "安排发布时间", "按你定的时段和每天条数，把确认过的内容排上日程。", "rule", params=("slots", "per_day"), lock="内容要按时段排好才发"),
        _node("publish", "在平台页面发布", "到点后，脉客助手在你的电脑上打开平台页面，把内容发出去。", "browser", lock="发布岗位就是做这一步"),
        _node("evidence", "保存截图和结果", "发完截一张图，连同链接和结果一起留下来。", "evidence", lock="每次发布都留证"),
    ],
    "engager": [
        _node("scan", "找相关内容", "先看对标账号最近的作品，看完再按对你生意的了解到全网搜更多潜在客户。关掉就等于停掉整个获客岗位。", "browser", params=("keywords", "benchmarks", "max_items"), toggle={"path": "engage.enabled", "on": True, "off": False, "label": "找客户", "hint_on": "开着：先看对标账号的作品，在评论区找人；看完再按你的生意（卖什么、卖给谁、在哪）到全网搜更多潜在客户。", "hint_off": "关着：整个获客岗位停下来，不搜、不回复。下面的设置会留着。"}),
        _node("filter", "按关键词筛评论", "获客号把评论读回来，带关键词的留下，其余的不要。", "rule", params=("comment_keywords", "max_comments", "comment_max_age_days"), lock="评论读回来都先过这一步；不填词就是全留"),
        _node("score", "AI 再筛一遍", "让 AI 看一遍留下来的评论，过了分数线的才算潜在客户。", "ai", params=("min_score",), toggle={"path": "engage.ai_filter", "on": True, "off": False, "label": "AI 再筛一遍", "hint_on": "开着：AI 给每条评论打意向分，过了分数线的才算潜在客户。每条评论花 1 个 AI 额度。", "hint_off": "关着：带关键词的评论直接算潜在客户，不花 AI 额度。没填关键词时，读到的每个人都会算进来。"}),
        _node("draft", "获客号回复评论", "获客号在对方的评论下面回一句。关着的话获客号只找人，不说话。", "ai", params=("tone", "reply_cta", "reply_image_id"), toggle={"path": "engage.scout_reply", "on": True, "off": False, "label": "获客号回复评论", "hint_on": "开着：获客号给每位潜在客户起草一句回复，发不发、要不要先给你看，按账号的 AI 授权来。", "hint_off": "关着：获客号只负责找人，不回复、不互动，互动交给养号。"}),
        _node("approval", "等你确认", "回复发出去之前给不给你看，按账号定。", "human", lock="要不要先给你看，在账号的 AI 授权里按账号设"),
        _node("send", "发出回复并留证", "用你的账号发出去，并截图留证。", "browser", params=("actions",), lock="回复发出去都要留证"),
        _node("nurture", "养号去互动", "把潜在客户交给养号：进对方主页，给最近的作品点赞、留一句评论。", "browser", params=("nurture_actions",), toggle={"path": "engage.nurture_enabled", "on": True, "off": False, "label": "养号去互动", "hint_on": "开着：每位潜在客户安排一个养号去互动一次。需要至少一个用途是「养号」或「都做」的账号。", "hint_off": "关着：只把潜在客户列出来，不去互动。"}),
    ],
}


def system_nodes(role: str) -> list[dict[str, Any]]:
    return [dict(node, params=[dict(param) for param in node["params"]]) for node in SYSTEM_NODES.get(role, ())]
