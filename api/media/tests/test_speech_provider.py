"""配音：对百炼语音合成接口的调用（假上游）。"""

from __future__ import annotations

import base64

import httpx
import pytest

import api.media as media
import api.media.speech as speech
from api.media.tests.helpers import (
    BASE,
    KEY,
    bytes_reply,
    cfg,
    error_reply,
    install,
    json_reply,
    make_audio,
    request_json,
    requires_ffmpeg,
    wav_bytes,
    wav_seconds,
)

GENERATION_URL = BASE + "/services/aigc/multimodal-generation/generation"
SYNTHESIZER_URL = BASE + "/services/audio/tts/SpeechSynthesizer"
AUDIO_URL = "http://oss.example/audio/a.wav?Expires=1&Signature=abc"
TEXT = "这款防晒霜真的很清爽"


def audio_ok(url=AUDIO_URL, data="") -> httpx.Response:
    """语音合成成功时的响应（结构照官方文档的示例）。"""
    return json_reply(
        {
            "request_id": "req-1",
            "output": {"finish_reason": "stop", "audio": {"data": data, "url": url, "id": "audio_1", "expires_at": 1795794025}},
            "usage": {"characters": 20},
        }
    )


def no_ffmpeg(monkeypatch) -> None:
    monkeypatch.setenv("FFMPEG_BIN", "no-such-ffmpeg-binary")
    monkeypatch.setenv("FFPROBE_BIN", "no-such-ffprobe-binary")


# ---------- 千问 TTS：多模态生成接口 ----------


def test_qwen_tts_request_and_result():
    upstream = install(audio_ok(), bytes_reply(wav_bytes(1.5), "audio/wav"))
    result = media.synthesize_speech(cfg(), TEXT)
    post, get = upstream.requests
    assert post.method == "POST"
    assert str(post.url) == GENERATION_URL
    assert post.headers["authorization"] == f"Bearer {KEY}"
    # 非流式调用：不带 SSE 和异步请求头
    assert "x-dashscope-sse" not in post.headers
    assert "x-dashscope-async" not in post.headers
    assert request_json(post) == {"model": "qwen3-tts-flash", "input": {"text": TEXT, "voice": "Cherry", "language_type": "Chinese"}}
    assert str(get.url) == AUDIO_URL
    assert "authorization" not in get.headers
    assert result.mime == "audio/wav"
    assert result.model == "qwen3-tts-flash"
    assert result.duration_ms == pytest.approx(1500, abs=30)
    assert wav_seconds(result.data) == pytest.approx(1.5, abs=0.01)


def test_voice_argument_overrides_config_and_english_has_no_language_hint():
    upstream = install(audio_ok(), bytes_reply(wav_bytes(1.0)))
    media.synthesize_speech(cfg(), "Hello world", voice="Ethan")
    assert request_json(upstream.requests[0])["input"] == {"text": "Hello world", "voice": "Ethan"}


def test_text_whitespace_is_collapsed():
    upstream = install(audio_ok(), bytes_reply(wav_bytes(1.0)))
    media.synthesize_speech(cfg(), "  第一句。\n\n第二句。  ")
    assert request_json(upstream.requests[0])["input"]["text"] == "第一句。 第二句。"


# ---------- Qwen-Audio-TTS、CosyVoice：语音合成接口 ----------


@pytest.mark.parametrize(
    "model, voice",
    [("qwen-audio-3.1-tts-flash", "longanhuan_v3.1"), ("cosyvoice-v3-flash", "longanyang"), ("cosyvoice-v3.5-plus", "my-cloned-voice")],
)
def test_synthesizer_endpoint_request(model, voice):
    upstream = install(audio_ok(), bytes_reply(wav_bytes(1.0)))
    result = media.synthesize_speech(cfg(tts_model=model, tts_voice=voice), TEXT)
    post = upstream.requests[0]
    assert str(post.url) == SYNTHESIZER_URL
    assert post.headers["authorization"] == f"Bearer {KEY}"
    assert request_json(post) == {"model": model, "input": {"text": TEXT, "voice": voice, "format": "wav", "sample_rate": 24000}}
    assert result.model == model
    assert result.mime == "audio/wav"


