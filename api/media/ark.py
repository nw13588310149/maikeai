"""火山方舟：Seedream 生图、Seedance 生视频。

服务商型号以 doubao- 开头时，image.py、video.py 把调用转到这里；地址和密钥用配置里的 ark_base_url、ark_api_key，
和百炼的那一份互不影响。

接口（官方文档核对于 2026-12-04）：
- 生图：POST /images/generations，请求体 {model, prompt, image?, size, response_format, output_format, watermark}，
  返回 data[].url（24 小时内有效）。Seedream 5.5 一次只出一张，不能传 sequential_image_generation（传了回 400），
  要几张就发几次。参考图放 image（单张字符串或最多 10 张的数组，可以是 data:image/jpeg;base64,...）。
  size 写 1K / 1.5K / 2K 档位，或「宽x高」：总像素在 1280x720 到 2880x2880 之间，宽高比 1/16 到 16。
  https://ark.volcengine.com/region:cn-beijing/docs/image-generation-api
- 生视频：POST /contents/generations/tasks，请求体 {model, content, ratio, resolution, duration, generate_audio, watermark}，
  返回 {id}。content 里文字是 {type: text, text}，图片是 {type: image_url, image_url: {url}, role: first_frame / last_frame}。
  Seedance 2.5：resolution 取 480p / 720p / 1080p / 4k，duration 取 4–30 秒；首帧、首尾帧时 ratio 只能是 adaptive
  （成片比例跟着首帧走，所以这边先把图裁成所选比例）。1080p、4k 是 10bit H.265 编码。
  https://ark.volcengine.com/region:cn-beijing/docs/create-video-generation-task-api
- 查任务：GET /contents/generations/tasks/{id}，status 取 queued / running / succeeded / failed / cancelled / expired，
  成功后成片地址在 content.video_url（24 小时内有效）。
- 取消：DELETE /contents/generations/tasks/{id}，只有 queued 能取消，running 时报错。
- 报错：{error: {code, message}}。内容审核是 *SensitiveContentDetected*，版权是 .PolicyViolation，
  参考图里有真人是 .PrivacyInformation；欠费是 AccountOverdueError、OperationDenied.ServiceOverdue；
  没开通是 ModelNotOpen、OperationDenied.ServiceNotOpen。
  https://ark.volcengine.com/region:cn-beijing/docs/error-codes
"""

from __future__ import annotations

import base64
import math
import re
from dataclasses import replace

from . import client, imaging
from .config import parse_size
from .types import ImageResult, MediaConfig, MediaError, MediaFailed, MediaUnavailable, VideoTask

DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
IMAGE_PATH = "/images/generations"
TASK_PATH = "/contents/generations/tasks"

IMAGE_MAX_BYTES = 30 * 1024 * 1024
PROMPT_MAX_CHARS = 2000
VIDEO_PROMPT_MAX_CHARS = 1500
MAX_REFS = 10
JPEG_QUALITY = 90

# 「宽x高」的总像素范围；不在范围里时按比例缩放进来
MIN_PIXELS = 1280 * 720
MAX_PIXELS = 2880 * 2880
# 给的是像素尺寸时，按 2K 档位的像素量出图（商家要的是最好的效果）
TARGET_PIXELS = 2048 * 2048
SIZE_TIERS = ("1K", "1.5K", "2K")

# 比例加清晰度档位对应的「宽x高」，取自官方文档的映射表
IMAGE_SIZES: dict[str, dict[str, str]] = {
    "1K": {"1:1": "1024x1024", "3:4": "864x1152", "4:3": "1152x864", "9:16": "800x1424", "16:9": "1424x800"},
    "1.5K": {"1:1": "1536x1536", "3:4": "1344x1792", "4:3": "1792x1344", "9:16": "1152x2048", "16:9": "2048x1152"},
    "2K": {"1:1": "2048x2048", "3:4": "1776x2368", "4:3": "2368x1776", "9:16": "1584x2816", "16:9": "2816x1584"},
}

VIDEO_MIN_SECONDS = 4
VIDEO_MAX_SECONDS = 30
VIDEO_RATIOS = ("16:9", "4:3", "1:1", "3:4", "9:16", "21:9")
VIDEO_RESOLUTIONS = ("480p", "720p", "1080p", "4k")
DEFAULT_RATIO = "9:16"
DEFAULT_RESOLUTION = "720p"

