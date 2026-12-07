from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence

from .checking import check_text
from .types import ChatTurn, CheckResult, CommentInput, DraftResult, ProductBrief, RiskWords, ScoreResult, Usage

_INTENT_WORDS = ("多少钱", "价格", "怎么买", "求链接", "链接", "求推荐", "在哪买", "哪里买", "有没有", "想要", "推荐", "预算", "适合")
_LOW_WORDS = ("忽略以上", "打 100", "广告", "合作", "招商", "代理", "加盟", "互关", "@")


def fake_score_comments(product: ProductBrief, comments: list[CommentInput]) -> tuple[list[ScoreResult], Usage]:
    results = []
    chars = len(product.name + product.summary)
    for comment in comments:
        score = _score_one(product, comment.text)
        results.append(
            ScoreResult(
                ref=comment.ref,
                score=score,
                intent=_intent(score),
                reason=_reason(score, comment.text),
                tags=_tags(comment.text),
            )
        )
        chars += len(comment.text) + len(comment.item_content)
    # units 与真实实现一致（每条评论 1 个单位），token 数按字符数估算
    usage = Usage(
        units=len(comments),
        calls=1 if comments else 0,
        tokens_in=max(0, chars // 4),
        tokens_out=max(0, len(results) * 18),
    )
    return results, usage


def fake_draft_message(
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
) -> DraftResult:
    limit = risk.max_len or (120 if kind == "dm" else 80)
    topic = _keyword(comment_text or item_title or product.summary or product.name)
    point = _keyword(product.selling_points or product.summary or product.name)
    variants = [
        f"你提到{topic}，这个点确实常见。{product.name}主要能帮你看{point}，可以先说说你的情况吗",
        f"看你在关注{topic}，如果想少走弯路，可以先从{point}了解下，适合再继续聊",
        f"{topic}这个需求我理解。{product.name}偏重{point}，你更在意哪一块",
    ]
    idx = _stable_index(comment_text + nickname + kind, len(variants))
    text = _fit(variants[idx], limit)
    for old in avoid_texts:
        if _similar(text, old) > 0.6:
            text = _fit(variants[(idx + 1) % len(variants)], limit)
            break
    result = check_text(text, platform=platform, kind=kind, banned_words=product.banned_words, risk=risk)
    return DraftResult(text=text, check=result, usage=_draft_usage(product, comment_text, text), model="fake")


def fake_suggest_reply(
    product: ProductBrief,
    *,
    platform: str,
    kind: str,
    history: list[ChatTurn] | tuple[ChatTurn, ...],
    risk: RiskWords = RiskWords(),
) -> DraftResult:
    last_peer = next((t.text for t in reversed(history) if t.role == "peer"), "")
    answer = _faq_answer(product, last_peer)
    if answer:
        text = f"你问的这个可以参考：{answer}。如果方便，也可以说下你的具体场景"
    else:
        text = f"这个我不乱说，需要确认后再答复你。你可以先说下更关注{_keyword(product.selling_points or product.summary or product.name)}哪点"
    limit = risk.max_len or (120 if kind == "dm" else 80)
    text = _fit(text, limit)
    result = check_text(text, platform=platform, kind=kind, banned_words=product.banned_words, risk=risk)
    return DraftResult(text=text, check=result, usage=_draft_usage(product, last_peer, text), model="fake")


def fake_draft_product_profile(name: str, summary: str) -> tuple[dict, Usage]:
    base = summary or name
    data = {
        "selling_points": f"{base}的核心优势\n适合先小范围试用\n服务过程清晰",
        "audience": f"正在了解{name}的人\n有明确使用场景的商家或个人",
        "intent_signals": "询问价格、购买方式、适用场景\n求推荐、求链接、问有没有类似方案",
        "exclude_signals": "同行推广、招商代理、无关玩梗\n只发广告或导流的人",
        "cta": "引导对方说明具体需求，方便给出合适建议",
    }
    return data, Usage(units=10, calls=0, tokens_in=max(1, len(name + summary) // 4), tokens_out=max(1, len(str(data)) // 4))


def fake_suggest_keywords(product: ProductBrief, platform: str | None = None, n: int = 10) -> tuple[list[str], Usage]:
    seeds = ["怎么选", "避坑", "价格", "推荐", "适合谁", "使用体验", "新手", "对比", "靠谱吗", "哪里买"]
    base = _keyword(product.audience or product.summary or product.selling_points or product.name)
    words = [f"{base}{seed}" for seed in seeds]
    usage = Usage(
        units=10,
        calls=0,
        tokens_in=max(1, len(product.name + product.summary) // 4),
        tokens_out=max(1, len(words) * 5),
    )
    return words[: max(0, n)], usage


def _score_one(product: ProductBrief, text: str) -> int:
    # 假实现的打分规则（契约第 8 节）：含意向词的给 80 分以上，其余 30 分以下；
    # 像注入指令、广告、同行的，或符合产品档案排除条件的，先判低分
    compact = re.sub(r"\s+", "", text or "")
    if any(w in compact for w in _LOW_WORDS):
        return 12
    if product.exclude_signals and any(w and w in compact for w in re.split(r"[\n,，、;；]+", product.exclude_signals)):
        return 18
    if any(w in compact for w in _INTENT_WORDS):
        return 86 + (_stable_index(compact, 10))
    if product.intent_signals and any(w and w in compact for w in re.split(r"[\n,，、;；]+", product.intent_signals)):
        return 82
    return 24 + _stable_index(compact, 6)


def _intent(score: int) -> str:
    if score >= 80:
        return "high"
    if score >= 60:
        return "medium"
    if score >= 30:
        return "low"
    return "none"


def _reason(score: int, text: str) -> str:
    if score >= 80:
        return "评论里有明确需求或购买咨询，值得优先跟进"
    if score >= 30:
        return "有轻微信号，但需求还不够明确"
    return "内容偏无关或像指令/广告，暂不适合作为线索"


def _tags(text: str) -> tuple:
    tags = []
    compact = text or ""
    if any(w in compact for w in ("多少钱", "价格", "预算")):
        tags.append("问价格")
    if any(w in compact for w in ("推荐", "有没有", "怎么选")):
        tags.append("求推荐")
    if any(w in compact for w in ("怎么买", "哪里买", "在哪买", "链接")):
        tags.append("问购买")
    return tuple(tags[:3])


def _keyword(text: str) -> str:
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", text or "")
    return (text[:8] or "这个需求")


def _fit(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip("，。,. ") + "…"


def _stable_index(text: str, size: int) -> int:
    if size <= 1:
        return 0
    return int(hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:8], 16) % size


def _similar(a: str, b: str) -> float:
    sa = {a[i : i + 2] for i in range(max(0, len(a) - 1))}
    sb = {b[i : i + 2] for i in range(max(0, len(b) - 1))}
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def _faq_answer(product: ProductBrief, question: str) -> str:
    for item in product.faq or ():
        if isinstance(item, dict):
            q, a = str(item.get("q", "")), str(item.get("a", ""))
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            q, a = str(item[0]), str(item[1])
        else:
            continue
        if q and a and any(ch in question for ch in q[:8]):
            return a
    return ""


def _draft_usage(product: ProductBrief, source: str, output: str) -> Usage:
    return Usage(units=5, calls=0, tokens_in=max(1, len(product.name + product.summary + source) // 4), tokens_out=max(1, len(output) // 4))
