"""聚合站 kdaiapi：一把密钥调多家的生图、生视频模型（Seedream、Nano Banana、GPT Image、万相、Seedance、可灵等）。

服务商型号带斜杠（`厂商/型号/任务`，例如 bytedance/seedream-v5.5/text-to-image）时，image.py、video.py 把调用转到这里；
地址和密钥用配置里的 kdai_base_url、kdai_api_key，和百炼的那一份互不影响。

接口（官方文档核对于 2026-12-10，https://kdaiapi.com/reference）：
- 生图（全部异步）：POST /v1/images/generations/async，请求体 {model, prompt, ...}，返回 {code: success, data: {task_id}}；
  GET /v1/images/generations/async/{task_id}，data.status 取 NOT_START / SUBMITTED / QUEUED / IN_PROGRESS / SUCCESS / FAILURE，
  成功后图片地址在 data.outputs[]（约 24 小时内有效），失败原因在 data.fail_reason。报错是 {code, message, data: null}。
- 生视频：POST /v1/video/generations，返回 {id, status}；GET /v1/video/generations/{id}，status 取 queued / processing /
  completed / failed / cancelled，成片在 outputs[0].url，失败时 error: {code, message}。报错是 {error: {type, code, message, param}}。
  没有取消任务的接口。
- 每个型号的参数名和取值都不一样（size 是固定几档还是随便写、有没有 aspect_ratio、清晰度写 720p 还是 1080P、时长范围），
  聚合站在 GET /api/models/{型号} 给出机器可读的说明。这里先读说明，再按说明把比例、清晰度、时长落到这个型号收的值上，
  说明里没有的参数一律不传。说明在进程里缓存一小时。
- 参考图生图是另一个型号：文生图型号以 /text-to-image 结尾时，带参考图就换成同名的 /edit，反过来也一样。
"""

from __future__ import annotations

import base64
import math
import re
import time
from dataclasses import replace

from . import client, imaging
from .config import parse_size
from .types import ImageResult, MediaConfig, MediaError, MediaFailed, MediaUnavailable, VideoTask

DEFAULT_BASE_URL = "https://kdaiapi.com"
IMAGE_PATH = "/v1/images/generations/async"
VIDEO_PATH = "/v1/video/generations"
SCHEMA_PATH = "/api/models/"

IMAGE_MAX_BYTES = 30 * 1024 * 1024
PROMPT_MAX_CHARS = 2000
VIDEO_PROMPT_MAX_CHARS = 1500
MAX_REFS = 10
JPEG_QUALITY = 90
REF_QUALITY = 92
REF_MIN_SIDE = 240
REF_MAX_SIDE = 2048
FRAME_MAX_SIDE = 2048

# 尺寸随便写的型号：两边都落在这个范围里、取 16 的倍数（千问要求每边 512–2048，GPT Image 要求 16 的倍数）
FREE_MIN_SIDE = 512
FREE_MAX_SIDE = 2048

DEFAULT_RATIO = "9:16"
DEFAULT_RESOLUTION = "720p"
DEFAULT_SECONDS = 5

# 生图任务每隔几秒查一次，最多等这么久
_POLL_SLEEP = 3.0
TASK_WAIT_SECONDS = 300.0
SCHEMA_TTL = 3600.0

MSG_EMPTY_PROMPT = "描述是空的，先写一句想要的画面"
MSG_BROKEN_IMAGE = "生成的图片打不开，请重试"
MSG_BAD_REF = "参考图打不开，换一张再试"
MSG_SMALL_REF = "参考图太小了，换一张清晰些的再试"
MSG_REF_UNSUPPORTED = "这个型号不支持参考图生图"
MSG_BAD_FRAME = "这张图片打不开，换一张再试"
MSG_SMALL_FRAME = "这张图片太小了，换一张清晰些的再试"
MSG_NO_MODEL = "聚合站没有这个型号，请检查型号名"
MSG_NO_I2V = "这个型号不支持用图片生成视频"
MSG_NEED_IMAGE = "这个型号要先给一张图片才能生成视频"
MSG_NO_LAST_FRAME = "这个型号不支持首尾帧"
MSG_BAD_TASK = "视频生成任务号不正确，请重新生成"
MSG_TASK_FAILED = "这段视频没有生成成功，请稍后重试或换个描述"
MSG_IMAGE_FAILED = "这张图没有生成成功，请稍后重试或换个描述"
MSG_TASK_CANCELED = "视频生成任务被取消了，请重新生成"
MSG_TASK_GONE = "视频生成任务不存在或已经过期，请重新生成"
MSG_NO_RESULT = "视频生成完了，但没有拿到成片，请重新生成"

