from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from .types import CheckResult, Hit, RiskWords

_ZERO_WIDTH = frozenset("\u200b\u200c\u200d\ufeff")
# 发布内容的长度上限：标题按最严的平台 20 字，正文 1000 字（契约第 16 节）
POST_TITLE_MAX = 20
POST_BODY_MAX = 1000
# 绝对化用语里的短词会撞上的日常说法：命中的位置落在这些说法里不算
_ABSOLUTE_BENIGN = (
    "最近",
    "最后",
    "最初",
    "最终",
    "最开始",
    "最起码",
    "最多",
    "最少",
    "最喜欢",
    "最爱",
    "最怕",
    "最想",
    "最常",
    "最担心",
    "最关心",
    "最在意",
    "最头疼",
    "第一次",
    "第一步",
    "第一天",
    "第一眼",
    "第一时间",
    "第一反应",
    "第一印象",
    "第一件",
    "第一条",
    "第一个",
    "第一张",
    "第一篇",
    "第一批",
    "第一期",
    "第一节",
    "第一句",
    "第一口",
    "第一炉",
    "唯一的缺点",
)
# 词表的规避写法里，字与字之间夹的东西：空格、标点或符号（即不是字母、数字、汉字的字符），每处最多 2 个
_GAP = r"([\W_]{0,2})"
# 联系方式的叫法里，字与字之间允许夹的空格和常见分隔符，用来识别「微 信」「v-x」这类写法
_SEP = r"[\s\-_·.。,:：，/\\|]*"

# ---- 联系方式识别的规则，都作用在归一化后的文本上（半角、小写、没有零宽字符） ----

