"""模型按 skill 写出的提示词，交出去之前再过一遍确定性的检查和收尾。

系统提示里已经写了这些要求；这里是兜底，只做有把握的事：
- 去掉包装：代码围栏、Markdown 标记、「提示词：」这样的开头、表情符号。
- 去掉不该写进正文的参数：画幅比例、清晰度、帧率、总时长（官方的要求是这些由接口参数决定）。
- 商家没要求的，删掉模型自己加的：图片上的字（引号里的字样）、视频里的台词（花括号里的话）。
- 补上缺的必须有的句子：带参考图时开头交代参考图怎么用；视频只要现场的声音、不出现字幕；图片不出现文字。
- 收到字数上限以内，尽量断在句末；补的句子不占正文以外的字数，也不会被截掉。
结果太短或者没有中文，按模型输出不合格处理（调用方会重试一次）。
"""

from __future__ import annotations

import re
from typing import Any

from ..client import MSG_BAD_STRUCTURE
from ..common import clean_text
from ..types import AiBadOutput
from .director import Plan, keep_line, lead_line, sound_line

MIN_CJK = 10
_VIDEO_TAIL = "画面不出现字幕和任何文字。"
_IMAGE_TAIL = "画面里不出现文字、标志和水印。"
_NO_MUSIC = "不要背景音乐，不要旁白。"
_ROUNDS = 3
# 商家的原话里出现这些，说明他要图上有字 / 要人物说话，模型写的就不删
_TEXT_CUES = ("字", "写", "标题", "文案", "标语", "海报", "logo", "“", '"', "「")
_SPEECH_CUES = ("说", "台词", "口播", "介绍", "讲", "喊", "旁白", "配音", "对话", "聊", "唱", "问", "答", "念", "{", "｛")
# 商家自己对声音有安排时，不再替他补「只要现场声、不要音乐」
_SOUND_CUES = ("音乐", "配乐", "bgm", "歌", "声音", "音效", "静音", "无声")

_EMOJI = re.compile("[\U0001f000-\U0001faff\U0001f1e6-\U0001f1ff\u2600-\u27bf\u2b00-\u2bff\ufe0f\u200d\u20e3]")
_FENCE = re.compile(r"(?m)^\s*```[\w-]*\s*$")
_HEADING = re.compile(r"^\s*#{1,6}\s*")
_BULLET = re.compile(r"^\s*[-*•·]\s+")
_PREFIX = re.compile(r"^(?:优化后的?|扩写后的?|最终的?|完整的?)?(?:提示词|画面描述|描述|prompt)\s*(?:如下)?\s*[:：]\s*", re.I)
# 【】在 Seedance 里是字幕的标记：模型拿它当小标题用时，换成普通的冒号
_LABEL = re.compile(r"【([^】\n]{1,30})】\s*[:：]?")
_RATIO = re.compile(
    r"(?:(?:画幅|画面|视频|图片)?(?:比例|宽高比|尺寸)|画幅)?\s*[为是:：]?\s*"
    r"(?<!\d)(?:9\s*[:：]\s*16|16\s*[:：]\s*9|3\s*[:：]\s*4|4\s*[:：]\s*3|21\s*[:：]\s*9)(?!\d)"
    r"(?:\s*的?(?:画幅|比例|宽高比))?"
)
_RESOLUTION = re.compile(
    r"(?:分辨率|清晰度|画质)?\s*[为是:：]?\s*(?<![A-Za-z0-9.])(?:[248][kK]|(?:480|720|1080|2160)[pP])(?![A-Za-z0-9])"
    r"(?:\s*(?:超高清|高清|超清|画质|分辨率|清晰度))*"
)
_FPS = re.compile(r"(?:帧率)?\s*[为是:：]?\s*\d+\s*(?:fps|帧/秒|帧每秒)", re.I)
_DURATION = re.compile(r"(?:总|视频)?时长\s*[为约是:：]?\s*\d+\s*秒(?:钟)?(?:左右)?")
# 「生成一段 10 秒的短视频」里的秒数；「0-3秒：」这样的时间段不动
_CLIP_SECONDS = re.compile(r"([段条个成作])\s*\d+\s*秒(?:钟)?的?(?=(?:竖屏|横屏|竖版|横版|短)*视频)")
_QUOTED = re.compile(r"[“\"][^”\"\n]{1,30}[”\"]")
_TEXT_WORDS = re.compile(r"字|写着|标题|文案|标语|logo|价格|slogan", re.I)
# 一句台词，连同前面「店员说：」这样的引出语
_SPEECH = re.compile(r"(?:[，,]?[^，,。；：:\n{}｛｝]{0,16}[:：]\s*)?[{｛][^{}｛｝\n]{1,80}[}｝]")
_SENTENCE = re.compile(r"[^。！？!?\n]*[。！？!?\n]?")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_KEPT = re.compile(r"不变|一致|不改变")
# 商家点名要写在图上的字：「写着“新店开业”」「“新店开业”四个字」。前面有「不要」「别」的不算
_OPEN, _CLOSE = "[“\"「『]", "[”\"」』]"
_WANTED = re.compile(
    rf"(?:写着?|写上|印着?|印上|标题[是为]?|字样[是为]?|文字[是为]?|配字|加字)\s*[:：]?\s*{_OPEN}([^“”\"「」『』\n]{{1,20}}){_CLOSE}"
    rf"|{_OPEN}([^“”\"「」『』\n]{{1,20}}){_CLOSE}\s*(?:这?[一二两三四五六七八九十\d几]*个?大?字|字样|的字)"
)
_NEGATED = re.compile(r"(?:不要|别|不用|不能|不许|不想|不)\S{0,2}$")
_MAX_WANTED = 3
_HAS_SOUND = re.compile(r"声音|音效|环境声|[<＜]")
_HAS_MUSIC_RULE = re.compile(r"音乐|配乐")
# 正文里提到了参考图，说明模型已经交代了图怎么用
_REF_MENTION = re.compile(r"图[一二三四1-4]|参考图|原图|图中|图里|图片|首帧|尾帧|第一帧|最后一帧|第一张图|最后一张图")
_SENTENCE_END = "。！？!?\n"


