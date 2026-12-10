"""文生视频、图生视频：调百炼的视频生成（通义万相），异步任务。

接口（官方文档核对于 2026-12-03）：
- 创建任务：POST /services/aigc/video-generation/video-synthesis，请求头 X-DashScope-Async: enable，返回 output.task_id。
  请求体随型号的代数不同：
  - wan2.7、wan3.0 等新型号：input.prompt，图生视频另加 input.media=[{type: first_frame, url}]；
    parameters.resolution（720P 这类档位），文生视频加 parameters.ratio，parameters.duration。
  - wan2.6 及更早（含 wanx2.1）：文生视频用 parameters.size（宽*高）；图生视频用 input.img_url 加 parameters.resolution。
  图片都用 data:image/jpeg;base64,... 的方式内联传。
- 查询任务：GET /tasks/{task_id}，output.task_status 取值 PENDING / RUNNING / SUCCEEDED / FAILED / CANCELED / UNKNOWN，
  成功后成片地址在 output.video_url（24 小时内有效）。

生成工作台加的参数（官方文档核对于 2026-12-04）：
- wan2.7 文生视频：parameters.ratio 取 16:9 / 9:16 / 1:1 / 4:3 / 3:4，resolution 取 720P / 1080P，duration 取 2–15 秒。
  https://help.aliyun.com/zh/model-studio/text-to-video-api-reference
- wan2.7 图生视频：input.media 里 first_frame 加 last_frame 就是首尾帧；成片宽高比跟着首帧走，没有 ratio 参数，
  所以要指定比例时先把首帧（和尾帧）居中裁成那个比例再传。
  https://help.aliyun.com/zh/model-studio/image-to-video-general-api-reference
- 取消任务：POST /tasks/{task_id}/cancel，只有还在排队（PENDING）的任务能取消，其余状态回 400 UnsupportedOperation。
  https://help.aliyun.com/zh/model-studio/manage-asynchronous-tasks
"""

from __future__ import annotations

import base64
import re

from . import ark, client, fake, imaging, kdai
from .types import MediaConfig, MediaFailed, MediaUnavailable, VideoTask

CREATE_PATH = "/services/aigc/video-generation/video-synthesis"
TASK_QUERY_PATH = "/tasks/"
ASYNC_HEADERS = {"X-DashScope-Async": "enable"}

PROMPT_MAX_CHARS = 1500
# 成片是竖屏短视频
RATIO = "9:16"
PORTRAIT_SIZES = {"480P": "480*832", "720P": "720*1280", "1080P": "1080*1920"}
DEFAULT_RESOLUTION = "720P"
# 首帧图片：最长边缩到这个尺寸以内再传；任一边小于下限的服务商不收
FRAME_MAX_SIDE = 2048
FRAME_MIN_SIDE = 240
FRAME_QUALITY = 92

MSG_EMPTY_PROMPT = "视频的画面描述是空的，先写一句想要的画面"
MSG_BAD_FRAME = "这张图片打不开，换一张再试"
MSG_SMALL_FRAME = "这张图片太小了，换一张清晰些的再试"
MSG_BAD_RESOLUTION = "视频分辨率只能填 480P、720P 或 1080P"
MSG_BAD_TASK = "视频生成任务号不正确，请重新生成"
MSG_TASK_FAILED = "这段视频没有生成成功，请稍后重试或换个描述"
MSG_TASK_CANCELED = "视频生成任务被取消了，请重新生成"
MSG_TASK_GONE = "视频生成任务不存在或已经过期，请重新生成"
MSG_NO_RESULT = "视频生成完了，但没有拿到成片，请重新生成"
MSG_NO_LAST_FRAME = "这个型号不支持首尾帧"
MSG_BAD_RATIO = "这个型号不支持这个画面比例"

CANCEL_SUFFIX = "/cancel"

# wan2.6 及更早的型号用老的请求格式
_LEGACY_RE = re.compile(r"^(wanx|wan2\.[0-6]-)", re.IGNORECASE)
# 这些型号的时长固定（5 秒），不接受 duration 参数
_FIXED_DURATION_RE = re.compile(r"^(wanx2\.1|wan2\.1|wan2\.2)-", re.IGNORECASE)
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}$")
_PENDING_STATES = ("PENDING", "RUNNING")


