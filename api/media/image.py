"""配图：调百炼的文生图（通义万相、千问图像）。

两种接口（官方文档核对于 2026-12-03）：
- 同步接口（wan2.6-t2i、wan2.7-image、qwen-image 系列等）：POST /services/aigc/multimodal-generation/generation，
  请求体 {model, input: {messages: [{role: user, content: [{text}]}]}, parameters: {size, n}}，
  一次请求直接返回 output.choices[].message.content[].image（图片地址）。
- 异步任务接口（wan2.5 及更早的万相型号，只支持异步）：POST /services/aigc/text2image/image-synthesis，
  请求头 X-DashScope-Async: enable，请求体 {model, input: {prompt}, parameters: {size, n}}，返回 output.task_id；
  再 GET /tasks/{task_id} 轮询，成功后在 output.results[].url 里。

生成工作台用的 generate_images（官方文档核对于 2026-12-04）：
- 张数 parameters.n 取 1–4，按成功生成的张数计费；同步接口一次返回多张时每张在 choices[].message.content[].image 里。
  https://help.aliyun.com/zh/model-studio/text-to-image-v2-api-reference
- 参考图生图（wan2.6-image 的图像编辑模式）：参考图和描述放在同一条消息里，
  content = [{text}, {image: URL 或 data:image/jpeg;base64,...}, ...]，最多 4 张，每张宽高在 240–8000 像素、不超过 10MB；
  不带 enable_interleave 时默认就是图像编辑模式。size 写「宽*高」时总像素在 768*768 到 2048*2048 之间。
  https://help.aliyun.com/zh/model-studio/wan-image-generation-api-reference
- 老的异步任务接口（wan2.5 及更早）不收参考图。
"""

from __future__ import annotations

import base64
import binascii
import re
import time

from . import ark, client, fake, imaging, kdai
from .config import normalize_size
from .types import ImageResult, MediaConfig, MediaFailed, MediaUnavailable

SYNC_PATH = "/services/aigc/multimodal-generation/generation"
TASK_CREATE_PATH = "/services/aigc/text2image/image-synthesis"
TASK_QUERY_PATH = "/tasks/"
ASYNC_HEADERS = {"X-DashScope-Async": "enable"}

IMAGE_MAX_BYTES = 30 * 1024 * 1024
PROMPT_MAX_CHARS = 2000
JPEG_QUALITY = 90
# 异步任务每隔几秒查一次，最多等这么久（老型号出一张图通常要一两分钟）
_POLL_SLEEP = 3.0
TASK_WAIT_SECONDS = 300.0

MSG_EMPTY_PROMPT = "配图的描述是空的，先写一句想要的画面"
MSG_BROKEN_IMAGE = "生成的图片打不开，请重试"
MSG_BAD_REF = "参考图打不开，换一张再试"
MSG_SMALL_REF = "参考图太小了，换一张清晰些的再试"
MSG_REF_UNSUPPORTED = "这个型号不支持参考图生图"

MAX_COUNT = 4
MAX_REFS = 4
REF_MIN_SIDE = 240
REF_MAX_SIDE = 2048
REF_QUALITY = 92

# 比例加清晰度档位对应的像素尺寸。1K 是文生图文档里各比例的推荐尺寸（总像素约 1280*1280）；
# 2K 用于参考图生图（总像素不超过 2048*2048），最长边 2048、比例取整
IMAGE_SIZES: dict[str, dict[str, str]] = {
    "1K": {"1:1": "1280*1280", "3:4": "1104*1472", "4:3": "1472*1104", "9:16": "960*1696", "16:9": "1696*960"},
    "2K": {"1:1": "2048*2048", "3:4": "1536*2048", "4:3": "2048*1536", "9:16": "1152*2048", "16:9": "2048*1152"},
}

# 只支持异步任务接口的老型号：wanx 开头的，以及 wan2.1 到 wan2.5
_TASK_ONLY_RE = re.compile(r"^(wanx|wan2\.[0-5]-)", re.IGNORECASE)
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_PENDING_STATES = ("PENDING", "RUNNING")


def generate_image(cfg: MediaConfig, prompt: str, *, size: str = "") -> ImageResult:
    """按描述画一张图，返回 JPEG 字节和宽高。size 不给就用配置里的 image_size。

    返回前用 Pillow 打开核对确实是图片，并统一转成 JPEG（质量 90）。
    """
    if cfg.fake:
        return fake.image(cfg, prompt, size)
    return generate_images(cfg, prompt, size=size)[0]


