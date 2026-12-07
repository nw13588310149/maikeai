"""把站点媒体设置转换为媒体能力库配置。"""

from __future__ import annotations

import os

from sqlalchemy.orm import Session

from ..core import site
from ..core.crypto import decrypt_json
from ..media import MediaConfig
from ..media.config import config_from_settings


def media_config(db: Session) -> MediaConfig:
    """读取媒体设置，媒体密钥为空时复用大模型密钥；火山方舟的密钥单独存。"""
    media = site.get(db, "media") or {}
    api_key = _decrypt(media.get("api_key_enc"))
    if not api_key:
        llm = site.get(db, "llm") or {}
        api_key = _decrypt(llm.get("api_key_enc")) or os.environ.get("LLM_API_KEY", "")
    return config_from_settings(media, api_key, os.environ, ark_api_key=_decrypt(media.get("ark_api_key_enc")))


def _decrypt(encrypted: object) -> str:
    if not encrypted:
        return ""
    try:
        return str(decrypt_json(encrypted) or "")
    except Exception:
        return ""
