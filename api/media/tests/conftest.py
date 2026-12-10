"""媒体能力库测试的公共夹具。"""

from __future__ import annotations

import httpx
import pytest

import api.media.client as client
import api.media.image as image
import api.media.kdai as kdai


def _unexpected_request(request: httpx.Request) -> httpx.Response:
    raise AssertionError("测试里发出了没有预期的请求：" + str(request.url))


@pytest.fixture(autouse=True)
def isolated_upstream(monkeypatch):
    # 每个用例都从「没有假上游、重试和轮询都不等待」的状态开始；没装假上游就发请求直接判失败，保证不访问真实网络
    monkeypatch.setattr(client, "_transport", httpx.MockTransport(_unexpected_request))
    monkeypatch.setattr(client, "_RETRY_SLEEP", 0)
    monkeypatch.setattr(image, "_POLL_SLEEP", 0)
    monkeypatch.setattr(kdai, "_POLL_SLEEP", 0)
    monkeypatch.setattr(kdai, "_SCHEMAS", {})
    # 测试不受本机环境变量影响
    for name in ("MEDIA_DIR", "MEDIA_FONT", "FFMPEG_BIN", "FFPROBE_BIN", "KDAI_API_KEY", "KDAI_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