def generate_images(
    cfg: MediaConfig,
    prompt: str,
    *,
    model: str = "",
    size: str = "",
    n: int = 1,
    refs: tuple[bytes, ...] | list[bytes] = (),
) -> list[ImageResult]:
    """按描述画 n 张（1–4）图；refs 非空时是参考图生图。model 不给就用配置里的 image_model。

    服务商少给了几张（部分成功）时照实返回拿到的那几张，调用方按实际张数结算；一张都没有时抛异常。
    """
    count = min(max(int(n or 1), 1), MAX_COUNT)
    resolved = (model or cfg.image_model or "").strip()
    if kdai.is_kdai_model(resolved) and not cfg.fake:
        pictures = [kdai.ref_data_url(item) for item in list(refs)[: kdai.MAX_REFS]]
        return kdai.generate_images(cfg, prompt, model=resolved, size=size, n=count, refs=pictures)
    if ark.is_ark_model(resolved) and not cfg.fake:
        pictures = [ark.ref_data_url(item) for item in list(refs)[:MAX_REFS]]
        return ark.generate_images(cfg, prompt, model=resolved, size=size, n=count, refs=pictures)
    pictures = [_ref_data_url(item) for item in list(refs)[:MAX_REFS]]
    if cfg.fake:
        return fake.images(cfg, prompt, size, count, list(refs)[:MAX_REFS], model=model)
    model = resolved
    client.ensure_ready(cfg, model, client.SERVICE_IMAGE)
    description = " ".join(str(prompt or "").split())[:PROMPT_MAX_CHARS]
    if not description:
        raise MediaFailed(MSG_EMPTY_PROMPT)
    wanted = normalize_size(size) or normalize_size(cfg.image_size)
    if uses_task_protocol(model):
        if pictures:
            raise MediaUnavailable(MSG_REF_UNSUPPORTED)
        sources = _generate_by_task(cfg, model, description, wanted, count)
    else:
        sources = _generate_sync(cfg, model, description, wanted, count, pictures)
    results: list[ImageResult] = []
    first_error: Exception | None = None
    for source in sources[:count]:
        try:
            results.append(_to_result(_fetch(cfg, source), model))
        except (MediaFailed, MediaUnavailable) as exc:
            first_error = first_error or exc
    if not results:
        raise first_error or MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))
    return results


def size_for(ratio: str, resolution: str, model: str = "") -> str:
    """比例和清晰度档位对应的尺寸；不认识时返回空字符串。百炼是 1K / 2K 的「宽*高」，火山方舟和聚合站是 1K / 1.5K / 2K 的「宽x高」。"""
    if kdai.is_kdai_model(model):
        return kdai.size_for(ratio, resolution)
    if ark.is_ark_model(model):
        return ark.size_for(ratio, resolution)
    return IMAGE_SIZES.get(str(resolution or "").strip().upper(), {}).get(str(ratio or "").strip(), "")


def _ref_data_url(picture: bytes) -> str:
    """参考图整理成服务商收的格式：摆正方向、去掉透明通道、最长边缩到 2048 以内，转成 JPEG 的 data URL。"""
    try:
        frame = imaging.open_upright(picture)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BAD_REF) from exc
    if min(frame.size) < REF_MIN_SIDE:
        raise MediaFailed(MSG_SMALL_REF)
    frame = imaging.shrink(frame, REF_MAX_SIDE)
    return "data:image/jpeg;base64," + base64.b64encode(imaging.jpeg_bytes(frame, REF_QUALITY)).decode("ascii")


def uses_task_protocol(model: str) -> bool:
    """这个型号是不是只能走异步任务接口（wan2.5 及更早的万相型号）。"""
    return bool(_TASK_ONLY_RE.match((model or "").strip()))


def smallest_size(model: str) -> str:
    """连通性测试用的最小尺寸；不认识的型号返回空字符串（用配置里的尺寸）。各型号的下限来自官方文档。"""
    lowered = (model or "").strip().lower()
    if kdai.is_kdai_model(lowered):
        # 按型号说明落到它收的最接近的一档
        return "1024x1024"
    if ark.is_ark_model(lowered):
        return "1K"
    if re.match(r"^wan2\.[56]-", lowered):
        # 总像素不能低于 1280*1280
        return "1280*1280"
    if lowered.startswith("wan2.7-image"):
        return "768*768"
    if lowered.startswith("qwen-image") or re.match(r"^(wanx2\.[01]|wan2\.[12])-", lowered):
        return "512*512"
    return ""


def _parameters(wanted: str, count: int = 1) -> dict:
    # n 一定要写：万相默认一次出 4 张，按张计费
    parameters: dict = {"n": count}
    if wanted:
        parameters["size"] = wanted
    return parameters


