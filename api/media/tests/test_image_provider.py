"""配图：对百炼文生图接口的调用（假上游）。核对请求地址、鉴权头、请求体，以及各种失败时抛的异常和文案。"""

from __future__ import annotations

import io

import httpx
import pytest
from PIL import Image

import api.media as media
from api.media.tests.helpers import (
    BASE,
    KEY,
    bytes_reply,
    cfg,
    error_reply,
    install,
    jpeg_bytes,
    json_reply,
    png_bytes,
    request_json,
)

SYNC_URL = BASE + "/services/aigc/multimodal-generation/generation"
TASK_URL = BASE + "/services/aigc/text2image/image-synthesis"
IMAGE_URL = "https://oss.example/result/a.png?Expires=1&Signature=abc"
PROMPT = "一间有着精致窗户的花店，漂亮的木质门"


def sync_ok(url=IMAGE_URL) -> httpx.Response:
    """同步接口成功时的响应（结构照官方文档的示例）。"""
    return json_reply(
        {
            "output": {
                "choices": [
                    {"finish_reason": "stop", "message": {"role": "assistant", "content": [{"image": url, "type": "image"}]}}
                ],
                "finished": True,
            },
            "usage": {"image_count": 1, "size": "1104*1472"},
            "request_id": "req-1",
        }
    )


def task_reply(status, **extra) -> httpx.Response:
    return json_reply({"request_id": "req-2", "output": {"task_id": "task-123", "task_status": status, **extra}})


# ---------- 同步接口 ----------


def test_sync_success_request_and_result():
    upstream = install(sync_ok(), bytes_reply(png_bytes(120, 160), "image/png"))
    result = media.generate_image(cfg(), PROMPT)
    post, get = upstream.requests
    assert post.method == "POST"
    assert str(post.url) == SYNC_URL
    assert post.headers["authorization"] == f"Bearer {KEY}"
    assert post.headers["content-type"] == "application/json"
    # 同步接口不能带异步请求头
    assert "x-dashscope-async" not in post.headers
    body = request_json(post)
    assert body["model"] == "wan2.6-t2i"
    assert body["input"] == {"messages": [{"role": "user", "content": [{"text": PROMPT}]}]}
    # n 必须明确写 1（万相默认一次出 4 张）；尺寸取配置里的 image_size
    assert body["parameters"] == {"n": 1, "size": "1104*1472"}
    assert get.method == "GET"
    assert str(get.url) == IMAGE_URL
    # 下载结果文件不带百炼的密钥
    assert "authorization" not in get.headers
    assert result.mime == "image/jpeg"
    assert (result.width, result.height) == (120, 160)
    assert result.model == "wan2.6-t2i"
    opened = Image.open(io.BytesIO(result.data))
    assert opened.format == "JPEG"
    assert opened.size == (120, 160)


def test_default_base_url_is_dashscope():
    upstream = install(sync_ok(), bytes_reply(png_bytes()))
    media.generate_image(cfg(base_url=""), PROMPT)
    assert str(upstream.requests[0].url) == "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"


def test_base_url_trailing_slash_and_size_argument():
    upstream = install(sync_ok(), bytes_reply(png_bytes()))
    media.generate_image(cfg(base_url=BASE + "/", image_model="qwen-image-2.0"), PROMPT, size="1536x2688")
    assert str(upstream.requests[0].url) == SYNC_URL
    body = request_json(upstream.requests[0])
    assert body["model"] == "qwen-image-2.0"
    assert body["parameters"]["size"] == "1536*2688"


def test_transparent_png_is_flattened_to_jpeg():
    upstream = install(sync_ok(), bytes_reply(png_bytes(40, 40, (255, 0, 0, 0), mode="RGBA")))
    result = media.generate_image(cfg(), PROMPT)
    assert upstream.calls == 2
    opened = Image.open(io.BytesIO(result.data)).convert("RGB")
    # 透明的地方铺成白底，而不是变黑
    assert min(opened.getpixel((20, 20))) > 240


