"""AES-256-GCM 加密（凭证备份、支付商户密钥）与密码哈希。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import get_settings

_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
KEY_VERSION = 1


def _key() -> bytes:
    raw = base64.b64decode(get_settings().master_key)
    if len(raw) != 32:
        raise RuntimeError("APP_MASTER_KEY 必须是 32 字节的 base64")
    return raw


def encrypt_bytes(data: bytes, aad: bytes = b"") -> bytes:
    nonce = os.urandom(12)
    return bytes([KEY_VERSION]) + nonce + AESGCM(_key()).encrypt(nonce, data, aad or None)


def decrypt_bytes(blob: bytes, aad: bytes = b"") -> bytes:
    if not blob or blob[0] != KEY_VERSION:
        raise ValueError("密文版本不支持")
    return AESGCM(_key()).decrypt(blob[1:13], blob[13:], aad or None)


def encrypt_json(value: Any, aad: str = "") -> str:
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.b64encode(encrypt_bytes(data, aad.encode())).decode()


def decrypt_json(token: str, aad: str = "") -> Any:
    return json.loads(decrypt_bytes(base64.b64decode(token), aad.encode()))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def random_code(length: int, alphabet: str = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789") -> str:
    return "".join(secrets.choice(alphabet) for _ in range(length))