def start_video(
    cfg: MediaConfig,
    prompt: str,
    *,
    image: bytes | None = None,
    seconds: int = 0,
    model: str = "",
    ratio: str = "",
    resolution: str = "",
    last_frame: bytes | None = None,
) -> str:
    """提交一个视频生成任务，返回服务商的任务号。

    image 非空时走图生视频型号（video_i2v_model），图片作为首帧；last_frame 是尾帧（首尾帧，只有 wan2.7 起的新型号支持）。
    seconds 不给就用配置里的 video_seconds；model、ratio、resolution 不给就用配置里的型号、竖屏 9:16 和 video_resolution。
    视频生成按秒计费，提交成功就开始计费，调用方要自己控制次数。
    """
    if last_frame and not image:
        raise MediaFailed(MSG_BAD_FRAME)
    if cfg.fake:
        return fake.start_video(cfg, prompt, image, seconds, ratio=ratio, resolution=resolution or cfg.video_resolution)
    model = (model or (cfg.video_i2v_model if image else cfg.video_model) or "").strip()
    if kdai.is_kdai_model(model):
        return kdai.start_video(
            cfg, prompt, model=model, image=image, last_frame=last_frame, seconds=seconds, ratio=ratio, resolution=resolution
        )
    if ark.is_ark_model(model):
        return ark.start_video(
            cfg, prompt, model=model, image=image, last_frame=last_frame, seconds=seconds, ratio=ratio, resolution=resolution
        )
    client.ensure_ready(cfg, model, client.SERVICE_VIDEO)
    description = " ".join(str(prompt or "").split())[:PROMPT_MAX_CHARS]
    if not description and not image:
        raise MediaFailed(MSG_EMPTY_PROMPT)
    duration = int(seconds) if seconds and int(seconds) > 0 else int(cfg.video_seconds or 0)
    payload = build_payload(cfg, model, description, image, duration, ratio=ratio, resolution=resolution, last_frame=last_frame)
    body = client.request_json(
        cfg, "POST", CREATE_PATH, service=client.SERVICE_VIDEO, payload=payload, headers=ASYNC_HEADERS
    )
    output = body.get("output")
    output = output if isinstance(output, dict) else {}
    task_id = str(output.get("task_id") or "")
    if not _TASK_ID_RE.match(task_id):
        if output.get("code"):
            raise client.task_error(client.error_code(output), _text(output.get("message")), client.SERVICE_VIDEO)
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_VIDEO))
    return task_id


def cancel_video(cfg: MediaConfig, task_id: str, *, model: str = "") -> bool:
    """请服务商取消一个任务。取消成功返回 True；任务已经开始生成（服务商不让取消）返回 False。

    查询以外的失败（网络、密钥）照常抛 MediaError，调用方决定要不要再试。
    """
    if cfg.fake:
        return fake.cancel_video(task_id)
    model = model or cfg.video_model or cfg.video_i2v_model
    if kdai.is_kdai_model(model):
        return kdai.cancel_video(cfg, task_id, model=model)
    if ark.is_ark_model(model):
        return ark.cancel_video(cfg, task_id, model=model)
    ident = str(task_id or "").strip()
    if not _TASK_ID_RE.match(ident):
        return False
    client.ensure_ready(cfg, model, client.SERVICE_VIDEO)
    reply = client.send(cfg, "POST", TASK_QUERY_PATH + ident + CANCEL_SUFFIX, service=client.SERVICE_VIDEO)
    if 200 <= reply.status < 300:
        return True
    if reply.status == 400 and reply.code.lower() == "unsupportedoperation":
        return False
    raise client.upstream_error(reply.status, reply.code, reply.upstream_message, client.SERVICE_VIDEO)


