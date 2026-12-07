"""配音：调百炼的非实时语音合成（HTTP），返回 wav 或 mp3。

两种接口（官方文档核对于 2026-12-03）：
- 千问 TTS（qwen3-tts-flash、qwen-tts 等）：POST /services/aigc/multimodal-generation/generation，
  请求体 {model, input: {text, voice, language_type}}，返回 output.audio.url。
- Qwen-Audio-TTS、CosyVoice（qwen-audio-3.1-tts-flash、cosyvoice-v3-flash 等）：POST /services/audio/tts/SpeechSynthesizer，
  请求体 {model, input: {text, voice, format, sample_rate}}，返回 output.audio.url。
CosyVoice 的 WebSocket 接口和各种 realtime 型号不在这里。
"""

from __future__ import annotations

import base64
import binascii
import io
import os
import tempfile
import unicodedata
import wave

from . import client, fake, ffmpeg
from .probing import probe, sniff
from .types import AudioResult, MediaConfig, MediaFailed, MediaUnavailable

GENERATION_PATH = "/services/aigc/multimodal-generation/generation"
SYNTHESIZER_PATH = "/services/audio/tts/SpeechSynthesizer"

AUDIO_MAX_BYTES = 50 * 1024 * 1024
# 千问 TTS 单次最多 600 个字符，一个汉字按 2 个字符算；每段留一点余量。其他型号也按这个长度分段，读起来没有差别
CHUNK_UNITS = 560
SAMPLE_RATE = 24000
OUTPUT_FORMAT = "wav"
_CONVERT_TIMEOUT = 300
# 分段时优先在这些标点后面断开
_SENTENCE_ENDS = "。！？；!?;…\n"
_CLAUSE_ENDS = "，、,：: "

MSG_NO_VOICE = "还没有配置配音音色"
MSG_EMPTY_TEXT = "要配音的文字是空的"
MSG_REALTIME_MODEL = "这个配音型号只支持实时接口，请换成非实时的语音合成型号"
MSG_UNSUPPORTED_MODEL = "暂不支持这个配音型号，请换成千问或 CosyVoice 的语音合成型号"
MSG_BROKEN_AUDIO = "生成的配音文件打不开，请重试"
MSG_NEED_FFMPEG = "服务器没有安装 ffmpeg，处理不了这段配音"


def synthesize_speech(cfg: MediaConfig, text: str, *, voice: str = "") -> AudioResult:
    """把一段文字合成语音，返回 wav 或 mp3 的字节和时长。voice 不给就用配置里的音色。

    文字太长时按句子分段合成再接起来。服务商给的不是 wav / mp3 时用 ffmpeg 转成 mp3。
    """
    content = _clean(text)
    if cfg.fake:
        return fake.speech(cfg, content)
    model = (cfg.tts_model or "").strip()
    client.ensure_ready(cfg, model, client.SERVICE_TTS)
    lowered = model.lower()
    if "realtime" in lowered:
        raise MediaUnavailable(MSG_REALTIME_MODEL)
    if lowered.startswith("minimax/"):
        raise MediaUnavailable(MSG_UNSUPPORTED_MODEL)
    speaker = (voice or cfg.tts_voice or "").strip()
    if not speaker:
        raise MediaUnavailable(MSG_NO_VOICE)
    if not content:
        raise MediaFailed(MSG_EMPTY_TEXT)
    pieces = [_synthesize_piece(cfg, model, speaker, piece) for piece in split_text(content, CHUNK_UNITS)]
    data = pieces[0] if len(pieces) == 1 else _join(pieces)
    data, mime = _normalize(data)
    return AudioResult(data=data, mime=mime, duration_ms=_measure(data, mime, content), model=model)


def uses_generation_endpoint(model: str) -> bool:
    """千问 TTS 系列走多模态生成接口；其余（Qwen-Audio-TTS、CosyVoice）走语音合成接口。"""
    lowered = (model or "").strip().lower()
    return lowered.startswith(("qwen3-tts", "qwen-tts"))


