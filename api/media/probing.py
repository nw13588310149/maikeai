"""素材探测：按文件头认类型、量尺寸和时长、做缩略图、抽帧。图片用 Pillow，音视频用 ffprobe / ffmpeg。"""

from __future__ import annotations

import json
import os
import secrets
from typing import Any

from PIL import Image

from . import ffmpeg, imaging
from .types import MediaFailed, MediaInfo, MediaUnavailable

MSG_MISSING = "文件不存在"
MSG_BROKEN = "文件损坏，读不出内容"
MSG_BROKEN_IMAGE = "图片文件损坏，打不开"
MSG_NO_PICTURE = "这种文件没有画面，做不了缩略图"

_HEAD_BYTES = 64
_PROBE_TIMEOUT = 60
_FRAME_TIMEOUT = 120
_THUMB_QUALITY = 85
_FRAME_QUALITY = 85

# ftyp 里的品牌：这些是音频（m4a），这些是图片（heic / avif，不在支持的格式里）
_AUDIO_BRANDS = frozenset({b"M4A ", b"M4B ", b"M4P "})
_IMAGE_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis"})
_IMAGE_MIMES = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "GIF": "image/gif", "BMP": "image/bmp"}
# 这些 EXIF 方向表示照片是横着存的，显示时宽高要对调
_SWAPPED_ORIENTATIONS = (5, 6, 7, 8)
_EXIF_ORIENTATION = 0x0112


def sniff(head: bytes) -> tuple[str, str] | None:
    """按文件头判断（种类，MIME）。认 jpg、png、webp、mp4 / mov、mp3、wav、m4a；认不出返回 None。"""
    data = bytes(head or b"")
    if data.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF":
        if data[8:12] == b"WEBP":
            return "image", "image/webp"
        if data[8:12] == b"WAVE":
            return "audio", "audio/wav"
        return None
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in _AUDIO_BRANDS:
            return "audio", "audio/mp4"
        if brand in _IMAGE_BRANDS:
            return None
        if brand == b"qt  ":
            return "video", "video/quicktime"
        return "video", "video/mp4"
    # 老式的 mov 文件没有 ftyp，直接以 moov / mdat / wide 开头
    if len(data) >= 8 and data[4:8] in (b"moov", b"mdat", b"wide"):
        return "video", "video/quicktime"
    if data.startswith(b"ID3"):
        return "audio", "audio/mpeg"
    if _is_mp3_frame(data):
        return "audio", "audio/mpeg"
    return None


def _is_mp3_frame(data: bytes) -> bool:
    """文件是否以一个 MP3 帧头开始：11 位同步字，Layer III，比特率和采样率不是保留值。"""
    if len(data) < 4 or data[0] != 0xFF or data[1] & 0xE0 != 0xE0:
        return False
    version = (data[1] >> 3) & 0x03
    layer = (data[1] >> 1) & 0x03
    bitrate = (data[2] >> 4) & 0x0F
    sample_rate = (data[2] >> 2) & 0x03
    return version != 0x01 and layer == 0x01 and bitrate not in (0x00, 0x0F) and sample_rate != 0x03


def probe(path: str) -> MediaInfo:
    """探测一个文件：种类、显示宽高（照片按 EXIF、视频按旋转信息摆正之后的）、时长、有没有声音、MIME。

    文件不存在或损坏抛 MediaFailed；是音视频而本机没有 ffprobe 时抛 MediaUnavailable。
    """
    if not path or not os.path.isfile(path):
        raise MediaFailed(MSG_MISSING)
    try:
        with open(path, "rb") as handle:
            head = handle.read(_HEAD_BYTES)
    except OSError as exc:
        raise MediaFailed(MSG_BROKEN) from exc
    if not head:
        raise MediaFailed(MSG_BROKEN)
    sniffed = sniff(head)
    if sniffed and sniffed[0] == "image":
        return _probe_image(path)
    if sniffed is None:
        # 文件头认不出的先当图片试一次（gif、bmp 等），不行再交给 ffprobe
        try:
            return _probe_image(path)
        except MediaFailed:
            pass
    return _probe_av(path, sniffed)


def _probe_image(path: str) -> MediaInfo:
    try:
        with Image.open(path) as opened:
            image_format = opened.format or ""
            width, height = opened.size
            orientation = opened.getexif().get(_EXIF_ORIENTATION, 1)
            # 完整解码一遍，截断的文件在这里才会暴露出来
            opened.load()
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(MSG_BROKEN_IMAGE) from exc
    if orientation in _SWAPPED_ORIENTATIONS:
        width, height = height, width
    mime = _IMAGE_MIMES.get(image_format) or Image.MIME.get(image_format, "application/octet-stream")
    return MediaInfo(kind="image", width=int(width), height=int(height), duration_ms=0, has_audio=False, mime=mime)


