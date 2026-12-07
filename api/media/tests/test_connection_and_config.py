"""后台「测试连接」和配置合成。"""

from __future__ import annotations

import httpx
import pytest

import api.media as media
import api.media.check as check
from api.media.tests.helpers import BASE, bytes_reply, cfg, error_reply, install, json_reply, png_bytes, request_json, wav_bytes

IMAGE_URL = "https://oss.example/a.png"
AUDIO_URL = "https://oss.example/a.wav"


def image_ok() -> httpx.Response:
    return json_reply({"output": {"choices": [{"message": {"content": [{"image": IMAGE_URL}]}}]}})


def audio_ok() -> httpx.Response:
    return json_reply({"output": {"audio": {"url": AUDIO_URL, "data": ""}}})


# ---------- test_connection ----------


@pytest.mark.parametrize(
    "model, size",
    [
        ("wan2.6-t2i", "1280*1280"),
        ("wan2.7-image-pro", "768*768"),
        ("qwen-image-2.0", "512*512"),
        # 不认识的型号用配置里的尺寸
        ("z-image-turbo", "1104*1472"),
    ],
)
def test_image_connection_draws_the_smallest_picture(model, size):
    upstream = install(image_ok(), bytes_reply(png_bytes(32, 32)))
    result = media.test_connection(cfg(image_model=model), "image")
    assert result["ok"] is True
    assert result["model"] == model
    assert result["error"] == ""
    assert isinstance(result["latency_ms"], int) and result["latency_ms"] >= 0
    body = request_json(upstream.requests[0])
    assert body["parameters"] == {"n": 1, "size": size}
    # 真的走完了「生成、下载、解码」整条路
    assert upstream.calls == 2


def test_image_connection_with_legacy_model_uses_task_protocol():
    upstream = install(
        json_reply({"output": {"task_id": "t1", "task_status": "PENDING"}}),
        json_reply({"output": {"task_id": "t1", "task_status": "SUCCEEDED", "results": [{"url": IMAGE_URL}]}}),
        bytes_reply(png_bytes(32, 32)),
    )
    result = media.test_connection(cfg(image_model="wanx2.1-t2i-turbo"), "image")
    assert result["ok"] is True
    assert request_json(upstream.requests[0])["parameters"]["size"] == "512*512"


def test_tts_connection_synthesizes_two_characters():
    upstream = install(audio_ok(), bytes_reply(wav_bytes(0.5)))
    result = media.test_connection(cfg(), "tts")
    assert result == {"ok": True, "model": "qwen3-tts-flash", "latency_ms": result["latency_ms"], "error": "", "note": ""}
    assert request_json(upstream.requests[0])["input"]["text"] == "你好"


def test_video_connection_only_checks_configuration():
    upstream = install(image_ok())
    result = media.test_connection(cfg(), "video")
    assert result["ok"] is True
    assert result["model"] == "wan2.7-t2v"
    assert result["error"] == ""
    assert "视频生成按条计费，这里不实际生成" in result["note"]
    missing = media.test_connection(cfg(video_i2v_model=""), "video")
    assert missing["ok"] is True
    assert "图生视频型号还没有填" in missing["note"]
    # 视频按条计费：测试连接不发任何请求
    assert upstream.calls == 0


@pytest.mark.parametrize(
    "config, kind, error",
    [
        (cfg(image_model=""), "image", "还没有配置配图服务"),
        (cfg(tts_model=""), "tts", "还没有配置配音服务"),
        (cfg(tts_voice=""), "tts", "还没有配置配音音色"),
        (cfg(video_model=""), "video", "还没有配置视频生成服务"),
        (cfg(enabled=False), "image", "媒体服务已停用"),
        (cfg(enabled=False), "video", "媒体服务已停用"),
        (cfg(api_key=""), "video", "还没有配置媒体服务的密钥"),
        (cfg(base_url="not a url"), "video", "媒体服务的接口地址不正确"),
    ],
)
def test_connection_reports_configuration_problems(config, kind, error):
    upstream = install(image_ok())
    result = media.test_connection(config, kind)
    assert result["ok"] is False
    assert result["error"] == error
    assert upstream.calls == 0


def test_connection_reports_upstream_problems_without_raising():
    install(error_reply(401, "InvalidApiKey"))
    assert media.test_connection(cfg(), "image")["error"] == "媒体服务的密钥无效或没有权限"
    install(httpx.ConnectError("refused"))
    assert media.test_connection(cfg(), "tts")["error"] == "配音服务暂时不可用，请稍后再试"
    install(error_reply(400, "DataInspectionFailed", "Input data may contain inappropriate content."))
    assert media.test_connection(cfg(), "image")["ok"] is False