def test_endpoint_choice_by_model_name():
    assert speech.uses_generation_endpoint("qwen3-tts-flash") is True
    assert speech.uses_generation_endpoint("qwen-tts-flash") is True
    assert speech.uses_generation_endpoint("Qwen3-TTS-Flash-2025-11-27") is True
    assert speech.uses_generation_endpoint("qwen-audio-3.0-tts-plus") is False
    assert speech.uses_generation_endpoint("cosyvoice-v2") is False


# ---------- 结果的格式和时长 ----------


@requires_ffmpeg
def test_mp3_result_is_kept_and_measured(tmp_path):
    source = make_audio(tmp_path / "voice.mp3", seconds=2.0, codec="libmp3lame")
    mp3 = open(source, "rb").read()
    install(audio_ok(), bytes_reply(mp3, "audio/mpeg"))
    result = media.synthesize_speech(cfg(), TEXT)
    assert result.mime == "audio/mpeg"
    assert result.data == mp3
    assert result.duration_ms == pytest.approx(2000, abs=120)


@requires_ffmpeg
@pytest.mark.parametrize("name, codec", [("voice.m4a", "aac"), ("voice.flac", "flac")])
def test_other_formats_are_converted_to_mp3(tmp_path, name, codec):
    source = make_audio(tmp_path / name, seconds=1.5, codec=codec)
    install(audio_ok(), bytes_reply(open(source, "rb").read()))
    result = media.synthesize_speech(cfg(), TEXT)
    assert result.mime == "audio/mpeg"
    assert media.sniff(result.data[:32]) == ("audio", "audio/mpeg")
    assert result.duration_ms == pytest.approx(1500, abs=150)


def test_without_ffmpeg_wav_is_measured_by_wave_module(monkeypatch):
    no_ffmpeg(monkeypatch)
    install(audio_ok(), bytes_reply(wav_bytes(2.5, rate=16000, channels=2)))
    result = media.synthesize_speech(cfg(), TEXT)
    assert result.mime == "audio/wav"
    assert result.duration_ms == 2500


def test_without_ffmpeg_mp3_duration_is_estimated_from_text(monkeypatch):
    no_ffmpeg(monkeypatch)
    # 一个以 ID3 开头的假 mp3：没有 ffprobe 时量不了，按每秒 4 个字估算
    install(audio_ok(), bytes_reply(b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 200))
    result = media.synthesize_speech(cfg(), "一二三四五六七八九十一二")
    assert result.mime == "audio/mpeg"
    assert result.duration_ms == 3000


def test_without_ffmpeg_unknown_format_cannot_be_converted(monkeypatch):
    no_ffmpeg(monkeypatch)
    install(audio_ok(), bytes_reply(b"OggS" + b"\x00" * 200))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(), TEXT)
    assert "ffmpeg" in str(caught.value)


@requires_ffmpeg
def test_garbage_audio_is_media_failed():
    install(audio_ok(), bytes_reply(b"<html>this is not audio at all</html>" * 10))
    with pytest.raises(media.MediaFailed) as caught:
        media.synthesize_speech(cfg(), TEXT)
    assert caught.value.message == "生成的配音文件打不开，请重试"


def test_inline_wav_data_without_url():
    encoded = base64.b64encode(wav_bytes(1.0)).decode("ascii")
    upstream = install(audio_ok(url="", data=encoded))
    result = media.synthesize_speech(cfg(), TEXT)
    assert upstream.calls == 1
    assert result.mime == "audio/wav"
    assert wav_seconds(result.data) == pytest.approx(1.0, abs=0.01)


def test_inline_raw_pcm_is_wrapped_as_wav():
    # 只给了裸的采样数据：按 24k 单声道 16 位包成 wav
    pcm = b"\x10\x00" * 24000
    install(audio_ok(url="", data=base64.b64encode(pcm).decode("ascii")))
    result = media.synthesize_speech(cfg(), TEXT)
    assert result.mime == "audio/wav"
    assert wav_seconds(result.data) == pytest.approx(1.0, abs=0.01)