def finish(plan: Plan, raw: Any, seed: str = "") -> str:
    """把模型给的提示词收拾成可以直接提交的正文；不合格时抛 AiBadOutput。seed 是商家的原话。"""
    text = _drop_params(_unwrap(clean_text(raw)))
    if plan.kind == "video":
        text = _LABEL.sub(lambda match: f"{match.group(1)}：", text)
        if not _asked(seed, _SPEECH_CUES):
            text = _SPEECH.sub("", text)
    elif not _asked(seed, _TEXT_CUES):
        kept = [part for part in _SENTENCE.findall(text) if part and not (_QUOTED.search(part) and _TEXT_WORDS.search(part))]
        text = "".join(kept)
    text = _tidy(text)
    lead = lead_line(plan)
    head = f"{lead}。" if lead and not _REF_MENTION.search(text) else ""
    # 必须有的句子要看收完字数以后还在不在：模型写超了的时候，被截掉的往往正好是最后那几句
    body, tails = text, []
    for _ in range(_ROUNDS):
        body = _fit(text, plan.limit - len(head) - sum(len(tail) for tail in tails) - 3)
        missing = _missing(plan, body, seed)
        if missing == tails:
            break
        tails = missing
    if tails and body and body[-1] not in _SENTENCE_END:
        body += "。"
    joiner = "\n" if "\n" in body else ""
    out = joiner.join(part for part in (head, body, "".join(tails)) if part)
    if len(_CJK.findall(body)) < MIN_CJK:
        raise AiBadOutput(MSG_BAD_STRUCTURE)
    return out


def _missing(plan: Plan, body: str, seed: str) -> list[str]:
    """正文里还缺哪几句必须有的。商家自己有安排的那一项不补。"""
    tails: list[str] = []
    if plan.kind == "video":
        if not _asked(seed, _SOUND_CUES + _SPEECH_CUES) and not _HAS_MUSIC_RULE.search(body):
            tails.append(_NO_MUSIC if _HAS_SOUND.search(body) else f"{sound_line(plan)}。")
        if "字幕" not in body:
            tails.append(_VIDEO_TAIL)
    else:
        tails.extend(f"画面中醒目的位置写着“{word}”。" for word in wanted_text(seed) if word not in body)
        if not _asked(seed, _TEXT_CUES) and "文字" not in body and "水印" not in body:
            tails.append(_IMAGE_TAIL)
    keep = keep_line(plan)
    if keep and not _KEPT.search(body):
        tails.append(f"{keep}。")
    return tails


def wanted_text(seed: str) -> list[str]:
    """商家在原话里点名要写在图上的字（用引号标出来的），按出现的先后，最多三处。"""
    found: list[str] = []
    for match in _WANTED.finditer(seed or ""):
        word = (match.group(1) or match.group(2) or "").strip()
        if word and word not in found and not _NEGATED.search(seed[max(0, match.start() - 6) : match.start()]):
            found.append(word)
    return found[:_MAX_WANTED]


def _unwrap(text: str) -> str:
    text = _EMOJI.sub("", _FENCE.sub("", text))
    lines: list[str] = []
    for line in text.split("\n"):
        line = _BULLET.sub("", _HEADING.sub("", line))
        line = line.replace("**", "").replace("__", "").replace("`", "").strip()
        if line:
            lines.append(line)
    return _PREFIX.sub("", "\n".join(lines))


def _drop_params(text: str) -> str:
    for pattern in (_RATIO, _RESOLUTION, _FPS, _DURATION):
        text = pattern.sub("", text)
    return _CLIP_SECONDS.sub(r"\1", text)


def _asked(seed: str, cues: tuple[str, ...]) -> bool:
    low = (seed or "").lower()
    return any(cue in low for cue in cues)


def _tidy(text: str) -> str:
    """删掉东西之后留下的空壳：连着的标点、行首的标点、空行。"""
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"[ \t]*([，。；：、！？])[ \t]*", r"\1", text)
    text = re.sub(r"[，、；：]+(?=[。！？])", "", text)
    text = re.sub(r"([，、；])[，、；]+", r"\1", text)
    text = re.sub(r"。{2,}", "。", text)
    lines = [re.sub(r"^[，。；、]+", "", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _fit(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind(mark) for mark in _SENTENCE_END)
    if cut >= limit * 0.6:
        return head[: cut + 1].rstrip()
    return head.rstrip("，、；：,;: \n")