_T2I_SUFFIX = "/text-to-image"
_EDIT_SUFFIX = "/edit"
_I2V_SUFFIX = "/image-to-video"
_REF2V_SUFFIX = "/reference-to-video"
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9_.\-]+(/[A-Za-z0-9_.\-]+)+$")
_IMAGE_PENDING = ("NOT_START", "SUBMITTED", "QUEUED", "IN_PROGRESS", "")
_VIDEO_PENDING = ("queued", "processing", "")
# 上游报错原文只用来判断是哪一类，不会出现在文案里
_MODERATION_HINTS = ("moderation", "sensitive", "inappropriate", "safety", "nsfw", "content policy", "审核", "违规", "敏感")
_COPYRIGHT_HINTS = ("copyright", "infringement", "版权")
_PERSON_HINTS = ("real person", "privacy", "真人")
_BILLING_HINTS = ("insufficient", "balance", "quota", "credit", "余额", "欠费", "额度")
_RES_NUM_RE = re.compile(r"(\d+)")

_SCHEMAS: dict[str, tuple[float, dict]] = {}


def is_kdai_model(model: str) -> bool:
    """这个服务商型号是不是聚合站的：聚合站的型号名都是「厂商/型号/任务」，带斜杠。"""
    return "/" in (model or "").strip()


def kdai_config(cfg: MediaConfig) -> MediaConfig:
    """换成聚合站的地址和密钥，其余（超时、停用开关）沿用原配置。"""
    return replace(cfg, base_url=(cfg.kdai_base_url or "").strip() or DEFAULT_BASE_URL, api_key=cfg.kdai_api_key or "")


IMAGE_SIZES: dict[str, dict[str, str]] = {
    "1K": {"1:1": "1024x1024", "3:4": "864x1152", "4:3": "1152x864", "9:16": "800x1424", "16:9": "1424x800"},
    "1.5K": {"1:1": "1536x1536", "3:4": "1344x1792", "4:3": "1792x1344", "9:16": "1152x2048", "16:9": "2048x1152"},
    "2K": {"1:1": "2048x2048", "3:4": "1776x2368", "4:3": "2368x1776", "9:16": "1584x2816", "16:9": "2816x1584"},
}


def size_for(ratio: str, resolution: str) -> str:
    """比例和清晰度档位对应的「宽x高」。真正发出去之前还会按型号的说明落到它收的那几档上。"""
    return IMAGE_SIZES.get(str(resolution or "").strip().upper(), {}).get(str(ratio or "").strip(), "")


def image_model_for(model: str, with_refs: bool) -> str:
    """带参考图用 /edit，不带用 /text-to-image；型号名不是这两种结尾的原样返回。"""
    name = (model or "").strip()
    if with_refs and name.endswith(_T2I_SUFFIX):
        return name[: -len(_T2I_SUFFIX)] + _EDIT_SUFFIX
    if not with_refs and name.endswith(_EDIT_SUFFIX):
        return name[: -len(_EDIT_SUFFIX)] + _T2I_SUFFIX
    return name


def video_model_for(model: str, with_image: bool) -> str:
    """/reference-to-video 带首帧图时切到同族 /image-to-video，不带首帧图时原样走 /reference-to-video（文生视频）。"""
    name = (model or "").strip()
    if with_image and name.endswith(_REF2V_SUFFIX):
        return name[: -len(_REF2V_SUFFIX)] + _I2V_SUFFIX
    return name


# ───────── 型号说明 ─────────