def build_request(model: str, speaker: str, content: str) -> tuple[str, dict]:
    """一次合成请求的地址和请求体。"""
    if uses_generation_endpoint(model):
        inputs: dict = {"text": content, "voice": speaker}
        # 文字里有中文时明确告诉模型按中文读，官方文档说明这比自动判断语种的效果好
        if _has_chinese(content):
            inputs["language_type"] = "Chinese"
        return GENERATION_PATH, {"model": model, "input": inputs}
    inputs = {"text": content, "voice": speaker, "format": OUTPUT_FORMAT, "sample_rate": SAMPLE_RATE}
    return SYNTHESIZER_PATH, {"model": model, "input": inputs}


def _synthesize_piece(cfg: MediaConfig, model: str, speaker: str, content: str) -> bytes:
    path, payload = build_request(model, speaker, content)
    body = client.request_json(cfg, "POST", path, service=client.SERVICE_TTS, payload=payload)
    output = body.get("output")
    audio = output.get("audio") if isinstance(output, dict) else None
    if not isinstance(audio, dict):
        raise MediaUnavailable(client.msg_bad_response(client.SERVICE_TTS))
    url = audio.get("url")
    if isinstance(url, str) and url.strip():
        return client.download(url.strip(), max_bytes=AUDIO_MAX_BYTES, timeout=cfg.timeout)
    encoded = audio.get("data")
    if isinstance(encoded, str) and encoded.strip():
        return _decode_inline(encoded)
    raise MediaUnavailable(client.msg_bad_response(client.SERVICE_TTS))