# 前面不能紧挨着英文字母或数字：「new xiaomi」里的 w x、单词中间的 qq 不是缩写
_NOT_IN_WORD = r"(?<![a-z0-9])"
# 叫法与账号之间可以夹分隔符，也可以有「号 / 号码 / 是 / 等号」
_ID_LEAD = _SEP + r"(?:号码是|号码|号是|号|是|=)?" + _SEP
# 微信的常见叫法，字符之间可以夹分隔符
_WECHAT_CN_NAMES = ("微信", "薇信", "威信")
_WECHAT_LATIN_NAMES = ("vx", "v信", "wx")
_WECHAT_NAME = (
    "(?:"
    + "|".join(_SEP.join(name) for name in _WECHAT_CN_NAMES)
    + "|"
    + _NOT_IN_WORD
    + "(?:"
    + "|".join(_SEP.join(name) for name in _WECHAT_LATIN_NAMES)
    + "|weixin))"
)
_WECHAT_RE = re.compile(
    r"(?P<add>(?<![参增])加(?:我|个|下|一下|一个)?"
    + _SEP
    + ")?(?P<name>"
    + _WECHAT_NAME
    + ")(?P<lead>"
    + _ID_LEAD
    + r")(?P<id>[a-z0-9][a-z0-9_\-]{4,19})"
)
_QQ_RE = re.compile(_NOT_IN_WORD + "q" + _SEP + "q(?P<lead>" + _ID_LEAD + r")(?P<id>[1-9][0-9]{4,11})(?![0-9])")
# 「QQ群 / Q群 / 群号 + 5–11 位数字」也算联系方式
_QQ_GROUP_RE = re.compile(
    "(?:"
    + _NOT_IN_WORD
    + "q"
    + _SEP
    + "(?:q"
    + _SEP
    + ")?群"
    + _SEP
    + "号?|群"
    + _SEP
    + "号)(?P<lead>"
    + _ID_LEAD
    + r")(?P<id>[1-9][0-9]{4,10})(?![0-9])"
)
_EMAIL_RE = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}")
# 网址：要么有 http(s):// 前缀，要么以常见顶级域结尾（abc.com、t.cn/xxx、淘宝.com）。
# 不是「任何字母后缀」都算：19.90、2026.12.01、v2.10、main.py、hello.world 都不是网址
_HTTP_URL_RE = re.compile(r"https?://[!-~]+")
# 契约 12.7 列出的常见顶级域（com.cn 这类由最后一段 cn 覆盖）
_CONTRACT_TLDS = (
    "com cn net org cc top vip xyz shop site store link live app co io me info club online tech ltd wang ren fun icu "
    "biz pro mobi tv hk tw"
)
# 补充的：国内注册商常卖的便宜后缀、短链常用的后缀，以及几个常见的国别和机构后缀
_EXTRA_TLDS = (
    "ink work xin art cloud group kim red pub asia la im ai ws pw ly gg cf tk ml ga gq cyou sbs buzz click wiki zone "
    "edu gov mo jp kr us uk"
)
_TLDS = tuple(sorted((_CONTRACT_TLDS + " " + _EXTRA_TLDS).split(), key=len, reverse=True))
_CJK = "\u4e00-\u9fff"
# 域名的第一段：字母数字开头（前面不能紧挨字母数字），或者 1–8 个汉字（中文域名，取紧挨着点号的那几个字）
_DOMAIN_RE = re.compile(
    r"(?:(?<![a-z0-9\-])[a-z0-9][a-z0-9\-]{0,62}|["
    + _CJK
    + r"]{1,8})(?:\.[a-z0-9"
    + _CJK
    + r"][a-z0-9\-"
    + _CJK
    + r"]{0,62})*\.(?:"
    + "|".join(_TLDS)
    + r")(?![a-z0-9\-])(?:[/?#][!-~]*)?"
)
# 网址后面跟着的标点不算网址的一部分
_URL_TAIL = ".,;:!?)]}>'\""
_MOBILE_RE = re.compile(r"1[3-9][0-9]{9}")
# 紧跟在「订单号 / 单号 / 编号 / 运单号」后面的数字串是单号，不算手机号（订单号、运单号都以「单号」结尾）
_ORDER_LABEL_RE = re.compile(r"(?:单号|编号)码?[\s:=#是为]{0,3}$")
# 手机号分段写时，段与段之间允许的分隔符
_PHONE_GAP = re.compile(r"[\s\-_·.]{1,3}")
# 不含空格的分隔：两段数字这样紧挨着，说明它们属于同一串编号
_TIGHT_GAP = re.compile(r"[\-_·.]{1,3}")
_CN_DIGITS = str.maketrans(
    {
        "零": "0",
        "〇": "0",
        "一": "1",
        "壹": "1",
        "二": "2",
        "两": "2",
        "贰": "2",
        "三": "3",
        "叁": "3",
        "四": "4",
        "肆": "4",
        "五": "5",
        "伍": "5",
        "六": "6",
        "陆": "6",
        "七": "7",
        "柒": "7",
        "八": "8",
        "捌": "8",
        "九": "9",
        "玖": "9",
    }
)


