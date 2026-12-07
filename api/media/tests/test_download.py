"""download：取回结果文件。限制大小、带超时、只接受 http / https。"""

from __future__ import annotations

import httpx
import pytest

import api.media as media
from api.media.tests.helpers import bytes_reply, install

URL = "https://oss.example/result/file.bin?Expires=1"


def test_download_success():
    upstream = install(bytes_reply(b"0123456789"))
    assert media.download(URL, max_bytes=10) == b"0123456789"
    assert upstream.requests[0].method == "GET"
    assert str(upstream.requests[0].url) == URL


@pytest.mark.parametrize(
    "url",
    [
        "", "ftp://oss.example/a.png", "file:///etc/passwd", "C:\\Windows\\win.ini", "/etc/passwd",
        "oss://bucket/key", "javascript:alert(1)", "http://", "https:///nohost",
    ],
)
def test_only_http_and_https_are_accepted(url):
    upstream = install(bytes_reply(b"data"))
    with pytest.raises(media.MediaFailed) as caught:
        media.download(url, max_bytes=1024)
    assert str(caught.value) == "文件地址不正确"
    assert upstream.calls == 0


def test_too_large_by_declared_length():
    upstream = install(httpx.Response(200, content=b"x" * 2048))
    with pytest.raises(media.MediaFailed) as caught:
        media.download(URL, max_bytes=1024)
    assert str(caught.value) == "文件太大，超过了大小限制"
    # 超限是确定的结果，不重试
    assert upstream.calls == 1


def test_too_large_when_length_is_not_declared():
    def chunks():
        for _ in range(64):
            yield b"y" * 1024

    upstream = install(lambda request: httpx.Response(200, content=chunks()))
    with pytest.raises(media.MediaFailed) as caught:
        media.download(URL, max_bytes=10 * 1024)
    assert str(caught.value) == "文件太大，超过了大小限制"
    assert upstream.calls == 1


def test_streamed_body_within_limit():
    def chunks():
        for index in range(4):
            yield bytes([65 + index]) * 3

    install(lambda request: httpx.Response(200, content=chunks()))
    assert media.download(URL, max_bytes=100) == b"AAABBBCCCDDD"


@pytest.mark.parametrize("status", [400, 403, 404, 410])
def test_gone_link_is_media_failed(status):
    upstream = install(httpx.Response(status, text="AccessDenied"))
    with pytest.raises(media.MediaFailed) as caught:
        media.download(URL, max_bytes=1024)
    assert str(caught.value) == "文件下载失败，文件可能已经过期"
    assert upstream.calls == 1


@pytest.mark.parametrize(
    "reply",
    [httpx.Response(500, text="oops"), httpx.Response(429, text="slow down"), httpx.ConnectError("refused"), httpx.ReadTimeout("slow")],
)
def test_temporary_failure_retries_once(reply):
    upstream = install(reply)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.download(URL, max_bytes=1024)
    assert str(caught.value) == "文件下载失败，请稍后再试"
    assert caught.value.temporary is True
    assert upstream.calls == 2
    recovered = install(reply, bytes_reply(b"ok"))
    assert media.download(URL, max_bytes=1024) == b"ok"
    assert recovered.calls == 2


def test_empty_body():
    install(httpx.Response(200, content=b""))
    with pytest.raises(media.MediaFailed) as caught:
        media.download(URL, max_bytes=1024)
    assert str(caught.value) == "下载到的文件是空的"


def test_redirect_is_followed():
    upstream = install(httpx.Response(302, headers={"location": "https://cdn.example/real.bin"}), bytes_reply(b"moved"))
    assert media.download(URL, max_bytes=1024) == b"moved"
    assert upstream.urls() == [URL, "https://cdn.example/real.bin"]


def test_timeout_is_passed_to_http_client(monkeypatch):
    import api.media.client as client

    seen = {}
    original = httpx.Client

    def recording_client(*args, **kwargs):
        seen.update(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(client.httpx, "Client", recording_client)
    install(bytes_reply(b"ok"))
    media.download(URL, max_bytes=1024, timeout=7.5)
    assert seen["timeout"] == 7.5


@pytest.mark.parametrize("max_bytes", [0, -1])
def test_non_positive_limit(max_bytes):
    upstream = install(bytes_reply(b"ok"))
    with pytest.raises(media.MediaFailed):
        media.download(URL, max_bytes=max_bytes)
    assert upstream.calls == 0
