"""媒体能力库（契约第 17 节）。

配图、配音、文生视频调阿里云百炼（DashScope）的原生 HTTP 接口，豆包系列型号（doubao-）调火山方舟，
型号名带斜杠的（厂商/型号/任务）调聚合站 kdaiapi；封面用 Pillow 画；
素材探测、缩略图、视频剪辑合成用 ffmpeg；文件存本地磁盘。纯函数库：不读数据库，不依赖 api 的其他包。
"""

from __future__ import annotations

from .ark import is_ark_model
from .check import test_connection
from .client import download
from .config import config_from_settings
from .cover import render_cover
from .edit import compose
from .ffmpeg import ffmpeg_available
from .fonts import find_font
from .image import generate_image, generate_images
from .image import size_for as image_size_for
from .kdai import is_kdai_model
from .probing import extract_frames, make_thumbnail, probe, sniff
from .speech import synthesize_speech
from .storage import LocalStorage, Storage, get_storage, new_rel_path
from .types import (
    AudioResult,
    ComposeSpec,
    ImageResult,
    MediaConfig,
    MediaError,
    MediaFailed,
    MediaInfo,
    MediaUnavailable,
    Segment,
    VideoTask,
)
from .video import cancel_video, poll_video, start_video

__all__ = [
    "AudioResult",
    "ComposeSpec",
    "ImageResult",
    "LocalStorage",
    "MediaConfig",
    "MediaError",
    "MediaFailed",
    "MediaInfo",
    "MediaUnavailable",
    "Segment",
    "Storage",
    "VideoTask",
    "cancel_video",
    "compose",
    "config_from_settings",
    "download",
    "extract_frames",
    "ffmpeg_available",
    "find_font",
    "generate_image",
    "generate_images",
    "get_storage",
    "image_size_for",
    "is_ark_model",
    "is_kdai_model",
    "make_thumbnail",
    "new_rel_path",
    "poll_video",
    "probe",
    "render_cover",
    "sniff",
    "start_video",
    "synthesize_speech",
    "test_connection",
]