def default_risk_words() -> dict:
    """站点设置 risk_words 的默认值。

    词表是按「文本里包含这个词」来匹配的，所以不放容易撞上日常说法的短词，改用更具体的说法：
    「包过」会撞上「红包过期」「打包过来」，「百分百」会撞上「百分百纯棉」，「第一名」会撞上「考了第一名」，
    「必买」会撞上「不必买」，「加我」会撞上「参加我们」，「加一下」会撞上「帮你加一下」，
    「群里」会撞上「人群里」，「小窗」会撞上「小窗户」。
    """
    return {
        "sensitive": [
            "最便宜",
            "最低价",
            "全网最低",
            "全网第一",
            "行业第一",
            "全国第一",
            "销量第一",
            "第一品牌",
            "顶级",
            "极品",
            "绝对有效",
            "保证有效",
            "保证成功",
            "稳赚",
            "稳赚不赔",
            "包过班",
            "保过班",
            "考试包过",
            "一次包过",
            "包治",
            "根治",
            "永久有效",
            "无效退款",
            "百分百有效",
            "百分百成功",
            "100%有效",
            "零风险",
            "立刻见效",
            "马上暴富",
            "躺赚",
            "官方指定",
            "国家级",
            "独家秘方",
            "销量冠军",
            "唯一选择",
        ],
        "diversion": {
            "*": [
                "私信我",
                "私聊",
                "加我微信",
                "加我好友",
                "加我v",
                "加我q",
                "加我聊",
                "加我一下",
                "加我哦",
                "加我吧",
                "加一下微信",
                "加一下好友",
                "加一下v",
                "主页有",
                "看主页",
                "主页置顶",
                "进群",
                "加群",
                "拉群",
                "粉丝群",
                "福利群",
                "留个方式",
                "联系方式",
            ],
            "xhs": ["小窗我", "小窗聊", "薯我", "看收藏", "主页笔记"],
            "douyin": ["抖我", "看橱窗", "点头像", "主页团购"],
        },
        "max_len": {"reply": 80, "comment": 80, "dm": 120},
        # 广告法绝对化用语（契约第 16 节），只有 check_post 用，命中记 warn。
        # 「最」「第一」会撞上「最近」「第一次」这类日常说法，这些说法在 _ABSOLUTE_BENIGN 里排除
        "absolute": [
            "最",
            "第一",
            "唯一",
            "首选",
            "顶级",
            "顶尖",
            "极致",
            "国家级",
            "世界级",
            "全球领先",
            "行业领先",
            "遥遥领先",
            "100%",
            "百分百",
            "绝对",
            "永久",
            "万能",
            "史上",
            "全网",
            "销量冠军",
            "独一无二",
            "无与伦比",
            "绝无仅有",
            "前所未有",
            "NO.1",
            "TOP1",
        ],
    }


def risk_words_for(setting: dict, platform: str, kind: str) -> RiskWords:
    """把站点设置 risk_words 合并成某个平台、某种话术用的词表。

    按键回退（契约 12.7、第 16 节）：setting 里缺少 sensitive / diversion / max_len / absolute 中的某个键
    （或 setting 整个为空）时，该键用 default_risk_words() 的值；键存在时以后台填的值为准，哪怕是空列表，
    也不与默认词表合并。库里旧的设置没有 absolute 键，因此用内置的绝对化用语表。
    """
    setting = setting if isinstance(setting, dict) else {}
    defaults = default_risk_words()
    sensitive_cfg = _setting_value(setting, defaults, "sensitive", (list, tuple))
    diversion_cfg = _setting_value(setting, defaults, "diversion", dict)
    max_len_cfg = _setting_value(setting, defaults, "max_len", dict)
    absolute_cfg = _setting_value(setting, defaults, "absolute", (list, tuple))

    # 导流词按平台合并：通用的（"*"）加上该平台专属的，去重并保持顺序
    diversion: list[str] = []
    for key in ("*", platform):
        diversion.extend(_word_list(diversion_cfg.get(key)))
    # 没有给这种话术配长度上限时记 0，由 check_text 用内置默认值
    try:
        max_len = max(0, int(max_len_cfg.get(kind, 0) or 0))
    except (TypeError, ValueError):
        max_len = 0
    return RiskWords(
        sensitive=tuple(_word_list(sensitive_cfg)),
        diversion=tuple(dict.fromkeys(diversion)),
        max_len=max_len,
        absolute=tuple(_word_list(absolute_cfg)),
    )


def _setting_value(setting: dict, defaults: dict, key: str, types: type | tuple[type, ...]) -> Any:
    """取设置里的一个键；键不存在、值为 null 或类型不对时回退到默认值。"""
    value = setting.get(key)
    if isinstance(value, types):
        return value
    return defaults[key]


def _word_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item) for item in value if str(item).strip()]


def check_text(
    text: str,
    *,
    platform: str,
    kind: str,
    banned_words: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
    own_links: Sequence[str] = (),
) -> CheckResult:
    """own_links：商家自己写在回复引导话里的网址（用 own_links_in 取）。文本里出现这几个网址不拦，记一条 warn（kind=own_link）。"""
    text = text or ""
    hits = _Hits()
    # block 级：产品禁用词、敏感词、联系方式；warn 级：导流词、商家自己的网址、超长
    _scan(hits, text, banned_words, risk, own_links=own_links)

    # 长度上限：max_len 为 0 时用内置默认（回复和评论 80 字，私信 120 字）
    max_len = risk.max_len or _default_max_len(kind)
    if max_len and len(text.strip()) > max_len:
        hits.add(f"超出 {len(text.strip()) - max_len} 字", "length", "warn")

    return hits.result()


