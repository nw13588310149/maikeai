"""文生视频、图生视频：创建任务和轮询（假上游）。"""

from __future__ import annotations

import base64
import io

import httpx
import pytest
from PIL import Image

import api.media as media
import api.media.video as video
from api.media.tests.helpers import BASE, KEY, cfg, error_reply, install, jpeg_bytes, json_reply, png_bytes, request_json

CREATE_URL = BASE + "/services/aigc/video-generation/video-synthesis"
TASK_ID = "0385dc79-5ff8-4d82-bcb6-000000000001"
TASK_URL = BASE + "/tasks/" + TASK_ID
VIDEO_URL = "https://oss.example/result/v.mp4?Expires=1&Signature=abc"
PROMPT = "一只小猫在月光下奔跑"


def created(task_id=TASK_ID) -> httpx.Response:
    return json_reply({"output": {"task_status": "PENDING", "task_id": task_id}, "request_id": "req-1"})


def task(status, **extra) -> httpx.Response:
    return json_reply({"request_id": "req-2", "output": {"task_id": TASK_ID, "task_status": status, **extra}})


def frame_from(url: str) -> Image.Image:
    assert url.startswith("data:image/jpeg;base64,")
    return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))


# ---------- 创建任务：文生视频 ----------


def test_text_to_video_new_protocol():
    upstream = install(created())
    task_id = media.start_video(cfg(), PROMPT)
    assert task_id == TASK_ID
    request = upstream.requests[0]
    assert request.method == "POST"
    assert str(request.url) == CREATE_URL
    assert request.headers["authorization"] == f"Bearer {KEY}"
    # 视频生成只支持异步调用，必须带这个请求头
    assert request.headers["x-dashscope-async"] == "enable"
    assert request_json(request) == {
        "model": "wan2.7-t2v",
        "input": {"prompt": PROMPT},
        "parameters": {"resolution": "720P", "ratio": "9:16", "duration": 5},
    }
    assert upstream.calls == 1


def test_seconds_argument_and_resolution_setting():
    upstream = install(created())
    media.start_video(cfg(video_model="wan3.0-video", video_resolution="1080P", video_seconds=8), PROMPT, seconds=12)
    body = request_json(upstream.requests[0])
    assert body["model"] == "wan3.0-video"
    assert body["parameters"] == {"resolution": "1080P", "ratio": "9:16", "duration": 12}
    media.start_video(cfg(video_seconds=8), PROMPT)
    assert request_json(upstream.requests[1])["parameters"]["duration"] == 8


@pytest.mark.parametrize(
    "resolution, size",
    [("480P", "480*832"), ("720P", "720*1280"), ("1080P", "1080*1920")],
)
def test_text_to_video_legacy_protocol_uses_size(resolution, size):
    upstream = install(created())
    media.start_video(cfg(video_model="wan2.6-t2v", video_resolution=resolution), PROMPT, seconds=10)
    assert request_json(upstream.requests[0]) == {
        "model": "wan2.6-t2v",
        "input": {"prompt": PROMPT},
        "parameters": {"size": size, "duration": 10},
    }


@pytest.mark.parametrize("model", ["wanx2.1-t2v-turbo", "wan2.2-t2v-plus", "wan2.1-t2v-plus"])
def test_fixed_duration_models_do_not_send_duration(model):
    upstream = install(created())
    media.start_video(cfg(video_model=model), PROMPT, seconds=10)
    assert request_json(upstream.requests[0])["parameters"] == {"size": "720*1280"}


def test_legacy_model_with_unknown_resolution():
    upstream = install(created())
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(cfg(video_model="wan2.6-t2v", video_resolution="540P"), PROMPT)
    assert str(caught.value) == "视频分辨率只能填 480P、720P 或 1080P"
    assert upstream.calls == 0


def test_model_generation_detection():
    assert video.is_legacy_model("wan2.6-t2v") is True
    assert video.is_legacy_model("wanx2.1-i2v-turbo") is True
    assert video.is_legacy_model("WAN2.5-t2v-preview") is True
    assert video.is_legacy_model("wan2.7-t2v-2026-06-12") is False
    assert video.is_legacy_model("wan3.0-video-prime") is False


# ---------- 创建任务：图生视频 ----------


