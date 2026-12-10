"""对话驱动的部分：访谈、品牌定位卡、工作流建议、选题、日常对话（契约第 16 节）。

访谈和日常对话用对话模型（cfg.model_chat，为空时用 model_draft）流式返回；其余用起草模型一次性返回 JSON。
模型的输出一律先做结构校验和取值收敛：超长的截断，多了的裁掉，少得离谱的按结构不对处理（重试一次，仍不对抛 AiBadOutput）。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from functools import partial
from typing import Any

from .client import MSG_BAD_STRUCTURE, chat_json
from .common import (
    FORMATS,
    INTERVIEW_OPENING,
    INTERVIEW_QUESTIONS,
    INTERVIEW_READY,
    brief_fields,
    clean_text,
    clip,
    deliver,
    enough,
    fake_usage,
    fit_plain,
    merge_brief,
    missing_slot,
    one_line,
    str_items,
    text_key,
    to_int,
)
from .fake_assistant import fake_assistant_turn
from .fake_studio import fake_brand_card, fake_interview_turn, fake_topics, fake_workflow_plan
from .prompts_studio import (
    SUGGESTION_CHARS,
    SUGGESTIONS_MAX,
    assistant_messages,
    assistant_repair_messages,
    card_messages,
    interview_messages,
    interview_repair_messages,
    topics_messages,
    workflow_messages,
)
from .streaming import chat_reply
from .types import (
    AiBadOutput,
    AssistantResult,
    BrandBrief,
    ChatImage,
    ChatTurn,
    InterviewResult,
    LlmConfig,
    OnDelta,
    Usage,
    usage_with_units,
)

# 计费单位（契约第 13.4 节）：对话 1 轮 1，定位卡 10，一批选题 10。工作流建议是搭建的一步，契约没有定价，记 0
_UNITS_CHAT = 1
_UNITS_CARD = 10
_UNITS_TOPICS = 10
_UNITS_WORKFLOW = 0

# 用户已经说过这么多次时，再说的这一句就是最后一轮（加上这句是第 6 次）
_FORCE_READY_AFTER = 5
# 一次最多策划这么多条选题；选题标题最长留这么多字（提示词要求不超过 24 字，库里的列宽是 120）
_MAX_TOPICS = 30
_TOPIC_TITLE_MAX = 60
# 模型一次给出的修改指令、动作最多留这么多条
_MAX_OPS = 20
_MAX_ACTIONS = 10
# 一句话最多带几张图（契约第 25.2 节）
_MAX_IMAGES = 4

_WORKFLOW_KEYS = ("pillars", "topics_per_week", "formats", "slots", "keywords")
_DEFAULT_SLOTS = ("12:00", "20:00")
_DEFAULT_TOPICS_PER_WEEK = 5
_SLOT_RE = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")

# 模型没写回复正文时的兜底话术
_FALLBACK_DONE = "好的，已经按你说的安排了。"
_FALLBACK_NOTHING = "这句话我没有理解清楚，可以换个说法再说一次吗？"


def interview_opening() -> str:
    """访谈的开场白：固定的一段话，不调模型。"""
    return INTERVIEW_OPENING


def interview_turn(
    cfg: LlmConfig,
    brief: BrandBrief,
    history: Sequence[ChatTurn],
    text: str,
    *,
    on_delta: OnDelta | None = None,
    images: Sequence[ChatImage] = (),
) -> InterviewResult:
    """槽位式访谈的一轮：回应用户这句话，返回更新后的完整定位字段和是否问完。

    images 是商家这句话带的图片或视频，规则同 assistant_turn：配了看图模型且有画面时改用看图模型，结果的 saw_images 为真。

    - 必填项（行业、卖什么、卖给谁、平台）齐了 ready=True。history 里用户已经说过 5 次时（加上这句是第 6 次）
      强制 ready=True，缺的必填项由模型按已知信息补全，补不出就留空。
    - 模型给的字段按列宽截断；平台只收平台代码（中文名先映射，认不出的丢弃）；已知的项被模型清空了保留旧值。
    - 回复正文边到边交给 on_delta。拿不到结构化部分时定位字段不变，不抛错。
    """
    brief = merge_brief(brief, {})
    turns = list(history)
    # 用户发言次数由调用方数着，这里再保证一次：到了第 6 次必须收尾
    last_turn = sum(1 for turn in turns if turn.role == "user") >= _FORCE_READY_AFTER
    pictures = tuple(images)[:_MAX_IMAGES]
    vision = _can_see(cfg, pictures)
    if cfg.fake:
        reply, fields = fake_interview_turn(brief, text, last_turn)
        merged = merge_brief(brief, fields)
        deliver(reply, on_delta)
        usage = fake_usage(_UNITS_CHAT, text or "", reply)
        return InterviewResult(reply=reply, brief=merged, ready=last_turn or missing_slot(merged) is None, usage=usage, model="fake", saw_images=vision)

    outcome = chat_reply(
        cfg,
        model=cfg.model_vision if vision else (cfg.model_chat or cfg.model_draft),
        prompt=partial(interview_messages, brief, turns, text, last_turn, pictures, vision),
        repair_prompt=partial(interview_repair_messages, brief, turns, text, last_turn, pictures),
        parse=_parse_interview,
        on_delta=on_delta,
    )
    # 没有结构化结果时定位字段不变
    merged = brief if outcome.value is None else merge_brief(brief, outcome.value)
    # 是否问完由代码定，不采信模型给的 ready：必填项齐了，或者已经是最后一轮
    ready = last_turn or missing_slot(merged) is None
    reply = outcome.reply
    if not reply:
        # 模型只给了结构化部分、没写回复：按现在的进度补一句固定的话
        slot = missing_slot(merged)
        reply = INTERVIEW_READY if ready or slot is None else "好的，记下了。" + INTERVIEW_QUESTIONS[slot]
        deliver(reply, on_delta, size=len(reply))
    return InterviewResult(reply=reply, brief=merged, ready=ready, usage=usage_with_units(outcome.usage, _UNITS_CHAT), model=outcome.model, saw_images=vision)


def _can_see(cfg: LlmConfig, images: Sequence[ChatImage]) -> bool:
    return bool((cfg.model_vision or "").strip()) and any(image.pictures for image in images)


def build_brand_card(cfg: LlmConfig, brief: BrandBrief) -> tuple[dict, Usage]:
    """生成品牌定位卡（契约第 15.3 节的 BrandCard）：内容方向 3–4 个，客户画像 3 条，钩子 3 条，一句话定位不超过 20 字。"""
    if cfg.fake:
        card = _parse_card(fake_brand_card(brief))
        return card, fake_usage(_UNITS_CARD, str(brief_fields(brief)), str(card))
    card, usage, _ = chat_json(cfg, model=cfg.model_draft, prompt=partial(card_messages, brief), parse=_parse_card)
    return card, usage_with_units(usage, _UNITS_CARD)


def plan_workflow(cfg: LlmConfig, brief: BrandBrief, card: dict) -> tuple[dict, Usage]:
    """给出起步阶段的运营安排：{pillars, topics_per_week, formats, slots, keywords}，取值都在契约第 14.2 节的范围内。"""
    parse = partial(_parse_workflow, _card_pillar_names(card))
    if cfg.fake:
        plan = parse(fake_workflow_plan(brief, card))
        return plan, fake_usage(_UNITS_WORKFLOW, str(brief_fields(brief)), str(plan))
    plan, usage, _ = chat_json(cfg, model=cfg.model_draft, prompt=partial(workflow_messages, brief, card), parse=parse)
    return plan, usage_with_units(usage, _UNITS_WORKFLOW)


def plan_topics(
    cfg: LlmConfig,
    brief: BrandBrief,
    card: dict,
    *,
    pillars: Sequence[str],
    formats: Sequence[str],
    n: int,
    avoid_titles: Sequence[str] = (),
    workflow_instruction: str = "",
    references: Sequence[dict] = (),
    winners: Sequence[dict] = (),
) -> tuple[list[dict], Usage]:
    """策划一批选题，返回最多 n 条 {pillar, title, angle, format}；参考了 references 里某一条的，多一个 ref 记第几条。

    winners 是商家自己发过、在评论区带来客人最多的内容（{title, leads, won}），策划会多排同方向的选题。

    pillar 一定在传入的 pillars 里、format 一定在 formats 里（模型给了别的，按顺序轮流换成合法的）；
    标题互不相同，也不与 avoid_titles 重复。能用的不到 n 的一半按结构不对处理；够一半但不足 n 条时有几条给几条。
    """
    n = min(to_int(n), _MAX_TOPICS)
    # 一条都不要时不调模型、不计费
    if n <= 0:
        return [], Usage()
    # 内容方向原样使用（返回的 pillar 要能在传入的列表里找到）；没传时用定位卡里的。形式只留合法的，一个都没有就按图文
    allowed_pillars = list(dict.fromkeys(item for item in pillars if isinstance(item, str) and item.strip())) or _card_pillar_names(card)
    allowed_formats = [item for item in dict.fromkeys(formats) if item in FORMATS] or [FORMATS[0]]
    refs = list(references)[:20]
    parse = partial(_parse_topics, allowed_pillars, allowed_formats, n, list(avoid_titles), len(refs))
    if cfg.fake:
        topics = parse(fake_topics(brief, allowed_pillars, allowed_formats, n, avoid_titles))
        return topics, fake_usage(_UNITS_TOPICS, str(brief_fields(brief)), str(topics))
    # 多要两条备用：去掉重复的之后还能凑够 n 条
    prompt = partial(topics_messages, brief, card, allowed_pillars, allowed_formats, n + 2, list(avoid_titles), workflow_instruction, refs, list(winners)[:5])
    topics, usage, _ = chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=parse)
    return topics, usage_with_units(usage, _UNITS_TOPICS)


def assistant_turn(
    cfg: LlmConfig,
    brief: BrandBrief,
    *,
    definition: dict,
    context: dict,
    history: Sequence[ChatTurn],
    text: str,
    on_delta: OnDelta | None = None,
    images: Sequence[ChatImage] = (),
) -> AssistantResult:
    """日常对话的一轮：回答问题，或者给出修改指令（ops，契约第 14.2 节）、动作（actions，第 15.3、25.2 节）
    和建议的下一句话（suggestions，最多 3 条）。

    context 是调用方给的事实摘要，原样作为数据交给模型，模型只能据此回答数字；产品问题依据固定的产品说明。
    history 按字数预算截断（见 prompts_studio.fit_history）。
    images 是商家这句话带的图：配了看图模型（cfg.model_vision）且图片有内容时，这一轮改用看图模型、图片随消息发出，
    结果的 saw_images 为真；没配时只把名称、标签、描述作为文字交给对话模型，不报错。
    这里只保证 ops、actions 是字典的元组（不是字典的元素丢弃），白名单校验由调用方做。
    回复正文边到边交给 on_delta。拿不到结构化部分时 ops、actions、suggestions 为空，不抛错。
    """
    turns = list(history)
    pictures = tuple(images)[:_MAX_IMAGES]
    vision = _can_see(cfg, pictures)
    if cfg.fake:
        reply, value = fake_assistant_turn(definition, context, text, history=turns, images=pictures, vision=vision)
        ops, actions, suggestions = _parse_assistant(value)
        deliver(reply, on_delta)
        return AssistantResult(reply=reply, ops=ops, actions=actions, usage=fake_usage(_UNITS_CHAT, text or "", reply), model="fake", suggestions=suggestions, saw_images=vision)

    outcome = chat_reply(
        cfg,
        model=cfg.model_vision if vision else (cfg.model_chat or cfg.model_draft),
        prompt=partial(assistant_messages, brief, definition, context, turns, text, pictures, vision),
        repair_prompt=partial(assistant_repair_messages, brief, definition, context, turns, text, pictures),
        parse=_parse_assistant,
        on_delta=on_delta,
    )
    ops, actions, suggestions = outcome.value if outcome.value is not None else ((), (), ())
    reply = outcome.reply
    if not reply:
        reply = _FALLBACK_DONE if ops or actions else _FALLBACK_NOTHING
        deliver(reply, on_delta, size=len(reply))
    return AssistantResult(
        reply=reply,
        ops=ops,
        actions=actions,
        usage=usage_with_units(outcome.usage, _UNITS_CHAT),
        model=outcome.model,
        suggestions=suggestions,
        saw_images=vision,
    )


# ---------- 校验与收敛 ----------


def _parse_interview(value: Any) -> dict:
    """取出访谈的结构化部分里的定位字段。没有 brief 对象算结构不对。"""
    fields = value.get("brief") if isinstance(value, dict) else None
    if not isinstance(fields, dict):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return fields


def _parse_card(value: Any) -> dict:
    """校验并收敛品牌定位卡。

    一句话定位不超过 20 字；客户画像、钩子各留 3 条；内容方向最多留 4 个，每个要有名称。
    一句话定位或定位说明为空，或者客户画像、钩子、内容方向里有一项不到 2 条，按结构不对处理。
    """
    if not isinstance(value, dict):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    tagline = fit_plain(one_line(value.get("tagline")), 20)
    positioning = clip(clean_text(value.get("positioning")), 300)
    portraits = str_items(value.get("audience_portrait"), item_limit=60, max_items=3)
    hooks = str_items(value.get("hooks"), item_limit=40, max_items=3)
    pillars = _card_pillars(value.get("pillars"))
    if not tagline or not positioning:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    if not (enough(len(portraits), 3) and enough(len(hooks), 3) and enough(len(pillars), 3)):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return {
        "tagline": tagline,
        "positioning": positioning,
        "audience_portrait": portraits,
        "pillars": pillars,
        "tone_words": str_items(value.get("tone_words"), item_limit=8, max_items=5),
        "hooks": hooks,
    }


def _card_pillars(raw: Any) -> list[dict]:
    """定位卡里的内容方向：名称不超过 20 字（与工作流里的上限一致）、不重复，最多 4 个。"""
    pillars: list[dict] = []
    if not isinstance(raw, list):
        return pillars
    for item in raw:
        # 模型只给了名称（字符串）时也认
        entry = item if isinstance(item, dict) else {"name": item}
        name = fit_plain(one_line(entry.get("name")), 20)
        if not name or any(name == pillar["name"] for pillar in pillars):
            continue
        pillars.append(
            {
                "name": name,
                "why": clip(one_line(entry.get("why")), 100),
                "examples": str_items(entry.get("examples"), item_limit=40, max_items=3),
            }
        )
        if len(pillars) >= 4:
            break
    return pillars


def _card_pillar_names(card: Any) -> list[str]:
    raw = card.get("pillars") if isinstance(card, dict) else None
    return [pillar["name"] for pillar in _card_pillars(raw)]


def _parse_workflow(card_pillars: list[str], value: Any) -> dict:
    """校验并收敛运营安排，取值都落在契约第 14.2 节的范围内。

    内容方向 1–6 个、每个最长 20 字，模型没给时沿用定位卡里的；每周选题数 1–14，读不出数字按 5；
    内容形式只留合法的，一个都没有按图文；发布时间只留 HH:MM，去重后升序、最多 6 个，一个都没有按 12:00 和 20:00；
    关键词最多 20 个、每个最长 30 字。五项一项都没给算结构不对。
    """
    if not isinstance(value, dict) or not any(key in value for key in _WORKFLOW_KEYS):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    pillars = str_items(value.get("pillars"), item_limit=20, max_items=6) or card_pillars[:6]
    if not pillars:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    per_week = to_int(value.get("topics_per_week"))
    per_week = min(per_week, 14) if per_week >= 1 else _DEFAULT_TOPICS_PER_WEEK
    raw_formats = value.get("formats") if isinstance(value.get("formats"), list) else []
    formats = [item for item in dict.fromkeys(item for item in raw_formats if isinstance(item, str)) if item in FORMATS]
    return {
        "pillars": pillars,
        "topics_per_week": per_week,
        "formats": formats or [FORMATS[0]],
        "slots": _slots(value.get("slots")) or list(_DEFAULT_SLOTS),
        "keywords": str_items(value.get("keywords"), item_limit=30, max_items=20),
    }


def _slots(raw: Any) -> list[str]:
    """发布时间点：认 HH:MM（全角冒号、个位数的小时也认），去重后升序，最多 6 个。"""
    if not isinstance(raw, list):
        return []
    slots: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        match = _SLOT_RE.fullmatch(unicodedata.normalize("NFKC", item).strip())
        if match is not None:
            slots.add(f"{int(match.group(1)):02d}:{match.group(2)}")
    return sorted(slots)[:6]


def _parse_topics(pillars: list[str], formats: list[str], n: int, avoid_titles: list[str], ref_count: int, value: Any) -> list[dict]:
    """校验并收敛一批选题。

    标题不能为空、不能互相重复、不能与已有的标题重复（比较时忽略标点、空白和大小写）；
    pillar 不在允许的方向里、format 不在允许的形式里时，按顺序轮流换成合法的；多了裁到 n 条；
    能用的不到 n 的一半算结构不对。
    """
    # 模型直接给了列表、没包外层对象时也认
    raw = value.get("topics") if isinstance(value, dict) else value
    if not isinstance(raw, list):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    taken = {text_key(title) for title in avoid_titles if isinstance(title, str)}
    # 模型写的方向名和传入的差了空格、标点或大小写时，仍然对回传入的那个写法
    known_pillars = {text_key(pillar): pillar for pillar in pillars}
    topics: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = fit_plain(one_line(item.get("title")), _TOPIC_TITLE_MAX)
        key = text_key(title)
        if not key or key in taken:
            continue
        taken.add(key)
        index = len(topics)
        pillar = known_pillars.get(text_key(one_line(item.get("pillar"))))
        if pillar is None:
            pillar = pillars[index % len(pillars)] if pillars else ""
        content_format = item.get("format")
        if content_format not in formats:
            content_format = formats[index % len(formats)]
        topic = {"pillar": pillar, "title": title, "angle": clip(one_line(item.get("angle")), 300), "format": content_format}
        ref = item.get("ref")
        if isinstance(ref, int) and not isinstance(ref, bool) and 0 <= ref < ref_count:
            topic["ref"] = ref
        topics.append(topic)
        if len(topics) >= n:
            break
    if not enough(len(topics), n):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return topics


def _parse_assistant(value: Any) -> tuple[tuple, tuple, tuple]:
    """取出修改指令、动作和建议的下一句话。

    指令和动作只留字典，其余丢弃，不做白名单校验；建议只留非空的一行字，截到 SUGGESTION_CHARS 字、去重、最多 3 条。
    结构化部分不是对象算结构不对。
    """
    if not isinstance(value, dict):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return _dicts(value.get("ops"), _MAX_OPS), _dicts(value.get("actions"), _MAX_ACTIONS), _suggestions(value.get("suggestions"))


def _suggestions(raw: Any) -> tuple:
    if not isinstance(raw, (list, tuple)):
        return ()
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        line = fit_plain(one_line(item), SUGGESTION_CHARS)
        if line and line not in out:
            out.append(line)
        if len(out) >= SUGGESTIONS_MAX:
            break
    return tuple(out)


def _dicts(raw: Any, limit: int) -> tuple:
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(item for item in raw if isinstance(item, dict))[:limit]

