"""百炼（DashScope）HTTP 调用的公共部分：发请求、重试、把上游的报错换成写给人看的话、下载结果文件。

写法与 api/ai/client.py 同一种思路：httpx 直接调，_transport 是给测试注入假上游用的钩子。
对外只抛 MediaError 的子类；文案里不带密钥、提示词，也不照搬上游的原始报错。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from . import fake
from .types import MediaConfig, MediaError, MediaFailed, MediaUnavailable

_transport: httpx.BaseTransport | None = None
_RETRY_SLEEP = 1.0

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/api/v1"
DEFAULT_TIMEOUT = 120.0

SERVICE_IMAGE = "配图服务"
SERVICE_TTS = "配音服务"
SERVICE_VIDEO = "视频生成服务"

MSG_DISABLED = "媒体服务已停用"
MSG_NO_KEY = "还没有配置媒体服务的密钥"
MSG_BAD_URL = "媒体服务的接口地址不正确"
MSG_AUTH = "媒体服务的密钥无效或没有权限"
MSG_BILLING = "媒体服务的账户欠费或额度已用完，请联系管理员处理"
MSG_MODERATION = "这段描述没有通过内容审核，换个说法再试"
MSG_COPYRIGHT = "这段描述可能涉及受版权保护的角色或作品，换个说法再试"
MSG_BAD_FILE_URL = "文件地址不正确"
MSG_TOO_LARGE = "文件太大，超过了大小限制"
MSG_DOWNLOAD_LATER = "文件下载失败，请稍后再试"
MSG_DOWNLOAD_GONE = "文件下载失败，文件可能已经过期"
MSG_DOWNLOAD_EMPTY = "下载到的文件是空的"

# 百炼的错误码（官方文档「错误码」一页）。比较时不区分大小写
_MODERATION_CODES = frozenset({"datainspectionfailed", "data_inspection_failed", "faqruleblocked", "customroleblocked"})
_COPYRIGHT_CODES = frozenset({"ipinfringementsuspect"})
_BILLING_CODES = frozenset(
    {
        "arrearage",
        "accountoverdue",
        "prepaidbilloverdue",
        "postpaidbilloverdue",
        "budgetlimitexceeded",
        "commoditynotpurchased",
        "accessdenied.unpurchased",
        "allocationquota.freetieronly",
    }
)
# 上游报错原文只用来判断是不是内容审核，不会出现在文案里
_MODERATION_HINTS = ("inappropriate content", "green network", "data inspection failed")
_COPYRIGHT_HINTS = ("ip infringement",)
_TEMPORARY_PREFIXES = ("internalerror", "internal_error", "throttling", "serviceunavailable", "service_unavailable")
_CODE_RE = re.compile(r"[^A-Za-z0-9_.\-]")
_CHUNK = 64 * 1024


@dataclass(frozen=True)
class Reply:
    """上游的一次应答：状态码，和响应体解析出的 JSON（不是 JSON 时为 None）。"""

    status: int
    body: Any

    @property
    def code(self) -> str:
        return error_code(self.body)

    @property
    def upstream_message(self) -> str:
        if isinstance(self.body, dict) and isinstance(self.body.get("message"), str):
            return self.body["message"]
        return ""


def msg_not_configured(service: str) -> str:
    return f"还没有配置{service}"


def msg_unavailable(service: str) -> str:
    return f"{service}暂时不可用，请稍后再试"


def msg_bad_response(service: str) -> str:
    return f"{service}返回的内容格式不对，请检查接口地址"


def base_url(cfg: MediaConfig) -> str:
    return (cfg.base_url or "").strip().rstrip("/") or DEFAULT_BASE_URL


def ensure_ready(cfg: MediaConfig, model: str, service: str) -> None:
    """发请求之前的检查。停用优先于未配置：后台关掉开关时，不管其他项填没填都提示已停用。"""
    if not cfg.enabled:
        raise MediaUnavailable(MSG_DISABLED)
    if not (model or "").strip():
        raise MediaUnavailable(msg_not_configured(service))
    try:
        parsed = urlparse(base_url(cfg))
    except ValueError as exc:
        raise MediaUnavailable(MSG_BAD_URL) from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise MediaUnavailable(MSG_BAD_URL)
    key = cfg.api_key or ""
    if not key:
        raise MediaUnavailable(MSG_NO_KEY)
    # 密钥里混进中文、空格或换行（多半是粘贴带进来的）时请求头发不出去，按密钥无效提示
    if not key.isascii() or not key.isprintable() or " " in key:
        raise MediaUnavailable(MSG_AUTH)


def send(
    cfg: MediaConfig,
    method: str,
    path: str,
    *,
    service: str,
    payload: dict | None = None,
    headers: dict | None = None,
) -> Reply:
    """向百炼发一次请求，返回应答（2xx 或不值得重试的 4xx）。

    网络错误、超时、5xx、429 重试 1 次（间隔约 1 秒），仍失败抛 MediaUnavailable（temporary=True）。
    """
    url = base_url(cfg) + path
    request_headers = {"Authorization": f"Bearer {cfg.api_key}"}
    request_headers.update(headers or {})
    retried = False
    while True:
        failure: Exception | None = None
        try:
            with httpx.Client(timeout=_timeout(cfg.timeout), transport=_transport) as client:
                response = client.request(method, url, headers=request_headers, json=payload)
        except httpx.HTTPError as exc:
            # 连不上、超时、连接中断等，下面按可重试处理
            failure = exc
        except (httpx.InvalidURL, ValueError) as exc:
            raise MediaUnavailable(MSG_BAD_URL) from exc
        if failure is None and response.status_code != 429 and response.status_code < 500:
            return Reply(response.status_code, _json_body(response))
        if retried:
            raise MediaUnavailable(msg_unavailable(service), temporary=True) from failure
        retried = True
        time.sleep(_RETRY_SLEEP)


def check(reply: Reply, service: str) -> dict:
    """应答正常时返回响应体；否则按状态码和错误码抛出对应的异常。"""
    if 200 <= reply.status < 300:
        if not isinstance(reply.body, dict):
            raise MediaUnavailable(msg_bad_response(service))
        # 个别情况下上游用 200 带回错误码：没有 output 又带 code 的按报错处理
        if reply.code and not isinstance(reply.body.get("output"), dict):
            raise upstream_error(reply.status, reply.code, reply.upstream_message, service)
        return reply.body
    raise upstream_error(reply.status, reply.code, reply.upstream_message, service)


def request_json(
    cfg: MediaConfig,
    method: str,
    path: str,
    *,
    service: str,
    payload: dict | None = None,
    headers: dict | None = None,
) -> dict:
    """发请求并返回响应体（字典）。各种失败都换成 MediaError 的子类抛出。"""
    return check(send(cfg, method, path, service=service, payload=payload, headers=headers), service)


def upstream_error(status: int, code: str, upstream_message: str, service: str) -> MediaError:
    """把一次失败的应答换成异常。

    内容审核不通过是服务商明确拒绝，抛 MediaFailed，文案写给商家看；
    401 / 403 是密钥或权限的问题；其余 4xx 多半是型号或参数填错了，提示去检查配置。
    """
    rejected = rejection(code, upstream_message)
    if rejected:
        return MediaFailed(rejected)
    if code.lower() in _BILLING_CODES:
        return MediaUnavailable(MSG_BILLING)
    if status in (401, 403):
        return MediaUnavailable(MSG_AUTH)
    if status == 429 or status >= 500:
        return MediaUnavailable(msg_unavailable(service), temporary=True)
    label = f"HTTP {status} {code}" if code else f"HTTP {status}"
    return MediaUnavailable(f"{service}返回错误（{label}），请检查接口地址和型号")


def task_error(code: str, upstream_message: str, service: str) -> MediaError:
    """异步任务失败时（任务结果里带的错误码，没有 HTTP 状态码）对应的异常。"""
    rejected = rejection(code, upstream_message)
    if rejected:
        return MediaFailed(rejected)
    lowered = code.lower()
    if lowered in _BILLING_CODES:
        return MediaUnavailable(MSG_BILLING)
    if not code or lowered.startswith(_TEMPORARY_PREFIXES) or "timeout" in lowered:
        return MediaUnavailable(msg_unavailable(service), temporary=True)
    return MediaUnavailable(f"{service}返回错误（{code}），请检查型号和参数")


def rejection(code: str, upstream_message: str) -> str:
    """服务商因为内容问题明确拒绝时，返回写给商家看的话；不是这类情况返回空字符串。"""
    lowered = code.lower()
    text = (upstream_message or "").lower()
    if lowered in _COPYRIGHT_CODES or any(hint in text for hint in _COPYRIGHT_HINTS):
        return MSG_COPYRIGHT
    if lowered in _MODERATION_CODES or any(hint in text for hint in _MODERATION_HINTS):
        return MSG_MODERATION
    return ""


def error_code(body: Any) -> str:
    """响应体里的错误码。只留字母、数字和少量符号，避免把上游的任意文本带进文案。"""
    if not isinstance(body, dict):
        return ""
    value = body.get("code")
    if not isinstance(value, str):
        return ""
    return _CODE_RE.sub("", value)[:60]


def download(url: str, *, max_bytes: int, timeout: float = 120.0) -> bytes:
    """把结果文件取回来。只接受 http / https（以及假实现的 fake://）；超过 max_bytes 抛 MediaFailed。

    网络错误、超时、5xx、429 重试 1 次，仍失败抛 MediaUnavailable；地址失效（4xx）抛 MediaFailed。
    """
    text = str(url or "").strip()
    if text.startswith(fake.URL_PREFIX):
        return fake.download(text, max_bytes=max_bytes)
    try:
        parsed = urlparse(text)
    except ValueError as exc:
        raise MediaFailed(MSG_BAD_FILE_URL) from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise MediaFailed(MSG_BAD_FILE_URL)
    limit = int(max_bytes)
    if limit <= 0:
        raise MediaFailed(MSG_TOO_LARGE)
    retried = False
    while True:
        failure: Exception | None = None
        status = 0
        try:
            with httpx.Client(timeout=_timeout(timeout), transport=_transport, follow_redirects=True, max_redirects=3) as client:
                with client.stream("GET", text) as response:
                    status = response.status_code
                    if 200 <= status < 300:
                        return _read_limited(response, limit)
        except httpx.HTTPError as exc:
            failure = exc
        except (httpx.InvalidURL, ValueError) as exc:
            raise MediaFailed(MSG_BAD_FILE_URL) from exc
        # 地址过期、没有权限、文件不存在：重试也没用
        if failure is None and status != 429 and status < 500:
            raise MediaFailed(MSG_DOWNLOAD_GONE)
        if retried:
            raise MediaUnavailable(MSG_DOWNLOAD_LATER, temporary=True) from failure
        retried = True
        time.sleep(_RETRY_SLEEP)


def _read_limited(response: httpx.Response, limit: int) -> bytes:
    """边读边数，超过上限立刻停下，不把超大的文件整个读进内存。"""
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise MediaFailed(MSG_TOO_LARGE)
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_bytes(_CHUNK):
        total += len(chunk)
        if total > limit:
            raise MediaFailed(MSG_TOO_LARGE)
        chunks.append(chunk)
    if total == 0:
        raise MediaFailed(MSG_DOWNLOAD_EMPTY)
    return b"".join(chunks)


def _timeout(value: Any) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    if not 0 < timeout <= 600:
        return DEFAULT_TIMEOUT
    return timeout


def _json_body(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None
