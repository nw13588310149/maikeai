"""对话、定位卡、选题、写稿这些函数共用的东西：平台代码、定位字段的宽度、访谈的固定话术、文本清理。"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from .types import BrandBrief, OnDelta, Usage

# 平台代码与中文名（契约第 0 节）。fake 只在联调时用，提示词里不告诉模型
PLATFORM_NAMES: dict[str, str] = {
    "xhs": "小红书",
    "douyin": "抖音",
    "kuaishou": "快手",
    "weibo": "微博",
    "tieba": "贴吧",
    "zhihu": "知乎",
    "bilibili": "B站",
    "fake": "假平台",
}
PROMPT_PLATFORMS: tuple[str, ...] = tuple(code for code in PLATFORM_NAMES if code != "fake")
# 平台的常见叫法（已经是小写、半角），用来把中文名映射成平台代码
_PLATFORM_ALIASES: dict[str, tuple[str, ...]] = {
    "xhs": ("小红书", "小红薯", "红书", "xiaohongshu", "rednote"),
    "douyin": ("抖音", "douyin"),
    "kuaishou": ("快手", "kuaishou"),
    "weibo": ("微博", "weibo"),
    "tieba": ("贴吧", "tieba"),
    "zhihu": ("知乎", "zhihu"),
    "bilibili": ("b站", "哔哩哔哩", "哔站", "bilibili"),
    "fake": ("假平台",),
}

# 内容形式（契约第 13.1 节）
FORMATS: tuple[str, ...] = ("image_text", "mix_cut", "ai_video")
FORMAT_NAMES: dict[str, str] = {"image_text": "图文笔记", "mix_cut": "混剪视频", "ai_video": "AI 视频"}

# 品牌定位各文字项的长度上限，与 brand_profiles 的列宽一致（契约第 14 节）；三个长文本各 500
BRIEF_WIDTHS: dict[str, int] = {
    "brand_name": 60,
    "industry": 40,
    "offering": 500,
    "audience": 500,
    "selling_points": 500,
    "tone": 40,
    "goal": 200,
    "region": 40,
}
# 访谈的必填项，也是假实现提问的顺序
REQUIRED_SLOTS: tuple[str, ...] = ("industry", "offering", "audience", "platforms")

# 访谈的固定话术：开场白、每个必填项的问法（口语化，后面带两三个可以照着答的示例）、收尾
INTERVIEW_QUESTIONS: dict[str, str] = {
    "industry": "你是做什么行业的？比如「开了家社区烘焙店」「做少儿编程培训」「在网上卖宠物用品」，照这样说一句就行。",
    "offering": "那你主要卖什么，或者提供什么服务？比如「现烤面包和生日蛋糕」「周末小班课」「猫粮和猫砂」，说两三样主打的就行。",
    "audience": "这些主要是卖给谁的？比如「附近小区的宝妈」「刚工作的年轻人」「给孩子报班的家长」，说说你印象里买得多的那类人。",
    "platforms": "你想在哪些平台上做内容？比如「小红书」「抖音」，或者「小红书和抖音都做」。",
}
INTERVIEW_OPENING = (
    "你好，我是脉客星球。先聊两句你的生意，我来帮你理清定位、搭好一支营销团队。\n\n"
    "先说说，" + INTERVIEW_QUESTIONS["industry"]
)
INTERVIEW_READY = "了解了，我先把你的定位整理出来，稍等一下。"

# 截断之后留在末尾不好看的标点
_TRAILING_PUNCT = "，。、,.!！?？：:；;~～…—- \t\r\n"
_SENTENCE_END = "。！？!?…\n"


def platform_codes(value: Any) -> tuple[str, ...]:
    """把模型或用户给的平台写法收成平台代码：认代码本身和常见的中文叫法，认不出的丢弃，去重并保持顺序。"""
    if isinstance(value, str):
        items: Sequence[Any] = [value]
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        return ()
    codes: list[str] = []
    for item in items:
        if not isinstance(item, str):
            continue
        for code in platforms_in_text(item):
            if code not in codes:
                codes.append(code)
    return tuple(codes)


def platforms_in_text(text: str) -> tuple[str, ...]:
    """一段话里提到了哪些平台，按出现的先后给出平台代码。"""
    norm = unicodedata.normalize("NFKC", text or "").lower()
    found: list[tuple[int, str]] = []
    for code, aliases in _PLATFORM_ALIASES.items():
        positions = [norm.find(alias) for alias in aliases if alias in norm]
        # 平台代码本身要单独成词才算，不从别的英文词里抠
        match = re.search(rf"(?<![a-z0-9]){re.escape(code)}(?![a-z0-9])", norm)
        if match is not None:
            positions.append(match.start())
        if positions:
            found.append((min(positions), code))
    return tuple(code for _, code in sorted(found))


def platform_label(codes: Sequence[str]) -> str:
    """平台代码的中文名，用「和」连起来，给用户看的话里用。"""
    return _join_items([PLATFORM_NAMES.get(code, code) for code in codes])


def brief_fields(brief: BrandBrief | None) -> dict:
    """定位字段的字典形式，放进提示词的数据块或交给假实现改。"""
    brief = brief or BrandBrief()
    return {
        "brand_name": brief.brand_name or "",
        "industry": brief.industry or "",
        "offering": brief.offering or "",
        "audience": brief.audience or "",
        "selling_points": brief.selling_points or "",
        "tone": brief.tone or "",
        "goal": brief.goal or "",
        "platforms": list(platform_codes(list(brief.platforms or ()))),
        "region": brief.region or "",
    }


def merge_brief(brief: BrandBrief | None, fields: Any) -> BrandBrief:
    """把模型（或假实现）给出的定位字段并到已知的定位上。

    规则：文字项按 brand_profiles 的列宽截断；模型把已经知道的项清空了（空串、缺键、类型不对）保留旧值；
    platforms 只收平台代码（中文名先映射，认不出的丢弃），一个都认不出时保留旧值。
    """
    old = brief_fields(brief)
    new = fields if isinstance(fields, dict) else {}
    merged: dict[str, Any] = {}
    for key, width in BRIEF_WIDTHS.items():
        value = _brief_text(new.get(key), width)
        merged[key] = value or clip(old[key], width)
    codes = platform_codes(new.get("platforms"))
    merged["platforms"] = codes or tuple(old["platforms"])
    return BrandBrief(**merged)


def _brief_text(value: Any, width: int) -> str:
    # 模型偶尔把多条写成数组：用顿号连起来；其余类型一律当作没给
    if isinstance(value, (list, tuple)):
        value = "、".join(item.strip() for item in value if isinstance(item, str) and item.strip())
    if not isinstance(value, str):
        return ""
    # 短的项（行业、语气、城市、品牌名、目标）收成一行；三个长文本保留换行
    text = clean_text(value) if width >= 500 else one_line(value)
    return clip(text, width)


def missing_slot(brief: BrandBrief) -> str | None:
    """还没问到的第一个必填项；都有了返回 None。"""
    fields = brief_fields(brief)
    for slot in REQUIRED_SLOTS:
        if not fields[slot]:
            return slot
    return None


def clean_text(value: Any) -> str:
    """模型给的一段文字：不是字符串当作空；统一换行，去掉行尾空白和首尾空白，连续的空行并成一个。"""
    if not isinstance(value, str):
        return ""
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def one_line(value: Any) -> str:
    """收成一行：换行和连续的空白都变成一个空格。"""
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()


def clip(text: str, limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit]


def fit_plain(text: str, limit: int) -> str:
    """短文本（标题、封面字、字幕）的截断：超长直接截到上限，末尾的标点不要。"""
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip(_TRAILING_PUNCT)


def fit_paragraphs(text: str, limit: int) -> str:
    """长文本（正文）的截断：超长时尽量断在上限之前最近的句末或段落末，实在找不到再硬截。"""
    text = text or ""
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind(mark) for mark in _SENTENCE_END)
    # 句末离上限太远（要丢掉三成以上）就不迁就了，直接截
    if cut >= limit * 0.7:
        return head[: cut + 1].rstrip()
    return head.rstrip()


def str_items(value: Any, *, item_limit: int, max_items: int) -> list[str]:
    """模型给的字符串列表：只留非空的字符串，每个收成一行并截到 item_limit，去重，最多 max_items 个。"""
    if not isinstance(value, (list, tuple)):
        return []
    items: list[str] = []
    for item in value:
        text = fit_plain(one_line(item), item_limit)
        if text and text not in items:
            items.append(text)
        if len(items) >= max_items:
            break
    return items


def to_int(value: Any) -> int:
    """模型给的数字转成整数；转不出来（包括 NaN、无穷大、布尔值）按 0。"""
    if isinstance(value, bool):
        return 0
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return 0
    if not isinstance(value, (int, float)):
        return 0
    if not -1e12 < value < 1e12:
        return 0
    return int(value)


def enough(count: int, required: int) -> bool:
    """数量够不够用：不到要求的一半算少得离谱，按结构不对处理；够一半就照有的用。"""
    return count * 2 >= required


def text_key(text: str) -> str:
    """比较两段短文本是不是同一个（比如选题标题查重）：忽略大小写、全半角、空白和标点。"""
    norm = unicodedata.normalize("NFKC", text or "").lower()
    return "".join(char for char in norm if char.isalnum())


def keyword(text: str, limit: int, default: str | None = None) -> str:
    """从用户的一句话里取一个能嵌进句子里的短语，不超过 limit 个字。假实现拼文案用。

    取第一个分句、去掉标点；太长时不从词中间硬截，而是依次尝试：只留并列的前几项（「现烤面包和生日蛋糕」留「现烤面包」）、
    只留最后一个「的」后面的中心词（「附近小区的宝妈」留「宝妈」）。都不行时用 default；没给 default 才硬截。
    原话是空的也用 default。
    """
    first = re.split(r"[，。；！？,;!?\n]", (text or "").strip(), maxsplit=1)[0]
    word = re.sub(r"[^\w、]+", "", first).strip("、_")
    if not word:
        return default or ""
    if len(word) <= limit:
        return word
    head = _leading_items(word, limit)
    if head:
        return head
    core = _split_items(word)[0].rsplit("的", 1)[-1]
    if 2 <= len(core) <= limit:
        return core
    return word[:limit] if default is None else default


def _split_items(word: str) -> list[str]:
    """按顿号和「和、与、及、跟、或」拆成并列的几项；拆出来有一边不足两个字的不算并列（「和牛」「温和」）。"""
    items = [word]
    for mark in ("、", "以及", "还有", "和", "与", "及", "跟", "或"):
        pieces: list[str] = []
        for item in items:
            parts = item.split(mark)
            pieces.extend(parts if all(len(part) >= 2 for part in parts) else [item])
        items = pieces
    return items


def _leading_items(word: str, limit: int) -> str:
    """并列的几项里，从头起能放进 limit 个字的那几项；第一项就放不下返回空字符串。"""
    kept: list[str] = []
    for item in _split_items(word):
        if len(_join_items([*kept, item])) > limit:
            break
        kept.append(item)
    return _join_items(kept)


def _join_items(items: list[str]) -> str:
    # 两项用「和」连，三项以上前面用顿号、最后一项用「和」
    if len(items) <= 1:
        return "".join(items)
    return "、".join(items[:-1]) + "和" + items[-1]


def stable_index(seed: str, size: int) -> int:
    """由文本决定的下标：同样的输入得到同样的结果。假实现用它在几种写法里挑一种。"""
    if size <= 1:
        return 0
    return int(hashlib.sha256((seed or "").encode("utf-8")).hexdigest()[:8], 16) % size


def fake_usage(units: int, source: str, output: str) -> Usage:
    """假实现的用量：不发请求所以 calls 为 0，token 数按字符数估算。"""
    return Usage(units=units, calls=0, tokens_in=max(1, len(source) // 4), tokens_out=max(1, len(output) // 4))


def deliver(reply: str, on_delta: OnDelta | None, size: int = 6) -> None:
    """把一段现成的回复按若干字一段交给 on_delta（假实现和兜底话术用）。"""
    if on_delta is None:
        return
    for index in range(0, len(reply), size):
        on_delta(reply[index : index + size])
