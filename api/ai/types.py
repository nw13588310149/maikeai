from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class LlmConfig:
    base_url: str
    api_key: str
    model_score: str
    model_draft: str
    timeout: float = 30.0
    enabled: bool = True
    fake: bool = False
    # 对话模型为空时用 model_draft；看图模型不回退，为空就是没有配置
    model_chat: str = ""
    model_vision: str = ""


@dataclass(frozen=True)
class ProductBrief:
    name: str
    summary: str = ""
    selling_points: str = ""
    audience: str = ""
    intent_signals: str = ""
    exclude_signals: str = ""
    faq: tuple = ()
    banned_words: tuple = ()
    tone: str = "真诚自然"
    cta: str = ""


@dataclass(frozen=True)
class CommentInput:
    ref: str
    text: str
    source: str = "comment"
    nickname: str = ""
    item_title: str = ""
    item_content: str = ""


@dataclass(frozen=True)
class ScoreResult:
    ref: str
    score: int
    intent: str
    reason: str
    tags: tuple


@dataclass(frozen=True)
class Usage:
    units: int = 0
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass(frozen=True)
class Hit:
    word: str
    kind: str
    level: str


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    hits: tuple


@dataclass(frozen=True)
class DraftResult:
    text: str
    check: CheckResult
    usage: Usage
    model: str


@dataclass(frozen=True)
class ChatTurn:
    role: str
    text: str


@dataclass(frozen=True)
class RiskWords:
    sensitive: tuple = ()
    diversion: tuple = ()
    max_len: int = 0
    # 广告法绝对化用语，只有 check_post 用
    absolute: tuple = ()


@dataclass(frozen=True)
class BrandBrief:
    brand_name: str = ""
    industry: str = ""
    offering: str = ""
    audience: str = ""
    selling_points: str = ""
    tone: str = ""
    goal: str = ""
    platforms: tuple = ()
    region: str = ""


@dataclass(frozen=True)
class InterviewResult:
    reply: str
    brief: BrandBrief
    ready: bool
    usage: Usage
    model: str
    # 这一轮带的图片或视频的画面真的交给了看图模型
    saw_images: bool = False


@dataclass(frozen=True)
class AssistantResult:
    reply: str
    ops: tuple
    actions: tuple
    usage: Usage
    model: str
    # 建议的下一句话，最多 3 条
    suggestions: tuple = ()
    # 这一轮的图片真的交给了看图模型（没配看图模型时只给了名称、标签和描述）
    saw_images: bool = False


@dataclass(frozen=True)
class ChatImage:
    """商家在对话里带的一个素材（图片或视频）。名称、标签、描述作为文字交给模型；画面本身只交给看图模型：
    图片是 data，视频是 frames（按时间先后均匀抽出的几帧 JPEG）。"""

    name: str = ""
    description: str = ""
    tags: tuple = ()
    data: bytes = b""
    kind: str = "image"
    frames: tuple = ()
    duration_ms: int = 0

    @property
    def pictures(self) -> tuple:
        """交给看图模型的画面；没有画面时为空。"""
        if self.kind == "video":
            return tuple(frame for frame in self.frames if frame)
        return (self.data,) if self.data else ()


@dataclass(frozen=True)
class PostDraft:
    title: str
    body: str
    hashtags: tuple
    cover_text: str
    image_prompts: tuple
    check: CheckResult
    usage: Usage
    model: str


@dataclass(frozen=True)
class AssetNote:
    ref: str
    kind: str
    description: str = ""
    tags: tuple = ()
    duration_ms: int = 0


@dataclass(frozen=True)
class Shot:
    source: str
    asset_ref: str
    prompt: str
    start_ms: int
    duration_ms: int
    caption: str
    narration: str


@dataclass(frozen=True)
class ScriptDraft:
    title: str
    body: str
    hashtags: tuple
    cover_text: str
    shots: tuple
    check: CheckResult
    usage: Usage
    model: str


# 流式回复的回调：每拿到一段正文调用一次
OnDelta = Callable[[str], None]


class AiError(Exception):
    code = "ai_error"


class AiUnavailable(AiError):
    code = "ai_unavailable"


class AiBadOutput(AiError):
    code = "ai_bad_output"


def add_usage(a: Usage, b: Usage) -> Usage:
    return Usage(
        units=a.units + b.units,
        calls=a.calls + b.calls,
        tokens_in=a.tokens_in + b.tokens_in,
        tokens_out=a.tokens_out + b.tokens_out,
    )


def usage_with_units(usage: Usage, units: int) -> Usage:
    return Usage(units=units, calls=usage.calls, tokens_in=usage.tokens_in, tokens_out=usage.tokens_out)
