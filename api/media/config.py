"""把站点设置 media 合成一份 MediaConfig。"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

from .types import MediaConfig

DEFAULT_IMAGE_SIZE = "1104*1472"
DEFAULT_VIDEO_RESOLUTION = "720P"
DEFAULT_VIDEO_SECONDS = 5
DEFAULT_TIMEOUT = 120.0
MAX_VIDEO_SECONDS = 30

_SIZE_RE = re.compile(r"^\s*(\d{2,5})\s*[*xX×]\s*(\d{2,5})\s*$")


def config_from_settings(
    media: dict, api_key: str, env: Mapping[str, str] = os.environ, *, ark_api_key: str = "", kdai_api_key: str = ""
) -> MediaConfig:
    """把站点设置 media 和密钥合成一份配置。型号优先取站点设置，留空时读取 LLM_IMAGE_MODEL、LLM_VIDEO_MODEL 等环境变量。

    api_key 由调用方解密后传入；后台没有单独填媒体密钥时，调用方传大模型的密钥（同一个百炼账号），
    两者都没有时回退环境变量 LLM_API_KEY。LLM_FAKE=1 或接口地址的主机名以 .test 结尾时走假实现，不发网络请求。
    ark_api_key 是火山方舟的密钥，后台没填时回退环境变量 ARK_API_KEY；地址留空时用方舟北京的默认地址。
    kdai_api_key 是聚合站 kdaiapi 的密钥，后台没填时回退环境变量 KDAI_API_KEY；地址留空时用 https://kdaiapi.com。
    """
    media = media if isinstance(media, dict) else {}
    base_url = _text(media.get("base_url"))
    key = str(api_key or env.get("LLM_API_KEY", "") or "").strip()
    fake = env.get("LLM_FAKE") == "1" or _hostname(base_url).endswith(".test")
    return MediaConfig(
        base_url=base_url,
        api_key=key,
        image_model=_text(media.get("image_model") or env.get("LLM_IMAGE_MODEL")),
        image_size=normalize_size(media.get("image_size") or env.get("LLM_IMAGE_SIZE")) or DEFAULT_IMAGE_SIZE,
        tts_model=_text(media.get("tts_model") or env.get("LLM_TTS_MODEL")),
        tts_voice=_text(media.get("tts_voice") or env.get("LLM_TTS_VOICE")),
        video_model=_text(media.get("video_model") or env.get("LLM_VIDEO_MODEL")),
        video_i2v_model=_text(media.get("video_i2v_model") or env.get("LLM_VIDEO_I2V_MODEL")),
        video_resolution=_resolution(media.get("video_resolution")),
        video_seconds=_seconds(media.get("video_seconds")),
        timeout=_timeout(media.get("timeout")),
        enabled=_parse_enabled(media.get("enabled")),
        fake=fake,
        ark_base_url=_text(media.get("ark_base_url") or env.get("ARK_BASE_URL")),
        ark_api_key=str(ark_api_key or env.get("ARK_API_KEY", "") or "").strip(),
        kdai_base_url=_text(media.get("kdai_base_url") or env.get("KDAI_BASE_URL")),
        kdai_api_key=str(kdai_api_key or env.get("KDAI_API_KEY", "") or "").strip(),
    )


def normalize_size(value: Any) -> str:
    """图片尺寸统一成「宽*高」。写成 1104x1472、1104×1472 也认；1K / 2K 这类档位写法原样保留，交给服务商判断。"""
    text = _text(value)
    if not text:
        return ""
    matched = _SIZE_RE.match(text)
    if matched:
        return f"{int(matched.group(1))}*{int(matched.group(2))}"
    return text


def parse_size(value: Any) -> tuple[int, int] | None:
    """把「宽*高」拆成两个整数；不是这种写法时返回 None。"""
    matched = _SIZE_RE.match(_text(value))
    if not matched:
        return None
    return int(matched.group(1)), int(matched.group(2))


def _text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _resolution(value: Any) -> str:
    # 720p、720 都统一成 720P
    text = _text(value).upper()
    if not text:
        return DEFAULT_VIDEO_RESOLUTION
    if text.isdigit():
        return text + "P"
    return text


def _seconds(value: Any) -> int:
    try:
        seconds = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_VIDEO_SECONDS
    if seconds < 1:
        return DEFAULT_VIDEO_SECONDS
    return min(seconds, MAX_VIDEO_SECONDS)


def _timeout(value: Any) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    if not 0 < timeout <= 600:
        return DEFAULT_TIMEOUT
    return timeout


def _parse_enabled(value: Any) -> bool:
    """media.enabled 的取值与 llm.enabled 同一套规则：布尔值，或字符串 true / false / 1 / 0；缺省视为启用。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        # 只有明确写了 false / 0 才算停用
        return value.strip().lower() not in ("false", "0")
    return True


def _hostname(base_url: str) -> str:
    # 地址写错了（比如方括号不成对）时 urlparse 会抛 ValueError，这里只取主机名，取不出就当没有
    try:
        return urlparse(base_url).hostname or ""
    except ValueError:
        return ""