def poll_video(cfg: MediaConfig, task_id: str, *, model: str = "") -> VideoTask:
    """查一次任务进度：排队和生成中是 pending，成功是 done（带成片地址），其余是 failed（error 是写给商家看的话）。

    查询本身出问题（网络、限流、密钥）时抛 MediaUnavailable，任务状态不受影响，过一会儿可以再查。
    """
    if cfg.fake:
        return fake.poll_video(task_id)
    model = model or cfg.video_model or cfg.video_i2v_model
    if kdai.is_kdai_model(model):
        return kdai.poll_video(cfg, task_id, model=model)
    if ark.is_ark_model(model):
        return ark.poll_video(cfg, task_id, model=model)
    ident = str(task_id or "").strip()
    if not _TASK_ID_RE.match(ident):
        return VideoTask(state="failed", error=MSG_BAD_TASK)
    client.ensure_ready(cfg, model, client.SERVICE_VIDEO)
    body = client.request_json(cfg, "GET", TASK_QUERY_PATH + ident, service=client.SERVICE_VIDEO)
    output = body.get("output")
    output = output if isinstance(output, dict) else {}
    status = str(output.get("task_status") or "").upper()
    if status == "SUCCEEDED":
        url = _video_url(output)
        if not url:
            return VideoTask(state="failed", error=MSG_NO_RESULT)
        return VideoTask(state="done", url=url)
    if status == "FAILED":
        rejected = client.rejection(client.error_code(output), _text(output.get("message")))
        return VideoTask(state="failed", error=rejected or MSG_TASK_FAILED)
    if status == "CANCELED":
        return VideoTask(state="failed", error=MSG_TASK_CANCELED)
    if status == "UNKNOWN":
        return VideoTask(state="failed", error=MSG_TASK_GONE)
    # PENDING、RUNNING，以及文档里没有列出的其他状态，都按还在生成处理
    return VideoTask(state="pending")


def is_legacy_model(model: str) -> bool:
    """wan2.6 及更早的型号（含 wanx 开头的）用老的请求格式。"""
    return bool(_LEGACY_RE.match((model or "").strip()))


def build_payload(
    cfg: MediaConfig,
    model: str,
    description: str,
    picture: bytes | None,
    duration: int,
    *,
    ratio: str = "",
    resolution: str = "",
    last_frame: bytes | None = None,
) -> dict:
    """按型号的代数拼出创建任务的请求体。"""
    legacy = is_legacy_model(model)
    resolution = (resolution or cfg.video_resolution or DEFAULT_RESOLUTION).strip().upper()
    inputs: dict = {}
    parameters: dict = {}
    if description:
        inputs["prompt"] = description
    if picture:
        # 图生视频：成片的宽高比跟着首帧图片走，只需要给分辨率档位；指定了比例就先把图裁成那个比例
        frame = frame_data_url(picture, ratio=ratio)
        if legacy:
            if last_frame:
                raise MediaUnavailable(MSG_NO_LAST_FRAME)
            inputs["img_url"] = frame
        else:
            inputs["media"] = [{"type": "first_frame", "url": frame}]
            if last_frame:
                inputs["media"].append({"type": "last_frame", "url": frame_data_url(last_frame, ratio=ratio)})
        parameters["resolution"] = resolution
    elif legacy:
        # 老型号的文生视频要写具体的宽高，这里只有竖屏的尺寸
        if ratio and ratio != RATIO:
            raise MediaUnavailable(MSG_BAD_RATIO)
        if resolution not in PORTRAIT_SIZES:
            raise MediaUnavailable(MSG_BAD_RESOLUTION)
        parameters["size"] = PORTRAIT_SIZES[resolution]
    else:
        parameters["resolution"] = resolution
        parameters["ratio"] = ratio or RATIO
    if duration > 0 and not _FIXED_DURATION_RE.match(model):
        parameters["duration"] = duration
    return {"model": model, "input": inputs, "parameters": parameters}


def frame_data_url(picture: bytes, *, ratio: str = "") -> str:
    """把首帧图片整理成服务商收的格式：摆正方向、去掉透明通道、按比例居中裁切、限制尺寸，转成 JPEG 的 data URL。"""
    try:
        frame = imaging.open_upright(picture)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BAD_FRAME) from exc
    frame = imaging.crop_to_ratio(frame, ratio)
    if min(frame.size) < FRAME_MIN_SIDE:
        raise MediaFailed(MSG_SMALL_FRAME)
    frame = imaging.shrink(frame, FRAME_MAX_SIDE)
    encoded = base64.b64encode(imaging.jpeg_bytes(frame, FRAME_QUALITY)).decode("ascii")
    return "data:image/jpeg;base64," + encoded


def _video_url(output: dict) -> str:
    url = output.get("video_url")
    if isinstance(url, str) and url.strip():
        return url.strip()
    # 个别型号把结果放在 results 里
    results = output.get("results")
    candidates = results if isinstance(results, list) else [results]
    for item in candidates:
        if isinstance(item, dict) and isinstance(item.get("video_url"), str) and item["video_url"].strip():
            return item["video_url"].strip()
    return ""


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""
