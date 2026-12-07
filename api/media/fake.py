"""假实现（cfg.fake=True 时用）：结果是确定性的，不发任何网络请求。测试和联调都走这里。

视频任务号和成片地址里带着全部信息（秒数、颜色、创建时间），不依赖进程内的状态，进程重启后照样能轮询和下载。
"""

from __future__ import annotations

import colorsys
import hashlib
import io
import math
import os
import re
import secrets
import struct
import tempfile
import time
import wave

from PIL import Image, ImageDraw

from . import ffmpeg, fonts, text
from .config import DEFAULT_IMAGE_SIZE, parse_size
from .types import AudioResult, ImageResult, MediaConfig, MediaFailed, MediaUnavailable, VideoTask

URL_PREFIX = "fake://"
TASK_PREFIX = "fake-"
# 任务创建后这么多秒之内轮询算「还在生成」，之后算完成
PENDING_SECONDS = 1.0
VIDEO_SIZE = (720, 1280)
VIDEO_FPS = 30
MIN_SIDE = 64
MAX_SIDE = 4096
# 假配音：每秒 4 个字，最短 1 秒
CHARS_PER_SECOND = 4
SPEECH_RATE = 16000
SPEECH_PERIOD = 80
SPEECH_VOLUME = 0.06

MSG_BAD_TASK = "视频生成任务号不正确，请重新生成"
MSG_BAD_URL = "文件地址不正确"
MSG_NO_FFMPEG = "服务器没有安装 ffmpeg，生成不了示例视频"
MSG_TOO_LARGE = "文件太大，超过了大小限制"

# 任务号和成片地址里可以带成片尺寸（「-宽x高」），不带时是 720×1280
_TASK_RE = re.compile(r"^fake-(\d{1,3})-([0-9a-f]{6})(?:-(\d{2,4})x(\d{2,4}))?-(\d{10,16})-[0-9a-f]{1,16}$")
_URL_RE = re.compile(r"^fake://video/(\d{1,3})/([0-9a-f]{6})(?:-(\d{2,4})x(\d{2,4}))?\.mp4$")
# 生成工作台的比例、清晰度对应的成片尺寸（720P、1080P 是 wan2.7 文生视频文档里的表）
VIDEO_SIZES: dict[str, dict[str, tuple[int, int]]] = {
    "480P": {"16:9": (848, 480), "9:16": (480, 848), "1:1": (640, 640), "4:3": (640, 480), "3:4": (480, 640)},
    "720P": {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (960, 960), "4:3": (1104, 832), "3:4": (832, 1104)},
    "1080P": {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1440, 1440), "4:3": (1648, 1248), "3:4": (1248, 1648)},
}
# 示例视频不必真的那么大：按比例缩到最长边 640，生成快、文件小，宽高比和请求一致
FAKE_VIDEO_MAX_SIDE = 640


def image(cfg: MediaConfig, prompt: str, size: str = "") -> ImageResult:
    """画一张渐变底色加提示词摘要的图。底色由提示词的哈希决定，尺寸取 size，没给就用配置里的 image_size。"""
    width, height = parse_size(size) or parse_size(cfg.image_size) or parse_size(DEFAULT_IMAGE_SIZE)
    width = min(max(width, MIN_SIDE), MAX_SIDE)
    height = min(max(height, MIN_SIDE), MAX_SIDE)
    digest = hashlib.sha256(str(prompt or "").encode("utf-8")).digest()
    hue = digest[0] / 255.0
    top = _rgb(hue, 0.42, 0.88)
    bottom = _rgb((hue + 0.06 + digest[1] / 2550.0) % 1.0, 0.62, 0.42)
    canvas = _gradient(width, height, top, bottom)
    _draw_summary(canvas, str(prompt or ""))
    buffer = io.BytesIO()
    canvas.save(buffer, format="JPEG", quality=90)
    return ImageResult(data=buffer.getvalue(), mime="image/jpeg", width=width, height=height, model=cfg.image_model or "fake-image")