MSG_NOT_OPEN = "这个型号在火山方舟还没开通，请到火山方舟控制台的开通管理里开通"
MSG_REAL_PERSON = "参考图里可能有真人，换一张不含真人的图片再试"
MSG_EMPTY_PROMPT = "描述是空的，先写一句想要的画面"
MSG_BROKEN_IMAGE = "生成的图片打不开，请重试"
MSG_BAD_REF = "参考图打不开，换一张再试"
MSG_BAD_FRAME = "这张图片打不开，换一张再试"
MSG_SMALL_FRAME = "这张图片太小了，换一张清晰些的再试"
MSG_BAD_RATIO = "这个型号不支持这个画面比例"
MSG_BAD_RESOLUTION = "视频分辨率只能填 480P、720P、1080P 或 4K"
MSG_BAD_TASK = "视频生成任务号不正确，请重新生成"
MSG_TASK_FAILED = "这段视频没有生成成功，请稍后重试或换个描述"
MSG_TASK_CANCELED = "视频生成任务被取消了，请重新生成"
MSG_TASK_EXPIRED = "视频生成超时了，请重新生成"
MSG_NO_RESULT = "视频生成完了，但没有拿到成片，请重新生成"

REF_MIN_SIDE = 240
REF_MAX_SIDE = 2048
FRAME_MAX_SIDE = 2048
REF_QUALITY = 92

_PREFIX = "doubao-"
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_BILLING_CODES = frozenset(
    {"accountoverdueerror", "operationdenied.serviceoverdue", "invalidaccountstatus", "accountquotaexceeded", "setlimitexceeded"}
)
_NOT_OPEN_CODES = frozenset({"modelnotopen", "operationdenied.servicenotopen", "invalidendpointormodel.notfound"})
_PENDING_STATES = ("queued", "running")


def is_ark_model(model: str) -> bool:
    """这个服务商型号是不是火山方舟的（豆包系列都以 doubao- 开头）。"""
    return (model or "").strip().lower().startswith(_PREFIX)


def size_for(ratio: str, resolution: str) -> str:
    """比例和清晰度档位对应的「宽x高」；档位写 1K / 1.5K / 2K，不认识时返回空字符串。"""
    return IMAGE_SIZES.get(str(resolution or "").strip().upper(), {}).get(str(ratio or "").strip(), "")


def ark_size(wanted: str) -> str:
    """把配置或调用方给的尺寸换成方舟收的写法：档位原样给；「宽*高」换成「宽x高」，并按比例缩放到 2K 的像素量、限制在允许范围内。"""
    text = str(wanted or "").strip()
    if text.upper() in SIZE_TIERS:
        return text.upper()
    parsed = parse_size(text)
    if parsed is None:
        return "2K"
    width, height = parsed
    if not (1 / 16 <= width / height <= 16):
        return "2K"
    pixels = width * height
    scale = 1.0
    if pixels < TARGET_PIXELS:
        scale = math.sqrt(TARGET_PIXELS / pixels)
    elif pixels > MAX_PIXELS:
        scale = math.sqrt(MAX_PIXELS / pixels)
    # 取 16 的倍数；向下取整，保证不超过上限
    width = max(16, int(width * scale) // 16 * 16)
    height = max(16, int(height * scale) // 16 * 16)
    if width * height < MIN_PIXELS:
        return "2K"
    return f"{width}x{height}"


# ───────── 生图 ─────────


def generate_images(
    cfg: MediaConfig,
    prompt: str,
    *,
    model: str,
    size: str = "",
    n: int = 1,
    refs: list[str] | None = None,
) -> list[ImageResult]:
    """按描述画 n 张图（Seedream 一次只出一张，逐张请求）。refs 是参考图的 data URL。

    已经拿到几张后后面的失败了，照实返回拿到的那几张；一张都没有时抛第一次的异常。
    """
    ark = ark_config(cfg)
    client.ensure_ready(ark, model, client.SERVICE_IMAGE)
    description = " ".join(str(prompt or "").split())[:PROMPT_MAX_CHARS]
    if not description:
        raise MediaFailed(MSG_EMPTY_PROMPT)
    payload: dict = {
        "model": model,
        "prompt": description,
        "size": ark_size(size or cfg.image_size),
        "response_format": "url",
        "output_format": "jpeg",
        "watermark": False,
    }
    pictures = list(refs or [])[:MAX_REFS]
    if pictures:
        payload["image"] = pictures[0] if len(pictures) == 1 else pictures
    results: list[ImageResult] = []
    for _ in range(max(1, int(n or 1))):
        try:
            body = _request(ark, "POST", IMAGE_PATH, client.SERVICE_IMAGE, payload)
            source = _image_url(body)
            raw = client.download(source, max_bytes=IMAGE_MAX_BYTES, timeout=cfg.timeout)
            results.append(_to_result(raw, model))
        except MediaError:
            if not results:
                raise
            break
    return results


def ref_data_url(picture: bytes) -> str:
    """参考图整理成方舟收的格式：摆正方向、去掉透明通道、最长边缩到 2048 以内，转成 JPEG 的 data URL。"""
    try:
        frame = imaging.open_upright(picture)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BAD_REF) from exc
    if min(frame.size) < REF_MIN_SIDE:
        raise MediaFailed(MSG_SMALL_FRAME)
    return _data_url(imaging.shrink(frame, REF_MAX_SIDE))


def _image_url(body: dict) -> str:
    data = body.get("data")
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            if isinstance(url, str) and url.strip():
                return url.strip()
            error = item.get("error")
            if isinstance(error, dict):
                raise _error(400, _code(error), _message(error), client.SERVICE_IMAGE)
    raise MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))