def test_image_to_video_new_protocol():
    upstream = install(created())
    task_id = media.start_video(cfg(), PROMPT, image=png_bytes(600, 800), seconds=6)
    assert task_id == TASK_ID
    body = request_json(upstream.requests[0])
    # 有图片时用图生视频型号
    assert body["model"] == "wan2.7-i2v"
    assert body["input"]["prompt"] == PROMPT
    media_items = body["input"]["media"]
    assert len(media_items) == 1 and media_items[0]["type"] == "first_frame"
    frame = frame_from(media_items[0]["url"])
    assert frame.format == "JPEG" and frame.size == (600, 800)
    # 成片比例跟着首帧走，不传 ratio
    assert body["parameters"] == {"resolution": "720P", "duration": 6}
    assert "img_url" not in body["input"]


def test_image_to_video_legacy_protocol():
    upstream = install(created())
    media.start_video(cfg(video_i2v_model="wan2.6-i2v-flash"), PROMPT, image=jpeg_bytes(400, 300))
    body = request_json(upstream.requests[0])
    assert body["model"] == "wan2.6-i2v-flash"
    assert frame_from(body["input"]["img_url"]).size == (400, 300)
    assert "media" not in body["input"]
    assert body["parameters"] == {"resolution": "720P", "duration": 5}


def test_first_frame_is_normalized():
    upstream = install(created())
    # 带透明通道、按 EXIF 要旋转、尺寸很大的图：摆正、铺白底、缩小后再传
    media.start_video(cfg(), "", image=jpeg_bytes(3000, 1000, exif_orientation=6))
    body = request_json(upstream.requests[0])
    frame = frame_from(body["input"]["media"][0]["url"])
    assert frame.size == (683, 2048)
    # 图生视频可以不写描述
    assert "prompt" not in body["input"]
    media.start_video(cfg(), PROMPT, image=png_bytes(300, 300, (0, 0, 0, 0), mode="RGBA"))
    transparent = frame_from(request_json(upstream.requests[1])["input"]["media"][0]["url"])
    assert min(transparent.convert("RGB").getpixel((150, 150))) > 240


def test_bad_first_frame():
    upstream = install(created())
    with pytest.raises(media.MediaFailed) as caught:
        media.start_video(cfg(), PROMPT, image=b"this is not an image")
    assert str(caught.value) == "这张图片打不开，换一张再试"
    with pytest.raises(media.MediaFailed) as caught:
        media.start_video(cfg(), PROMPT, image=png_bytes(100, 100))
    assert str(caught.value) == "这张图片太小了，换一张清晰些的再试"
    assert upstream.calls == 0


def test_missing_models():
    upstream = install(created())
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(cfg(video_model=""), PROMPT)
    assert str(caught.value) == "还没有配置视频生成服务"
    # 只配了文生视频型号时，图生视频用不了
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(cfg(video_i2v_model=""), PROMPT, image=png_bytes(600, 800))
    assert str(caught.value) == "还没有配置视频生成服务"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(cfg(enabled=False), PROMPT)
    assert str(caught.value) == "媒体服务已停用"
    with pytest.raises(media.MediaFailed):
        media.start_video(cfg(), "   ")
    assert upstream.calls == 0


# ---------- 创建任务：失败 ----------


def test_create_auth_failure_is_not_retried():
    upstream = install(error_reply(401, "InvalidApiKey", "No API-key provided."))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(cfg(), PROMPT)
    assert str(caught.value) == "媒体服务的密钥无效或没有权限"
    assert upstream.calls == 1


def test_create_rate_limited_then_success():
    upstream = install(error_reply(429, "Throttling.RateQuota"), created())
    assert media.start_video(cfg(), PROMPT) == TASK_ID
    assert upstream.calls == 2


