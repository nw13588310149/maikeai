"""媒体生成提示词的中间层（内容流水线这一侧）。

写稿的模型已经按 skill 的写法给出了每张图、每个镜头的画面描述（见 `skills.inline_rules`）。
这一层不再调模型：按 skill 包的结构把描述补成目标模型能稳定执行的提示词——用途、构图或镜头、光线、收尾、声音和安全要求，
描述里已经写到的不重复补，也不把商家没有说过的卖点、人物或场景编进画面。目标模型不同，写法也不同（见 `skills.dialect_of`）。
"""

from __future__ import annotations

import re

from . import skills

# 描述已经够具体时，选题和角度不再往画面里加：那是给人看的编辑意图，图片模型容易把它画成字
_THIN_SUBJECT = 40


def optimize_image_prompt(
    prompt: str,
    *,
    title: str = "",
    topic: str = "",
    angle: str = "",
    pillar: str = "",
    platform: str = "",
    model: str = "",
    index: int = -1,
    industry: str = "",
) -> str:
    """把图文配图描述整理成可以提交的提示词。

    model 是服务商侧的型号名，决定写法和字数上限；index 是这张图在这篇图文里排第几（0 是封面的底图，要给标题留位置），
    不知道时不传；industry 是商家的行业，和选题一起用来判断场景。pillar 是内容方向，只是编辑上的分类，不写进画面。
    """
    subject = _first(prompt, title, topic)
    role = "cover" if index == 0 else "inner" if index > 0 else ""
    plan = skills.make_plan("image", subject, model=model, role=role, hints=(industry, topic, title))
    return skills.compose(plan, subject, context=_context(subject, topic, angle), platform=platform)


def optimize_video_prompt(
    prompt: str,
    *,
    title: str = "",
    topic: str = "",
    angle: str = "",
    platform: str = "douyin",
    model: str = "",
    seconds: int = 0,
    industry: str = "",
) -> str:
    """把 AI 视频的一个镜头描述整理成可以提交的提示词：一个连续镜头，结尾停一秒方便剪辑，不带字幕和人声。

    model、industry 的含义同上；seconds 是这个镜头的时长。画幅和时长由接口参数决定，不写进提示词，所以 platform 不再影响内容。
    """
    subject = _first(prompt, title, topic)
    plan = skills.make_plan("video", subject, model=model, seconds=seconds, role="shot", hints=(industry, topic, title))
    return skills.compose(plan, subject, context=_context(subject, topic, angle), platform=platform)


def _context(subject: str, topic: str, angle: str) -> str:
    if len(subject) >= _THIN_SUBJECT:
        return ""
    items: list[str] = []
    for value in (topic, angle):
        text = _clean(value)
        if text and text not in subject and text not in items:
            items.append(text)
    return "内容主题：" + "；".join(items) if items else ""


def _first(*values: str) -> str:
    for value in values:
        text = _clean(value)
        if text:
            return text
    return ""


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip(" ;；\n\r")