def test_exif_rotated_result_is_uprighted():
    upstream = install(sync_ok(), bytes_reply(jpeg_bytes(100, 60, exif_orientation=6)))
    result = media.generate_image(cfg(), PROMPT)
    assert upstream.calls == 2
    assert (result.width, result.height) == (60, 100)


def test_inline_base64_image_is_accepted():
    import base64

    inline = "data:image/png;base64," + base64.b64encode(png_bytes(30, 20)).decode("ascii")
    upstream = install(sync_ok(inline))
    result = media.generate_image(cfg(), PROMPT)
    assert upstream.calls == 1
    assert (result.width, result.height) == (30, 20)


# ---------- 失败：密钥、限流、上游故障 ----------


@pytest.mark.parametrize("status, code", [(401, "InvalidApiKey"), (403, "AccessDenied")])
def test_auth_failure_is_not_retried(status, code):
    upstream = install(error_reply(status, code, "Invalid API-key provided."))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == "媒体服务的密钥无效或没有权限"
    assert caught.value.temporary is False
    assert upstream.calls == 1


def test_rate_limited_then_success():
    upstream = install(error_reply(429, "Throttling.RateQuota"), sync_ok(), bytes_reply(png_bytes()))
    result = media.generate_image(cfg(), PROMPT)
    assert result.width == 64
    assert upstream.calls == 3
    assert [request.method for request in upstream.requests] == ["POST", "POST", "GET"]


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_upstream_failure_twice_is_unavailable(status):
    upstream = install(error_reply(status, "InternalError", "boom"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == "配图服务暂时不可用，请稍后再试"
    # 暂时性故障要标出来，调用方据此决定过一会儿再试
    assert caught.value.temporary is True
    assert upstream.calls == 2


@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("closed")])
def test_network_error_retries_once(failure):
    upstream = install(failure)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == "配图服务暂时不可用，请稍后再试"
    assert upstream.calls == 2
    recovered = install(failure, sync_ok(), bytes_reply(png_bytes()))
    assert media.generate_image(cfg(), PROMPT).height == 48
    assert recovered.calls == 3


# ---------- 失败：服务商明确拒绝 ----------


@pytest.mark.parametrize(
    "code, message, expected",
    [
        ("DataInspectionFailed", "Input data may contain inappropriate content.", "这段描述没有通过内容审核，换个说法再试"),
        ("data_inspection_failed", "Output data may contain inappropriate content.", "这段描述没有通过内容审核，换个说法再试"),
        ("IPInfringementSuspect", "Input data is suspected of being involved in IP infringement.", "这段描述可能涉及受版权保护的角色或作品，换个说法再试"),
        ("InvalidParameter", "The image content does not comply with green network verification.", "这段描述没有通过内容审核，换个说法再试"),
    ],
)
def test_content_rejection_is_media_failed(code, message, expected):
    upstream = install(error_reply(400, code, message))
    with pytest.raises(media.MediaFailed) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == expected
    # 文案是写给商家看的，不照搬上游原文
    assert message not in str(caught.value)
    assert upstream.calls == 1


def test_other_client_error_points_to_configuration():
    upstream = install(error_reply(400, "InvalidParameter", "num_images_per_prompt must be 1 sk-secret"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(), PROMPT)
    text = str(caught.value)
    assert text == "配图服务返回错误（HTTP 400 InvalidParameter），请检查接口地址和型号"
    assert "sk-secret" not in text and KEY not in text and PROMPT not in text
    assert caught.value.temporary is False
    assert upstream.calls == 1


def test_model_not_found():
    install(error_reply(404, "ModelNotFound", "Model not exist."))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(image_model="no-such-model"), PROMPT)
    assert "HTTP 404" in str(caught.value) and "型号" in str(caught.value)