def _generate_sync(cfg: MediaConfig, model: str, description: str, wanted: str, count: int = 1, pictures: list[str] | None = None) -> list[str]:
    """同步接口：一次请求拿到图片地址。pictures 是参考图（data URL），跟描述放在同一条消息里。"""
    content: list[dict] = [{"text": description}]
    content.extend({"image": picture} for picture in pictures or ())
    payload = {
        "model": model,
        "input": {"messages": [{"role": "user", "content": content}]},
        "parameters": _parameters(wanted, count),
    }
    reply = client.send(cfg, "POST", SYNC_PATH, service=client.SERVICE_IMAGE, payload=payload)
    if reply.status == 403 and "synchronous" in reply.upstream_message.lower() and not pictures:
        # 上游明确说这个型号不支持同步调用：改走异步任务接口
        return _generate_by_task(cfg, model, description, wanted, count)
    body = client.check(reply, client.SERVICE_IMAGE)
    sources = _images_from_choices(body.get("output"))
    if not sources:
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))
    return sources


def _generate_by_task(cfg: MediaConfig, model: str, description: str, wanted: str, count: int = 1) -> list[str]:
    """异步任务接口：先创建任务，再轮询到出结果为止。"""
    payload = {"model": model, "input": {"prompt": description}, "parameters": _parameters(wanted, count)}
    created = client.request_json(
        cfg, "POST", TASK_CREATE_PATH, service=client.SERVICE_IMAGE, payload=payload, headers=ASYNC_HEADERS
    )
    output = created.get("output")
    task_id = str(output.get("task_id") or "") if isinstance(output, dict) else ""
    if not _TASK_ID_RE.match(task_id):
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))
    deadline = time.monotonic() + max(TASK_WAIT_SECONDS, float(cfg.timeout or 0))
    while True:
        body = client.request_json(cfg, "GET", TASK_QUERY_PATH + task_id, service=client.SERVICE_IMAGE)
        output = body.get("output")
        output = output if isinstance(output, dict) else {}
        status = str(output.get("task_status") or "").upper()
        if status == "SUCCEEDED":
            return _image_from_task(output)
        if status and status not in _PENDING_STATES:
            # FAILED、CANCELED、UNKNOWN：任务不会再有结果了
            raise client.task_error(client.error_code(output), _text(output.get("message")), client.SERVICE_IMAGE)
        if time.monotonic() >= deadline:
            raise MediaUnavailable(client.msg_unavailable(client.SERVICE_IMAGE), temporary=True)
        time.sleep(_POLL_SLEEP)


def _image_from_task(output: dict) -> list[str]:
    """从任务结果里取图片地址。老接口放在 results[].url；单张失败时那一项里是错误码，其余成功的照样用。"""
    results = output.get("results")
    if isinstance(results, list):
        urls = [item["url"].strip() for item in results if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].strip()]
        if urls:
            return urls
        for item in results:
            if isinstance(item, dict) and item.get("code"):
                raise client.task_error(client.error_code(item), _text(item.get("message")), client.SERVICE_IMAGE)
    sources = _images_from_choices(output)
    if not sources:
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_IMAGE))
    return sources


def _images_from_choices(output: object) -> list[str]:
    """从 output.choices[].message.content[] 里找出全部图片地址；一张都没有时返回空列表。"""
    choices = output.get("choices") if isinstance(output, dict) else None
    if not isinstance(choices, list):
        return []
    found: list[str] = []
    for choice in choices:
        message = choice.get("message") if isinstance(choice, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("image"), str) and item["image"].strip():
                found.append(item["image"].strip())
    return found


def _fetch(cfg: MediaConfig, source: str) -> bytes:
    """取回图片字节。正常是一个地址；万一直接给了 data: 开头的 Base64，就地解码。"""
    if source.startswith("data:"):
        _, _, encoded = source.partition(",")
        try:
            raw = base64.b64decode(encoded, validate=False)
        except (binascii.Error, ValueError) as exc:
            raise MediaFailed(MSG_BROKEN_IMAGE) from exc
        if not raw or len(raw) > IMAGE_MAX_BYTES:
            raise MediaFailed(MSG_BROKEN_IMAGE)
        return raw
    return client.download(source, max_bytes=IMAGE_MAX_BYTES, timeout=cfg.timeout)


def _to_result(raw: bytes, model: str) -> ImageResult:
    """核对取回来的确实是图片，摆正方向、去掉透明通道后转成 JPEG。"""
    try:
        picture = imaging.open_upright(raw)
        data = imaging.jpeg_bytes(picture, JPEG_QUALITY)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BROKEN_IMAGE) from exc
    return ImageResult(data=data, mime="image/jpeg", width=picture.width, height=picture.height, model=model)


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""