def test_create_upstream_down():
    upstream = install(httpx.ConnectTimeout("timeout"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(cfg(), PROMPT)
    assert str(caught.value) == "视频生成服务暂时不可用，请稍后再试"
    assert caught.value.temporary is True
    assert upstream.calls == 2


def test_create_rejected_by_moderation():
    upstream = install(error_reply(400, "DataInspectionFailed", "Input data may contain inappropriate content."))
    with pytest.raises(media.MediaFailed) as caught:
        media.start_video(cfg(), PROMPT)
    assert str(caught.value) == "这段描述没有通过内容审核，换个说法再试"
    assert upstream.calls == 1


@pytest.mark.parametrize(
    "reply",
        [
            json_reply({"output": {"task_status": "PENDING"}}),
            json_reply({"output": {"task_id": "../../etc/passwd"}}),
            json_reply({"request_id": "x"}),
        ],
)
def test_create_without_usable_task_id(reply):
    install(reply)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(cfg(), PROMPT)
    assert str(caught.value) == "视频生成服务返回的内容格式不对，请检查接口地址"


# ---------- 轮询 ----------


@pytest.mark.parametrize("status", ["PENDING", "RUNNING", "pending", "SOMETHING_NEW"])
def test_poll_pending_states(status):
    upstream = install(task(status))
    assert media.poll_video(cfg(), TASK_ID) == media.VideoTask(state="pending")
    request = upstream.requests[0]
    assert request.method == "GET"
    assert str(request.url) == TASK_URL
    assert request.headers["authorization"] == f"Bearer {KEY}"


def test_poll_succeeded():
    install(task("SUCCEEDED", video_url=VIDEO_URL, orig_prompt=PROMPT))
    assert media.poll_video(cfg(), TASK_ID) == media.VideoTask(state="done", url=VIDEO_URL)


def test_poll_succeeded_without_url():
    install(task("SUCCEEDED"))
    result = media.poll_video(cfg(), TASK_ID)
    assert result.state == "failed"
    assert result.error == "视频生成完了，但没有拿到成片，请重新生成"


@pytest.mark.parametrize(
    "reply, expected",
    [
        (task("FAILED", code="DataInspectionFailed", message="Output data may contain inappropriate content."), "这段描述没有通过内容审核，换个说法再试"),
        (task("FAILED", code="IPInfringementSuspect", message="suspected"), "这段描述可能涉及受版权保护的角色或作品，换个说法再试"),
        (task("FAILED", code="InvalidParameter", message="The size is not match xxxxxx"), "这段视频没有生成成功，请稍后重试或换个描述"),
        (task("FAILED"), "这段视频没有生成成功，请稍后重试或换个描述"),
        (task("CANCELED"), "视频生成任务被取消了，请重新生成"),
        (task("UNKNOWN"), "视频生成任务不存在或已经过期，请重新生成"),
    ],
)
def test_poll_failed_states(reply, expected):
    install(reply)
    result = media.poll_video(cfg(), TASK_ID)
    assert result.state == "failed"
    assert result.url == ""
    # error 是写给商家看的话，不带上游原文
    assert result.error == expected


def test_full_task_lifecycle():
    upstream = install(created(), task("PENDING"), task("RUNNING"), task("SUCCEEDED", video_url=VIDEO_URL))
    task_id = media.start_video(cfg(), PROMPT)
    states = [media.poll_video(cfg(), task_id).state for _ in range(3)]
    assert states == ["pending", "pending", "done"]
    assert [request.method for request in upstream.requests] == ["POST", "GET", "GET", "GET"]


def test_poll_problems_raise_and_do_not_fail_the_task():
    upstream = install(httpx.Response(500, text="oops"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.poll_video(cfg(), TASK_ID)
    assert str(caught.value) == "视频生成服务暂时不可用，请稍后再试"
    assert caught.value.temporary is True
    assert upstream.calls == 2
    recovered = install(httpx.ReadTimeout("slow"), task("RUNNING"))
    assert media.poll_video(cfg(), TASK_ID).state == "pending"
    assert recovered.calls == 2
    denied = install(error_reply(403, "AccessDenied"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.poll_video(cfg(), TASK_ID)
    assert str(caught.value) == "媒体服务的密钥无效或没有权限"
    assert denied.calls == 1


@pytest.mark.parametrize("task_id", ["", "a/b", "../x", "id with space", "x" * 200, "id?query=1"])
def test_poll_with_malformed_task_id_sends_nothing(task_id):
    upstream = install(task("RUNNING"))
    result = media.poll_video(cfg(), task_id)
    assert result.state == "failed"
    assert result.error == "视频生成任务号不正确，请重新生成"
    assert upstream.calls == 0


def test_poll_works_with_only_image_to_video_model():
    install(task("RUNNING"))
    assert media.poll_video(cfg(video_model=""), TASK_ID).state == "pending"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.poll_video(cfg(video_model="", video_i2v_model=""), TASK_ID)
    assert str(caught.value) == "还没有配置视频生成服务"
