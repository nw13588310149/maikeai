"""上游出问题时的表现（契约 12.7）：对外只抛 AiError 的子类，错误文案要准确。"""

from __future__ import annotations

import httpx
import pytest

import api.ai as ai
from api.ai.tests.helpers import cfg, chat_response, install, product, raw_response, request_json, text_response

GOOD_SCORE = '{"results": [{"ref": "a", "score": 80, "reason": "有需求", "tags": []}]}'

MSG_DISABLED = "AI 服务已停用"
MSG_NOT_CONFIGURED = "还没有配置 AI 服务"
MSG_AUTH = "AI 服务的密钥无效或没有权限"


def call_score(config):
    return ai.score_comments(config, product(), [ai.CommentInput("a", "想要")], platform="xhs")


def call_draft(config):
    return ai.draft_message(config, product(), platform="xhs", kind="reply", comment_text="怎么找客户")


def call_reply(config):
    return ai.suggest_reply(config, product(), platform="xhs", kind="dm", history=[ai.ChatTurn("peer", "多少钱")])


def call_profile(config):
    return ai.draft_product_profile(config, "脉客", "社媒获客")


def call_keywords(config):
    return ai.suggest_keywords(config, product(), "xhs", 5)


CALLS = [call_score, call_draft, call_reply, call_profile, call_keywords]


# ---------- 响应体不是预期结构：AiBadOutput ----------


@pytest.mark.parametrize(
    "reply",
    [
        raw_response([]),
        raw_response([{"choices": []}]),
        raw_response("just text"),
        raw_response(None),
        raw_response({"error": {"message": "model overloaded"}}),
        raw_response({"choices": []}),
        raw_response({"choices": "none"}),
        raw_response({"choices": [{}]}),
        raw_response({"choices": [{"message": None}]}),
        raw_response({"choices": [{"message": {"content": None}}]}),
        raw_response({"choices": [{"message": {"content": ""}}]}),
        raw_response({"choices": [{"message": {"content": 123}}]}),
        text_response("<html><body>502 Bad Gateway</body></html>"),
        text_response(""),
    ],
)
def test_unexpected_response_body_is_bad_output(reply):
    upstream = install(reply)
    with pytest.raises(ai.AiBadOutput):
        call_score(cfg())
    # 与模型输出无法解析一样：重试一次，仍不对才抛
    assert upstream.calls == 2


@pytest.mark.parametrize("call", CALLS)
def test_every_function_raises_only_ai_errors_on_garbage_body(call):
    install(raw_response([1, 2, 3]))
    with pytest.raises(ai.AiError):
        call(cfg())


def test_unexpected_body_then_good_succeeds():
    upstream = install(raw_response([]), GOOD_SCORE)
    results, usage = call_score(cfg())
    assert results[0].score == 80
    assert upstream.calls == 2
    # 两次都拿到了上游的响应，调用次数如实累计
    assert usage.calls == 2
    assert usage.units == 1


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize(
    "content",
    [
        "null",
        "true",
        "123",
        '"只是一句话"',
        "[[1, 2], [3]]",
        '[{"ref": {"x": 1}, "score": [1]}]',
        '{"results": [[1, 2], null, "x", {"ref": ["a"], "score": {"v": 1}}]}',
        '{"results": [{"ref": "a", "score": 1e400, "reason": {"x": 1}, "tags": [1, null, {"y": 2}]}]}',
        '{"text": {"x": 1}, "keywords": [{"x": 1}, 5, null], "selling_points": {"x": 1}, "cta": [[1]]}',
        '{"text": ["a"], "keywords": "x", "results": 5, "audience": 7}',
    ],
)
def test_weird_model_output_never_leaks_other_exceptions(call, content):
    # 模型给出什么奇怪的结构都只能是「解析成功」或抛 AiError，不能冒出 TypeError / AttributeError 之类
    install(content)
    try:
        call(cfg())
    except ai.AiError:
        pass


def test_malformed_base_url_in_settings_does_not_break_config():
    # 地址里方括号不成对时 urlparse 会抛 ValueError：读配置不能因此出错，调用时提示地址不正确
    config = ai.config_from_settings({"base_url": "http://[bad", "model_score": "m"}, "k", {})
    assert config.fake is False
    upstream = install(GOOD_SCORE)
    with pytest.raises(ai.AiUnavailable):
        call_score(config)
    assert upstream.calls == 0


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": "abc", "completion_tokens": None},
        {"prompt_tokens": [], "completion_tokens": {}},
        {"prompt_tokens": -5, "completion_tokens": True},
        "n/a",
        [],
    ],
)
def test_garbage_usage_falls_back_to_estimate(usage):
    body = {"model": "m", "choices": [{"message": {"content": GOOD_SCORE}}], "usage": usage}
    install(raw_response(body))
    results, counted = call_score(cfg())
    assert results[0].score == 80
    assert counted.calls == 1
    assert counted.tokens_in > 0
    assert counted.tokens_out > 0


# ---------- 网络、超时、5xx、429：AiUnavailable ----------


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("read timed out"),
        httpx.ConnectTimeout("connect timed out"),
        httpx.RemoteProtocolError("server disconnected"),
        raw_response({"error": "down"}, status=500),
        raw_response({"error": "bad gateway"}, status=502),
        raw_response({"error": "slow down"}, status=429),
    ],
)
def test_transient_failure_retries_once_then_unavailable(failure):
    upstream = install(failure)
    with pytest.raises(ai.AiUnavailable) as caught:
        call_score(cfg())
    assert upstream.calls == 2
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("failure", [httpx.ConnectError("boom"), raw_response({"error": "slow down"}, status=429)])
def test_transient_failure_then_good_succeeds(failure):
    upstream = install(failure, GOOD_SCORE)
    results, _ = call_score(cfg())
    assert results[0].score == 80
    assert upstream.calls == 2