def _probe_av(path: str, sniffed: tuple[str, str] | None) -> MediaInfo:
    if not ffmpeg.ffprobe_available():
        raise MediaUnavailable(ffmpeg.MSG_NO_FFMPEG)
    args = [
        ffmpeg.ffprobe_bin(),
        "-v",
        "error",
        "-of",
        "json",
        "-show_format",
        "-show_streams",
        os.path.abspath(path),
    ]
    result = ffmpeg.run(args, timeout=_PROBE_TIMEOUT, what="读取文件信息", check=False)
    if result.returncode != 0:
        raise MediaFailed(MSG_BROKEN, detail=ffmpeg.error_tail(result.stderr))
    try:
        data = json.loads(result.stdout.decode("utf-8", "replace") or "{}")
    except ValueError as exc:
        raise MediaFailed(MSG_BROKEN) from exc
    streams = data.get("streams") if isinstance(data, dict) else None
    streams = [stream for stream in streams or [] if isinstance(stream, dict)]
    container = data.get("format") if isinstance(data.get("format"), dict) else {}
    # 音频文件里嵌的封面图也是一条视频流，不能因此把它当成视频
    videos = [stream for stream in streams if stream.get("codec_type") == "video" and not _is_cover_art(stream)]
    audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
    format_name = str(container.get("format_name") or "")
    if videos:
        video = videos[0]
        width, height = _display_size(video)
        if width <= 0 or height <= 0:
            raise MediaFailed(MSG_BROKEN)
        duration_ms = _duration_ms(container, video)
        mime = sniffed[1] if sniffed and sniffed[0] == "video" else _video_mime(format_name)
        return MediaInfo(kind="video", width=width, height=height, duration_ms=duration_ms, has_audio=bool(audios), mime=mime)
    if audios:
        duration_ms = _duration_ms(container, audios[0])
        mime = sniffed[1] if sniffed and sniffed[0] == "audio" else _audio_mime(format_name)
        return MediaInfo(kind="audio", width=0, height=0, duration_ms=duration_ms, has_audio=True, mime=mime)
    raise MediaFailed(MSG_BROKEN)


def _is_cover_art(stream: dict) -> bool:
    disposition = stream.get("disposition")
    return isinstance(disposition, dict) and _int(disposition.get("attached_pic")) == 1


def _display_size(stream: dict) -> tuple[int, int]:
    """视频的显示宽高：先按像素宽高比折算，再按旋转信息对调（手机竖拍的视频存的是横的）。"""
    width = _int(stream.get("width"))
    height = _int(stream.get("height"))
    ratio = str(stream.get("sample_aspect_ratio") or "")
    if ":" in ratio:
        numerator, _, denominator = ratio.partition(":")
        num = _int(numerator)
        den = _int(denominator)
        if num > 0 and den > 0 and num != den:
            width = max(1, round(width * num / den))
    if abs(_rotation(stream)) % 180 == 90:
        width, height = height, width
    return width, height


def _rotation(stream: dict) -> int:
    """旋转角度：新版 ffprobe 放在 side_data_list 的 rotation，老版本放在 tags.rotate。"""
    side_data = stream.get("side_data_list")
    if isinstance(side_data, list):
        for item in side_data:
            if isinstance(item, dict) and "rotation" in item:
                return int(round(_float(item.get("rotation"))))
    tags = stream.get("tags")
    if isinstance(tags, dict) and "rotate" in tags:
        return int(round(_float(tags.get("rotate"))))
    return 0


def _duration_ms(container: dict, stream: dict) -> int:
    seconds = _float(container.get("duration"))
    if seconds <= 0:
        seconds = _float(stream.get("duration"))
    if seconds <= 0 or seconds > 10**7:
        return 0
    return int(round(seconds * 1000))


def _video_mime(format_name: str) -> str:
    names = format_name.split(",")
    if "mp4" in names or "mov" in names:
        return "video/mp4"
    if "webm" in names or "matroska" in names:
        return "video/webm" if "webm" in names and "matroska" not in names else "video/x-matroska"
    if "avi" in names:
        return "video/x-msvideo"
    if "mpegts" in names:
        return "video/mp2t"
    return "application/octet-stream"


