"""后台「测试连接」用的检查。"""

from __future__ import annotations

import time

from . import ark, client, kdai
from .image import generate_image, smallest_size
from .speech import synthesize_speech
from .types import MediaConfig, MediaError

KINDS = ("image", "tts", "video")

TEST_IMAGE_PROMPT = "白色桌面上放着一个红苹果"
TEST_SPEECH_TEXT = "你好"

MSG_UNKNOWN_KIND = "不认识的测试项目，只能测试配图、配音或视频生成"
MSG_TEST_FAILED = "媒体服务测试失败，请检查配置"
NOTE_VIDEO = "视频生成按条计费，这里不实际生成，只检查了配置是否齐全"
NOTE_VIDEO_NO_I2V = "视频生成按条计费，这里不实际生成，只检查了配置是否齐全。图生视频型号还没有填，用图片生成视频时会用不了"


def test_connection(cfg: MediaConfig, kind: str) -> dict:
    """检查某一项媒体服务能不能用，返回 {ok, model, latency_ms, error, note}，不抛异常。

    image 真的画一张最小尺寸的图；tts 合成两个字；video 只检查配置齐全（视频生成按条计费，不实际生成）。
    note 是补充说明，只有 video 会填。假实现直接返回成功。
    """
    model = _model(cfg, kind)
    if kind not in KINDS:
        return _result(False, model, 0, MSG_UNKNOWN_KIND)
    if cfg.fake:
        return _result(True, model or "fake", 0, "", _video_note(cfg) if kind == "video" else "")
    started = time.perf_counter()
    error = ""
    note = ""
    try:
        if kind == "image":
            model = generate_image(cfg, TEST_IMAGE_PROMPT, size=smallest_size(cfg.image_model)).model
        elif kind == "tts":
            model = synthesize_speech(cfg, TEST_SPEECH_TEXT).model
        elif kdai.is_kdai_model(cfg.video_model):
            client.ensure_ready(kdai.kdai_config(cfg), cfg.video_model, client.SERVICE_VIDEO)
            # 聚合站的型号说明不收费：顺手核对两个视频型号在聚合站上都有
            for name in (cfg.video_model, cfg.video_i2v_model):
                if kdai.is_kdai_model(name):
                    kdai.model_params(cfg, name, client.SERVICE_VIDEO)
            note = _video_note(cfg)
        else:
            ready = ark.ark_config(cfg) if ark.is_ark_model(cfg.video_model) else cfg
            client.ensure_ready(ready, cfg.video_model, client.SERVICE_VIDEO)
            note = _video_note(cfg)
    except MediaError as exc:
        # 与正式调用用同一套文案：已停用、还没有配置、密钥无效等
        error = exc.message or str(exc)
    except Exception:  # noqa: BLE001 - 这个函数约定不抛异常
        error = MSG_TEST_FAILED
    latency_ms = int((time.perf_counter() - started) * 1000)
    return _result(not error, model, latency_ms, error, note)


def _model(cfg: MediaConfig, kind: str) -> str:
    if kind == "image":
        return cfg.image_model or ""
    if kind == "tts":
        return cfg.tts_model or ""
    if kind == "video":
        return cfg.video_model or ""
    return ""


def _video_note(cfg: MediaConfig) -> str:
    return NOTE_VIDEO if (cfg.video_i2v_model or "").strip() else NOTE_VIDEO_NO_I2V


def _result(ok: bool, model: str, latency_ms: int, error: str, note: str = "") -> dict:
    return {"ok": ok, "model": model, "latency_ms": latency_ms, "error": error, "note": note}