# ---------- 长文字分段 ----------


def test_long_text_is_split_and_joined():
    sentence = "这是一句用来凑长度的话，一共二十个字左右吧。"
    content = sentence * 40
    upstream = install(lambda request: audio_ok() if request.method == "POST" else bytes_reply(wav_bytes(1.0)))
    result = media.synthesize_speech(cfg(), content)
    posts = [request for request in upstream.requests if request.method == "POST"]
    assert len(posts) >= 3
    pieces = [request_json(request)["input"]["text"] for request in posts]
    # 每段都不超过上限（一个汉字算 2），都在句末断开，拼起来还是原文
    assert all(speech._units(piece) <= speech.CHUNK_UNITS for piece in pieces)
    assert all(piece.endswith("。") for piece in pieces)
    assert "".join(pieces) == content
    assert result.mime == "audio/wav"
    assert wav_seconds(result.data) == pytest.approx(len(posts) * 1.0, abs=0.05)
    assert result.duration_ms == pytest.approx(len(posts) * 1000, abs=80)


def test_split_text_without_punctuation():
    content = "字" * 700
    pieces = speech.split_text(content, 560)
    assert "".join(pieces) == content
    assert all(speech._units(piece) <= 560 for piece in pieces)
    assert speech.split_text("短短一句。", 560) == ["短短一句。"]


# ---------- 失败 ----------


def test_not_configured_and_unsupported_models():
    upstream = install(audio_ok())
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(tts_model=""), TEXT)
    assert str(caught.value) == "还没有配置配音服务"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(tts_voice=""), TEXT)
    assert str(caught.value) == "还没有配置配音音色"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(enabled=False), TEXT)
    assert str(caught.value) == "媒体服务已停用"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(tts_model="qwen3-tts-flash-realtime"), TEXT)
    assert "实时" in str(caught.value)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(tts_model="MiniMax/speech-2.8-hd"), TEXT)
    assert "暂不支持" in str(caught.value)
    with pytest.raises(media.MediaFailed):
        media.synthesize_speech(cfg(), "   ")
    assert upstream.calls == 0


def test_auth_failure_is_not_retried():
    upstream = install(error_reply(401, "InvalidApiKey"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(), TEXT)
    assert str(caught.value) == "媒体服务的密钥无效或没有权限"
    assert upstream.calls == 1


def test_rate_limit_then_success_and_persistent_failure():
    upstream = install(error_reply(429, "Throttling"), audio_ok(), bytes_reply(wav_bytes(1.0)))
    assert media.synthesize_speech(cfg(), TEXT).mime == "audio/wav"
    assert upstream.calls == 3
    failing = install(httpx.Response(503, text="busy"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(), TEXT)
    assert str(caught.value) == "配音服务暂时不可用，请稍后再试"
    assert caught.value.temporary is True
    assert failing.calls == 2


def test_moderation_and_bad_voice():
    install(error_reply(400, "DataInspectionFailed", "Input data may contain inappropriate content."))
    with pytest.raises(media.MediaFailed) as caught:
        media.synthesize_speech(cfg(), TEXT)
    assert str(caught.value) == "这段描述没有通过内容审核，换个说法再试"
    install(error_reply(400, "InvalidParameter", "Request voice is invalid!"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(tts_voice="NoSuchVoice"), TEXT)
    assert str(caught.value) == "配音服务返回错误（HTTP 400 InvalidParameter），请检查接口地址和型号"


@pytest.mark.parametrize(
    "reply",
    [
        json_reply({"output": {"audio": {"url": "", "data": ""}}}),
        json_reply({"output": {"finish_reason": "stop"}}),
        json_reply({"request_id": "x"}),
    ],
)
def test_response_without_audio(reply):
    install(reply)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.synthesize_speech(cfg(), TEXT)
    assert str(caught.value) == "配音服务返回的内容格式不对，请检查接口地址"
