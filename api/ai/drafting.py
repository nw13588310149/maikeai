from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from functools import partial
from typing import Any

from .checking import check_text, own_links_in
from .client import MSG_BAD_STRUCTURE, chat_json
from .fake import fake_draft_message, fake_draft_product_profile, fake_suggest_keywords, fake_suggest_reply
from .prompts import draft_messages, followup_messages, keywords_messages, profile_messages
from .types import (
    AiBadOutput,
    ChatTurn,
    CheckResult,
    DraftResult,
    LlmConfig,
    ProductBrief,
    RiskWords,
    Usage,
    add_usage,
    usage_with_units,
)

_PROFILE_KEYS = ("selling_points", "audience", "intent_signals", "exclude_signals", "cta")
# 与最近发过的话的相似度超过这个值算雷同
_SIMILAR_LIMIT = 0.62
# 获客回复（正文 + 结尾引导话）的总字数上限
REPLY_MAX_LEN = 60
_TAIL_PUNCT = "，,。.！!？?～~、；; "


def draft_message(
    cfg: LlmConfig,
    product: ProductBrief,
    *,
    platform: str,
    kind: str,
    comment_text: str,
    nickname: str = "",
    item_title: str = "",
    source: str = "comment",
    avoid_texts: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
    workflow_instruction: str = "",
    append_cta: bool = False,
) -> DraftResult:
    """起草一条话术。

    `append_cta=True`（获客回复）时：模型只写正文，产品档案的 cta 由这里接在结尾，
    正文 + cta 合计不超过 `REPLY_MAX_LEN` 字，cta 不会被截断或漏掉。
    """
    # 长度上限取 risk.max_len，为 0 时用内置默认（回复和评论 80 字，私信 120 字）
    max_len = risk.max_len or _default_limit(kind)
    tail = (product.cta or "").strip() if append_cta else ""
    if append_cta:
        max_len = min(max_len, REPLY_MAX_LEN)
        tail = tail[: max_len - 8]
    body_len = max_len - len(tail) - 1 if tail else max_len
    if tail:
        # 引导话由代码负责，不让模型再写一遍
        product = replace(product, cta="")
        risk = replace(risk, max_len=body_len)
    if cfg.fake:
        draft = fake_draft_message(
            product,
            platform=platform,
            kind=kind,
            comment_text=comment_text,
            nickname=nickname,
            item_title=item_title,
            source=source,
            avoid_texts=avoid_texts,
            risk=risk,
        )
        return _with_tail(draft, tail, max_len, platform=platform, kind=kind, product=product, risk=risk) if append_cta else draft
    draft = _draft_body(
        cfg, product, platform=platform, kind=kind, comment_text=comment_text, nickname=nickname, item_title=item_title,
        source=source, avoid_texts=avoid_texts, risk=risk, workflow_instruction=workflow_instruction,
        max_len=body_len, tail=tail,
    )
    return _with_tail(draft, tail, max_len, platform=platform, kind=kind, product=product, risk=risk) if append_cta else draft