def model_params(cfg: MediaConfig, model: str, service: str) -> dict:
    """读型号说明里的 parameters（参数名 → 说明）。型号不存在抛 MediaUnavailable；读不到时按网络故障处理。"""
    name = (model or "").strip()
    if not _MODEL_RE.match(name):
        raise MediaUnavailable(MSG_NO_MODEL)
    kd = kdai_config(cfg)
    cache_key = kd.base_url.rstrip("/") + "|" + name
    cached = _SCHEMAS.get(cache_key)
    now = time.monotonic()
    if cached and now - cached[0] < SCHEMA_TTL:
        return cached[1]
    reply = client.send(kd, "GET", SCHEMA_PATH + name, service=service)
    if reply.status == 404:
        raise MediaUnavailable(MSG_NO_MODEL)
    if not (200 <= reply.status < 300) or not isinstance(reply.body, dict):
        raise MediaUnavailable(client.msg_unavailable(service), temporary=True)
    params = reply.body.get("parameters")
    params = params if isinstance(params, dict) else {}
    _SCHEMAS[cache_key] = (now, params)
    return params


def _enum(params: dict, name: str) -> list:
    spec = params.get(name)
    values = spec.get("enum") if isinstance(spec, dict) else None
    return list(values) if isinstance(values, list) else []


def _ratio_value(text: str) -> float | None:
    parts = str(text or "").split(":")
    if len(parts) != 2:
        return None
    try:
        width, height = float(parts[0]), float(parts[1])
    except ValueError:
        return None
    return width / height if width > 0 and height > 0 else None


def nearest_ratio(wanted: str, choices: list) -> str:
    """在型号收的比例里挑和 wanted 最接近的（adaptive、auto 这类不算比例）；一个能比的都没有时返回空字符串。"""
    target = _ratio_value(wanted)
    candidates = [(str(item), _ratio_value(str(item))) for item in choices]
    candidates = [(text, value) for text, value in candidates if value]
    if not candidates:
        return ""
    if target is None:
        return candidates[0][0]
    return min(candidates, key=lambda pair: abs(math.log(pair[1] / target)))[0]


def nearest_size(width: int, height: int, choices: list) -> str:
    """在固定几档「宽x高」里挑：先比例最接近，再像素量最接近。"""
    target_ratio = width / height
    target_pixels = width * height
    best = ""
    best_key: tuple[float, float] | None = None
    for item in choices:
        parsed = parse_size(item)
        if parsed is None:
            continue
        w, h = parsed
        key = (round(abs(math.log((w / h) / target_ratio)), 3), abs(math.log((w * h) / target_pixels)))
        if best_key is None or key < best_key:
            best, best_key = str(item), key
    return best


def free_size(width: int, height: int) -> str:
    """尺寸随便写的型号：按比例缩放到两边都在 512–2048 之间，取 16 的倍数。"""
    scale = min(1.0, FREE_MAX_SIDE / max(width, height))
    scale = max(scale, FREE_MIN_SIDE / min(width, height))
    w = min(FREE_MAX_SIDE, max(FREE_MIN_SIDE, round(width * scale / 16) * 16))
    h = min(FREE_MAX_SIDE, max(FREE_MIN_SIDE, round(height * scale / 16) * 16))
    return f"{w}x{h}"


def _resolution_number(text: str) -> int:
    matched = _RES_NUM_RE.search(str(text or ""))
    if not matched:
        return 0
    value = int(matched.group(1))
    # 1k / 2k / 4k 写法按长边换成像素数
    return value * 1024 if value < 10 else value


def nearest_resolution(wanted: str, choices: list) -> str:
    """清晰度：大小写不同的同一档直接用；没有这一档时挑数字最接近的，带超分（-sr、-esr）的放在后面考虑。"""
    lowered = str(wanted or "").strip().lower()
    texts = [str(item) for item in choices]
    for text in texts:
        if text.lower() == lowered:
            return text
    target = _resolution_number(lowered)
    plain = [text for text in texts if re.fullmatch(r"\d+[pk]?", text.strip().lower())] or texts
    if not plain:
        return ""
    return min(plain, key=lambda text: abs(_resolution_number(text) - target))