def check_post(
    title: str,
    body: str,
    hashtags: Sequence[str],
    *,
    platform: str,
    banned_words: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
) -> CheckResult:
    """发布前检查一条内容的标题、正文和话题，纯本地规则，不调模型（契约第 16 节）。

    命中禁用词、敏感词、联系方式记 block；命中导流词、广告法绝对化用语（risk.absolute）记 warn；
    标题超过 20 字、正文超过 1000 字记 warn。长度上限是固定的，不看 risk.max_len（那是评论和私信的上限）。
    词表以传入的 risk 为准：risk.absolute 为空就不查绝对化用语，内置词表由 risk_words_for 在设置里缺这个键时补上。
    """
    return check_script_texts(title, body, hashtags, (), platform=platform, banned_words=banned_words, risk=risk)


def check_script_texts(
    title: str,
    body: str,
    hashtags: Sequence[str],
    spoken: Sequence[str],
    *,
    platform: str,
    banned_words: Sequence[str] = (),
    risk: RiskWords = RiskWords(),
) -> CheckResult:
    """check_post 再加上视频脚本里要念、要显示的话（旁白和字幕）：规则相同，逐段检查后合在一起报。"""
    title = title or ""
    body = body or ""
    hits = _Hits()
    # 各段分开查，免得把上一段的结尾和下一段的开头拼成一个词
    for text in (title, body, *hashtags, *spoken):
        if isinstance(text, str) and text:
            _scan(hits, text, banned_words, risk, risk.absolute)
    title_len = len(title.strip())
    if title_len > POST_TITLE_MAX:
        hits.add(f"标题超出 {title_len - POST_TITLE_MAX} 字", "length", "warn")
    body_len = len(body.strip())
    if body_len > POST_BODY_MAX:
        hits.add(f"正文超出 {body_len - POST_BODY_MAX} 字", "length", "warn")
    return hits.result()


class _Hits:
    """收集命中：同一个词、同一种命中只报一次。"""

    def __init__(self) -> None:
        self._items: list[Hit] = []
        self._seen: set[tuple[str, str, str]] = set()

    def add(self, word: str, kind: str, level: str) -> None:
        key = (_norm_key(word), kind, level)
        if word and key not in self._seen:
            self._seen.add(key)
            self._items.append(Hit(word=word, kind=kind, level=level))

    def result(self) -> CheckResult:
        # ok = 没有 block 级命中
        return CheckResult(ok=not any(hit.level == "block" for hit in self._items), hits=tuple(self._items))


def own_links_in(text: str) -> tuple[str, ...]:
    """从商家自己写的引导话里取出网址（归一化后的写法），传给 check_text 的 own_links。

    只认网址：手机号、微信号、QQ 号、邮箱写在引导话里也不放行。
    """
    norm, _ = _normalize_with_map(text or "")
    return tuple(dict.fromkeys(norm[start:end] for start, end in _drop_nested(_url_spans(norm))))


def _scan(
    hits: _Hits,
    text: str,
    banned_words: Sequence[str],
    risk: RiskWords,
    absolute: Sequence[str] = (),
    own_links: Sequence[str] = (),
) -> None:
    """在一段文本里找禁用词、敏感词、导流词、联系方式，以及绝对化用语（给了 absolute 才查），命中的原文片段记进 hits。"""
    # 所有匹配都在归一化后的文本上做，命中后再按位置对照表取回原文片段
    norm, index_map = _normalize_with_map(text)
    blocked: list[tuple[int, int]] = []

    def add_span(span: tuple[int, int] | None, hit_kind: str, level: str) -> None:
        if span is not None:
            hits.add(_original(text, index_map, span), hit_kind, level)
            if level == "block":
                blocked.append(span)

    for word in banned_words:
        add_span(_find_word(norm, str(word)), "banned", "block")
    for word in risk.sensitive:
        add_span(_find_word(norm, str(word)), "sensitive", "block")
    for word in risk.diversion:
        add_span(_find_word(norm, str(word)), "diversion", "warn")

    own = {str(link) for link in own_links if str(link).strip()}
    for span in _contact_spans(norm):
        # 商家自己写在引导话里的网址：放行，但记一条提醒。平台对评论里的网址管得严，这件事要一直让人看得见
        if own and norm[span[0] : span[1]] in own:
            add_span(span, "own_link", "warn")
        else:
            add_span(span, "contact", "block")

    for word in absolute:
        add_span(_absolute_span(norm, str(word), blocked), "absolute", "warn")


