"""聚合站 kdaiapi：生图、生视频（假上游）。核对转发规则、按型号说明拼出的请求体，以及各种失败时的文案。"""

from __future__ import annotations

import httpx
import pytest

import api.media as media
from api.media import kdai
from api.media.config import config_from_settings
from api.media.tests.helpers import KEY, bytes_reply, cfg, install, jpeg_bytes, json_reply, png_bytes, request_json
import api.media.client as client

KDAI_BASE = "https://kdai.example"
KDAI_KEY = "kd-test-key"
SEEDREAM = "bytedance/seedream-v5.5/text-to-image"
SEEDREAM_EDIT = "bytedance/seedream-v5.5/edit"
NANO = "google/nano-banana-2/text-to-image"
QWEN = "qwen-image-3.0-pro/text-to-image"
WAN_T2V = "alibaba/wan-2.7-t2v"
SEEDANCE = "bytedance/seedance-2.5/image-to-video"
KLING = "kwaivgi/kling-v3.0-pro/image-to-video"
FIRST_ONLY = "acme/first-frame-only/image-to-video"
IMAGE_URL = "https://cdn.example/images/a.png"
VIDEO_URL = "https://cdn.example/videos/v.mp4"
PROMPT = "白色桌面上的一瓶护手霜，柔和的晨光"

_SEEDREAM_SIZES = ["2048x2048", "2368x1776", "1776x2368", "2816x1584", "1584x2816", "1536x1536", "1792x1344", "1344x1792",
                   "2048x1152", "1152x2048", "1024x1024", "1152x864", "864x1152", "1424x800", "800x1424"]


def _p(**spec) -> dict:
    return {"type": "string", "required": False, "nullable": False, **spec}