def images(cfg: MediaConfig, prompt: str, size: str, count: int, refs: list[bytes], *, model: str = "") -> list[ImageResult]:
    """一次画 count 张：每张的底色各不相同（同一提示词的几张不会被素材库按内容去重成一张）。

    有参考图时底色取第一张参考图的平均色，看得出结果「跟着参考图走」。
    """
    width, height = parse_size(size) or parse_size(cfg.image_size) or parse_size(DEFAULT_IMAGE_SIZE)
    width = min(max(width, MIN_SIDE), MAX_SIDE)
    height = min(max(height, MIN_SIDE), MAX_SIDE)
    base = _ref_hue(refs[0]) if refs else None
    results = []
    for index in range(max(1, count)):
        digest = hashlib.sha256(f"{prompt}#{index}#{secrets.token_hex(4)}".encode("utf-8")).digest()
        hue = ((base if base is not None else digest[0] / 255.0) + index * 0.13) % 1.0
        top = _rgb(hue, 0.42, 0.88)
        bottom = _rgb((hue + 0.06 + digest[1] / 2550.0) % 1.0, 0.62, 0.42)
        canvas = _gradient(width, height, top, bottom)
        _draw_summary(canvas, str(prompt or ""))
        buffer = io.BytesIO()
        canvas.save(buffer, format="JPEG", quality=90)
        results.append(ImageResult(data=buffer.getvalue(), mime="image/jpeg", width=width, height=height, model=model or cfg.image_model or "fake-image"))
    return results


def _ref_hue(picture: bytes) -> float | None:
    try:
        with Image.open(io.BytesIO(picture)) as opened:
            red, green, blue = opened.convert("RGB").resize((1, 1)).getpixel((0, 0))
    except Exception:  # noqa: BLE001 - 参考图读不出颜色时随便给一个底色
        return None
    return colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)[0]


def _rgb(hue: float, saturation: float, value: float) -> tuple[int, int, int]:
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return int(red * 255), int(green * 255), int(blue * 255)