def _absolute_span(norm: str, word: str, blocked: list[tuple[int, int]]) -> tuple[int, int] | None:
    """绝对化用语在归一化文本里第一处算数的位置。

    两种情况不算：落在日常说法里（「最近」里的「最」、「第一次」里的「第一」）；
    已经被禁用词、敏感词的命中盖住（「全网第一」报了敏感词，就不再为里面的「第一」多报一条）。
    """
    tokens = _normalize_with_map(word or "")[0].split()
    if not tokens:
        return None
    key = "".join(tokens)
    benign = [phrase for phrase in _ABSOLUTE_BENIGN if key in phrase]
    spans = [match.span() for match in re.finditer(r"\s*".join(re.escape(token) for token in tokens), norm)]
    if not spans:
        # 没有连续写的，再看规避写法（保*证*成*功 这一类）
        evasive = _find_word(norm, word)
        spans = [evasive] if evasive is not None else []
    for start, end in spans:
        if any(left <= start and end <= right for left, right in blocked):
            continue
        if any(_inside_phrase(norm, start, key, phrase) for phrase in benign):
            continue
        return start, end
    return None


def _inside_phrase(norm: str, start: int, key: str, phrase: str) -> bool:
    """norm 里从 start 开始的 key，是不是正好处在 phrase 这个说法里。"""
    offset = phrase.find(key)
    while offset >= 0:
        left = start - offset
        if left >= 0 and norm[left : left + len(phrase)] == phrase:
            return True
        offset = phrase.find(key, offset + 1)
    return False


def _default_max_len(kind: str) -> int:
    return {"reply": 80, "comment": 80, "dm": 120}.get(kind, 80)


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    """匹配前归一化：全角转半角、去掉零宽字符、转小写。

    同时记下归一化后每个字符来自原文的哪个位置。归一化会改变长度（零宽字符被去掉、「㎏」展开成 kg），
    不记位置的话命中片段会错位，而 Hit.word 是给界面在原文里高亮用的。
    """
    chars: list[str] = []
    index_map: list[int] = []
    for index, char in enumerate(text):
        if char in _ZERO_WIDTH:
            continue
        for piece in unicodedata.normalize("NFKC", char).lower():
            chars.append(piece)
            index_map.append(index)
    return "".join(chars), index_map


def _original(text: str, index_map: list[int], span: tuple[int, int]) -> str:
    """归一化文本里的一段，对应原文的哪个片段（夹在中间的零宽字符照原样带上）。"""
    start, end = span
    return text[index_map[start] : index_map[end - 1] + 1]


def _norm_key(text: str) -> str:
    return re.sub(_SEP, "", _normalize_with_map(text)[0])


def _find_word(norm: str, word: str) -> tuple[int, int] | None:
    """词表里的一个词在归一化文本里的位置，没有命中返回 None。匹配分两步（契约 12.7）。"""
    tokens = _normalize_with_map(word or "")[0].split()
    if not tokens:
        return None
    # 第一步：连续匹配。词表里的词自带空格（如 free trial）时，文本里有没有这个空格都算
    match = re.search(r"\s*".join(re.escape(token) for token in tokens), norm)
    if match is not None:
        return match.span()
    # 第二步：规避写法。字与字之间夹了空格、标点或符号（每处不超过 2 个字符），并且这样的间隔至少有 2 处才算：
    # 「保*证*成*功」「第，一，名」命中；只隔一处的多半是正常断句（「质量有保证，成功案例很多」），不算。
    # 两个字的词只有一处间隔，所以不做规避写法匹配。
    chars = "".join(tokens)
    if len(chars) < 3:
        return None
    pattern = _GAP.join(re.escape(char) for char in chars)
    for match in re.finditer(pattern, norm):
        if sum(1 for gap in match.groups() if gap) >= 2:
            return match.span()
    return None


