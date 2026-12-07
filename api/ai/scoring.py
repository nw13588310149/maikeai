from __future__ import annotations

import re
from functools import partial
from typing import Any

from .client import MSG_BAD_STRUCTURE, chat_json
from .fake import fake_score_comments
from .prompts import scoring_messages
from .types import AiBadOutput, CommentInput, LlmConfig, ProductBrief, ScoreResult, Usage, add_usage

# 一次模型调用最多评估 20 条，多了分批
_BATCH_SIZE = 20

# 模型先归类再给分；分数按类别收进对应的分数段（提示词里写的是同一套）。模型没给类别或给了认不出的类别时不收，照用它的分数。
CATEGORY_BANDS = {
    "buy": (80, 100),
    "pain": (60, 79),
    "related": (30, 59),
    "other": (0, 29),
    "seller": (0, 15),
}


def score_comments(
    cfg: LlmConfig,
    product: ProductBrief,
    comments: list[CommentInput],
    *,
    platform: str,
) -> tuple[list[ScoreResult], Usage]:
    # 空输入不调模型、不计费
    if not comments:
        return [], Usage()
    if cfg.fake:
        return fake_score_comments(product, comments)

    all_results: list[ScoreResult] = []
    # 计费：每条评论 1 个单位，与分了几批、调了几次模型无关
    usage_total = Usage(units=len(comments))
    # 任何一批失败都整次抛错、不返回部分结果：调用方不改线索状态、不计费，下次再试
    for i in range(0, len(comments), _BATCH_SIZE):
        batch = comments[i : i + _BATCH_SIZE]
        payload = [_comment_payload(c) for c in batch]
        # 每次请求都重新拼提示词，数据块的边界标记每次都是新的
        prompt = partial(scoring_messages, product, payload, platform)
        results, usage, _ = chat_json(cfg, model=cfg.model_score, prompt=prompt, parse=partial(_parse_results, batch))
        usage_total = add_usage(usage_total, usage)
        all_results.extend(results)
    return all_results, usage_total


def _comment_payload(comment: CommentInput) -> dict:
    # 控制成本：评论最多带 300 字，帖子正文最多带 200 字
    return {
        "ref": comment.ref,
        "source": comment.source if comment.source in ("comment", "post") else "comment",
        "nickname": _clip(comment.nickname, 40),
        "text": _clip(comment.text, 300),
        "item_title": _clip(comment.item_title, 80),
        "item_content": _clip(comment.item_content, 200),
    }


def _parse_results(batch: list[CommentInput], value: Any) -> list[ScoreResult]:
    """把模型给的结果对回本批评论；结构不对时抛 AiBadOutput，由 chat_json 重试一次（契约 12.7）。"""
    # 模型直接给了结果列表、没包外层对象时也认
    raw_results = value.get("results") if isinstance(value, dict) else value
    # 缺少结果列表、结果不是列表、输入非空而结果为空
    if not isinstance(raw_results, list) or not raw_results:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    usable: dict[str, dict] = {}
    for item in raw_results:
        entry = _usable_entry(item)
        if entry is not None:
            usable.setdefault(entry["ref"], entry)
    # 有效结果覆盖不到本批条目的一半：这次输出整体不可信，不能把缺的条目都记成 0 分
    covered = sum(1 for comment in batch if _ref_key(comment.ref) in usable)
    if covered * 2 < len(batch):
        raise AiBadOutput(MSG_BAD_STRUCTURE)

    # 每条输入都要有一条结果，顺序与输入一致；只缺个别条目时，缺的按 0 分、无意向补上
    results = []
    for comment in batch:
        entry = usable.get(_ref_key(comment.ref))
        if entry is None:
            results.append(_fallback(comment.ref))
            continue
        # intent 一律按分数重新计算，不采信模型给的
        score, reason, tags = entry["score"], entry["reason"], entry["tags"]
        if score > SELLER_CAP and looks_like_seller(comment.text):
            # 贴链接、「需要找我」这类卖家话术：模型判成高分也不信，按同行处理
            score, reason, tags = SELLER_CAP, "评论在推销或引流（贴链接、找我、试用），按同行处理", ("同行",)
        results.append(ScoreResult(ref=comment.ref, score=score, intent=_intent(score), reason=reason, tags=tags))
    return results


SELLER_CAP = 15
# 买家不会这么说话的卖家话术；「求链接」「有链接吗」是买家，所以不拿「链接」单字判断
_SELLER_RE = re.compile(
    r"https?://|www\.|\.cn/|\.com/|复制链接|注册购买|下单一个月|加群|进群|"
    r"需要(的)?(可以)?找我|有需要(的)?(私|找|滴|d)|找我(呀|啊|哦|拿|要|买)|私我|滴滴我|dd我|"
    r"免费(用|试用)?(一|1)天|试用(一|1)天|包教|功能强大",
    re.IGNORECASE,
)


def looks_like_seller(text: str) -> bool:
    return bool(_SELLER_RE.search(text or ""))


def _usable_entry(item: Any) -> dict | None:
    """一条结果能不能用：要有 ref 和能读成数字的分数。给了非法值的条目等于没给。"""
    if not isinstance(item, dict):
        return None
    ref = _ref_key(item.get("ref"))
    score = _parse_score(item.get("score"))
    if not ref or score is None:
        return None
    category = item.get("category")
    band = CATEGORY_BANDS.get(category.strip().lower()) if isinstance(category, str) else None
    if band is not None:
        score = max(band[0], min(band[1], score))
    reason = item.get("reason")
    reason = reason.strip()[:60] if isinstance(reason, str) else ""
    tags: tuple = ()
    tags_raw = item.get("tags")
    if isinstance(tags_raw, (list, tuple)):
        tags = tuple(tag.strip()[:12] for tag in tags_raw if isinstance(tag, str) and tag.strip())[:3]
    return {"ref": ref, "score": score, "reason": reason or "模型未给出有效理由", "tags": tags}


def _ref_key(ref: Any) -> str:
    # 模型可能把数字样子的 ref 写成数字，统一成去掉首尾空白的字符串再比对
    if isinstance(ref, bool) or not isinstance(ref, (str, int)):
        return ""
    return str(ref).strip()


def _parse_score(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if not isinstance(value, (int, float)):
        return None
    # 排除 NaN 和无穷大
    if not -1e9 < value < 1e9:
        return None
    # 分数裁剪到 0–100
    return max(0, min(100, int(value)))


def _fallback(ref: str) -> ScoreResult:
    return ScoreResult(ref=ref, score=0, intent="none", reason="模型未返回该条结果，已按无意向处理", tags=())


def _intent(score: int) -> str:
    # 意向与分数的对应：80 及以上 high，60–79 medium，30–59 low，30 以下 none
    if score >= 80:
        return "high"
    if score >= 60:
        return "medium"
    if score >= 30:
        return "low"
    return "none"


def _clip(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit]
