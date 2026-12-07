"""假的日常对话（LLM_FAKE=1 时 assistant_turn 用它，不发网络请求）。

行为向前端演示模式（web/src/demo/handlers/assistant.ts）看齐，这样联调时的结果和演示接近：
- 认得常见的改设置说法，给出白名单里的修改指令；认得「做一条」「生成一张图」「暂停」「恢复」「重新策划」「改回去」，给出动作。
- 接上文：「再多一条」在上一次改的那一项上加一，「不对，是晚上」用新的值重改那一项（上一次改了什么看 context.last_change）。
- 提问只按 context 里的事实摘要和产品说明回答，摘要里没有的不说；答不了就说答不了，再给三件能做的事。
- 带图时：没配看图模型就说明只看到了名称和描述。
数值照用户说的给，不替调用方做范围校验；每轮给 0 到 3 句建议的下一句话。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from .common import clip, one_line
from .fake_studio import _CN_NUMBERS, _CREATE_RE, _PLAN_RE, _content_format, _per_day, _review_mode, _tone_in
from .types import ChatImage, ChatTurn

_NUM = r"(\d{1,3}|[零一二两三四五六七八九十]{1,3})"
_UNDO_RE = re.compile(r"^(?:那|那就|算了|还是)?[，,\s]*(?:改回去|改回来|撤销|撤回|恢复原样|还是原来那样|还是按原来的|还是原来的|不改了)")
_MORE_RE = re.compile(r"^(?:那|那就)?再(?:多|加|来|多发|多加|多排)(?:一|1)(?:条|篇|个|张)?[吧啊呀。.！!]*$")
_LESS_RE = re.compile(r"^(?:那|那就)?(?:再)?少(?:发)?(?:一|1)(?:条|篇|个|张)[吧啊呀。.！!]*$")
_FIX_RE = re.compile(r"^(?:不对|不是|错了|说错了|搞错了|我是说|我说的是|我的意思是)[，,。.\s]*(?:是|应该是|改成|要)?(.+)")
_TOPICS_RE = re.compile(rf"(?:每周|一周)(?:排|出|做|策划|安排|改成|改为)?{_NUM}个?(?:选题|题目)")
_IMAGES_RE = re.compile(rf"(?:配|放|用){_NUM}张(?:图|配图)|配图(?:数量|张数)?(?:改成|改为|改到)?{_NUM}张")
_SECONDS_RE = re.compile(rf"视频(?:时长|长度)?(?:改成|改为|做成|控制在|剪到|改到|做)?{_NUM}秒")
_ABOUT_TIME_RE = re.compile(r"发布时间|发布时段|时段|几点|点.{0,2}发|(?:早上|早晨|上午|中午|下午|傍晚|晚上)(?:再)?(?:发|推)|(?:改到|换成|换到|放到|挪到|改成|改为).{0,4}?(?:早上|早晨|上午|中午|下午|傍晚|晚上|\d{1,2}[点:：])")
_TIME_RE = re.compile(rf"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚间|夜里)?\s*{_NUM}\s*(?:[:：]\s*(\d{{2}})|点\s*(半|一刻|三刻|(\d{{1,2}})\s*分?)?)")
_VAGUE_TIMES = (("早上", "08:00"), ("早晨", "08:00"), ("上午", "10:00"), ("中午", "12:00"), ("下午", "15:00"), ("傍晚", "18:30"), ("晚上", "20:00"))
_ENGAGE_ON_RE = re.compile(r"(?:打开|开启|开始|启用)获客|帮我找(?:客人|客户)")
_ENGAGE_OFF_RE = re.compile(r"(?:关掉|关闭|停掉|停止|暂停|停用)获客")
_IMAGE_GEN_RE = re.compile(r"(?:生成|画|做|出|来|要)(?:一|1|几)?(?:张|幅)(?:图片|配图|图|海报|封面)?[:：，,]*(.*)")
_VIDEO_GEN_RE = re.compile(r"(?:生成|做|来|出|拍|要)(?:一|1)?(?:个|段)(?:AI)?(?:短)?视频[:：，,]*(.*)", re.IGNORECASE)
_QUESTION_RE = re.compile(r"[?？]|^(?:请问)?(?:怎么|怎样|如何|为什么|为啥|能不能|可不可以|会不会|是不是|有没有|多少|什么|哪|几)|(?:吗|呢|么)[。.！!~～]*$")

# 能「再多一条」的数量类设置：（叫法，单位）
_COUNTERS = {
    "publish.per_day": ("每天发布", "条"),
    "plan.topics_per_week": ("每周选题", "个"),
    "create.images_per_post": ("每篇配图", "张"),
    "create.ai_video_per_week": ("每周 AI 视频", "条"),
}

_ROLE_WORDS = (("策划", "planner"), ("创作", "creator"), ("拍板", "reviewer"), ("审核", "reviewer"), ("发布", "publisher"), ("获客", "engager"))

_FALLBACK = (
    "这个我现在答不了。\n\n"
    "我能做的事，比如这三件：\n\n"
    "- 改团队的安排：「每天发 2 条」「发布时间改到晚上 8 点」\n"
    "- 做东西：「做一条关于周末新品的图文」「生成一张图：刚出炉的肉桂卷」\n"
    "- 汇报情况：「今天的战报」「有什么等我处理」"
)

# 不看数据就能回答的产品问题。说法与 product_guide.py 一致：风险如实说，不报价格，不承诺效果
_FAQS: tuple[tuple[str, re.Pattern, str, tuple[str, ...]], ...] = (
    (
        "risk",
        re.compile(r"封号|限流|被封|安全吗|安不安全|有风险|风险大|会被平台"),
        "有这个风险，这个得跟你说实话。\n\n"
        "自动发布和自动互动都可能被平台限流，严重的会封号。脉客星球做的是把风险压低，不是保证没事：\n\n"
        "- 发布和回复都在**你自己的电脑上**、用你自己登录的账号做，不是云端代发\n"
        "- 默认**先给你确认**再发，回复也是先起草、你点了才发\n"
        "- 每个账号每天能做多少次有上限，默认定得比较保守\n"
        "- 做过的每件事都有记录，随时能暂停\n\n"
        "想再稳一点，可以在[账号](/accounts)里把每天的上限调低。",
        ("能不能自动发", "账号现在什么状态"),
    ),
    (
        "price",
        re.compile(r"收费|多少钱|价格|价钱|怎么卖|贵不贵|怎么付|续费|升级套餐"),
        "价格和每个套餐里有什么，都写在[套餐与用量](/plan)里，以那一页为准。我这里不报数字，免得说错。",
        ("AI 额度还剩多少",),
    ),
    (
        "connect",
        re.compile(r"(?:怎么|怎样|如何|在哪|哪里|去哪).{0,6}(?:接|连|绑|登录|登陆|加|添加).{0,4}(?:账号|小红书|抖音)|接账号|(?:登录|登陆)(?:小红书|抖音)"),
        "在[账号](/accounts?connect=1)里接，三步：\n\n"
        "1. 点「接入账号」，选小红书或抖音\n"
        "2. 第一次用要先在电脑上装脉客助手，页面会带着你装\n"
        "3. 用手机扫码登录，不用输密码\n\n"
        "登录是在你自己的电脑上完成的。接上之后，确认过的内容就会按时发出去。",
        ("怎么装脉客助手", "会不会封号"),
    ),
    (
        "runner",
        re.compile(r"(?:怎么|怎样|如何|在哪|哪里).{0,4}(?:装|安装|下载).{0,6}助手|脉客助手(?:是什么|是啥|怎么装|怎么用|干什么|有什么用)"),
        "脉客助手是装在你电脑上的一个小程序。发布、回复这些要在平台页面上点的事，都由它在你的电脑上做。\n\n"
        "1. 打开[账号页的脉客助手](/accounts?tab=runners)\n"
        "2. 下载安装包，照页面上的步骤装好\n"
        "3. 装好后它会自己连上来，页面上显示在线就行\n\n"
        "电脑关着、或者它没开着的时候，内容发不出去。",
        ("怎么接账号",),
    ),
    (
        "abilities",
        re.compile(r"你(?:能|会|可以)(?:帮我)?(?:做|干)(?:些|点)?(?:什么|啥)|你(?:是谁|有什么用)|怎么用你|有什么功能|能干嘛"),
        "我是你这支团队的传话人。你说一句，我去改、去安排、去查。主要是三类事：\n\n"
        "- **改团队的安排**：每天发几条、几点发、语气、先确认还是自动发、要不要找客户\n"
        "- **做东西**：让创作写一条内容，或者单独生成一张图、一段视频\n"
        "- **汇报**：今天做了什么、有什么等你、账号和额度的情况\n\n"
        "每次改动我都会说清改了什么，不合适可以撤销。",
        ("今天的战报", "团队现在怎么设置的", "每天多发一条"),
    ),
    (
        "hello",
        re.compile(r"^(?:你好|您好|hi|hello|哈喽|嗨|在吗|在不在|有人吗)[呀啊吗。.！!~～ ]*$", re.IGNORECASE),
        "在。想改团队的安排、做一条内容，或者问问今天的情况，直接说就行。",
        ("今天的战报", "有什么等我处理"),
    ),
    (
        "thanks",
        re.compile(r"^(?:谢谢|多谢|谢了|辛苦了|好的|好|行|ok|嗯|知道了|明白了)[你您啦了呀。.！!~～ ]*$", re.IGNORECASE),
        "好的，有事随时叫我。",
        (),
    ),
)

_STATE_WORDS = {"new": "还没登录", "login_pending": "正在登录", "active": "已连接", "need_login": "要重新登录", "paused": "已暂停", "risk_paused": "被平台限制了"}
_PLATFORM_WORDS = {"xhs": "小红书", "douyin": "抖音", "fake": "测试平台"}


def fake_assistant_turn(
    definition: Any,
    context: Any,
    text: str,
    *,
    history: Sequence[ChatTurn] = (),
    images: Sequence[ChatImage] = (),
    vision: bool = False,
) -> tuple[str, dict]:
    """返回（回复，{"ops", "actions", "suggestions"}）。顺序：撤销 → 接上文 → 提问 → 生成 → 做内容 → 改设置和动作 → 带图 → 兜底。"""
    raw = one_line(text)
    compact = re.sub(r"\s+", "", raw)
    facts = context if isinstance(context, dict) else {}

    if _UNDO_RE.search(compact):
        return _out("好，把上一次的修改撤销了，团队按之前的安排干活。", actions=[{"action": "undo"}], suggestions=["团队现在怎么设置的"])

    follow = _follow_up(definition, facts, compact)
    if follow is not None:
        return follow

    question = bool(_QUESTION_RE.search(compact))
    if question:
        answered = _answer(definition, facts, compact)
        if answered is not None:
            return answered
        # 「怎么暂停」「为什么没发」是在问，不是让我去做：答不上来就老实说，不能顺手把团队停了
        if re.match(r"(?:请问)?(?:怎么|怎样|如何|为什么|为啥|什么|哪|多少|几)", compact):
            return _out(_FALLBACK, suggestions=["每天发 2 条", "做一条关于周末新品的图文", "今天的战报"])

    generated = _generate(compact)
    if generated is not None:
        return generated

    ops: list[dict] = []
    actions: list[dict] = []
    said: list[str] = []
    suggestions: list[str] = []
    created = _CREATE_RE.search(raw)
    if created is not None and created.group(2).strip():
        topic = clip(created.group(2).strip(), 120)
        content_format = _content_format(created.group(1) + (created.group(3) or ""))
        actions.append({"action": "create_content", "topic": topic, "format": content_format})
        kind = "图文" if content_format == "image_text" else "视频"
        with_images = f"，用上你发来的 {len(images)} 张图" if images and content_format != "ai_video" else ""
        said.append(f"让创作现在就做一条关于「{clip(topic, 20)}」的{kind}{with_images}，做好了会放进「等你拍板」")
        suggestions.append("有什么等我处理")
    else:
        for op, line in _setting_ops(definition, compact):
            ops.append(op)
            said.append(line)
    if _PLAN_RE.search(compact):
        actions.append({"action": "plan_topics"})
        said.append("这就重新策划本周的选题")
    if "获客" not in compact:
        if "暂停" in compact:
            actions.append({"action": "pause"})
            said.append("团队先停下了，想继续的时候跟我说「恢复」")
            suggestions.append("恢复")
        elif "恢复" in compact:
            actions.append({"action": "resume"})
            said.append("团队接着干活了，排好的内容会按时发")
    if said:
        if ops:
            last_path = ops[-1]["path"]
            if last_path in _COUNTERS:
                suggestions.append("再多一条")
            suggestions.extend(["改回去", "团队现在怎么设置的"])
        return _out("好，" + "；".join(said) + "。", ops=ops, actions=actions, suggestions=suggestions)

    if not question:
        answered = _answer(definition, facts, compact)
        if answered is not None:
            return answered
    if images:
        seen = "" if vision else "我看不到图片本身，只能看到名称和描述：" + "；".join(_image_note(image) for image in images[:4]) + "。\n\n"
        videos = sum(1 for image in images if image.kind == "video")
        got = "、".join(part for part in (f"{len(images) - videos} 张图" if len(images) > videos else "", f"{videos} 段视频" if videos else "") if part)
        return _out(f"收到 {got}。{seen}想用它做什么？可以让创作用它做一条图文。", suggestions=["用这张图做一条图文"])
    return _out(_FALLBACK, suggestions=["每天发 2 条", "做一条关于周末新品的图文", "今天的战报"])


def _out(reply: str, *, ops: list | None = None, actions: list | None = None, suggestions: Sequence[str] = ()) -> tuple[str, dict]:
    return reply, {"ops": ops or [], "actions": actions or [], "suggestions": list(dict.fromkeys(suggestions))[:3]}


def _image_note(image: ChatImage) -> str:
    parts = [image.name or "未命名"]
    if image.description:
        parts.append(image.description)
    if image.tags:
        parts.append("标签：" + "、".join(str(tag) for tag in list(image.tags)[:5]))
    return "，".join(parts)


# ---------- 接上文 ----------


def _last_path(facts: dict) -> str:
    change = facts.get("last_change")
    ops = change.get("ops") if isinstance(change, dict) else None
    if isinstance(ops, list) and ops and isinstance(ops[-1], dict):
        return str(ops[-1].get("path") or "")
    return ""


def _follow_up(definition: Any, facts: dict, compact: str) -> tuple[str, dict] | None:
    last = _last_path(facts)
    more, less = _MORE_RE.search(compact), _LESS_RE.search(compact)
    if more or less:
        if last in _COUNTERS:
            name, unit = _COUNTERS[last]
            value = _current(definition, facts, last) + (1 if more else -1)
            op = {"op": "set", "path": last, "value": value}
            return _out(f"好，{name}改成 {value} {unit}。", ops=[op], suggestions=["再多一条", "改回去"])
        return _out("你是指每天发几条，还是每周选题数？", suggestions=["每天多发一条", "每周多排一个选题"])
    fixed = _FIX_RE.search(compact)
    if fixed is None:
        return None
    rest = fixed.group(1)
    again = _setting_ops(definition, rest)
    if again:
        return _out("好，" + "；".join(line for _op, line in again) + "。", ops=[op for op, _line in again], suggestions=["改回去"])
    if last == "publish.slots":
        times = parse_times(rest)
        if times:
            return _out(f"好，发布时间改成 {'、'.join(times)}。", ops=[{"op": "set", "path": last, "value": times}], suggestions=["改回去"])
    elif last in _COUNTERS or last in ("create.video_seconds", "engage.min_score"):
        match = re.search(_NUM, rest)
        if match is not None:
            value = _cn_number(match.group(1))
            if value is not None:
                return _out(f"好，改成 {value}。", ops=[{"op": "set", "path": last, "value": value}], suggestions=["改回去"])
    elif last == "profile.tone":
        tone = rest.strip("。.！!").removesuffix("一点").removesuffix("一些")
        if 0 < len(tone) <= 8:
            return _out(f"好，语气调成「{tone}」。", ops=[{"op": "set", "path": last, "value": tone}], suggestions=["改回去"])
    hint = "没听明白要改成什么。" if last else "我没找到刚才改了什么。"
    return _out(hint + "把想改的那一项完整说一遍就行，比如「发布时间改到晚上 8 点」。", suggestions=["发布时间改到晚上 8 点", "每天发 2 条"])


def _current(definition: Any, facts: dict, path: str) -> int:
    settings = facts.get("settings")
    if isinstance(settings, dict) and isinstance(settings.get(path), int):
        return int(settings[path])
    stage, key = path.split(".", 1)
    stages = definition.get("stages") if isinstance(definition, dict) else None
    for item in stages if isinstance(stages, list) else ():
        if isinstance(item, dict) and item.get("type") == stage and isinstance(item.get(key), int):
            return int(item[key])
    return 0


# ---------- 改设置 ----------


def _setting_ops(definition: Any, compact: str) -> list[tuple[dict, str]]:
    out: list[tuple[dict, str]] = []

    def put(path: str, value: Any, line: str) -> None:
        out.append(({"op": "set", "path": path, "value": value}, line))

    per_day = _per_day(definition, compact)
    if per_day is not None:
        put("publish.per_day", per_day, f"每天发布改成 {per_day} 条")
    topics = _TOPICS_RE.search(compact)
    if topics is not None and _cn_number(topics.group(1)) is not None:
        put("plan.topics_per_week", _cn_number(topics.group(1)), f"每周选题改成 {_cn_number(topics.group(1))} 个")
    images = _IMAGES_RE.search(compact)
    if images is not None:
        value = _cn_number(images.group(1) or images.group(2))
        if value is not None:
            put("create.images_per_post", value, f"每篇配图改成 {value} 张")
    seconds = _SECONDS_RE.search(compact)
    if seconds is not None and _cn_number(seconds.group(1)) is not None:
        put("create.video_seconds", _cn_number(seconds.group(1)), f"视频时长改成 {_cn_number(seconds.group(1))} 秒")
    tone = _tone_in(compact)
    if tone:
        put("profile.tone", tone, f"语气调成「{tone}」")
    mode = _review_mode(compact)
    if mode is not None:
        put("review.mode", mode, "改成写好后自动发布" if mode == "auto" else "改成先由你确认再发布")
    if _ABOUT_TIME_RE.search(compact):
        times = parse_times(compact)
        if times:
            put("publish.slots", times, f"发布时间改成 {'、'.join(times)}")
    if _ENGAGE_ON_RE.search(compact):
        put("engage.enabled", True, "获客打开了")
    elif _ENGAGE_OFF_RE.search(compact):
        put("engage.enabled", False, "获客关掉了")
    return out


def _cn_number(text: str | None) -> int | None:
    """「12」「三」「十二」「二十」「两」→ 数字；认不出来返回 None。"""
    value = (text or "").strip()
    if value.isdigit():
        return int(value)
    if not value or any(char not in _CN_NUMBERS and char != "零" for char in value):
        return None
    if "十" not in value:
        return _CN_NUMBERS.get(value) if len(value) == 1 else None
    head, _, tail = value.partition("十")
    if len(head) > 1 or len(tail) > 1:
        return None
    return (_CN_NUMBERS.get(head, 1) if head else 1) * 10 + (_CN_NUMBERS.get(tail, 0) if tail else 0)


def parse_times(text: str) -> list[str]:
    """从一句话里找出发布时间，返回去重、升序的 HH:MM。认「20:00」「8 点半」「晚上 8 点」；一个具体的点都没有时认「中午」「晚上」。"""
    found: set[str] = set()
    for match in _TIME_RE.finditer(text):
        period, number, minute_text, tail, minute_digits = match.groups()
        hour = _cn_number(number)
        if hour is None or hour > 24:
            continue
        # 「活泼一点」里的「一点」不是时间
        if number == "一" and not period and not minute_text and not tail:
            continue
        minute = int(minute_text) if minute_text else 30 if tail == "半" else 15 if tail == "一刻" else 45 if tail == "三刻" else int(minute_digits) if minute_digits else 0
        if period in ("下午", "傍晚", "晚上", "晚间", "夜里") and hour < 12:
            hour += 12
        if period == "中午" and hour < 11:
            hour += 12
        if hour == 24:
            hour = 0
        if minute > 59:
            continue
        found.add(f"{hour:02d}:{minute:02d}")
    if not found:
        for word, time in _VAGUE_TIMES:
            if word in text:
                found.add(time)
    return sorted(found)


# ---------- 生成 ----------


def _generate(compact: str) -> tuple[str, dict] | None:
    image = _IMAGE_GEN_RE.search(compact)
    video = None if image else _VIDEO_GEN_RE.search(compact)
    if image is None and video is None:
        return None
    kind = "image" if image is not None else "video"
    prompt = (image or video).group(1).strip("。.！!，,")
    for lead in ("关于", "的", "是", "要"):
        prompt = prompt.removeprefix(lead)
    if not prompt:
        ask = "想要什么样的画面？写一句描述，比如「生成一张图：刚出炉的肉桂卷，暖色的晨光」。" if kind == "image" else "想要一段什么样的视频？写一句描述，比如「帮我做个视频：早上开门，第一炉面包出炉」。"
        return _out(ask)
    what = "一张图" if kind == "image" else "一段视频"
    return _out(
        f"好，开始生成{what}：{clip(prompt, 40)}。做好了会显示在下面，也能在[生成工作台](/content/studio?kind={kind})里看到。",
        actions=[{"action": "generate", "kind": kind, "prompt": clip(prompt, 200)}],
        suggestions=["AI 额度还剩多少"],
    )


# ---------- 按事实摘要回答 ----------


def _answer(definition: Any, facts: dict, compact: str) -> tuple[str, dict] | None:
    if re.search(r"(?:能不能|可以|可不可以|能|会不会).{0,6}(?:自动发|不用我?确认|直接发)|自动发.{0,4}(?:吗|么|\?|？)", compact):
        auto = _stage(definition, "review").get("mode") == "auto"
        reply = (
            "能，而且现在已经是自动发布了：做好的内容检查通过就直接排期。想改回先给你看，说「改回先确认」。"
            if auto
            else "能。现在是**先给你确认再发**，这是默认的、也更稳。想改成做好就自动发，说「改成自动发布」，随时能改回来。"
        )
        return _out(reply + "\n\n提醒一句：自动发布出了问题没人把关，平台限流的风险也会高一些。", suggestions=["会不会封号"])
    faq = next((item for item in _FAQS if item[1].search(compact)), None)
    if faq is not None and faq[0] not in ("hello", "thanks", "abilities"):
        return _out(faq[2], suggestions=faq[3])
    if re.search(r"额度|还剩多少|用了多少", compact):
        return _quota(facts)
    if re.search(r"账号.{0,8}(?:状态|怎么样|正常|在线|掉线|情况)|脉客助手.{0,6}(?:在线|状态|正常|怎么样|情况)|掉线", compact):
        return _accounts(facts)
    role = re.search(r"(策划|创作|发布|获客|拍板|审核).{0,6}(?:在干什么|在做什么|在干嘛|怎么样|忙什么|做了什么|什么状态|什么情况|进展)", compact)
    if role is not None:
        return _role(facts, dict(_ROLE_WORDS)[role.group(1)])
    if re.search(r"(?:团队|现在|目前).{0,6}(?:怎么设置|怎么安排|怎么配置|设置|配置|安排)|怎么设置的|当前设置", compact):
        return _settings(definition, facts)
    if re.search(r"等我|要我(?:做|处理|确认)|需要我|待办|轮到我|我该(?:做|干)什么|有什么(?:事|要处理)", compact):
        return _pending(facts)
    if re.search(r"(?:这周|本周|这一周|最近|这几天|七天|7天).{0,6}(?:怎么样|做了|干了|战报|情况|成绩|如何)|周报", compact):
        return _week(facts)
    if re.search(r"战报|今天.{0,4}(?:怎么样|干了|做了|如何|情况|成绩|进展|产出)|成绩", compact):
        return _today(facts)
    if faq is not None:
        return _out(faq[2], suggestions=faq[3])
    return None


def _stage(definition: Any, stage_type: str) -> dict:
    stages = definition.get("stages") if isinstance(definition, dict) else None
    for item in stages if isinstance(stages, list) else ():
        if isinstance(item, dict) and item.get("type") == stage_type:
            return item
    return {}


def _num(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _today(facts: dict) -> tuple[str, dict]:
    today = facts.get("today")
    if not isinstance(today, dict):
        return _out("现在还看不到今天的记录。", suggestions=["有什么等我处理"])
    if not any(_num(today.get(key)) for key in ("produced", "published", "replies", "leads")):
        return _out("今天到现在团队还没有产出。排好的内容到点会发，做好的会放进「等你拍板」。", suggestions=["这周怎么样", "有什么等我处理"])
    lines = [
        f"- 做好内容 **{_num(today.get('produced'))}** 条",
        f"- 发出去 **{_num(today.get('published'))}** 条",
        f"- 回复评论 **{_num(today.get('replies'))}** 条",
        f"- 新找到可能的客人 **{_num(today.get('leads'))}** 位",
    ]
    return _out("今天到现在：\n\n" + "\n".join(lines) + "\n\n每天的明细在[战报](/team?view=report)里。", suggestions=["这周怎么样", "有什么等我处理"])


def _week(facts: dict) -> tuple[str, dict]:
    week = facts.get("last_7_days")
    if not isinstance(week, dict):
        return _out("现在还看不到最近 7 天的记录。", suggestions=["今天的战报"])
    lines = [
        f"- 做好内容 **{_num(week.get('produced'))}** 条",
        f"- 发出去 **{_num(week.get('published'))}** 条",
        f"- 回复评论 **{_num(week.get('replies'))}** 条",
        f"- 新找到可能的客人 **{_num(week.get('leads'))}** 位",
    ]
    return _out("最近 7 天，团队做了这些：\n\n" + "\n".join(lines) + "\n\n每天的明细在[战报](/team?view=report)里。", suggestions=["今天的战报", "有什么等我处理"])


def _pending(facts: dict) -> tuple[str, dict]:
    pending = facts.get("pending") if isinstance(facts.get("pending"), dict) else {}
    items: list[str] = []
    subscription = facts.get("subscription")
    if isinstance(subscription, dict) and subscription.get("active") is False:
        items.append("套餐到期了，团队停着 → [去续费](/plan)")
    if _num(pending.get("review")):
        items.append(f"**{_num(pending.get('review'))} 条内容**等你拍板 → [去看看](/content?stage=review)")
    if _num(pending.get("reply_drafts")):
        items.append(f"**{_num(pending.get('reply_drafts'))} 条回复**等你确认 → [去确认](/leads?tab=drafts)")
    if _num(pending.get("problems")):
        items.append(f"**{_num(pending.get('problems'))} 条内容**没发出去或者要你核对 → [去处理](/content?stage=problem)")
    accounts = facts.get("accounts") if isinstance(facts.get("accounts"), list) else []
    for account in accounts:
        if isinstance(account, dict) and account.get("state") in ("need_login", "risk_paused"):
            items.append(f"{_PLATFORM_WORDS.get(account.get('platform'), '')}账号「{account.get('nickname') or '未命名'}」{_STATE_WORDS[account['state']]} → [去处理](/accounts)")
    if not any(isinstance(account, dict) and account.get("state") == "active" for account in accounts):
        items.append("还没有能发内容的账号，确认过的内容发不出去 → [去接入](/accounts?connect=1)")
    if not items:
        return _out("现在没有要你处理的事，团队在按排期干活。", suggestions=["今天的战报"])
    return _out(f"现在有 {len(items)} 件事等你：\n\n" + "\n".join(f"- {item}" for item in items), suggestions=["今天的战报", "团队现在怎么设置的"])


def _accounts(facts: dict) -> tuple[str, dict]:
    accounts = [item for item in facts.get("accounts") or () if isinstance(item, dict)]
    runners = [item for item in facts.get("runners") or () if isinstance(item, dict)]
    if not accounts:
        tail = "" if runners else "脉客助手也还没装。"
        return _out(f"还没有接账号。{tail}接上一个，确认过的内容才能发出去 → [去接入](/accounts?connect=1)", suggestions=["怎么接账号"])
    lines = [f"- {_PLATFORM_WORDS.get(item.get('platform'), item.get('platform') or '')}「{item.get('nickname') or '未命名'}」：{_STATE_WORDS.get(item.get('state'), item.get('state'))}" for item in accounts]
    lines += [f"- 脉客助手「{item.get('name') or '未命名'}」：{'在线' if item.get('online') else '不在线，内容暂时发不出去'}" for item in runners]
    if not runners:
        lines.append("- 脉客助手：还没装")
    return _out("账号和脉客助手现在的情况：\n\n" + "\n".join(lines), suggestions=["会不会封号", "有什么等我处理"])


def _quota(facts: dict) -> tuple[str, dict]:
    units = facts.get("ai_units")
    subscription = facts.get("subscription")
    if not isinstance(units, dict) or not isinstance(subscription, dict):
        return _out("现在还没有开通套餐，所以没有 AI 额度。套餐在[套餐与用量](/plan)里看。")
    expired = "已经到期了" if subscription.get("active") is False else f"{subscription.get('expire_at') or ''}到期"
    return _out(
        f"AI 额度还剩 **{_num(units.get('left'))}**（这个月一共 {_num(units.get('total'))}，已用 {_num(units.get('used'))}）。\n\n"
        f"现在的套餐是「{subscription.get('plan') or '未命名'}」，{expired}。每一项用了多少，在[套餐与用量](/plan)里。",
        suggestions=["怎么收费"],
    )


def _role(facts: dict, key: str) -> tuple[str, dict]:
    team = facts.get("team") if isinstance(facts.get("team"), dict) else {}
    role = next((item for item in team.get("roles") or () if isinstance(item, dict) and item.get("key") == key), None)
    if role is None:
        return _out("团队还没搭好，现在看不到岗位的情况。")
    return _out(f"**{role.get('name')}**现在：{role.get('status_line')}。", suggestions=["团队现在怎么设置的", "有什么等我处理"])


def _settings(definition: Any, facts: dict) -> tuple[str, dict]:
    plan, create, review, publish, engage = (_stage(definition, name) for name in ("plan", "create", "review", "publish", "engage"))
    status = (facts.get("team") or {}).get("status") if isinstance(facts.get("team"), dict) else None
    head = "团队现在是这样安排的" + ("，**现在暂停着**，恢复后才会接着干" if status == "paused" else "") + "："
    lines = [
        f"- **策划**：每周 {_num(plan.get('topics_per_week'))} 个选题，方向是" + "".join(f"「{item}」" for item in plan.get("pillars") or ()),
        f"- **创作**：每篇图文配 {_num(create.get('images_per_post'))} 张图",
        "- **你来拍板**：" + ("已经改成自动发布" if review.get("mode") == "auto" else "做好的内容先给你确认，你点了才发"),
        f"- **发布**：每天 {_num(publish.get('per_day'))} 条，时段 {'、'.join(publish.get('slots') or ())}",
        "- **获客**：" + ("已打开" if engage.get("enabled") else "没打开"),
    ]
    return _out(head + "\n\n" + "\n".join(lines) + "\n\n想改哪一项，直接说。细的设置在[团队](/team)里。", suggestions=["每天多发一条", "发布时间改到晚上 8 点"])
