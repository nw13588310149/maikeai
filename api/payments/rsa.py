"""RSA 签名验签工具：兼容 PEM、去掉头尾的 base64、PKCS#1/PKCS#8 私钥、公钥或 X.509 证书。"""
from __future__ import annotations

import base64
import re

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from .base import PaymentError

_HASH = {"SHA256": hashes.SHA256, "SHA1": hashes.SHA1}


def _b64body(text: str) -> bytes:
    return base64.b64decode(re.sub(r"-----[^-]+-----|\s", "", text))


def load_private(text: str):
    text = (text or "").strip()
    if not text:
        raise PaymentError("缺少私钥")
    if "BEGIN" in text:
        return serialization.load_pem_private_key(text.encode(), password=None)
    der = _b64body(text)
    try:
        return serialization.load_der_private_key(der, password=None)
    except ValueError:
        pem = "-----BEGIN RSA PRIVATE KEY-----\n" + text + "\n-----END RSA PRIVATE KEY-----"
        return serialization.load_pem_private_key(pem.encode(), password=None)


def load_public(text: str):
    text = (text or "").strip()
    if not text:
        raise PaymentError("缺少公钥")
    if "BEGIN CERTIFICATE" in text:
        return x509.load_pem_x509_certificate(text.encode()).public_key()
    if "BEGIN" in text:
        return serialization.load_pem_public_key(text.encode())
    der = _b64body(text)
    try:
        return serialization.load_der_public_key(der)
    except ValueError:
        return x509.load_der_x509_certificate(der).public_key()


def sign(key, data: str | bytes, alg: str = "SHA256") -> str:
    raw = data.encode() if isinstance(data, str) else data
    return base64.b64encode(key.sign(raw, padding.PKCS1v15(), _HASH[alg]())).decode()


def verify(key, data: str | bytes, signature: str, alg: str = "SHA256") -> bool:
    raw = data.encode() if isinstance(data, str) else data
    try:
        key.verify(base64.b64decode(signature), raw, padding.PKCS1v15(), _HASH[alg]())
        return True
    except Exception:
        return False


def sorted_query(params: dict, *, skip: tuple[str, ...] = ("sign",)) -> str:
    """按 key 排序的 k=v&k=v，跳过空值与 sign。"""
    items = []
    for k in sorted(params):
        v = params[k]
        if k in skip or v is None or v == "":
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        items.append(f"{k}={v}")
    return "&".join(items)