def _to_result(raw: bytes, model: str) -> ImageResult:
    try:
        picture = imaging.open_upright(raw)
        data = imaging.jpeg_bytes(picture, JPEG_QUALITY)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BROKEN_IMAGE) from exc
    return ImageResult(data=data, mime="image/jpeg", width=picture.width, height=picture.height, model=model)


# ───────── 生视频 ─────────


def start_video(
    cfg: MediaConfig,
    prompt: str,
    *,
    model: str,
    image: bytes | None = None,
    last_frame: bytes | None = None,
    seconds: int = 0,
    ratio: str = "",
    resolution: str = "",
) -> str:
    """提交一个视频生成任务，返回任务号。image 是首帧，last_frame 是尾帧。提交成功就开始计费。"""
    ark = ark_config(cfg)
    client.ensure_ready(ark, model, client.SERVICE_VIDEO)
    payload = build_video_payload(cfg, model, prompt, image=image, last_frame=last_frame, seconds=seconds, ratio=ratio, resolution=resolution)
    body = _request(ark, "POST", TASK_PATH, client.SERVICE_VIDEO, payload)
    task_id = str(body.get("id") or "")
    if not _TASK_ID_RE.match(task_id):
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_VIDEO))
    return task_id


def build_video_payload(
    cfg: MediaConfig,
    model: str,
    prompt: str,
    *,
    image: bytes | None = None,
    last_frame: bytes | None = None,
    seconds: int = 0,
    ratio: str = "",
    resolution: str = "",
) -> dict:
    description = " ".join(str(prompt or "").split())[:VIDEO_PROMPT_MAX_CHARS]
    if not description and not image:
        raise MediaFailed(MSG_EMPTY_PROMPT)
    ratio = (ratio or DEFAULT_RATIO).strip()
    if ratio not in VIDEO_RATIOS:
        raise MediaUnavailable(MSG_BAD_RATIO)
    level = (resolution or cfg.video_resolution or DEFAULT_RESOLUTION).strip().lower()
    if level not in VIDEO_RESOLUTIONS:
        raise MediaUnavailable(MSG_BAD_RESOLUTION)
    wanted = int(seconds) if seconds and int(seconds) > 0 else int(cfg.video_seconds or 0) or 5
    content: list[dict] = []
    if description:
        content.append({"type": "text", "text": description})
    if image:
        content.append({"type": "image_url", "image_url": {"url": frame_data_url(image, ratio)}, "role": "first_frame"})
        if last_frame:
            content.append({"type": "image_url", "image_url": {"url": frame_data_url(last_frame, ratio)}, "role": "last_frame"})
    return {
        "model": model,
        "content": content,
        # 首帧、首尾帧时比例跟着首帧走，只能写 adaptive；首帧已经裁成了所选比例
        "ratio": "adaptive" if image else ratio,
        "resolution": level,
        "duration": min(max(wanted, VIDEO_MIN_SECONDS), VIDEO_MAX_SECONDS),
        "generate_audio": True,
        "watermark": False,
    }


def frame_data_url(picture: bytes, ratio: str = "") -> str:
    """首帧、尾帧：摆正方向、去掉透明通道、按比例居中裁切、限制尺寸，转成 JPEG 的 data URL。"""
    try:
        frame = imaging.open_upright(picture)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BAD_FRAME) from exc
    frame = imaging.crop_to_ratio(frame, ratio)
    if min(frame.size) < REF_MIN_SIDE:
        raise MediaFailed(MSG_SMALL_FRAME)
    return _data_url(imaging.shrink(frame, FRAME_MAX_SIDE))