def test_connection_never_raises(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(check, "generate_image", broken)
    result = media.test_connection(cfg(), "image")
    assert result["ok"] is False
    assert result["error"] == "媒体服务测试失败，请检查配置"
    assert "unexpected" not in result["error"]


def test_connection_unknown_kind():
    result = media.test_connection(cfg(), "music")
    assert result["ok"] is False
    assert result["model"] == ""
    assert "不认识的测试项目" in result["error"]


# ---------- config_from_settings ----------


def test_config_from_full_settings():
    settings = {
        "base_url": " https://ws-1.cn-beijing.maas.aliyuncs.com/api/v1 ",
        "api_key_enc": "ignored-here",
        "image_model": "wan2.6-t2i",
        "image_size": "960x1696",
        "tts_model": "qwen3-tts-flash",
        "tts_voice": "Cherry",
        "video_model": "wan2.7-t2v",
        "video_i2v_model": "wan2.7-i2v",
        "video_resolution": "1080p",
        "video_seconds": "8",
        "enabled": True,
        "storage_mb": 2048,
        "video_clips_per_day": 3,
    }
    config = media.config_from_settings(settings, " sk-abc ", {})
    assert config == media.MediaConfig(
        base_url="https://ws-1.cn-beijing.maas.aliyuncs.com/api/v1",
        api_key="sk-abc",
        image_model="wan2.6-t2i",
        image_size="960*1696",
        tts_model="qwen3-tts-flash",
        tts_voice="Cherry",
        video_model="wan2.7-t2v",
        video_i2v_model="wan2.7-i2v",
        video_resolution="1080P",
        video_seconds=8,
        timeout=120.0,
        enabled=True,
        fake=False,
    )


def test_config_defaults_have_no_models():
    config = media.config_from_settings({}, "", {})
    # 型号只来自后台的填写，代码里没有默认型号
    assert (config.image_model, config.tts_model, config.tts_voice, config.video_model, config.video_i2v_model) == ("", "", "", "", "")
    assert config.base_url == ""
    assert config.image_size == "1104*1472"
    assert config.video_resolution == "720P"
    assert config.video_seconds == 5
    assert config.timeout == 120.0
    assert config.enabled is True
    assert config.fake is False
    assert media.config_from_settings(None, "k", {}).api_key == "k"


def test_config_fake_switch():
    assert media.config_from_settings({}, "k", {"LLM_FAKE": "1"}).fake is True
    assert media.config_from_settings({}, "k", {"LLM_FAKE": "0"}).fake is False
    assert media.config_from_settings({"base_url": "https://media.test/api/v1"}, "k", {}).fake is True
    assert media.config_from_settings({"base_url": "http://[bad"}, "k", {}).fake is False


def test_config_api_key_falls_back_to_llm_key():
    assert media.config_from_settings({}, "", {"LLM_API_KEY": "sk-llm"}).api_key == "sk-llm"
    assert media.config_from_settings({}, "sk-media", {"LLM_API_KEY": "sk-llm"}).api_key == "sk-media"


@pytest.mark.parametrize(
    "value, expected",
    [(True, True), (False, False), ("false", False), ("0", False), ("TRUE", True), (0, False), (None, True), ("", True)],
)
def test_config_enabled_values(value, expected):
    assert media.config_from_settings({"enabled": value}, "k", {}).enabled is expected


@pytest.mark.parametrize(
    "settings, field, expected",
    [
        ({"video_seconds": "abc"}, "video_seconds", 5),
        ({"video_seconds": 0}, "video_seconds", 5),
        ({"video_seconds": 999}, "video_seconds", 30),
        ({"video_seconds": 7.9}, "video_seconds", 7),
        ({"timeout": "bad"}, "timeout", 120.0),
        ({"timeout": 45}, "timeout", 45.0),
        ({"timeout": -3}, "timeout", 120.0),
        ({"image_size": ""}, "image_size", "1104*1472"),
        ({"image_size": "1280 × 1280"}, "image_size", "1280*1280"),
        ({"image_size": "2K"}, "image_size", "2K"),
        ({"video_resolution": ""}, "video_resolution", "720P"),
        ({"video_resolution": 480}, "video_resolution", "480P"),
        ({"image_model": None}, "image_model", ""),
        ({"image_model": "  qwen-image-2.0  "}, "image_model", "qwen-image-2.0"),
    ],
)
def test_config_tolerates_bad_values(settings, field, expected):
    assert getattr(media.config_from_settings(settings, "k", {}), field) == expected


def test_real_config_goes_to_configured_base_url():
    upstream = install(image_ok(), bytes_reply(png_bytes()))
    config = media.config_from_settings({"base_url": BASE, "image_model": "wan2.6-t2i"}, "sk-from-settings", {})
    media.generate_image(config, "测试")
    assert str(upstream.requests[0].url).startswith(BASE)
    assert upstream.requests[0].headers["authorization"] == "Bearer sk-from-settings"