def _gradient(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    # 先画一条 1 像素宽的竖条，再拉伸到整张图，比逐像素画快得多
    steps = 256
    strip = Image.new("RGB", (1, steps))
    pixels = []
    for index in range(steps):
        ratio = index / (steps - 1)
        pixels.append(tuple(int(top[channel] + (bottom[channel] - top[channel]) * ratio) for channel in range(3)))
    strip.putdata(pixels)
    return strip.resize((width, height), Image.Resampling.BILINEAR)


def _draw_summary(canvas: Image.Image, prompt: str) -> None:
    """把提示词的前几十个字写在图上。服务器没有中文字体时不写字（假实现不为这个报错）。"""
    summary = " ".join(prompt.split())[:60]
    if not summary:
        return
    try:
        path = fonts.find_font()
        size = max(14, canvas.width // 16)
        font = fonts.load_font(path, size)
        small = fonts.load_font(path, max(12, size // 2))
    except MediaUnavailable:
        return
    draw = ImageDraw.Draw(canvas)
    margin = max(8, canvas.width // 12)
    max_width = canvas.width - margin * 2
    lines = text.truncate(text.wrap(summary, max_width, font.getlength), 4, max_width, font.getlength)
    line_height = int(size * 1.4)
    top = max(margin, (canvas.height - line_height * len(lines)) // 2)
    draw.text((margin, max(4, top - int(size * 1.2))), "示例配图", font=small, fill=(255, 255, 255))
    for index, line in enumerate(lines):
        draw.text((margin, top + index * line_height), line, font=font, fill=(255, 255, 255))


def speech_seconds(content: str) -> float:
    """假配音的时长：每秒 4 个字（不算空白），最短 1 秒。"""
    count = sum(1 for char in str(content or "") if not char.isspace())
    return max(1.0, count / CHARS_PER_SECOND)


def speech(cfg: MediaConfig, content: str) -> AudioResult:
    """生成一段时长与字数相称的 wav：很轻的正弦音，用标准库 wave 写。"""
    frames = int(round(speech_seconds(content) * SPEECH_RATE))
    amplitude = SPEECH_VOLUME * 32767
    period = [int(amplitude * math.sin(2 * math.pi * index / SPEECH_PERIOD)) for index in range(SPEECH_PERIOD)]
    block = struct.pack(f"<{SPEECH_PERIOD}h", *period)
    pcm = block * (frames // SPEECH_PERIOD) + block[: (frames % SPEECH_PERIOD) * 2]
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SPEECH_RATE)
        handle.writeframes(pcm)
    duration_ms = int(round(frames * 1000 / SPEECH_RATE))
    return AudioResult(data=buffer.getvalue(), mime="audio/wav", duration_ms=duration_ms, model=cfg.tts_model or "fake-tts")


def start_video(cfg: MediaConfig, prompt: str, picture: bytes | None = None, seconds: int = 0, *, ratio: str = "", resolution: str = "") -> str:
    """返回 fake- 开头的任务号：fake-{秒数}-{颜色}[-{宽}x{高}]-{创建时间毫秒}-{随机串}。颜色由提示词（和图片）决定。

    给了比例时任务号里带上成片尺寸（按比例缩小过），下载到的示例视频就是这个宽高比。
    """
    length = seconds if seconds and seconds > 0 else cfg.video_seconds
    length = min(max(int(length or 1), 1), 30)
    digest = hashlib.sha256(str(prompt or "").encode("utf-8"))
    if picture:
        digest.update(hashlib.sha256(picture).digest())
    color = digest.hexdigest()[:6]
    size = video_size(ratio, resolution) if ratio else None
    label = f"-{size[0]}x{size[1]}" if size else ""
    return f"{TASK_PREFIX}{length}-{color}{label}-{int(_now() * 1000)}-{secrets.token_hex(3)}"


def video_size(ratio: str, resolution: str) -> tuple[int, int] | None:
    """示例视频的尺寸：取真实尺寸表里的宽高比，缩到最长边 640，宽高取偶数。认不出比例时返回 None。"""
    table = VIDEO_SIZES.get(str(resolution or "720P").strip().upper()) or VIDEO_SIZES["720P"]
    full = table.get(str(ratio or "").strip())
    if not full:
        return None
    scale = FAKE_VIDEO_MAX_SIDE / max(full)
    return max(2, round(full[0] * scale / 2) * 2), max(2, round(full[1] * scale / 2) * 2)


def cancel_video(task_id: str) -> bool:
    """还在「生成中」的假任务可以取消（和真实服务商只让取消排队中的任务对应）；做完了的不能取消。"""
    return poll_video(task_id).state == "pending"


def _now() -> float:
    return time.time()


def poll_video(task_id: str) -> VideoTask:
    """同一个任务号刚创建时返回 pending，过了 PENDING_SECONDS 之后返回 done 和 fake:// 开头的成片地址。"""
    matched = _TASK_RE.match(str(task_id or ""))
    if not matched:
        return VideoTask(state="failed", error=MSG_BAD_TASK)
    seconds = min(max(int(matched.group(1)), 1), 30)
    created_ms = int(matched.group(5))
    if _now() * 1000 - created_ms < PENDING_SECONDS * 1000:
        return VideoTask(state="pending")
    label = f"-{matched.group(3)}x{matched.group(4)}" if matched.group(3) else ""
    return VideoTask(state="done", url=f"{URL_PREFIX}video/{seconds}/{matched.group(2)}{label}.mp4")


def download(url: str, *, max_bytes: int) -> bytes:
    """按 fake:// 地址里的秒数和颜色，用 ffmpeg 现做一段 720×1280 的纯色短片（带静音音轨）。"""
    matched = _URL_RE.match(str(url or ""))
    if not matched:
        raise MediaFailed(MSG_BAD_URL)
    ffmpeg.require_ffmpeg(MSG_NO_FFMPEG)
    seconds = min(max(int(matched.group(1)), 1), 30)
    color = matched.group(2)
    width, height = (int(matched.group(3)), int(matched.group(4))) if matched.group(3) else VIDEO_SIZE
    with tempfile.TemporaryDirectory(prefix="mkfake-") as folder:
        target = os.path.join(folder, "clip.mp4")
        args = [
            ffmpeg.ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x{color}:s={width}x{height}:r={VIDEO_FPS}:d={seconds}",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-t",
            str(seconds),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-movflags",
            "+faststart",
            target,
        ]
        ffmpeg.run(args, timeout=60 + seconds * 10, what="生成示例视频")
        if os.path.getsize(target) > int(max_bytes):
            raise MediaFailed(MSG_TOO_LARGE)
        with open(target, "rb") as handle:
            return handle.read()
