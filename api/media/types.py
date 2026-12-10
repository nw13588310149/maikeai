"""媒体能力库的类型和异常（契约第 17 节）。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MediaConfig:
    base_url: str
    api_key: str
    image_model: str = ""
    image_size: str = "1104*1472"
    tts_model: str = ""
    tts_voice: str = ""
    video_model: str = ""
    video_i2v_model: str = ""
    video_resolution: str = "720P"
    video_seconds: int = 5
    timeout: float = 120.0
    enabled: bool = True
    fake: bool = False
    # 火山方舟（型号以 doubao- 开头时用这一份地址和密钥）
    ark_base_url: str = ""
    ark_api_key: str = ""
    # 聚合站 kdaiapi（型号名带斜杠时用这一份地址和密钥）
    kdai_base_url: str = ""
    kdai_api_key: str = ""


@dataclass(frozen=True)
class MediaInfo:
    kind: str
    width: int
    height: int
    duration_ms: int
    has_audio: bool
    mime: str


@dataclass(frozen=True)
class ImageResult:
    data: bytes
    mime: str
    width: int
    height: int
    model: str


@dataclass(frozen=True)
class AudioResult:
    data: bytes
    mime: str
    duration_ms: int
    model: str


@dataclass(frozen=True)
class VideoTask:
    # state: pending / done / failed
    state: str
    url: str = ""
    error: str = ""


@dataclass(frozen=True)
class Segment:
    path: str
    kind: str
    start_ms: int
    duration_ms: int
    caption: str = ""
    # 这一段的配音文件
    audio: str = ""


@dataclass(frozen=True)
class ComposeSpec:
    segments: tuple
    width: int = 1080
    height: int = 1920
    fps: int = 30
    bgm: str = ""
    bgm_volume: float = 0.15


class MediaError(Exception):
    """媒体能力库对外抛出的异常基类。

    message 是写给商家看的一句话；detail 是排查用的补充（例如 ffmpeg 报错的最后几行），会拼在 str() 的结果后面。
    temporary 为 True 表示暂时性故障（上游超时、限流、5xx），过一会儿重试可能就好了；没配置、被停用、密钥无效都是 False。
    """

    code = "media_error"

    def __init__(self, message: str = "", *, detail: str = "", temporary: bool = False) -> None:
        super().__init__(f"{message}：{detail}" if detail else message)
        self.message = message
        self.detail = detail
        self.temporary = temporary


class MediaUnavailable(MediaError):
    """没配置、被停用、上游超时或报错、没装 ffmpeg。"""

    code = "media_unavailable"


class MediaFailed(MediaError):
    """服务商明确拒绝（内容审核不过等）、文件损坏。"""

    code = "media_failed"
