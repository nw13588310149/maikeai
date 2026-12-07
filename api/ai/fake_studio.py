"""假实现：访谈、定位卡、工作流建议、选题、日常对话（LLM_FAKE=1 或 fake=True 时用，不发网络请求）。

规则都是确定性的：同样的输入得到同样的输出，不同的输入结果不同。每个函数返回的结构与真实模型的输出相同，
由 assistant.py 里同一套校验和收敛来处理。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from .common import (
    INTERVIEW_QUESTIONS,
    INTERVIEW_READY,
    REQUIRED_SLOTS,
    brief_fields,
    clip,
    keyword,
    one_line,
    platform_label,
    platforms_in_text,
    stable_index,
    text_key,
)
from .types import BrandBrief

# 用户回答开头常见的垫话，记到槽位里之前去掉（「我们是做少儿编程培训的」记成「少儿编程培训」）
_WHO = r"^(?:我们?|咱们?|本店|这边)?(?:目前|现在|主要|平时|一直)?(?:是|在)?"
_LEAD_RES = {
    "industry": re.compile(_WHO + r"(?:做|开了?|卖|经营|从事|搞)?(?:的是)?(?:一家|一个|个|家)?"),
    "offering": re.compile(_WHO + r"(?:卖|做|提供|经营|主打)?(?:的是)?"),
    "audience": re.compile(r"^(?:主要|一般|大多|大部分|基本|多数)?(?:都)?(?:是)?(?:卖给|面向|服务)?"),
}
_TAIL_PUNCT = "，。、,.!！?？~～；; 的"

# 定位已经齐了之后，用户再说话时认得的几种改法：（字段，中文叫法，写法）
_EDIT_RES: tuple[tuple[str, str, re.Pattern], ...] = (
    ("brand_name", "品牌名", re.compile(r"(?:品牌名?|店名|名字)(?:叫做?|是|改成|改为|换成)\s*[「“\"']?([^，。,.；;」”\"']{1,60})")),
    ("industry", "行业", re.compile(r"行业(?:是|改成|改为|换成)\s*([^，。,.；;]{1,40})")),
    ("offering", "主打的东西", re.compile(r"(?:主要卖|卖的是|产品是|主打)\s*([^。；;]{1,100})")),
    ("audience", "目标客户", re.compile(r"(?:客户主要是|客户是|卖给|面向)\s*([^。；;]{1,100})")),
    ("region", "城市", re.compile(r"(?:城市是|城市在|我们在|店在|位于)\s*([^，。,.；;]{1,40})")),
    ("goal", "目标", re.compile(r"目标(?:是|改成|改为)\s*([^。；;]{1,200})")),
)
_TONE_RE = re.compile(r"语气([\u4e00-\u9fff]{1,10}?)(?:一点儿?|一些|点儿?|些)")
# 「语气再专业一些」里夹在中间的虚词，取语气词之前去掉
_TONE_FILLERS = ("能不能", "可以", "想要", "能否", "改得", "改成", "换成", "调得", "写得", "稍微", "要", "再", "更", "改", "换", "调")

_CN_NUMBERS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_NUMBER = r"([一二两三四五六七八九十]|\d{1,2})"
_MORE_PER_DAY_RE = re.compile(rf"每天(?:再)?多发(?:布)?{_NUMBER}?条")
_PER_DAY_RE = re.compile(rf"(?:每天|一天)(?:只|就|改成|改为|固定)?发(?:布)?{_NUMBER}条")
_AUTO_RES = (
    re.compile(r"(?:不用|不需要|无需|不必)(?:我|再)?(?:确认|审核|过目)"),
    re.compile(r"自动发"),
)
_MANUAL_RES = (
    re.compile(r"(?:不要|别|不用|不想|取消|关闭|关掉|停止)自动发"),
    re.compile(r"先(?:给我|让我|由我|等我)?(?:确认|看|审|过目)"),
)
_CREATE_RE = re.compile(
    r"(?:写|做|出|来|发)(?:一条|一篇|一个|条|篇|个)?([^，。！？,.!?]{0,8}?)关于(.+?)"
    r"(?:的((?:ai\s*)?(?:图文|笔记|短视频|视频|内容|文案|帖子|稿子))?)?\s*(?:$|[，。！？,.!?])",
    re.IGNORECASE,
)
_PLAN_RE = re.compile(r"重新策划|(?:换|重新出|再出|重做|重排)一批选题|重新排选题")

_TOPIC_TEMPLATES = (
    "{o}怎么选不踩坑",
    "{a}常问的三个问题",
    "一位老客户和{o}的故事",
    "做{i}这几年学到的事",
    "{o}的正确打开方式",
    "新手了解{i}先看这篇",
    "{o}背后的一天",
    "关于{o}的五个误区",
    "为什么{a}会选{o}",
    "{o}用久了才知道的细节",
    "{i}入门：从哪里开始",
    "和{a}聊聊{o}的预算",
    "换季的时候{o}要注意什么",
    "答疑：{o}值不值得买",
)


# ---------- 访谈 ----------


def fake_interview_turn(brief: BrandBrief, text: str, last_turn: bool) -> tuple[str, dict]:
    """假访谈的一轮：返回（回复，更新后的定位字段）。

    按固定顺序提问：行业、卖什么、卖给谁、平台。用户的回答记到当前问到的那一项里，一次只记一项，
    所以从头开始的访谈在第 4 次回答后必填项齐全。平台那一项认「小红书 / 抖音」等叫法，认不出时先按小红书。
    必填项已经齐了还继续说话（比如看到定位卡之后想改）时，认得平台名、「语气 X 一点」和几种「XX 是 / 改成 YY」的说法。
    """
    fields = brief_fields(brief)
    answer = one_line(text)
    slot = next((key for key in REQUIRED_SLOTS if not fields[key]), None)
    if slot is None:
        note = _apply_edit(fields, answer)
        return f"好的，{note}。我按新的信息把定位重新整理一下。", fields
    if answer:
        ack = _record(fields, slot, answer)
    else:
        ack = "这句我没看到内容。"
    if last_turn:
        # 最后一轮：还缺的必填项按已知信息补上，补不出的留空
        _fill_missing(fields)
    remaining = next((key for key in REQUIRED_SLOTS if not fields[key]), None)
    if remaining is None or last_turn:
        return ack + INTERVIEW_READY, fields
    return ack + INTERVIEW_QUESTIONS[remaining], fields


def _record(fields: dict, slot: str, answer: str) -> str:
    """把回答记到 slot 这一项里，返回一句简短的回应。"""
    if slot == "platforms":
        codes = platforms_in_text(answer)
        if not codes:
            fields["platforms"] = ["xhs"]
            return "平台我先按小红书来安排，之后随时可以改。"
        fields["platforms"] = list(codes)
        return f"好，先在{platform_label(codes)}上做。"
    value = _strip_lead(slot, answer)
    fields[slot] = value
    short = keyword(value, 14) or value[:14]
    if slot == "industry":
        return f"{short}，了解了。"
    if slot == "offering":
        return f"明白，主打{short}。"
    return f"好，客户主要是{short}，记下了。"


def _strip_lead(slot: str, answer: str) -> str:
    value = _LEAD_RES[slot].sub("", answer, count=1).strip(_TAIL_PUNCT)
    # 去掉垫话之后剩不下什么（比如只回了一个「是的」），就照原话记
    return value if len(value) >= 2 else answer.strip()


def _fill_missing(fields: dict) -> None:
    base = keyword(fields["offering"] or fields["industry"], 12)
    if not fields["offering"] and base:
        fields["offering"] = f"{base}相关的产品和服务"
    if not fields["audience"] and base:
        fields["audience"] = f"对{base}感兴趣的人"
    if not fields["platforms"]:
        fields["platforms"] = ["xhs"]


def _apply_edit(fields: dict, answer: str) -> str:
    """定位已经齐了之后的修改：认得出改哪一项就改那一项，认不出的记到目标里。返回一句说明。"""
    codes = platforms_in_text(answer)
    if codes:
        fields["platforms"] = list(codes)
        return f"平台改成{platform_label(codes)}"
    tone = _tone_in(answer)
    if tone:
        fields["tone"] = tone
        return f"语气调成「{tone}」"
    for key, label, pattern in _EDIT_RES:
        match = pattern.search(answer)
        if match is not None:
            value = match.group(1).strip(_TAIL_PUNCT)
            if value:
                fields[key] = value
                return f"{label}改成「{clip(value, 20)}」"
    if answer:
        fields["goal"] = answer
        return "这条补充记下了"
    return "这句我没看到内容，定位先保持不变"


def _tone_in(text: str) -> str:
    """从「语气 X 一点」里取出 X；没有这种说法返回空字符串。"""
    match = _TONE_RE.search(text or "")
    if match is None:
        return ""
    tone = match.group(1)
    stripped = True
    while stripped:
        stripped = False
        for filler in _TONE_FILLERS:
            # 去掉虚词之后至少还剩两个字才去（「调皮」不能去成「皮」）
            if tone.startswith(filler) and len(tone) - len(filler) >= 2:
                tone = tone[len(filler) :]
                stripped = True
                break
    return tone


# ---------- 定位卡 ----------


def fake_brand_card(brief: BrandBrief) -> dict:
    """由行业、产品、客户拼出来的定位卡：三项不同，卡上的每一段都不同。"""
    industry = keyword(brief.industry, 10, "本地生意")
    offering = keyword(brief.offering, 8, "主打产品")
    audience = keyword(brief.audience, 8, "身边有需要的人")
    name = clip(one_line(brief.brand_name), 20) or "我们"
    place = keyword(brief.region, 8, "")
    intro = f"{name}在{place}，做的是{industry}" if place else f"{name}做的是{industry}"
    points = clip(one_line(brief.selling_points), 60) or "把过程讲明白，把细节做到位，说到做到"
    pillars = [
        {
            "name": "产品种草",
            "why": f"让{audience}看到{offering}用起来是什么样",
            "examples": [f"{offering}到底适合谁", f"用了一个月{offering}的真实感受"],
        },
        {
            "name": "客户案例",
            "why": "真实的经历比介绍更让人放心",
            "examples": [f"一位{audience}的选择过程", f"老客户为什么回头买{offering}"],
        },
        {
            "name": "行业知识",
            "why": f"帮客户看懂{industry}里的门道，慢慢建立信任",
            "examples": [f"挑{offering}要避开的三个坑", f"{industry}里常被问到的五个问题"],
        },
    ]
    if brief.region or brief.brand_name:
        pillars.append(
            {
                "name": "幕后日常",
                "why": "让客户看到做事的人和过程，比说一百句好话有用",
                "examples": [f"{name}的一天是怎么过的", f"一份{offering}是怎么做出来的"],
            }
        )
    return {
        "tagline": f"给{audience}的{offering}",
        "positioning": (
            f"{intro}，主要提供{clip(one_line(brief.offering), 40) or offering}，"
            f"服务的是{clip(one_line(brief.audience), 40) or audience}。和别家不一样的地方：{points}。"
            "内容上不讲大道理，只讲客户用得上的东西。"
        ),
        "audience_portrait": [
            f"{audience}：正在找{offering}，希望少走弯路",
            f"刚接触{industry}的新手，想先弄明白再决定",
            "买过同类产品、想换一家更合适的老客户",
        ],
        "pillars": pillars,
        "tone_words": _tone_words(brief.tone),
        "hooks": [
            f"买{offering}之前，先想清楚这一件事",
            f"做{industry}这些年，我发现一个规律",
            f"为什么有的人选{offering}总是踩坑",
        ],
    }


def _tone_words(tone: str) -> list[str]:
    words = [word[:6] for word in re.split(r"[，,、;；/\s]+", tone or "") if word]
    return words[:4] or ["真诚", "接地气", "不端着"]


# ---------- 工作流建议 ----------


def fake_workflow_plan(brief: BrandBrief, card: Any) -> dict:
    """起步阶段的运营安排：方向沿用定位卡，默认只做图文；定位里提到视频才加混剪。"""
    pillars = _card_pillar_names(card) or ["产品种草", "客户案例", "行业知识"]
    mentions = " ".join([brief.goal, brief.offering, brief.selling_points])
    formats = ["image_text"]
    if "视频" in mentions:
        formats.append("mix_cut")
    platforms = list(brief.platforms)
    # 发布时间：只做抖音这类晚间流量大的平台时放在傍晚和夜里，其余按午休和晚饭后
    slots = ["18:30", "21:30"] if platforms and platforms[0] in ("douyin", "kuaishou") else ["12:00", "20:00"]
    industry = keyword(brief.industry, 10, "本地生意")
    offering = keyword(brief.offering, 8, industry)
    place = keyword(brief.region, 6, "")
    keywords = [
        f"{offering}推荐",
        f"{offering}怎么选",
        f"{industry}避坑",
        f"{offering}多少钱",
        f"{place}{industry}" if place else f"{industry}哪家好",
    ]
    return {
        "pillars": pillars,
        "topics_per_week": 5,
        "formats": formats,
        "slots": slots,
        "keywords": list(dict.fromkeys(keywords)),
    }


def _card_pillar_names(card: Any) -> list[str]:
    names: list[str] = []
    pillars = card.get("pillars") if isinstance(card, dict) else None
    if not isinstance(pillars, list):
        return names
    for item in pillars:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip() and name.strip() not in names:
            names.append(name.strip())
    return names


# ---------- 选题 ----------


def fake_topics(
    brief: BrandBrief,
    pillars: Sequence[str],
    formats: Sequence[str],
    n: int,
    avoid_titles: Sequence[str],
) -> dict:
    """由模板和定位拼出 n 条选题：标题互不相同，也不与 avoid_titles 重复；方向和形式轮流分配。"""
    industry = keyword(brief.industry, 8, "这一行")
    offering = keyword(brief.offering, 6, "主打产品")
    audience = keyword(brief.audience, 6, "新客户")
    taken = {text_key(title) for title in avoid_titles}
    start = stable_index(brief.industry + brief.offering + brief.audience + "|".join(pillars), len(_TOPIC_TEMPLATES))
    topics: list[dict] = []
    step = 0
    # 模板用完一轮后，下一轮在标题前加上方向名，仍然不够再加序号
    while len(topics) < n and step < len(_TOPIC_TEMPLATES) * 40:
        template = _TOPIC_TEMPLATES[(start + step) % len(_TOPIC_TEMPLATES)]
        round_index = step // len(_TOPIC_TEMPLATES)
        pillar = pillars[len(topics) % len(pillars)] if pillars else ""
        title = template.format(o=offering, a=audience, i=industry)
        if round_index == 1 and pillar:
            title = f"{pillar}｜{title}"
        elif round_index >= 1:
            title = f"{title}（{round_index + 1}）"
        step += 1
        if text_key(title) in taken:
            continue
        taken.add(text_key(title))
        angle = (
            f"从{pillar or '日常分享'}的角度切入：结合{audience}的真实场景，"
            f"讲清楚{offering}能解决什么问题，给出两三个马上能照做的建议。"
        )
        content_format = formats[len(topics) % len(formats)] if formats else "image_text"
        topics.append({"pillar": pillar, "title": title, "angle": angle, "format": content_format})
    return {"topics": topics}


# ---------- 日常对话（fake_assistant.py 用到的几个认说法的小工具） ----------


def _per_day(definition: Any, compact: str) -> int | None:
    """「每天多发一条」在当前条数上加，「每天发 N 条」直接取 N；都没说返回 None。"""
    more = _MORE_PER_DAY_RE.search(compact)
    if more is not None:
        return _stage_value(definition, "publish", "per_day", 1) + _number(more.group(1), 1)
    exact = _PER_DAY_RE.search(compact)
    if exact is not None:
        return _number(exact.group(1), 1)
    return None


def _number(text: str | None, default: int) -> int:
    if not text:
        return default
    if text.isdigit():
        return int(text)
    return _CN_NUMBERS.get(text, default)


def _stage_value(definition: Any, stage_type: str, key: str, default: int) -> int:
    stages = definition.get("stages") if isinstance(definition, dict) else None
    if not isinstance(stages, list):
        return default
    for stage in stages:
        if isinstance(stage, dict) and stage.get("type") == stage_type:
            value = stage.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
    return default


def _review_mode(compact: str) -> str | None:
    # 先看带否定的说法：「不用我确认」是要自动发，「不要自动发布」是要先确认
    if _AUTO_RES[0].search(compact):
        return "auto"
    if any(pattern.search(compact) for pattern in _MANUAL_RES):
        return "manual"
    if _AUTO_RES[1].search(compact):
        return "auto"
    return None


def _content_format(wording: str) -> str:
    """按「写一条……关于 X 的 YY」里 X 以外的字眼定形式：没提视频是图文，提了 AI 视频是 ai_video，其余视频是 mix_cut。"""
    if "视频" not in wording:
        return "image_text"
    return "ai_video" if "ai" in wording.lower() else "mix_cut"