def clamp_seconds(seconds: int, spec: dict) -> int:
    values = spec.get("enum") if isinstance(spec, dict) else None
    if isinstance(values, list):
        numbers = [int(item) for item in values if isinstance(item, int) and not isinstance(item, bool) and item > 0]
        if numbers:
            return min(numbers, key=lambda item: abs(item - seconds))
    low = spec.get("minimum") if isinstance(spec, dict) else None
    high = spec.get("maximum") if isinstance(spec, dict) else None
    if isinstance(low, (int, float)):
        seconds = max(seconds, int(low))
    if isinstance(high, (int, float)):
        seconds = min(seconds, int(high))
    return seconds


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
    """按描述画 n 张图。refs 是参考图的 data URL。型号收 n 时一个任务出齐，不收时一张一个任务。

    已经拿到几张后后面的失败了，照实返回拿到的那几张；一张都没有时抛第一次的异常。
    """
    kd = kdai_config(cfg)
    pictures = list(refs or [])
    name = image_model_for(model, bool(pictures))
    client.ensure_ready(kd, name, client.SERVICE_IMAGE)
    description = " ".join(str(prompt or "").split())[:PROMPT_MAX_CHARS]
    if not description:
        raise MediaFailed(MSG_EMPTY_PROMPT)
    params = model_params(cfg, name, client.SERVICE_IMAGE)
    count = max(1, int(n or 1))
    payload = build_image_payload(params, name, description, size or cfg.image_size, pictures)
    batches: list[int] = []
    n_spec = params.get("n")
    if isinstance(n_spec, dict):
        most = int(n_spec.get("maximum") or 1)
        while count > 0:
            batches.append(min(count, max(1, most)))
            count -= batches[-1]
    else:
        batches = [1] * count
    task_ids: list[str] = []
    first_error: MediaError | None = None
    for batch in batches:
        body = dict(payload)
        if isinstance(n_spec, dict):
            body["n"] = batch
        try:
            task_ids.append(_create_image_task(kd, body))
        except MediaError as exc:
            first_error = exc
            break
    results: list[ImageResult] = []
    for task_id in task_ids:
        try:
            for source in _wait_image_task(kd, task_id, cfg.timeout):
                results.append(_to_result(_fetch(cfg, source), name))
        except MediaError as exc:
            first_error = first_error or exc
    if not results:
        raise first_error or MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))
    return results


def build_image_payload(params: dict, model: str, description: str, wanted: str, pictures: list[str]) -> dict:
    """按型号说明拼请求体：参考图放 images（数组）或 image（单张），尺寸落到 size、aspect_ratio、resolution 里它收的那几项。"""
    payload: dict = {"model": model, "prompt": description}
    if pictures:
        spec = params.get("images")
        if isinstance(spec, dict):
            most = int(spec.get("max_items") or MAX_REFS)
            payload["images"] = pictures[: max(1, min(most, MAX_REFS))]
        elif isinstance(params.get("image"), dict):
            payload["image"] = pictures[0]
        else:
            raise MediaUnavailable(MSG_REF_UNSUPPORTED)
    parsed = parse_size(wanted)
    if parsed is None:
        tier = str(wanted or "").strip().upper()
        parsed = parse_size(size_for("3:4", tier) or size_for("3:4", "2K"))
    width, height = parsed
    if isinstance(params.get("size"), dict):
        choices = _enum(params, "size")
        picked = nearest_size(width, height, choices) if choices else free_size(width, height)
        if picked:
            payload["size"] = picked
    if isinstance(params.get("aspect_ratio"), dict):
        ratio = nearest_ratio(f"{width}:{height}", _enum(params, "aspect_ratio"))
        if ratio:
            payload["aspect_ratio"] = ratio
    if isinstance(params.get("resolution"), dict):
        choices = _enum(params, "resolution")
        longest = max(width, height)
        tier = "1k" if longest <= 1280 else "2k" if longest <= 2560 else "4k"
        picked = nearest_resolution(tier, choices) if choices else ""
        if picked:
            payload["resolution"] = picked
    if "jpeg" in _enum(params, "output_format"):
        payload["output_format"] = "jpeg"
    return payload