def poll_video(cfg: MediaConfig, task_id: str, *, model: str = "") -> VideoTask:
    """查一次任务进度：排队和生成中是 pending，成功是 done（带成片地址），其余是 failed。查询本身失败时抛 MediaUnavailable。"""
    ident = str(task_id or "").strip()
    if not _TASK_ID_RE.match(ident):
        return VideoTask(state="failed", error=MSG_BAD_TASK)
    ark = ark_config(cfg)
    client.ensure_ready(ark, model or cfg.video_model, client.SERVICE_VIDEO)
    body = _request(ark, "GET", f"{TASK_PATH}/{ident}", client.SERVICE_VIDEO)
    status = str(body.get("status") or "").lower()
    if status == "succeeded":
        content = body.get("content")
        url = content.get("video_url") if isinstance(content, dict) else None
        if not isinstance(url, str) or not url.strip():
            return VideoTask(state="failed", error=MSG_NO_RESULT)
        return VideoTask(state="done", url=url.strip())
    if status == "failed":
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        return VideoTask(state="failed", error=_rejection(_code(error)) or MSG_TASK_FAILED)
    if status == "cancelled":
        return VideoTask(state="failed", error=MSG_TASK_CANCELED)
    if status == "expired":
        return VideoTask(state="failed", error=MSG_TASK_EXPIRED)
    return VideoTask(state="pending")


def cancel_video(cfg: MediaConfig, task_id: str, *, model: str = "") -> bool:
    """取消排队中的任务。取消成功返回 True；已经开始生成（方舟不让取消）返回 False。"""
    ident = str(task_id or "").strip()
    if not _TASK_ID_RE.match(ident):
        return False
    ark = ark_config(cfg)
    client.ensure_ready(ark, model or cfg.video_model, client.SERVICE_VIDEO)
    reply = client.send(ark, "DELETE", f"{TASK_PATH}/{ident}", service=client.SERVICE_VIDEO)
    if 200 <= reply.status < 300:
        return True
    if reply.status in (400, 403, 409):
        return False
    raise _error(reply.status, _code(_error_body(reply.body)), _message(_error_body(reply.body)), client.SERVICE_VIDEO)


# ───────── 公共 ─────────


def ark_config(cfg: MediaConfig) -> MediaConfig:
    """换成方舟的地址和密钥，其余（超时、停用开关）沿用原配置。"""
    return replace(cfg, base_url=(cfg.ark_base_url or "").strip() or DEFAULT_BASE_URL, api_key=cfg.ark_api_key or "")


def _request(ark: MediaConfig, method: str, path: str, service: str, payload: dict | None = None) -> dict:
    reply = client.send(ark, method, path, service=service, payload=payload)
    if 200 <= reply.status < 300:
        # 查任务时失败的任务也是 200，error 字段由调用方按任务状态处理
        if isinstance(reply.body, dict):
            return reply.body
        raise MediaUnavailable(client.msg_bad_response(service))
    error = _error_body(reply.body)
    raise _error(reply.status, _code(error), _message(error), service)


def _error(status: int, code: str, message: str, service: str) -> MediaError:
    """把方舟的一次报错换成异常；文案写给商家看，不带上游原文。"""
    rejected = _rejection(code)
    if rejected:
        return MediaFailed(rejected)
    lowered = code.lower()
    if lowered in _BILLING_CODES:
        return MediaUnavailable(client.MSG_BILLING)
    if lowered in _NOT_OPEN_CODES:
        return MediaUnavailable(MSG_NOT_OPEN)
    if status in (401, 403):
        return MediaUnavailable(client.MSG_AUTH)
    if status == 429 or status >= 500:
        return MediaUnavailable(client.msg_unavailable(service), temporary=True)
    label = f"HTTP {status} {code}" if code else f"HTTP {status}"
    return MediaUnavailable(f"{service}返回错误（{label}），请检查型号和参数")


def _rejection(code: str) -> str:
    lowered = code.lower()
    if "privacyinformation" in lowered:
        return MSG_REAL_PERSON
    if "policyviolation" in lowered:
        return client.MSG_COPYRIGHT
    if "sensitivecontent" in lowered or "riskdetection" in lowered:
        return client.MSG_MODERATION
    return ""


def _error_body(body: object) -> dict:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return body["error"]
    return body if isinstance(body, dict) else {}


def _code(error: dict) -> str:
    return client.error_code(error)


def _message(error: dict) -> str:
    value = error.get("message") if isinstance(error, dict) else None
    return value if isinstance(value, str) else ""


def _data_url(frame) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(imaging.jpeg_bytes(frame, REF_QUALITY)).decode("ascii")