def join_tail(body: str, tail: str, limit: int) -> str:
    """把引导话接在正文后面：正文里已经写了的先去掉，正文过长就截正文，保证引导话完整出现在结尾。"""
    body = (body or "").strip()
    if not tail:
        return _fit(body, limit)
    body = body.replace(tail, "").strip().rstrip(_TAIL_PUNCT)
    room = limit - len(tail) - 1
    if room <= 0:
        return tail[:limit]
    if len(body) > room:
        cut = body[:room]
        stop = max(cut.rfind(mark) for mark in "，。！？；,!?;")
        body = (cut[:stop] if stop >= room // 2 else cut).rstrip(_TAIL_PUNCT)
    return f"{body}。{tail}" if body else tail


def _with_tail(draft: DraftResult, tail: str, limit: int, *, platform: str, kind: str, product: ProductBrief, risk: RiskWords) -> DraftResult:
    text = join_tail(draft.text, tail, limit)
    if text == draft.text:
        return draft
    # 引导话是商家自己写的：里面的网址不当成联系方式拦下，记一条提醒（契约第 12.7 节）
    checked = check_text(
        text, platform=platform, kind=kind, banned_words=product.banned_words, risk=replace(risk, max_len=limit), own_links=own_links_in(tail)
    )
    return DraftResult(text=text, check=checked, usage=draft.usage, model=draft.model)


def _draft_body(
    cfg: LlmConfig,
    product: ProductBrief,
    *,
    platform: str,
    kind: str,
    comment_text: str,
    nickname: str,
    item_title: str,
    source: str,
    avoid_texts: Sequence[str],
    risk: RiskWords,
    workflow_instruction: str,
    max_len: int,
    tail: str,
) -> DraftResult:
    # 计费固定 5 个单位，不管内部重写了几次；calls 和 token 数如实累计
    usage_total = Usage(units=5)
    notes: list[str] = []
    similar_rewritten = False
    block_rewritten = False
    long_rewritten = False
    # 要接引导话时不在解析时截断（截出来的「…」接上引导话不成句），超长先让模型重写一次，仍超长由 join_tail 在标点处截
    parse_limit = 0 if tail else max_len
    # 雷同、block 命中各只重写一次（契约 12.7），所以最多生成三版；重写后仍有命中就照常返回，由调用方存成待修改的草稿
    while True:
        # 对方的昵称、评论、帖子标题是外部内容，进数据块；产品档案、最近发过的话、重写说明在数据块之外
        prompt = partial(
            draft_messages,
            product,
            platform=platform,
            kind=kind,
            source=source,
            max_len=max_len,
            nickname=_clip(nickname, 40),
            comment_text=_clip(comment_text, 300),
            item_title=_clip(item_title, 80),
            avoid_texts=list(avoid_texts)[:8],
            rewrite_note=" ".join(notes),
            workflow_instruction=workflow_instruction,
            cta_tail=tail,
        )
        # 模型没有给出文本时 _parse_text 抛 AiBadOutput，chat_json 重试一次后仍没有就抛给调用方
        text, usage, model_name = chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=partial(_parse_text, parse_limit))
        usage_total = add_usage(usage_total, usage)
        checked = check_text(text, platform=platform, kind=kind, banned_words=product.banned_words, risk=risk)
        rewrite = False
        if tail and not long_rewritten and len(text.replace(tail, "")) > max_len:
            notes.append(f"上一次正文写了 {len(text)} 字，太长了，正文必须在 {max_len} 字以内，只留最要紧的一句。")
            long_rewritten = True
            rewrite = True
        if not similar_rewritten and any(_similar(text, old) > _SIMILAR_LIMIT for old in avoid_texts):
            notes.append("上一次与最近发过的话过于相似，请换一种说法。")
            similar_rewritten = True
            rewrite = True
        block_words = _block_words(checked)
        if not block_rewritten and block_words:
            notes.append("上一次出现了不能出现的内容，请避开：" + "、".join(block_words[:8]) + "。")
            block_rewritten = True
            rewrite = True
        if not rewrite:
            return DraftResult(text=text, check=checked, usage=usage_with_units(usage_total, 5), model=model_name)


def suggest_reply(
    cfg: LlmConfig,
    product: ProductBrief,
    *,
    platform: str,
    kind: str,
    history: Sequence[ChatTurn],
    risk: RiskWords = RiskWords(),
    workflow_instruction: str = "",
    item_title: str = "",
) -> DraftResult:
    if cfg.fake:
        return fake_suggest_reply(product, platform=platform, kind=kind, history=tuple(history), risk=risk)

    max_len = risk.max_len or _default_limit(kind)
    # 计费固定 5 个单位
    usage_total = Usage(units=5)
    rewrite_note = ""
    # 对话历史是外部内容，进数据块
    turns = [{"role": t.role, "text": _clip(t.text, 300)} for t in history]
    while True:
        prompt = partial(
            followup_messages,
            product,
            platform=platform,
            kind=kind,
            max_len=max_len,
            history=turns,
            rewrite_note=rewrite_note,
            workflow_instruction=workflow_instruction,
            item_title=_clip(item_title, 80),
        )
        text, usage, model_name = chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=partial(_parse_text, max_len))
        usage_total = add_usage(usage_total, usage)
        checked = check_text(text, platform=platform, kind=kind, banned_words=product.banned_words, risk=risk)
        block_words = _block_words(checked)
        # 有 block 命中时把命中的词告诉模型，只重写一次；重写后仍有命中就照常返回（check.ok=False）
        if block_words and not rewrite_note:
            rewrite_note = "上一次出现了不能出现的内容，请避开：" + "、".join(block_words[:8]) + "。"
            continue
        return DraftResult(text=text, check=checked, usage=usage_with_units(usage_total, 5), model=model_name)


