"""把站点媒体设置转换为媒体能力库配置。"""

from __future__ import annotations

import os

from sqlalchemy.orm import Session

from ..core import site
from ..core.crypto import decrypt_json
from ..media import MediaConfig, is_ark_model
from ..media.config import config_from_settings
from .defaults import SETTING_DEFAULTS

# 火山方舟停用时，默认型号退回这几个（就是内置的万相默认值）
_WAN_FALLBACK = {key: SETTING_DEFAULTS["media"][key] for key in ("image_model", "video_model", "video_i2v_model")}


def ark_enabled(media: dict) -> bool:
    """火山方舟（doubao- 开头的型号）能不能用。只有明确打开（True）才算能用，缺省按关着处理。"""
    return media.get("ark_enabled") is True


def media_config(db: Session) -> MediaConfig:
    """读取媒体设置，媒体密钥为空时复用大模型密钥；火山方舟、聚合站的密钥单独存。

    火山方舟停用时，默认的图片、文生视频、图生视频型号要是 doubao- 开头的，换成万相，免得内容制作时去调欠费的账户。
    """
    media = dict(site.get(db, "media") or {})
    if not ark_enabled(media):
        for key, fallback in _WAN_FALLBACK.items():
            if is_ark_model(str(media.get(key) or "")):
                media[key] = fallback
    api_key = _decrypt(media.get("api_key_enc"))
    if not api_key:
        llm = site.get(db, "llm") or {}
        api_key = _decrypt(llm.get("api_key_enc")) or os.environ.get("LLM_API_KEY", "")
    return config_from_settings(
        media,
        api_key,
        os.environ,
        ark_api_key=_decrypt(media.get("ark_api_key_enc")),
        kdai_api_key=_decrypt(media.get("kdai_api_key_enc")),
    )


def _decrypt(encrypted: object) -> str:
    if not encrypted:
        return ""
    try:
        return str(decrypt_json(encrypted) or "")
    except Exception:
        return ""