def _create_image_task(kd: MediaConfig, payload: dict) -> str:
    body = _request(kd, "POST", IMAGE_PATH, client.SERVICE_IMAGE, payload)
    data = body.get("data")
    task_id = str(data.get("task_id") or "") if isinstance(data, dict) else ""
    if not _TASK_ID_RE.match(task_id):
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))
    return task_id


def _wait_image_task(kd: MediaConfig, task_id: str, timeout: float) -> list[str]:
    deadline = time.monotonic() + max(TASK_WAIT_SECONDS, float(timeout or 0))
    while True:
        body = _request(kd, "GET", f"{IMAGE_PATH}/{task_id}", client.SERVICE_IMAGE)
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        status = str(data.get("status") or "").upper()
        if status == "SUCCESS":
            outputs = data.get("outputs")
            urls = [item.strip() for item in outputs if isinstance(item, str) and item.strip()] if isinstance(outputs, list) else []
            if not urls:
                raise MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))
            return urls
        if status not in _IMAGE_PENDING:
            reason = _text(data.get("fail_reason"))
            raise MediaFailed(_rejection("", reason) or MSG_IMAGE_FAILED)
        if time.monotonic() >= deadline:
            raise MediaUnavailable(client.msg_unavailable(client.SERVICE_IMAGE), temporary=True)
        time.sleep(_POLL_SLEEP)


def _fetch(cfg: MediaConfig, source: str) -> bytes:
    return client.download(source, max_bytes=IMAGE_MAX_BYTES, timeout=cfg.timeout)


def ref_data_url(picture: bytes) -> str:
    """参考图整理成聚合站收的格式：摆正方向、去掉透明通道、最长边缩到 2048 以内，转成 JPEG 的 data URL。"""
    try:
        frame = imaging.open_upright(picture)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BAD_REF) from exc
    if min(frame.size) < REF_MIN_SIDE:
        raise MediaFailed(MSG_SMALL_REF)
    return _data_url(imaging.shrink(frame, REF_MAX_SIDE))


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
    kd = kdai_config(cfg)
    name = video_model_for(model, image is not None)
    client.ensure_ready(kd, name, client.SERVICE_VIDEO)
    params = model_params(cfg, name, client.SERVICE_VIDEO)
    payload = build_video_payload(
        cfg, params, name, prompt, image=image, last_frame=last_frame, seconds=seconds, ratio=ratio, resolution=resolution
    )
    body = _request(kd, "POST", VIDEO_PATH, client.SERVICE_VIDEO, payload)
    task_id = str(body.get("id") or "")
    if not _TASK_ID_RE.match(task_id):
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_VIDEO))
    return task_id


