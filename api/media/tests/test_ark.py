"""火山方舟：Seedream 生图、Seedance 生视频（假上游）。核对转发规则、请求体，以及各种失败时的文案。"""

from __future__ import annotations

import httpx
import pytest

import api.media as media
from api.media import ark
from api.media.tests.helpers import KEY, bytes_reply, cfg, install, jpeg_bytes, json_reply, png_bytes, request_json

ARK_BASE = "https://ark.example/api/v3"
ARK_KEY = "ark-test-key"
IMAGE_MODEL = "doubao-seedream-5-5-261028"
VIDEO_MODEL = "doubao-seedance-2-5-260628"
IMAGE_URL = "https://tos.example/a.jpeg?X-Tos-Signature=abc"
VIDEO_URL = "https://tos.example/v.mp4?X-Tos-Signature=abc"
PROMPT = "白色桌面上的一瓶护手霜，柔和的晨光"


def ark_cfg(**overrides) -> media.MediaConfig:
    data = {"ark_base_url": ARK_BASE, "ark_api_key": ARK_KEY, "image_model": IMAGE_MODEL, "video_model": VIDEO_MODEL}
    data.update(overrides)
    return cfg(**data)


def image_ok(url=IMAGE_URL) -> httpx.Response:
    return json_reply({"model": IMAGE_MODEL, "created": 1, "data": [{"url": url, "size": "1776x2368"}], "usage": {"generated_images": 1}})


def ark_error(status, code, message="upstream secret detail") -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message, "type": "BadRequest"}})


def test_is_ark_model():
    assert media.is_ark_model("doubao-seedream-5-5-261028")
    assert media.is_ark_model(" Doubao-Seedance-2-5-260628 ")
    assert not media.is_ark_model("wan2.6-t2i")
    assert not media.is_ark_model("")


# ---------- 生图 ----------


def test_image_routes_to_ark_with_ark_key():
    upstream = install(image_ok(), bytes_reply(png_bytes(300, 400), "image/png"))
    results = media.generate_images(ark_cfg(), PROMPT, size="1776x2368")
    post, get = upstream.requests
    assert str(post.url) == ARK_BASE + "/images/generations"
    assert post.headers["authorization"] == f"Bearer {ARK_KEY}"
    body = request_json(post)
    assert body == {
        "model": IMAGE_MODEL,
        "prompt": PROMPT,
        "size": "1776x2368",
        "response_format": "url",
        "output_format": "jpeg",
        "watermark": False,
    }
    # Seedream 5.5 传了组图参数会报 400
    assert "sequential_image_generation" not in body
    assert str(get.url) == IMAGE_URL
    assert len(results) == 1
    assert results[0].mime == "image/jpeg"
    assert results[0].model == IMAGE_MODEL


def test_image_without_ark_key_is_not_configured():
    install(image_ok())
    with pytest.raises(media.MediaUnavailable):
        media.generate_images(ark_cfg(ark_api_key=""), PROMPT)


def test_bailian_model_still_uses_bailian_key():
    upstream = install(
        json_reply({"output": {"choices": [{"message": {"content": [{"image": IMAGE_URL}]}}]}}),
        bytes_reply(png_bytes(120, 160), "image/png"),
    )
    media.generate_images(ark_cfg(), PROMPT, model="wan2.6-t2i")
    assert upstream.requests[0].headers["authorization"] == f"Bearer {KEY}"


def test_image_count_sends_one_request_each():
    picture = bytes_reply(png_bytes(), "image/png")
    upstream = install(image_ok(), picture, image_ok(), picture, image_ok(), picture)
    results = media.generate_images(ark_cfg(), PROMPT, n=3)
    posts = [request for request in upstream.requests if request.method == "POST"]
    assert len(posts) == 3
    assert len(results) == 3


def test_image_partial_success_keeps_what_was_made():
    install(image_ok(), bytes_reply(png_bytes(), "image/png"), ark_error(500, "InternalServiceError"))
    results = media.generate_images(ark_cfg(), PROMPT, n=3)
    assert len(results) == 1


def test_image_refs_become_data_urls():
    upstream = install(image_ok(), bytes_reply(png_bytes(), "image/png"))
    media.generate_images(ark_cfg(), PROMPT, refs=[jpeg_bytes(600, 800), png_bytes(500, 500)])
    images = request_json(upstream.requests[0])["image"]
    assert isinstance(images, list) and len(images) == 2
    assert all(item.startswith("data:image/jpeg;base64,") for item in images)


def test_single_ref_is_a_string():
    upstream = install(image_ok(), bytes_reply(png_bytes(), "image/png"))
    media.generate_images(ark_cfg(), PROMPT, refs=[jpeg_bytes(600, 800)])
    assert request_json(upstream.requests[0])["image"].startswith("data:image/jpeg;base64,")


def test_tiny_ref_is_rejected_before_calling():
    upstream = install(image_ok())
    with pytest.raises(media.MediaFailed):
        media.generate_images(ark_cfg(), PROMPT, refs=[png_bytes(64, 48)])
    assert upstream.calls == 0


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("OutputImageSensitiveContentDetected", "内容审核"),
        ("InputTextSensitiveContentDetected.PolicyViolation", "版权"),
        ("InputImageSensitiveContentDetected.PrivacyInformation", "真人"),
    ],
)
def test_image_rejections(code, message):
    install(ark_error(400, code))
    with pytest.raises(media.MediaFailed) as caught:
        media.generate_images(ark_cfg(), PROMPT)
    assert message in caught.value.message
    assert "secret" not in caught.value.message