def _audio_mime(format_name: str) -> str:
    names = format_name.split(",")
    if "mp3" in names:
        return "audio/mpeg"
    if "wav" in names:
        return "audio/wav"
    if "m4a" in names or "mp4" in names or "mov" in names:
        return "audio/mp4"
    if "flac" in names:
        return "audio/flac"
    if "ogg" in names:
        return "audio/ogg"
    if "aac" in names:
        return "audio/aac"
    return "application/octet-stream"


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    # nan 和无穷大都按 0 处理
    if number != number or number in (float("inf"), float("-inf")):
        return 0.0
    return number


def make_thumbnail(path: str, kind: str, out_path: str, *, max_side: int = 480) -> None:
    """做一张 JPEG 缩略图，最长边不超过 max_side。

    图片按 EXIF 摆正后缩小；视频取靠前的一帧（时长的 10%，最多第 3 秒）。写的时候先写临时文件再改名。
    """
    if not path or not os.path.isfile(path):
        raise MediaFailed(MSG_MISSING)
    if kind == "image":
        try:
            picture = imaging.shrink(imaging.open_upright(path), max_side)
        except imaging.IMAGE_ERRORS as exc:
            raise MediaFailed(MSG_BROKEN_IMAGE) from exc
        _write_atomic(out_path, imaging.jpeg_bytes(picture, _THUMB_QUALITY))
        return
    if kind != "video":
        raise MediaFailed(MSG_NO_PICTURE)
    info = probe(path)
    if info.kind != "video":
        raise MediaFailed(MSG_NO_PICTURE)
    at_seconds = min(info.duration_ms / 1000 * 0.1, 3.0)
    frame = _grab_frame(path, info, at_seconds, max_side)
    if not frame and at_seconds > 0:
        # 视频太短或时间戳不规整，退回取第一帧
        frame = _grab_frame(path, info, 0.0, max_side)
    if not frame:
        raise MediaFailed(MSG_BROKEN)
    _write_atomic(out_path, frame)


def extract_frames(path: str, n: int = 3, *, max_side: int = 768) -> list[bytes]:
    """从视频里均匀取 n 帧（JPEG 字节，给看图模型用）；图片返回它自己缩小后的一帧；音频返回空列表。"""
    info = probe(path)
    if info.kind == "image":
        try:
            picture = imaging.shrink(imaging.open_upright(path), max_side)
        except imaging.IMAGE_ERRORS as exc:
            raise MediaFailed(MSG_BROKEN_IMAGE) from exc
        return [imaging.jpeg_bytes(picture, _FRAME_QUALITY)]
    if info.kind != "video":
        return []
    count = min(max(int(n), 1), 30)
    seconds = info.duration_ms / 1000
    frames: list[bytes] = []
    for index in range(count):
        # 每一帧取在各自那一段的正中间，避开开头的黑场和结尾
        frame = _grab_frame(path, info, seconds * (index + 0.5) / count, max_side)
        if frame:
            frames.append(frame)
    if not frames:
        frame = _grab_frame(path, info, 0.0, max_side)
        if not frame:
            raise MediaFailed(MSG_BROKEN)
        frames.append(frame)
    return frames


def _grab_frame(path: str, info: MediaInfo, at_seconds: float, max_side: int) -> bytes:
    """用 ffmpeg 取某个时间点的一帧，缩到最长边 max_side 以内，返回 JPEG 字节；取不到返回空字节。"""
    ffmpeg.require_ffmpeg()
    width, height = _fit(info.width, info.height, max_side)
    args = [
        ffmpeg.ffmpeg_bin(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-ss",
        f"{max(at_seconds, 0.0):.3f}",
        "-i",
        os.path.abspath(path),
        "-frames:v",
        "1",
        "-an",
        "-vf",
        f"scale={width}:{height}",
        "-f",
        "image2pipe",
        "-c:v",
        "png",
        "-",
    ]
    result = ffmpeg.run(args, timeout=_FRAME_TIMEOUT, what="截取视频画面", check=False)
    if result.returncode != 0 or not result.stdout:
        return b""
    # ffmpeg 先给出无损的一帧，再由 Pillow 存成 JPEG：颜色范围和画质都由我们自己控制
    try:
        picture = imaging.open_upright(result.stdout)
    except imaging.IMAGE_ERRORS:
        return b""
    return imaging.jpeg_bytes(picture, _FRAME_QUALITY)


def _fit(width: int, height: int, max_side: int) -> tuple[int, int]:
    limit = max(16, int(max_side))
    longest = max(width, height, 1)
    ratio = min(1.0, limit / longest)
    return max(2, round(width * ratio)), max(2, round(height * ratio))


def _write_atomic(out_path: str, data: bytes) -> None:
    folder = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(folder, exist_ok=True)
    temp = os.path.join(folder, f".{os.path.basename(out_path)}.{secrets.token_hex(6)}.tmp")
    try:
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, out_path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