def _contact_spans(norm: str) -> list[tuple[int, int]]:
    """联系方式在归一化文本里的位置：手机号、微信号、QQ 号、邮箱、网址。"""
    # 手机号里的中文数字先换成阿拉伯数字，一个字换一个字，位置不变
    spans = _phone_spans(norm.translate(_CN_DIGITS))
    spans.extend(_wechat_spans(norm))
    spans.extend(_qq_spans(norm))
    spans.extend(match.span() for match in _EMAIL_RE.finditer(norm))
    spans.extend(_url_spans(norm))
    return _drop_nested(spans)


def _drop_nested(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """同一处联系方式只报最外层的一段：邮箱里的域名、网址里的域名、写成微信号的手机号不重复报。"""
    kept: list[tuple[int, int]] = []
    for start, end in sorted(set(spans), key=lambda span: (span[0], -span[1])):
        if kept and end <= kept[-1][1]:
            continue
        kept.append((start, end))
    return kept


# ---- 手机号 ----


def _phone_spans(view: str) -> list[tuple[int, int]]:
    """大陆手机号：连写的 11 位，或者分段、逐位分开写的 11 位（可以带 86 国家码）。

    按「一整段连续数字」为单位来认，不从长数字串中间截取：订单号、时间戳、证件号里恰好含有手机号样式的不算。
    """
    groups = [match.span() for match in re.finditer(r"[0-9]+", view)]
    spans = []
    for first, (start, end) in enumerate(groups):
        # 紧跟在「订单号 / 单号 / 编号 / 运单号」后面的数字串是单号，不当成手机号
        if _ORDER_LABEL_RE.search(view[max(0, start - 12) : _with_plus(view, start)]):
            continue
        if _is_mobile(view[start:end]):
            spans.append((_with_plus(view, start), end))
            continue
        found = _separated_phone(view, groups, first)
        if found is not None:
            spans.append(found)
    return spans


def _separated_phone(view: str, groups: list[tuple[int, int]], first: int) -> tuple[int, int] | None:
    """从第 first 段数字起往后拼，看能不能拼出一个分段写的手机号。"""
    start, last_end = groups[first]
    parts = [view[start:last_end]]
    gaps: list[str] = []
    for index in range(first + 1, len(groups)):
        next_start, next_end = groups[index]
        gap = view[last_end:next_start]
        if not _PHONE_GAP.fullmatch(gap):
            return None
        parts.append(view[next_start:next_end])
        gaps.append(gap)
        last_end = next_end
        digits = "".join(parts)
        if len(digits) > 15:
            return None
        if _is_mobile(digits) and _phone_layout_ok(parts, gaps) and not _inside_longer_code(view, groups, first, index):
            return _with_plus(view, start), last_end
    return None


def _is_mobile(digits: str) -> bool:
    """去掉可能带的国家码（86 / 0086）后，是不是 11 位大陆手机号。"""
    if len(digits) == 15 and digits.startswith("0086"):
        digits = digits[4:]
    elif len(digits) == 13 and digits.startswith("86"):
        digits = digits[2:]
    return _MOBILE_RE.fullmatch(digits) is not None


def _phone_layout_ok(parts: list[str], gaps: list[str]) -> bool:
    """分段写的 11 位数字像不像手机号。价格列表、金额区间、小数、IP 地址也可能凑出 11 位，要排除。"""
    # 单独写出来的国家码不算一段
    if parts[0] in ("86", "0086"):
        parts = parts[1:]
        gaps = gaps[1:]
    # 国家码后面整段连写，或者 11 位数字逐位分开
    if len(parts) in (1, 11):
        return True
    sizes = [len(part) for part in parts]
    # 用点分隔的只认 3-4-4（138.1234.5678），避免把小数、日期、IP 地址当成手机号
    if any("." in gap for gap in gaps):
        return sizes == [3, 4, 4]
    # 分成两段的：空格分隔都认；短横线分隔只认号段在前或尾号在后的分法（138-12345678），
    # 避免把「15000-100000」这类两头位数相近的区间当成手机号
    if len(parts) == 2:
        return all(gap.isspace() for gap in gaps) or sizes in ([3, 8], [4, 7], [7, 4])
    # 其余要求分成 3 到 5 段、第一段至少 3 位（号段），像「1 3 5 7 9 11 13 15」这种数字列表不算
    return len(parts) <= 5 and len(parts[0]) >= 3


def _inside_longer_code(view: str, groups: list[tuple[int, int]], first: int, last: int) -> bool:
    """前后还紧挨着（中间只有短横线或点，没有空格）别的数字段，说明这是一串更长的编号的一部分。"""
    if first > 0 and _TIGHT_GAP.fullmatch(view[groups[first - 1][1] : groups[first][0]]):
        return True
    if last + 1 < len(groups) and _TIGHT_GAP.fullmatch(view[groups[last][1] : groups[last + 1][0]]):
        return True
    return False


def _with_plus(view: str, start: int) -> int:
    # 号码前面的加号（+86）一并算进命中片段
    if start > 0 and view[start - 1] == "+":
        return start - 1
    return start


# ---- 微信号、QQ 号 ----


def _wechat_spans(norm: str) -> list[tuple[int, int]]:
    spans = []
    for match in _WECHAT_RE.finditer(norm):
        if _looks_like_wechat_id(match):
            spans.append((match.start("name"), match.end("id")))
    return spans


def _looks_like_wechat_id(match: re.Match) -> bool:
    """「叫法 + 一串字母数字」是不是在报微信号。正常句子里也有「微信 Android 版」「微信 WeChat」，不能都算。"""
    ident = match["id"]
    lead = match["lead"]
    has_digit = any(char.isdigit() for char in ident)
    has_alpha = any("a" <= char <= "z" for char in ident)
    # 字母和数字混合、或者带下划线的串，基本就是账号
    if (has_digit and has_alpha) or "_" in ident:
        return True
    # 前面有明确的提示：「微信号 xxx」「微信：xxx」「加微信 xxx」
    if match["add"] or any(mark in lead for mark in "号:="):
        return True
    # 纯数字：6 位以上才算（「微信 2026 年」不算）
    if ident.isdigit():
        return len(ident) >= 6
    # 纯字母：只有 vx / wx 这类缩写、并且与账号之间隔开时才算（「vx zhangsan」算，「VxWorks」「微信 WeChat」不算）
    return bool(has_alpha) and match["name"][0] in "vw" and lead != ""


def _qq_spans(norm: str) -> list[tuple[int, int]]:
    spans = []
    for match in _QQ_RE.finditer(norm):
        # 有「号」或冒号这类明确提示时 5 位起算，否则 6 位起算（QQ 号是 5 到 10 位）
        explicit = any(mark in match["lead"] for mark in "号:=")
        if explicit or len(match["id"]) >= 6:
            spans.append((match.start(), match.end("id")))
    # QQ 群号：5 到 11 位数字
    for match in _QQ_GROUP_RE.finditer(norm):
        spans.append((match.start(), match.end("id")))
    return spans


# ---- 网址 ----


def _url_spans(norm: str) -> list[tuple[int, int]]:
    spans = []
    for match in _HTTP_URL_RE.finditer(norm):
        spans.append(_trim_url(norm, match.span()))
    for match in _DOMAIN_RE.finditer(norm):
        spans.append(_trim_url(norm, match.span()))
    return spans


def _trim_url(norm: str, span: tuple[int, int]) -> tuple[int, int]:
    start, end = span
    while end > start + 1 and norm[end - 1] in _URL_TAIL:
        end -= 1
    return start, end