def test_weird_error_code_is_sanitized():
    install(error_reply(400, "<script>alert(1)</script> 很长的中文报错", "x"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(), PROMPT)
    assert "<" not in str(caught.value) and "中文报错" not in str(caught.value)


@pytest.mark.parametrize("code", ["Arrearage", "AccountOverdue", "BudgetLimitExceeded"])
def test_billing_problem_has_its_own_message(code):
    install(error_reply(400, code, "Access denied, please make sure your account is in good standing."))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == "媒体服务的账户欠费或额度已用完，请联系管理员处理"


# ---------- 失败：没配置 ----------


def test_not_configured_messages_and_no_request():
    upstream = install(sync_ok())
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(image_model=""), PROMPT)
    assert str(caught.value) == "还没有配置配图服务"
    assert caught.value.temporary is False
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(enabled=False), PROMPT)
    assert str(caught.value) == "媒体服务已停用"
    # 停用优先于未配置
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(enabled=False, image_model=""), PROMPT)
    assert str(caught.value) == "媒体服务已停用"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(api_key=""), PROMPT)
    assert str(caught.value) == "还没有配置媒体服务的密钥"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(api_key="sk 带空格的密钥"), PROMPT)
    assert str(caught.value) == "媒体服务的密钥无效或没有权限"
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(base_url="ftp://dashscope.example"), PROMPT)
    assert str(caught.value) == "媒体服务的接口地址不正确"
    with pytest.raises(media.MediaUnavailable):
        media.generate_image(cfg(base_url="http://[bad"), PROMPT)
    assert upstream.calls == 0


def test_empty_prompt_is_rejected_locally():
    upstream = install(sync_ok())
    with pytest.raises(media.MediaFailed):
        media.generate_image(cfg(), "  \n ")
    assert upstream.calls == 0


# ---------- 失败：上游给的东西不对 ----------


@pytest.mark.parametrize(
    "reply",
    [
        json_reply({"output": {"choices": []}}),
        json_reply({"output": {"choices": [{"message": {"content": [{"text": "只有文字"}]}}]}}),
        json_reply({"output": None}),
        json_reply([1, 2, 3]),
        httpx.Response(200, text="<html>网关页面</html>"),
    ],
)
def test_unexpected_success_body(reply):
    install(reply)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == "配图服务返回的内容格式不对，请检查接口地址"


def test_error_code_in_200_body_is_treated_as_error():
    install(json_reply({"code": "DataInspectionFailed", "message": "Input data may contain inappropriate content."}))
    with pytest.raises(media.MediaFailed):
        media.generate_image(cfg(), PROMPT)


def test_result_that_is_not_an_image():
    install(sync_ok(), bytes_reply(b"<html>not an image</html>", "text/html"))
    with pytest.raises(media.MediaFailed) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == "生成的图片打不开，请重试"


def test_result_link_expired():
    install(sync_ok(), httpx.Response(403, text="AccessDenied"))
    with pytest.raises(media.MediaFailed) as caught:
        media.generate_image(cfg(), PROMPT)
    assert str(caught.value) == "文件下载失败，文件可能已经过期"


# ---------- 异步任务接口（wan2.5 及更早的型号） ----------


@pytest.mark.parametrize("model", ["wanx2.1-t2i-turbo", "wan2.2-t2i-flash", "wan2.5-t2i-preview", "wanx-v1"])
def test_legacy_models_use_task_protocol(model):
    upstream = install(
        task_reply("PENDING"),
        task_reply("PENDING"),
        task_reply("RUNNING"),
        task_reply(
            "SUCCEEDED",
            results=[{"orig_prompt": PROMPT, "url": IMAGE_URL}],
            task_metrics={"TOTAL": 1, "SUCCEEDED": 1, "FAILED": 0},
        ),
        bytes_reply(png_bytes(90, 70)),
    )
    result = media.generate_image(cfg(image_model=model, image_size="1024*1024"), PROMPT)
    create = upstream.requests[0]
    assert create.method == "POST"
    assert str(create.url) == TASK_URL
    assert create.headers["x-dashscope-async"] == "enable"
    assert create.headers["authorization"] == f"Bearer {KEY}"
    assert request_json(create) == {"model": model, "input": {"prompt": PROMPT}, "parameters": {"n": 1, "size": "1024*1024"}}
    polls = upstream.requests[1:4]
    assert [request.method for request in polls] == ["GET", "GET", "GET"]
    assert {str(request.url) for request in polls} == {BASE + "/tasks/task-123"}
    assert all(request.headers["authorization"] == f"Bearer {KEY}" for request in polls)
    assert str(upstream.requests[4].url) == IMAGE_URL
    assert (result.width, result.height) == (90, 70)
    assert result.model == model


