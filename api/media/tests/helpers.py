"""媒体能力库测试的公用工具：构造配置、替换 HTTP 层、现场造图片和音视频。"""

from __future__ import annotations

import io
import json
import math
import struct
import subprocess
import wave

import httpx
import pytest
from PIL import Image

import api.media as media
import api.media.client as client

BASE = "https://dashscope.example/api/v1"
KEY = "sk-test-key"

requires_ffmpeg = pytest.mark.skipif(not media.ffmpeg_available(), reason="本机没有安装 ffmpeg")


def cfg(**overrides) -> media.MediaConfig:
    """一份填好了的真实配置（不是假实现），请求都会发到测试里装的假上游。"""
    data = {
        "base_url": BASE,
        "api_key": KEY,
        "image_model": "wan2.6-t2i",
        "tts_model": "qwen3-tts-flash",
        "tts_voice": "Cherry",
        "video_model": "wan2.7-t2v",
        "video_i2v_model": "wan2.7-i2v",
    }
    data.update(overrides)
    return media.MediaConfig(**data)


def fake_cfg(**overrides) -> media.MediaConfig:
    data = {"base_url": "", "api_key": "", "fake": True}
    data.update(overrides)
    return media.MediaConfig(**data)


def json_reply(body, status=200) -> httpx.Response:
    return httpx.Response(status, json=body)


def error_reply(status, code, message="upstream secret detail") -> httpx.Response:
    """百炼报错时的响应体：{code, message, request_id}。"""
    return httpx.Response(status, json={"code": code, "message": message, "request_id": "req-1"})


def bytes_reply(data, content_type="application/octet-stream") -> httpx.Response:
    return httpx.Response(200, content=data, headers={"content-type": content_type})


def request_json(request: httpx.Request) -> dict:
    return json.loads(request.content.decode("utf-8"))


class Upstream:
    """假上游：按顺序回放一组回复，回放完后一直重复最后一个，并记下收到的全部请求。

    回复可以是 httpx.Response、异常（当作网络错误抛出）或处理函数（收到请求后自己决定回什么）。
    """

    def __init__(self, *replies):
        self.replies = replies
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(request)
        return reply

    @property
    def calls(self) -> int:
        return len(self.requests)

    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]


def install(*replies) -> Upstream:
    upstream = Upstream(*replies)
    client._transport = httpx.MockTransport(upstream)
    return upstream


def png_bytes(width=64, height=48, color=(200, 80, 60), mode="RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def jpeg_bytes(width=64, height=48, color=(40, 120, 200), exif_orientation=None) -> bytes:
    buffer = io.BytesIO()
    picture = Image.new("RGB", (width, height), color)
    options = {"format": "JPEG", "quality": 90}
    if exif_orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        options["exif"] = exif
    picture.save(buffer, **options)
    return buffer.getvalue()


def wav_bytes(seconds=1.0, rate=24000, channels=1, volume=0.3) -> bytes:
    """一段正弦音的 wav。"""
    frames = int(seconds * rate)
    samples = []
    for index in range(frames):
        value = int(volume * 32767 * math.sin(2 * math.pi * 440 * index / rate))
        samples.extend([value] * channels)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buffer.getvalue()


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


def ffmpeg(*args) -> None:
    """跑一条 ffmpeg 命令造测试素材，失败时把报错带出来。"""
    result = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True, check=False)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")[-600:]


def make_video(path, *, size="320x180", seconds=2.0, fps=25, audio=True, source="testsrc2") -> str:
    """造一段测试视频（H.264，可选带一路正弦音的 AAC 音轨）。"""
    args = ["-f", "lavfi", "-i", f"{source}=s={size}:r={fps}:d={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=f=440:d={seconds}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac", "-shortest"]
    ffmpeg(*args, str(path))
    return str(path)


def make_audio(path, *, seconds=1.0, codec=None) -> str:
    args = ["-f", "lavfi", "-i", f"sine=f=330:d={seconds}"]
    if codec:
        args += ["-c:a", codec]
    ffmpeg(*args, str(path))
    return str(path)


def mean_volume(path, start, length) -> float:
    """某一段时间里音轨的平均音量（dB）。静音大约是 -91。"""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-nostats", "-ss", str(start), "-t", str(length), "-i", str(path),
            "-vn", "-af", "volumedetect", "-f", "null", "-",
        ],
        capture_output=True,
        check=False,
    )
    text = result.stderr.decode("utf-8", "replace")
    for line in text.splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0])
    raise AssertionError("没有量到音量：" + text[-300:])


def grab_frame(path, at_seconds) -> Image.Image:
    """取成片某个时间点的一帧。"""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(at_seconds), "-i", str(path),
            "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-",
        ],
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0 and result.stdout, result.stderr.decode("utf-8", "replace")[-300:]
    return Image.open(io.BytesIO(result.stdout)).convert("RGB")