def draft_product_profile(cfg: LlmConfig, name: str, summary: str) -> tuple[dict, Usage]:
    if cfg.fake:
        return fake_draft_product_profile(name, summary)
    profile, usage, _ = chat_json(cfg, model=cfg.model_draft, prompt=partial(profile_messages, name, summary), parse=_parse_profile)
    # 计费：AI 填产品档案固定 10 个单位
    return profile, usage_with_units(usage, 10)


def suggest_keywords(cfg: LlmConfig, product: ProductBrief, platform: str | None = None, n: int = 10) -> tuple[list[str], Usage]:
    if cfg.fake:
        return fake_suggest_keywords(product, platform, n)
    # 一个都不要时不调模型、不计费
    if n <= 0:
        return [], Usage()
    prompt = partial(keywords_messages, product, platform, n)
    keywords, usage, _ = chat_json(cfg, model=cfg.model_draft, prompt=prompt, parse=partial(_parse_keywords, product.name, n))
    # 计费：AI 推荐关键词固定 10 个单位
    return keywords, usage_with_units(usage, 10)


def _parse_text(max_len: int, value: Any) -> str:
    """取出模型写的话术。没有给出文本（缺键、不是字符串、空字符串）算结构不对，抛 AiBadOutput。"""
    text = value.get("text") if isinstance(value, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return _fit(text.strip(), max_len)


def _parse_profile(value: Any) -> dict:
    """取出产品档案的五个字段，值都是字符串。五个字段全空算结构不对。"""
    if not isinstance(value, dict):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    profile = {key: _profile_text(value.get(key)) for key in _PROFILE_KEYS}
    if not any(profile.values()):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return profile


def _profile_text(value: Any) -> str:
    # 多条用换行分隔：模型给了数组时拼成多行；不是文本的值给空字符串
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        lines = [item.strip() for item in value if isinstance(item, str) and item.strip()]
        return "\n".join(lines)
    return ""


def _parse_keywords(product_name: str, limit: int, value: Any) -> list[str]:
    """取出关键词列表。缺少列表、不是列表、清理后一个不剩都算结构不对。"""
    # 模型直接给了列表、没包外层对象时也认
    raw = value.get("keywords") if isinstance(value, dict) else value
    if not isinstance(raw, list):
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    keywords: list[str] = []
    # 去重、去掉产品名本身、每个不超过 30 字、最多 limit 个
    for item in raw:
        if not isinstance(item, str):
            continue
        word = item.strip()[:30]
        if not word or word == product_name or word in keywords:
            continue
        keywords.append(word)
        if len(keywords) >= limit:
            break
    if not keywords:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return keywords


def _block_words(checked: CheckResult) -> list[str]:
    # 写进重写说明的命中片段截短：它来自模型上一版的输出，不让一长串内容借这个口子进到数据块之外
    return [hit.word[:40] for hit in checked.hits if hit.level == "block"]


def _default_limit(kind: str) -> int:
    return 120 if kind == "dm" else 80


def _clip(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit]


def _fit(text: str, limit: int) -> str:
    if not limit or len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip("，。,. ") + "…"


def _similar(a: str, b: str) -> float:
    # 雷同检查：字符二元组的 Jaccard 相似度，1 为完全相同
    sa = {a[i : i + 2] for i in range(max(0, len(a) - 1))}
    sb = {b[i : i + 2] for i in range(max(0, len(b) - 1))}
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0