def _decode_inline(encoded: str) -> bytes:
    """响应里直接带音频数据（Base64）而没有地址时：能认出格式的原样用；认不出的按 24k 单声道 16 位 PCM 包成 wav。"""
    try:
        raw = base64.b64decode(encoded, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise MediaFailed(MSG_BROKEN_AUDIO) from exc
    if not raw:
        raise MediaFailed(MSG_BROKEN_AUDIO)
    if sniff(raw[:64]) is not None:
        return raw
    return _wav_bytes(raw[: len(raw) - len(raw) % 2], channels=1, width=2, rate=SAMPLE_RATE)


def split_text(content: str, limit: int) -> list[str]:
    """把长文字按句子切成几段，每段的长度（一个汉字算 2，其余算 1）不超过 limit。"""
    if _units(content) <= limit:
        return [content]
    pieces: list[str] = []
    current = ""
    for sentence in _sentences(content, limit):
        if current and _units(current + sentence) > limit:
            pieces.append(current.strip())
            current = ""
        current += sentence
    if current.strip():
        pieces.append(current.strip())
    return [piece for piece in pieces if piece]


def _sentences(content: str, limit: int) -> list[str]:
    """先按句末标点切；单句还是太长的再按逗号切；连逗号都没有的只能硬切。"""
    parts = _cut_after(content, _SENTENCE_ENDS)
    result: list[str] = []
    for part in parts:
        if _units(part) <= limit:
            result.append(part)
            continue
        for clause in _cut_after(part, _CLAUSE_ENDS):
            if _units(clause) <= limit:
                result.append(clause)
                continue
            result.extend(_hard_cut(clause, limit))
    return result


def _cut_after(content: str, marks: str) -> list[str]:
    parts: list[str] = []
    current = ""
    for char in content:
        current += char
        if char in marks:
            parts.append(current)
            current = ""
    if current:
        parts.append(current)
    return parts


def _hard_cut(content: str, limit: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for char in content:
        if current and _units(current + char) > limit:
            parts.append(current)
            current = ""
        current += char
    if current:
        parts.append(current)
    return parts


def _units(content: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in content)


def _has_chinese(content: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in content)


def _clean(content: str) -> str:
    # 去掉首尾空白，把连续的空白（含换行）压成一个空格，免得模型把换行读成长停顿或报参数错误
    return " ".join(str(content or "").split())


def _join(pieces: list[bytes]) -> bytes:
    """把分段合成的几段音频接成一段。都是同样参数的 wav 时直接拼采样数据；否则交给 ffmpeg 接成 mp3。"""
    decoded = [_read_wav(piece) for piece in pieces]
    if all(item is not None for item in decoded) and len({item[0] for item in decoded}) == 1:
        channels, width, rate = decoded[0][0]
        return _wav_bytes(b"".join(item[1] for item in decoded), channels=channels, width=width, rate=rate)
    if not ffmpeg.ffmpeg_available():
        raise MediaUnavailable(MSG_NEED_FFMPEG)
    with tempfile.TemporaryDirectory(prefix="mkvoice-") as folder:
        args = [ffmpeg.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
        for index, piece in enumerate(pieces):
            name = f"part{index:03d}.bin"
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(piece)
            args += ["-i", name]
        inputs = "".join(f"[{index}:a]" for index in range(len(pieces)))
        args += ["-filter_complex", f"{inputs}concat=n={len(pieces)}:v=0:a=1[a]", "-map", "[a]"]
        args += ["-c:a", "libmp3lame", "-q:a", "3", "joined.mp3"]
        ffmpeg.run(args, timeout=_CONVERT_TIMEOUT, cwd=folder, what="拼接配音")
        with open(os.path.join(folder, "joined.mp3"), "rb") as handle:
            return handle.read()


def _normalize(data: bytes) -> tuple[bytes, str]:
    """统一成 wav 或 mp3：是这两种的原样返回，其他格式用 ffmpeg 转成 mp3。"""
    sniffed = sniff(data[:64])
    if sniffed == ("audio", "audio/wav"):
        return data, "audio/wav"
    if sniffed == ("audio", "audio/mpeg"):
        return data, "audio/mpeg"
    if not ffmpeg.ffmpeg_available():
        raise MediaUnavailable(MSG_NEED_FFMPEG)
    with tempfile.TemporaryDirectory(prefix="mkvoice-") as folder:
        with open(os.path.join(folder, "source.bin"), "wb") as handle:
            handle.write(data)
        args = [ffmpeg.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", "source.bin"]
        args += ["-vn", "-c:a", "libmp3lame", "-q:a", "3", "voice.mp3"]
        try:
            ffmpeg.run(args, timeout=_CONVERT_TIMEOUT, cwd=folder, what="转换配音格式")
        except MediaFailed as exc:
            raise MediaFailed(MSG_BROKEN_AUDIO, detail=exc.detail) from exc
        with open(os.path.join(folder, "voice.mp3"), "rb") as handle:
            return handle.read(), "audio/mpeg"


def _measure(data: bytes, mime: str, content: str) -> int:
    """量出配音的时长（毫秒）。有 ffprobe 用 probe 量；没有时 wav 用标准库量，其他格式按字数估算。"""
    if ffmpeg.ffprobe_available():
        suffix = ".wav" if mime == "audio/wav" else ".mp3"
        handle, path = tempfile.mkstemp(prefix="mkvoice-", suffix=suffix)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            info = probe(path)
        except MediaFailed as exc:
            raise MediaFailed(MSG_BROKEN_AUDIO, detail=exc.detail) from exc
        finally:
            if os.path.exists(path):
                os.remove(path)
        if info.kind != "audio":
            raise MediaFailed(MSG_BROKEN_AUDIO)
        if info.duration_ms > 0:
            return info.duration_ms
    if mime == "audio/wav":
        decoded = _read_wav(data)
        if decoded is not None:
            (channels, width, rate), pcm = decoded
            return int(round(len(pcm) / (channels * width) * 1000 / rate))
    return int(round(fake.speech_seconds(content) * 1000))


def _read_wav(data: bytes) -> tuple[tuple[int, int, int], bytes] | None:
    """读出 wav 的参数（声道数、采样宽度、采样率）和采样数据；不是普通 PCM 的 wav 返回 None。"""
    try:
        with wave.open(io.BytesIO(data), "rb") as handle:
            params = (handle.getnchannels(), handle.getsampwidth(), handle.getframerate())
            pcm = handle.readframes(handle.getnframes())
    except (wave.Error, EOFError, ValueError):
        return None
    if params[0] <= 0 or params[1] <= 0 or params[2] <= 0:
        return None
    if not pcm:
        # 边合成边写出来的 wav，文件头里的长度可能是 0：从 data 标记之后一直取到文件末尾
        marker = data.find(b"data", 12, 4096)
        if marker < 0:
            return None
        pcm = data[marker + 8 :]
    frame = params[0] * params[1]
    return params, pcm[: len(pcm) - len(pcm) % frame]


def _wav_bytes(pcm: bytes, *, channels: int, width: int, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        handle.writeframes(pcm)
    return buffer.getvalue()