@pytest.mark.parametrize("call", CALLS)
def test_every_function_raises_unavailable_on_network_error(call):
    install(httpx.ConnectError("boom"))
    with pytest.raises(ai.AiUnavailable):
        call(cfg())


@pytest.mark.parametrize("base_url", ["llm.example/v1", "ftp://llm.example/v1", "http://", "://llm.example"])
def test_malformed_base_url_is_unavailable_without_request(base_url):
    upstream = install(GOOD_SCORE)
    with pytest.raises(ai.AiUnavailable):
        call_score(cfg(base_url=base_url))
    assert upstream.calls == 0


# ---------- 错误文案 ----------


def test_disabled_message():
    upstream = install(GOOD_SCORE)
    with pytest.raises(ai.AiUnavailable) as caught:
        call_score(cfg(enabled=False))
    assert str(caught.value) == MSG_DISABLED
    assert caught.value.code == "ai_unavailable"
    # 停用优先于未配置
    with pytest.raises(ai.AiUnavailable) as caught:
        call_score(ai.LlmConfig("", "", "", "", enabled=False))
    assert str(caught.value) == MSG_DISABLED
    assert upstream.calls == 0


@pytest.mark.parametrize(
    "config",
    [
        cfg(base_url=""),
        cfg(base_url="   "),
        cfg(model_score="", model_draft=""),
        ai.LlmConfig("", "", "", ""),
    ],
)
def test_not_configured_message(config):
    upstream = install(GOOD_SCORE)
    with pytest.raises(ai.AiUnavailable) as caught:
        call_score(config)
    assert str(caught.value) == MSG_NOT_CONFIGURED
    assert upstream.calls == 0


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failure_is_not_retried(status):
    upstream = install(raw_response({"error": {"message": "invalid api key secret"}}, status=status))
    with pytest.raises(ai.AiUnavailable) as caught:
        call_score(cfg())
    assert str(caught.value) == MSG_AUTH
    # 密钥不对重试也没用
    assert upstream.calls == 1


@pytest.mark.parametrize("status", [404, 422])
def test_other_client_errors_are_not_retried(status):
    upstream = install(raw_response({"error": "model not found"}, status=status))
    with pytest.raises(ai.AiUnavailable) as caught:
        call_score(cfg())
    assert upstream.calls == 1
    assert str(status) in str(caught.value)


def test_persistent_400_is_not_retried_beyond_the_format_fallback():
    # 400 先去掉 response_format 重发一次；仍是 400 就是请求本身有问题，不再重试
    upstream = install(raw_response({"error": "bad request"}, status=400))
    with pytest.raises(ai.AiUnavailable):
        call_score(cfg())
    assert ["response_format" in request_json(request) for request in upstream.requests] == [True, False]


def test_empty_api_key_is_allowed_and_sends_no_authorization_header():
    # 自建服务不需要密钥
    upstream = install(GOOD_SCORE)
    results, _ = call_score(cfg(api_key=""))
    assert results[0].score == 80
    assert "authorization" not in upstream.requests[0].headers


def test_api_key_is_sent_as_bearer_token():
    upstream = install(GOOD_SCORE)
    call_score(cfg(api_key="secret"))
    assert upstream.requests[0].headers["authorization"] == "Bearer secret"
    assert str(upstream.requests[0].url) == "https://llm.example/v1/chat/completions"


@pytest.mark.parametrize("api_key", ["密钥abc", "abc\ndef", "abc def"])
def test_api_key_with_illegal_characters_is_reported_as_invalid(api_key):
    # 粘贴时带进了中文、换行或空格：发不出去，按密钥无效提示，不能冒出编码错误
    upstream = install(GOOD_SCORE)
    with pytest.raises(ai.AiUnavailable) as caught:
        call_score(cfg(api_key=api_key))
    assert str(caught.value) == MSG_AUTH
    assert upstream.calls == 0


# ---------- test_connection ----------


def test_connection_ok():
    upstream = install(lambda request: chat_response('{"ok": true}', model="real-model"))
    result = ai.test_connection(cfg())
    assert result["ok"] is True
    assert result["model"] == "real-model"
    assert result["error"] == ""
    assert isinstance(result["latency_ms"], int)
    assert upstream.calls == 1


@pytest.mark.parametrize(
    ("config", "reply", "error"),
    [
        (cfg(enabled=False), GOOD_SCORE, MSG_DISABLED),
        (cfg(base_url=""), GOOD_SCORE, MSG_NOT_CONFIGURED),
        (cfg(model_score="", model_draft=""), GOOD_SCORE, MSG_NOT_CONFIGURED),
        (cfg(), raw_response({"error": "unauthorized"}, status=401), MSG_AUTH),
        (cfg(), raw_response({"error": "forbidden"}, status=403), MSG_AUTH),
    ],
)
def test_connection_reports_the_same_messages(config, reply, error):
    install(reply)
    result = ai.test_connection(config)
    assert result["ok"] is False
    assert result["error"] == error
    assert set(result) == {"ok", "model", "latency_ms", "error"}


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ConnectError("boom"),
        raw_response({"error": "down"}, status=500),
        raw_response([]),
        text_response("<html>"),
        "不是 JSON",
    ],
)
def test_connection_never_raises(reply):
    install(reply)
    result = ai.test_connection(cfg())
    assert result["ok"] is False
    assert result["error"]
    assert "secret" not in result["error"]