@pytest.mark.parametrize("model", ["wan2.6-t2i", "wan2.7-image", "qwen-image-2.0-pro", "qwen-image-3.0", "z-image-turbo"])
def test_newer_models_use_sync_protocol(model):
    upstream = install(sync_ok(), bytes_reply(png_bytes()))
    media.generate_image(cfg(image_model=model), PROMPT)
    assert str(upstream.requests[0].url) == SYNC_URL


def test_task_failed_by_moderation():
    install(
        task_reply("PENDING"),
        task_reply("FAILED", code="DataInspectionFailed", message="Output data may contain inappropriate content."),
    )
    with pytest.raises(media.MediaFailed) as caught:
        media.generate_image(cfg(image_model="wanx2.1-t2i-turbo"), PROMPT)
    assert str(caught.value) == "这段描述没有通过内容审核，换个说法再试"


def test_task_single_result_rejected():
    results = [{"code": "DataInspectionFailed", "message": "Output data may contain inappropriate content."}]
    install(task_reply("PENDING"), task_reply("SUCCEEDED", results=results))
    with pytest.raises(media.MediaFailed):
        media.generate_image(cfg(image_model="wanx2.1-t2i-turbo"), PROMPT)


@pytest.mark.parametrize(
    "final, temporary, expected",
    [
        (task_reply("FAILED", code="InternalError.Timeout", message="An internal timeout error."), True, "配图服务暂时不可用，请稍后再试"),
        (task_reply("UNKNOWN"), True, "配图服务暂时不可用，请稍后再试"),
        (task_reply("CANCELED"), True, "配图服务暂时不可用，请稍后再试"),
        (task_reply("FAILED", code="InvalidParameter", message="size is not match"), False, "配图服务返回错误（InvalidParameter），请检查型号和参数"),
    ],
)
def test_task_other_failures(final, temporary, expected):
    install(task_reply("PENDING"), final)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(image_model="wanx2.1-t2i-turbo"), PROMPT)
    assert str(caught.value) == expected
    assert caught.value.temporary is temporary


def test_task_wait_has_a_deadline(monkeypatch):
    import api.media.image as image_module

    monkeypatch.setattr(image_module, "TASK_WAIT_SECONDS", 0.0)
    upstream = install(task_reply("PENDING"), task_reply("RUNNING"))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(image_model="wanx2.1-t2i-turbo", timeout=0.01), PROMPT)
    assert caught.value.temporary is True
    assert upstream.calls >= 2


def test_task_create_without_task_id():
    install(json_reply({"output": {"task_status": "PENDING"}}))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.generate_image(cfg(image_model="wanx2.1-t2i-turbo"), PROMPT)
    assert "格式不对" in str(caught.value)


def test_sync_refused_falls_back_to_task_protocol():
    # 型号名认不出来、按同步接口发了，上游明确说只支持异步：自动改走异步任务接口
    upstream = install(
        error_reply(403, "AccessDenied", "current user api does not support synchronous calls."),
        task_reply("PENDING"),
        task_reply("SUCCEEDED", results=[{"url": IMAGE_URL}]),
        bytes_reply(png_bytes(50, 50)),
    )
    result = media.generate_image(cfg(image_model="some-old-model"), PROMPT)
    assert [str(request.url) for request in upstream.requests[:2]] == [SYNC_URL, TASK_URL]
    assert result.width == 50
