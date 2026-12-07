"""文字排版的公共部分：按宽度换行（封面标题、字幕都用）。

规则：中文按字换行；英文单词和数字不拆开；收尾的标点不出现在行首，开头的标点不留在行尾。
宽度怎么量由调用方给：封面按字体量像素，字幕按「一个汉字算 1」估算。
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable

Measure = Callable[[str], float]

ELLIPSIS = "…"

# 不能出现在行首的标点（跟着前一个字走）
_CLOSING = frozenset("，。！？；：、）】》」』〉”’…—～·％‰,.!?;:)]}>%")
# 不能留在行尾的标点和符号（跟着后一个字走）：开括号、开引号，以及话题号、货币符号
_OPENING = frozenset("（【《「『〈“‘([{<#@$¥￥")
# 这些前缀后面直到空白都视为同一个话题、账号或金额 token。
_PREFIX_TOKENS = frozenset("#@$¥￥")
# 英文单词、数字里可以出现的连接符号：和字母数字连在一起算一个词，不拆开（3.5mm、10:30、1,000、T-shirt）
_WORD_JOINERS = frozenset("._-+&/=~*^|\\:,'")
# 一句话到这些标点为止；遇到开括号、开书名号另起一句
_PHRASE_ENDS = frozenset("，。！？；：、,.!?;:…）】》」』)]")
_PHRASE_STARTS = frozenset("（【《「『([")
# 截断加省略号之前，把行尾这些标点去掉（不出现「，…」这样的结尾）
_TRAILING = "，、；：,;:（【《「『〈“‘([{<#@$¥￥-—·~ "


def _is_word_char(char: str) -> bool:
    if not char or char == " ":
        return False
    if char in _WORD_JOINERS:
        return True
    if char.isascii():
        return char.isalnum()
    # 带重音的拉丁字母、西里尔字母等同样按词处理；中日韩文字按字处理
    return char.isalnum() and ord(char) < 0x2E80 and unicodedata.east_asian_width(char) not in ("W", "F")


def _classify(char: str, previous: str, quote_open: bool) -> str:
    """一个字符在换行时的角色：open 跟后一个字走，close 跟前一个字走，word 和前面的词连在一起，other 单独成块。"""
    if char == '"':
        # 直双引号按出现的先后一开一闭
        return "close" if quote_open else "open"
    if char == "'":
        # 直单引号：夹在词里是撇号，其余按开引号处理
        return "word" if _is_word_char(previous) else "open"
    if char in _OPENING:
        return "open"
    if char in _CLOSING:
        return "close"
    if _is_word_char(char):
        return "word"
    return "other"


def _attach(units: list[str], text: str) -> None:
    # 没有后续文字可以依附的开头标点：接到前一块后面；前面也没有就单独成块
    if units and units[-1] != " ":
        units[-1] += text
    else:
        units.append(text)


def split_units(paragraph: str) -> list[str]:
    """把一段文字切成不能再拆的小块；连续的空白合成一块，用一个空格表示。"""
    units: list[str] = []
    prefix = ""
    previous = ""
    quote_open = False
    token_open = False
    for char in paragraph:
        if token_open:
            if char.isspace():
                units.append(prefix)
                prefix = ""
                token_open = False
                if units and units[-1] != " ":
                    units.append(" ")
                previous = " "
                continue
            prefix += char
            previous = char
            continue
        if quote_open:
            prefix += char
            if char == '"':
                units.append(prefix)
                prefix = ""
                quote_open = False
            previous = char
            continue
        if char.isspace():
            if prefix:
                _attach(units, prefix)
                prefix = ""
            if units and units[-1] != " ":
                units.append(" ")
            previous = " "
            continue
        if char == '"':
            prefix = char
            quote_open = True
            previous = char
            continue
        if char in _PREFIX_TOKENS:
            prefix = char
            token_open = True
            previous = char
            continue
        role = _classify(char, previous, quote_open)
        if char == '"':
            quote_open = not quote_open
        joined = not prefix and bool(units) and units[-1] != " "
        if role == "open":
            prefix += char
        elif role == "close" and joined:
            units[-1] += char
        elif role == "word" and joined and _is_word_char(previous):
            units[-1] += char
        else:
            units.append(prefix + char)
            prefix = ""
        previous = char
    if prefix:
        _attach(units, prefix)
    while units and units[-1] == " ":
        units.pop()
    return units


def _split_long(unit: str, max_width: float, measure: Measure) -> list[str]:
    """一个词比整行还宽（很长的英文或网址）时，只能按字符拆开。"""
    pieces: list[str] = []
    current = ""
    for char in unit:
        if current and measure(current + char) > max_width:
            pieces.append(current)
            current = char
        else:
            current += char
    if current:
        pieces.append(current)
    return pieces


def _paragraphs(text: str) -> list[str]:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def wrap(text: str, max_width: float, measure: Measure) -> list[str]:
    """按宽度换行，返回各行文字。原文里的换行保留；空行丢掉。"""
    lines: list[str] = []
    for paragraph in _paragraphs(text):
        line = ""
        pending_space = False
        for unit in split_units(paragraph):
            if unit == " ":
                pending_space = bool(line)
                continue
            candidate = line + (" " if pending_space else "") + unit
            pending_space = False
            if line and measure(candidate) <= max_width:
                line = candidate
                continue
            if line:
                lines.append(line)
            if measure(unit) <= max_width:
                line = unit
                continue
            pieces = _split_long(unit, max_width, measure)
            lines.extend(pieces[:-1])
            line = pieces[-1]
        if line:
            lines.append(line)
    return lines


def wrap_balanced(text: str, max_width: float, measure: Measure) -> list[str]:
    """换行后让各行长短尽量接近：行数不变的前提下把可用宽度收窄，避免最后一行只剩一两个字。"""
    lines = wrap(text, max_width, measure)
    if len(lines) <= 1:
        return lines
    count = len(lines)
    # 宽度不能收到比最宽的那一块还窄，否则原本放得下的词会被拆开
    widths = [measure(unit) for paragraph in _paragraphs(text) for unit in split_units(paragraph) if unit != " "]
    fitting = [width for width in widths if width <= max_width]
    low = max(fitting) if fitting else 0.0
    high = float(max_width)
    best = lines
    for _ in range(12):
        middle = (low + high) / 2
        attempt = wrap(text, middle, measure)
        if len(attempt) <= count:
            best = attempt
            high = middle
        else:
            low = middle
    return best


def split_phrases(paragraph: str) -> list[str]:
    """把一段文字按标点切成一句一句的（逗号、句号、冒号等之后断开，括号里的内容自成一句）。"""
    phrases: list[str] = []
    current = ""
    for unit in split_units(paragraph):
        if unit == " ":
            if current:
                current += " "
            continue
        if current.strip() and unit[0] in _PHRASE_STARTS:
            phrases.append(current.strip())
            current = ""
        current += unit
        if unit[-1] in _PHRASE_ENDS:
            phrases.append(current.strip())
            current = ""
    if current.strip():
        phrases.append(current.strip())
    return phrases


def _pack_phrases(phrases: list[str], max_width: float, measure: Measure) -> list[str]:
    lines: list[str] = []
    line = ""
    for phrase in phrases:
        # 两句接在同一行时：英文之间补一个空格，中文标点后面直接接
        joiner = " " if line and line[-1].isascii() and phrase[0].isascii() else ""
        if line and measure(line + joiner + phrase) <= max_width:
            line = line + joiner + phrase
            continue
        if line:
            lines.append(line)
        line = phrase
    if line:
        lines.append(line)
    return lines


def wrap_phrases(text: str, max_width: float, measure: Measure) -> list[str] | None:
    """只在标点后面换行，一句话不从中间断开，各行长短尽量接近。有哪一句比整行还宽时返回 None。"""
    groups = [split_phrases(paragraph) for paragraph in _paragraphs(text)]
    widths = [measure(phrase) for group in groups for phrase in group]
    if not widths or max(widths) > max_width:
        return None

    def pack(width: float) -> list[str]:
        return [line for group in groups for line in _pack_phrases(group, width, measure)]

    best = pack(max_width)
    count = len(best)
    low = max(widths)
    high = float(max_width)
    for _ in range(12):
        middle = (low + high) / 2
        attempt = pack(middle)
        if len(attempt) <= count:
            best = attempt
            high = middle
        else:
            low = middle
    return best


def wrap_natural(text: str, max_width: float, measure: Measure) -> list[str]:
    """优先在标点后面换行；哪一句比整行还长，这一句再按字拆开（字幕用）。"""
    lines: list[str] = []
    for paragraph in _paragraphs(text):
        line = ""
        for phrase in split_phrases(paragraph):
            joiner = " " if line and line[-1].isascii() and phrase[0].isascii() else ""
            if line and measure(line + joiner + phrase) <= max_width:
                line = line + joiner + phrase
                continue
            if line:
                lines.append(line)
            if measure(phrase) <= max_width:
                line = phrase
                continue
            pieces = wrap_balanced(phrase, max_width, measure)
            lines.extend(pieces[:-1])
            line = pieces[-1] if pieces else ""
        if line:
            lines.append(line)
    return lines


def truncate(lines: list[str], max_lines: int, max_width: float, measure: Measure) -> list[str]:
    """行数超过上限时截断，最后一行末尾加省略号（加上省略号后仍不超宽）。"""
    if len(lines) <= max_lines:
        return lines
    kept = lines[:max_lines]
    last = kept[-1].rstrip(_TRAILING)
    while last and measure(last + ELLIPSIS) > max_width:
        last = last[:-1].rstrip(_TRAILING)
    kept[-1] = last + ELLIPSIS
    return kept


def display_units(text: str) -> float:
    """估算文字的显示宽度：一个汉字（全角字符）算 1，空格算 0.3，英文、数字、半角标点算 0.55。"""
    total = 0.0
    for char in text:
        if unicodedata.east_asian_width(char) in ("W", "F"):
            total += 1.0
        elif char.isspace():
            total += 0.3
        else:
            total += 0.55
    return total