@pytest.mark.parametrize(
    ("status", "code", "message"),
    [
        (403, "AccountOverdueError", "欠费"),
        (404, "ModelNotOpen", "开通"),
        (401, "AuthenticationError", "密钥"),
    ],
)
def test_image_account_errors(status, code, message):
    install(ark_error(status, code))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_images(ark_cfg(), PROMPT)
    assert message in caught.value.message
    assert not caught.value.temporary


def test_rate_limit_is_temporary():
    install(ark_error(429, "RateLimitExceeded.EndpointRPMExceeded"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_images(ark_cfg(), PROMPT)
    assert caught.value.temporary


def test_sizes():
    assert media.image_size_for("3:4", "2K", IMAGE_MODEL) == "1776x2368"
    assert media.image_size_for("16:9", "1.5K", IMAGE_MODEL) == "2048x1152"
    assert media.image_size_for("3:4", "1K", "wan2.6-image") == "1104*1472"
    assert ark.ark_size("1K") == "1K"
    assert ark.ark_size("") == "2K"
    # 百炼写法的像素尺寸：换成 x，按 2K 的像素量放大，宽高都是 16 的倍数
    width, height = (int(value) for value in ark.ark_size("1104*1472").split("x"))
    assert width % 16 == 0 and height % 16 == 0
    assert 921600 <= width * height <= 8294400
    assert abs(width / height - 1104 / 1472) < 0.02


# ---------- 生视频 ----------


def test_text_to_video_payload():
    upstream = install(json_reply({"id": "cgt-20261204-abc"}))
    task_id = media.start_video(ark_cfg(), PROMPT, seconds=10, ratio="9:16", resolution="1080P")
    assert task_id == "cgt-20261204-abc"
    post = upstream.requests[0]
    assert str(post.url) == ARK_BASE + "/contents/generations/tasks"
    assert post.headers["authorization"] == f"Bearer {ARK_KEY}"
    assert request_json(post) == {
        "model": VIDEO_MODEL,
        "content": [{"type": "text", "text": PROMPT}],
        "ratio": "9:16",
        "resolution": "1080p",
        "duration": 10,
        "generate_audio": True,
        "watermark": False,
    }


def test_frames_use_adaptive_ratio():
    upstream = install(json_reply({"id": "cgt-1"}))
    media.start_video(
        ark_cfg(), PROMPT, image=jpeg_bytes(800, 800), last_frame=jpeg_bytes(800, 800), model=VIDEO_MODEL, ratio="3:4", seconds=5
    )
    body = request_json(upstream.requests[0])
    assert body["ratio"] == "adaptive"
    roles = [item.get("role") for item in body["content"] if item["type"] == "image_url"]
    assert roles == ["first_frame", "last_frame"]
    assert body["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_bad_resolution_is_rejected_before_calling():
    upstream = install(json_reply({"id": "cgt-1"}))
    with pytest.raises(media.MediaUnavailable):
        media.start_video(ark_cfg(), PROMPT, resolution="8K")
    assert upstream.calls == 0


@pytest.mark.parametrize(
    ("body", "state"),
    [
        ({"id": "cgt-1", "status": "queued"}, "pending"),
        ({"id": "cgt-1", "status": "running"}, "pending"),
        ({"id": "cgt-1", "status": "succeeded", "content": {"video_url": VIDEO_URL}}, "done"),
        ({"id": "cgt-1", "status": "failed", "error": {"code": "OutputVideoSensitiveContentDetected", "message": "x"}}, "failed"),
        ({"id": "cgt-1", "status": "expired"}, "failed"),
        ({"id": "cgt-1", "status": "cancelled"}, "failed"),
    ],
)
def test_poll_states(body, state):
    upstream = install(json_reply(body))
    task = media.poll_video(ark_cfg(), "cgt-1", model=VIDEO_MODEL)
    assert task.state == state
    assert str(upstream.requests[0].url) == ARK_BASE + "/contents/generations/tasks/cgt-1"
    if state == "done":
        assert task.url == VIDEO_URL
    if body["status"] == "failed":
        assert "内容审核" in task.error


def test_poll_without_model_uses_configured_video_model():
    upstream = install(json_reply({"status": "running"}))
    assert media.poll_video(ark_cfg(), "cgt-1").state == "pending"
    assert str(upstream.requests[0].url).startswith(ARK_BASE)


def test_cancel():
    upstream = install(httpx.Response(200, json={}))
    assert media.cancel_video(ark_cfg(), "cgt-1", model=VIDEO_MODEL)
    assert upstream.requests[0].method == "DELETE"
    install(ark_error(400, "InvalidParameter"))
    assert not media.cancel_video(ark_cfg(), "cgt-1", model=VIDEO_MODEL)


def test_default_base_url_and_env_key():
    config = media.config_from_settings({"video_model": VIDEO_MODEL}, "sk-bailian", {"ARK_API_KEY": "ark-env"})
    assert config.ark_api_key == "ark-env"
    upstream = install(json_reply({"id": "cgt-1"}))
    media.start_video(config, PROMPT)
    assert str(upstream.requests[0].url) == ark.DEFAULT_BASE_URL + "/contents/generations/tasks"


def test_video_connection_check_uses_ark_key():
    assert media.test_connection(ark_cfg(), "video")["ok"]
    assert not media.test_connection(ark_cfg(ark_api_key=""), "video")["ok"]