SCHEMAS: dict[str, dict] = {
    SEEDREAM: {
        "model": _p(required=True, enum=[SEEDREAM]),
        "prompt": _p(required=True),
        "size": _p(default="2048x2048", enum=_SEEDREAM_SIZES),
        "output_format": _p(default="png", enum=["png", "jpeg"]),
        "background": _p(default="auto", enum=["auto", "transparent", "opaque"]),
    },
    SEEDREAM_EDIT: {
        "model": _p(required=True, enum=[SEEDREAM_EDIT]),
        "prompt": _p(required=True),
        "images": _p(type="array", required=True, max_items=10),
        "size": _p(default="2048x2048", enum=_SEEDREAM_SIZES),
        "output_format": _p(default="png", enum=["png", "jpeg"]),
    },
    NANO: {
        "model": _p(required=True, enum=[NANO]),
        "prompt": _p(required=True),
        "aspect_ratio": _p(enum=["1:1", "3:2", "2:3", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"]),
        "resolution": _p(default="1k", enum=["1k", "2k", "4k"]),
        "output_format": _p(default="default", enum=["default", "png", "jpeg"]),
    },
    QWEN: {
        "model": _p(required=True, enum=[QWEN]),
        "prompt": _p(required=True),
        "n": _p(type="integer", default=1, minimum=1, maximum=4),
        "size": _p(description="WIDTHxHEIGHT; each edge must be 512–2048 pixels."),
    },
    WAN_T2V: {
        "model": _p(required=True, enum=[WAN_T2V]),
        "prompt": _p(required=True),
        "duration": _p(type="integer", default=5, minimum=2, maximum=15),
        "resolution": _p(default="720p", enum=["480p", "720p", "1080p"]),
        "aspect_ratio": _p(enum=["adaptive", "16:9", "9:16", "1:1", "4:3", "3:4"]),
    },
    SEEDANCE: {
        "model": _p(required=True, enum=[SEEDANCE]),
        "prompt": _p(),
        "image": _p(required=True),
        "end_image": _p(),
        "duration": _p(type="integer", default=5, minimum=4, maximum=30, also_allows=[-1]),
        "resolution": _p(default="720p", enum=["480p", "720p", "720p-sr", "1080p", "1080p-sr", "4k-esr"]),
        "aspect_ratio": _p(default="adaptive", enum=["adaptive"]),
    },
    KLING: {
        "model": _p(required=True, enum=[KLING]),
        "prompt": _p(),
        "image": _p(required=True),
        "end_image": _p(),
        "duration": _p(type="integer", default=5, minimum=3, maximum=15),
        "resolution": _p(default="1080P", enum=["1080P", "1440P-SR"]),
    },
    FIRST_ONLY: {
        "model": _p(required=True, enum=[FIRST_ONLY]),
        "prompt": _p(required=True),
        "image": _p(required=True),
    },
}


class Kdai:
    """假聚合站：按地址分发。型号说明按 SCHEMAS 回；生图、生视频的创建和查询按队列依次回放（回放完重复最后一个）。"""

    def __init__(self, *, image_creates=None, image_polls=None, video_creates=None, video_polls=None, downloads=None):
        self.requests: list[httpx.Request] = []
        self.queues = {
            "image_create": list(image_creates or [_ok_image_task()]),
            "image_poll": list(image_polls or [_image_status("SUCCESS", [IMAGE_URL])]),
            "video_create": list(video_creates or [_video_created()]),
            "video_poll": list(video_polls or [_video_status("completed")]),
            "download": list(downloads or [bytes_reply(png_bytes(300, 400), "image/png")]),
        }

    def _next(self, name: str) -> httpx.Response:
        queue = self.queues[name]
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        path = request.url.path
        if not url.startswith(KDAI_BASE):
            return self._next("download")
        if path.startswith(kdai.SCHEMA_PATH):
            name = path[len(kdai.SCHEMA_PATH):]
            if name not in SCHEMAS:
                return httpx.Response(404, json={"error": "not found"})
            return httpx.Response(200, json={"id": name, "parameters": SCHEMAS[name]})
        if path == kdai.IMAGE_PATH and request.method == "POST":
            return self._next("image_create")
        if path.startswith(kdai.IMAGE_PATH + "/"):
            return self._next("image_poll")
        if path == kdai.VIDEO_PATH and request.method == "POST":
            return self._next("video_create")
        if path.startswith(kdai.VIDEO_PATH + "/"):
            return self._next("video_poll")
        raise AssertionError("没有预期的请求：" + url)

    def posts(self, path: str) -> list[dict]:
        return [request_json(item) for item in self.requests if item.method == "POST" and item.url.path == path]

    def schema_calls(self) -> int:
        return sum(1 for item in self.requests if item.url.path.startswith(kdai.SCHEMA_PATH))


def install_kdai(**queues) -> Kdai:
    upstream = Kdai(**queues)
    client._transport = httpx.MockTransport(upstream)
    return upstream


def kd_cfg(**overrides) -> media.MediaConfig:
    data = {
        "kdai_base_url": KDAI_BASE,
        "kdai_api_key": KDAI_KEY,
        "image_model": SEEDREAM,
        "video_model": WAN_T2V,
        "video_i2v_model": SEEDANCE,
    }
    data.update(overrides)
    return cfg(**data)


def _ok_image_task(task_id="image_01K2ABC123") -> httpx.Response:
    return httpx.Response(200, json={"code": "success", "message": "", "data": {"task_id": task_id}})


def _image_status(status, outputs=(), fail_reason="") -> httpx.Response:
    data = {"task_id": "image_01K2ABC123", "status": status, "progress": "100%", "outputs": list(outputs), "fail_reason": fail_reason}
    return httpx.Response(200, json={"code": "success", "message": "", "data": data})


def _image_error(status, code, message="upstream secret detail") -> httpx.Response:
    return httpx.Response(status, json={"code": code, "message": message, "data": None})


def _video_created(task_id="vid_01K2ABC123") -> httpx.Response:
    return httpx.Response(200, json={"id": task_id, "object": "video.generation", "status": "queued", "outputs": []})


def _video_status(status, *, error=None, outputs=None) -> httpx.Response:
    if outputs is None:
        outputs = [{"type": "video", "url": VIDEO_URL}] if status == "completed" else []
    return httpx.Response(200, json={"id": "vid_01K2ABC123", "status": status, "outputs": outputs, "error": error})


def _video_error(status, code, param="", message="upstream secret detail") -> httpx.Response:
    return httpx.Response(status, json={"error": {"type": "invalid_request_error", "code": code, "message": message, "param": param}})


# ---------- 转发规则 ----------


def test_is_kdai_model():
    assert media.is_kdai_model(SEEDREAM)
    assert media.is_kdai_model(" qwen-image-3.0-pro/edit ")
    assert not media.is_kdai_model("doubao-seedream-5-5-261028")
    assert not media.is_kdai_model("wan2.6-t2i")
    assert not media.is_kdai_model("")


def test_image_model_for_switches_between_t2i_and_edit():
    assert kdai.image_model_for(SEEDREAM, True) == SEEDREAM_EDIT
    assert kdai.image_model_for(SEEDREAM_EDIT, False) == SEEDREAM
    assert kdai.image_model_for(SEEDREAM, False) == SEEDREAM
    assert kdai.image_model_for("google/nano-banana-2/reference-to-image", True) == "google/nano-banana-2/reference-to-image"


def test_config_reads_kdai_settings_and_env_fallback():
    from_settings = config_from_settings({"kdai_base_url": " https://kd.example "}, "", {}, kdai_api_key="kd-1")
    assert from_settings.kdai_base_url == "https://kd.example"
    assert from_settings.kdai_api_key == "kd-1"
    from_env = config_from_settings({}, "", {"KDAI_API_KEY": "kd-env", "KDAI_BASE_URL": "https://env.example"})
    assert from_env.kdai_api_key == "kd-env"
    assert from_env.kdai_base_url == "https://env.example"


def test_image_size_for_kdai_model_uses_tiers():
    assert media.image_size_for("3:4", "2K", SEEDREAM) == "1776x2368"
    assert media.image_size_for("9:16", "1K", NANO) == "800x1424"


# ---------- 生图 ----------


def test_image_routes_to_kdai_and_fits_size_to_the_model():
    upstream = install_kdai(image_polls=[_image_status("IN_PROGRESS"), _image_status("SUCCESS", [IMAGE_URL])])
    results = media.generate_images(kd_cfg(), PROMPT, size="1104*1472")
    assert [str(item.url) for item in upstream.requests] == [
        KDAI_BASE + "/api/models/" + SEEDREAM,
        KDAI_BASE + kdai.IMAGE_PATH,
        KDAI_BASE + kdai.IMAGE_PATH + "/image_01K2ABC123",
        KDAI_BASE + kdai.IMAGE_PATH + "/image_01K2ABC123",
        IMAGE_URL,
    ]
    post = next(item for item in upstream.requests if item.method == "POST")
    assert post.headers["authorization"] == f"Bearer {KDAI_KEY}"
    # 1104*1472 是 3:4：在固定几档里取同比例、像素量最接近的一档；说明里没有的参数不传
    assert request_json(post) == {"model": SEEDREAM, "prompt": PROMPT, "size": "1344x1792", "output_format": "jpeg"}
    assert len(results) == 1
    assert results[0].mime == "image/jpeg"
    assert (results[0].width, results[0].height) == (300, 400)
    assert results[0].model == SEEDREAM


def test_image_refs_switch_to_edit_model():
    upstream = install_kdai()
    media.generate_images(kd_cfg(), PROMPT, refs=[jpeg_bytes(600, 800), png_bytes(500, 500)])
    body = upstream.posts(kdai.IMAGE_PATH)[0]
    assert body["model"] == SEEDREAM_EDIT
    assert len(body["images"]) == 2
    assert all(item.startswith("data:image/jpeg;base64,") for item in body["images"])


def test_tiny_ref_is_rejected_before_calling():
    upstream = install_kdai()
    with pytest.raises(media.MediaFailed):
        media.generate_images(kd_cfg(), PROMPT, refs=[png_bytes(64, 48)])
    assert upstream.requests == []


def test_aspect_ratio_and_resolution_models():
    upstream = install_kdai()
    media.generate_images(kd_cfg(image_model=NANO), PROMPT, size="1776x2368")
    body = upstream.posts(kdai.IMAGE_PATH)[0]
    assert body["aspect_ratio"] == "3:4"
    assert body["resolution"] == "2k"
    assert body["output_format"] == "jpeg"
    assert "size" not in body


def test_count_without_n_creates_one_task_each():
    upstream = install_kdai()
    results = media.generate_images(kd_cfg(), PROMPT, n=3)
    assert len(upstream.posts(kdai.IMAGE_PATH)) == 3
    assert len(results) == 3
    # 型号说明只读一次
    assert upstream.schema_calls() == 1


def test_count_with_n_creates_one_task_and_free_size():
    upstream = install_kdai(image_polls=[_image_status("SUCCESS", [IMAGE_URL, IMAGE_URL + "?2", IMAGE_URL + "?3"])])
    results = media.generate_images(kd_cfg(), PROMPT, model=QWEN, size="1104*1472", n=3)
    posts = upstream.posts(kdai.IMAGE_PATH)
    assert len(posts) == 1
    assert posts[0]["n"] == 3
    assert posts[0]["size"] == "1104x1472"
    assert len(results) == 3


def test_free_size_stays_inside_edges():
    assert kdai.free_size(2368, 1776) == "2048x1536"
    assert kdai.free_size(300, 400) == "512x688"


def test_partial_success_keeps_what_was_made():
    install_kdai(image_creates=[_ok_image_task("image_a"), _image_error(500, "internal_error")])
    results = media.generate_images(kd_cfg(), PROMPT, n=2)
    assert len(results) == 1


def test_missing_key_is_not_configured():
    upstream = install_kdai()
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_images(kd_cfg(kdai_api_key=""), PROMPT)
    assert caught.value.message == client.MSG_NO_KEY
    assert upstream.requests == []


def test_unknown_model_says_so():
    install_kdai()
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_images(kd_cfg(), PROMPT, model="acme/no-such-model/text-to-image")
    assert caught.value.message == kdai.MSG_NO_MODEL


def test_bailian_model_still_uses_bailian_key():
    upstream = install(
        json_reply({"output": {"choices": [{"message": {"content": [{"image": IMAGE_URL}]}}]}}),
        bytes_reply(png_bytes(120, 160), "image/png"),
    )
    media.generate_images(kd_cfg(), PROMPT, model="wan2.6-t2i")
    assert upstream.requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert not str(upstream.requests[0].url).startswith(KDAI_BASE)


@pytest.mark.parametrize(
    ("reason", "message"),
    [
        ("Content moderation: sensitive content detected", client.MSG_MODERATION),
        ("possible copyright infringement", client.MSG_COPYRIGHT),
        ("upstream timeout", kdai.MSG_IMAGE_FAILED),
    ],
)
def test_image_task_failure(reason, message):
    install_kdai(image_polls=[_image_status("FAILURE", fail_reason=reason)])
    with pytest.raises(media.MediaFailed) as caught:
        media.generate_images(kd_cfg(), PROMPT)
    assert caught.value.message == message


@pytest.mark.parametrize(
    ("status", "code", "upstream_message", "expected"),
    [
        (401, "invalid_request", "Invalid or missing API key", client.MSG_AUTH),
        (402, "payment_required", "upstream secret detail", client.MSG_BILLING),
        (400, "invalid_request", "Insufficient balance", client.MSG_BILLING),
    ],
)
def test_image_create_errors(status, code, upstream_message, expected):
    install_kdai(image_creates=[_image_error(status, code, upstream_message)])
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_images(kd_cfg(), PROMPT)
    assert caught.value.message == expected


def test_bad_parameter_names_the_code_not_the_upstream_text():
    install_kdai(image_creates=[_image_error(400, "unsupported_parameter")])
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_images(kd_cfg(), PROMPT)
    assert "HTTP 400 unsupported_parameter" in caught.value.message
    assert "secret" not in caught.value.message


def test_fake_config_never_calls_kdai():
    upstream = install_kdai()
    results = media.generate_images(kd_cfg(fake=True), PROMPT, model=SEEDREAM, n=2)
    assert len(results) == 2
    assert upstream.requests == []


# ---------- 生视频 ----------


def test_text_to_video_payload_and_polling():
    upstream = install_kdai(video_polls=[_video_status("processing"), _video_status("completed")])
    task_id = media.start_video(kd_cfg(), PROMPT, seconds=10, ratio="9:16", resolution="720P")
    assert task_id == "vid_01K2ABC123"
    body = upstream.posts(kdai.VIDEO_PATH)[0]
    assert body == {"model": WAN_T2V, "prompt": PROMPT, "aspect_ratio": "9:16", "resolution": "720p", "duration": 10}
    assert media.poll_video(kd_cfg(), task_id).state == "pending"
    done = media.poll_video(kd_cfg(), task_id)
    assert done.state == "done" and done.url == VIDEO_URL
    polls = [item for item in upstream.requests if item.method == "GET" and item.url.path.startswith(kdai.VIDEO_PATH)]
    assert str(polls[0].url) == KDAI_BASE + kdai.VIDEO_PATH + "/vid_01K2ABC123"
    assert polls[0].headers["authorization"] == f"Bearer {KDAI_KEY}"


def test_image_to_video_uses_adaptive_ratio_and_end_image():
    upstream = install_kdai()
    frame = jpeg_bytes(900, 1600)
    media.start_video(kd_cfg(), PROMPT, image=frame, last_frame=frame, seconds=2, ratio="9:16", resolution="1080P")
    body = upstream.posts(kdai.VIDEO_PATH)[0]
    assert body["model"] == SEEDANCE
    assert body["image"].startswith("data:image/jpeg;base64,")
    assert body["end_image"].startswith("data:image/jpeg;base64,")
    assert body["aspect_ratio"] == "adaptive"
    assert body["resolution"] == "1080p"
    # 2 秒低于这个型号的下限，按下限 4 秒
    assert body["duration"] == 4


def test_resolution_falls_back_to_nearest_plain_tier():
    upstream = install_kdai()
    media.start_video(kd_cfg(), PROMPT, model=KLING, image=jpeg_bytes(900, 1600), seconds=30, resolution="720P")
    body = upstream.posts(kdai.VIDEO_PATH)[0]
    assert body["resolution"] == "1080P"
    assert body["duration"] == 15
    assert "aspect_ratio" not in body


def test_video_capability_checks():
    upstream = install_kdai()
    with pytest.raises(media.MediaUnavailable) as no_i2v:
        media.start_video(kd_cfg(), PROMPT, model=WAN_T2V, image=jpeg_bytes(900, 1600))
    assert no_i2v.value.message == kdai.MSG_NO_I2V
    with pytest.raises(media.MediaUnavailable) as need_image:
        media.start_video(kd_cfg(video_model=SEEDANCE), PROMPT)
    assert need_image.value.message == kdai.MSG_NEED_IMAGE
    with pytest.raises(media.MediaUnavailable) as no_last:
        media.start_video(kd_cfg(), PROMPT, model=FIRST_ONLY, image=jpeg_bytes(900, 1600), last_frame=jpeg_bytes(900, 1600))
    assert no_last.value.message == kdai.MSG_NO_LAST_FRAME
    assert upstream.posts(kdai.VIDEO_PATH) == []


def test_video_bad_value_names_the_parameter():
    install_kdai(video_creates=[_video_error(400, "unsupported_value", "duration")])
    with pytest.raises(media.MediaUnavailable) as caught:
        media.start_video(kd_cfg(), PROMPT)
    assert "HTTP 400 unsupported_value duration" in caught.value.message
    assert "secret" not in caught.value.message


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (_video_status("failed", error={"code": "content_moderation", "message": "sensitive"}), client.MSG_MODERATION),
        (_video_status("failed", error={"code": "internal", "message": "boom"}), kdai.MSG_TASK_FAILED),
        (_video_status("cancelled"), kdai.MSG_TASK_CANCELED),
        (_video_status("completed", outputs=[]), kdai.MSG_NO_RESULT),
        (_video_error(404, "task_not_found"), kdai.MSG_TASK_GONE),
    ],
)
def test_video_poll_failures(reply, error):
    install_kdai(video_polls=[reply])
    state = media.poll_video(kd_cfg(), "vid_01K2ABC123")
    assert state.state == "failed"
    assert state.error == error


def test_bad_task_id_is_not_sent():
    upstream = install_kdai()
    assert media.poll_video(kd_cfg(), "../x").error == kdai.MSG_BAD_TASK
    assert upstream.requests == []


def test_cancel_is_not_supported():
    upstream = install_kdai()
    assert media.cancel_video(kd_cfg(), "vid_01K2ABC123") is False
    assert upstream.requests == []


# ---------- 测试连接 ----------


def test_connection_checks_both_video_models_exist():
    upstream = install_kdai()
    result = media.test_connection(kd_cfg(), "video")
    assert result["ok"] is True
    assert upstream.schema_calls() == 2
    missing = media.test_connection(kd_cfg(video_i2v_model="acme/nope/image-to-video"), "video")
    assert missing["ok"] is False
    assert missing["error"] == kdai.MSG_NO_MODEL


def test_connection_image_uses_smallest_tier():
    upstream = install_kdai()
    result = media.test_connection(kd_cfg(), "image")
    assert result["ok"] is True
    assert upstream.posts(kdai.IMAGE_PATH)[0]["size"] == "1024x1024"
    assert result["model"] == SEEDREAM