def build_video_payload(
    cfg: MediaConfig,
    params: dict,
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
    image_spec = params.get("image")
    if image and not isinstance(image_spec, dict):
        raise MediaUnavailable(MSG_NO_I2V)
    if not image and isinstance(image_spec, dict) and image_spec.get("required"):
        raise MediaUnavailable(MSG_NEED_IMAGE)
    if last_frame and not isinstance(params.get("end_image"), dict):
        raise MediaUnavailable(MSG_NO_LAST_FRAME)
    wanted_ratio = (ratio or DEFAULT_RATIO).strip()
    payload: dict = {"model": model}
    if description:
        payload["prompt"] = description
    if image:
        # 成片比例跟着首帧走：先把图裁成所选比例
        payload["image"] = frame_data_url(image, wanted_ratio)
        if last_frame:
            payload["end_image"] = frame_data_url(last_frame, wanted_ratio)
    if isinstance(params.get("aspect_ratio"), dict):
        choices = [str(item) for item in _enum(params, "aspect_ratio")]
        if image and "adaptive" in choices:
            payload["aspect_ratio"] = "adaptive"
        elif choices:
            picked = nearest_ratio(wanted_ratio, choices)
            if picked:
                payload["aspect_ratio"] = picked
        else:
            payload["aspect_ratio"] = wanted_ratio
    level = (resolution or cfg.video_resolution or DEFAULT_RESOLUTION).strip()
    if isinstance(params.get("resolution"), dict):
        choices = _enum(params, "resolution")
        picked = nearest_resolution(level, choices) if choices else level.lower()
        if picked:
            payload["resolution"] = picked
    wanted = int(seconds) if seconds and int(seconds) > 0 else int(cfg.video_seconds or 0) or DEFAULT_SECONDS
    duration_spec = params.get("duration")
    if isinstance(duration_spec, dict):
        payload["duration"] = clamp_seconds(wanted, duration_spec)
    return payload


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
    kd = kdai_config(cfg)
    client.ensure_ready(kd, model or cfg.video_model, client.SERVICE_VIDEO)
    reply = client.send(kd, "GET", f"{VIDEO_PATH}/{ident}", service=client.SERVICE_VIDEO)
    if reply.status == 404:
        return VideoTask(state="failed", error=MSG_TASK_GONE)
    body = _checked(reply, client.SERVICE_VIDEO)
    status = str(body.get("status") or "").lower()
    if status == "completed":
        url = _video_url(body)
        if not url:
            return VideoTask(state="failed", error=MSG_NO_RESULT)
        return VideoTask(state="done", url=url)
    if status == "failed":
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        return VideoTask(state="failed", error=_rejection(_code(error), _message(error)) or MSG_TASK_FAILED)
    if status == "cancelled":
        return VideoTask(state="failed", error=MSG_TASK_CANCELED)
    return VideoTask(state="pending")


def cancel_video(cfg: MediaConfig, task_id: str, *, model: str = "") -> bool:
    """聚合站没有取消任务的接口：一律返回 False（任务照常跑完，调用方按不能取消处理）。"""
    return False


def _video_url(body: dict) -> str:
    outputs = body.get("outputs")
    if isinstance(outputs, list):
        for item in outputs:
            if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].strip():
                return item["url"].strip()
    return ""


# ───────── 公共 ─────────


def _request(kd: MediaConfig, method: str, path: str, service: str, payload: dict | None = None) -> dict:
    return _checked(client.send(kd, method, path, service=service, payload=payload), service)


def _checked(reply: client.Reply, service: str) -> dict:
    if 200 <= reply.status < 300 and isinstance(reply.body, dict):
        code = reply.body.get("code")
        # 生图接口成功时 code 是 success；200 却带别的 code 按报错处理
        if isinstance(code, str) and code and code != "success":
            raise _error(400, _code(reply.body), _message(reply.body), service)
        return reply.body
    if 200 <= reply.status < 300:
        raise MediaUnavailable(client.msg_bad_response(service))
    error = _error_body(reply.body)
    raise _error(reply.status, _code(error), _message(error), service, param=_text(error.get("param")))


def _error(status: int, code: str, message: str, service: str, *, param: str = "") -> MediaError:
    """把聚合站的一次报错换成异常；文案写给商家看，不带上游原文。"""
    rejected = _rejection(code, message)
    if rejected:
        return MediaFailed(rejected)
    text = f"{code} {message}".lower()
    if status == 402 or any(hint in text for hint in _BILLING_HINTS):
        return MediaUnavailable(client.MSG_BILLING)
    if status in (401, 403):
        return MediaUnavailable(client.MSG_AUTH)
    if status == 429 or status >= 500:
        return MediaUnavailable(client.msg_unavailable(service), temporary=True)
    detail = " ".join(part for part in (code, re.sub(r"[^A-Za-z0-9_.\-]", "", param)[:40]) if part)
    label = f"HTTP {status} {detail}" if detail else f"HTTP {status}"
    return MediaUnavailable(f"{service}返回错误（{label}），请检查型号和参数")


def _rejection(code: str, message: str) -> str:
    text = f"{code} {message}".lower()
    if any(hint in text for hint in _PERSON_HINTS):
        return "参考图里可能有真人，换一张不含真人的图片再试"
    if any(hint in text for hint in _COPYRIGHT_HINTS):
        return client.MSG_COPYRIGHT
    if any(hint in text for hint in _MODERATION_HINTS):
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


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _data_url(frame) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(imaging.jpeg_bytes(frame, REF_QUALITY)).decode("ascii")
