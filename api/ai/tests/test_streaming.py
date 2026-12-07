"""流式对话（契约第 16 节）：正文边到边送出，分隔标记和结构化部分不送；上游不支持流式、中途断开、结构化部分缺失时的兜底。"""

from __future__ import annotations

import json

import httpx
import pytest

import api.ai as ai
from api.ai.streaming import REPLY_MARKER, ReplySplitter
from api.ai.tests.helpers import (
    SSE_HEADERS,
    Upstream,
    broken_sse,
    cfg,
    chat_response,
    external_data,
    install,
    install_transport,
    is_stream,
    raw_response,
    request_json,
    split_text,
    sse,
    sse_body,
    text_response,
)

REPLY = "社区烘焙店，了解了。那你主要卖什么？比如「现烤面包」「生日蛋糕」，说两三样主打的就行。"
FIELDS = {"industry": "社区烘焙店", "offering": "", "audience": "", "platforms": []}
STRUCT = json.dumps({"brief": FIELDS, "ready": False}, ensure_ascii=False)
OUTPUT = f"{REPLY}\n{REPLY_MARKER}\n{STRUCT}"
MSG_UNAVAILABLE = "AI 服务暂时不可用，请稍后再试"
MSG_AUTH = "AI 服务的密钥无效或没有权限"


def chat_cfg(**overrides) -> ai.LlmConfig:
    return cfg(model_chat="chat-model", **overrides)


def interview(on_delta=None, config=None, brief=None, history=(), text="我们是做社区烘焙店的") -> ai.InterviewResult:
    return ai.interview_turn(config or chat_cfg(), brief or ai.BrandBrief(), list(history), text, on_delta=on_delta)


def assistant(on_delta=None, text="每天发 2 条") -> ai.AssistantResult:
    definition = {"version": 1, "stages": [{"type": "publish", "per_day": 1}]}
    return ai.assistant_turn(
        chat_cfg(),
        ai.BrandBrief(industry="烘焙"),
        definition=definition,
        context={},
        history=[],
        text=text,
        on_delta=on_delta,
    )


def assert_clean(deltas: list[str]) -> None:
    """送出去的每一段都不含分隔标记的任何一部分，也不含结构化部分。"""
    for delta in deltas:
        assert "<" not in delta
        assert ">" not in delta
        assert "JSON" not in delta
        assert "{" not in delta
        assert "brief" not in delta


# ---------- 正常的流 ----------


def test_stream_delivers_reply_piece_by_piece_and_parses_the_structure():
    usage = {"prompt_tokens": 321, "completion_tokens": 45}
    upstream = install(sse(*split_text(OUTPUT, 5), usage=usage, model="real-chat"))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 1
    assert result.reply == REPLY
    assert "".join(deltas) == REPLY
    assert len(deltas) > 3
    assert_clean(deltas)
    assert result.brief.industry == "社区烘焙店"
    assert result.ready is False
    assert result.model == "real-chat"
    # 用量取流最后给的 usage；一轮对话记 1 个单位
    assert result.usage == ai.Usage(units=1, calls=1, tokens_in=321, tokens_out=45)
    body = request_json(upstream.requests[0])
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert body["model"] == "chat-model"
    assert "response_format" not in body


def test_chat_model_falls_back_to_draft_model():
    upstream = install(sse(OUTPUT))
    interview(config=cfg())
    assert request_json(upstream.requests[0])["model"] == "draft-model"


def test_usage_is_estimated_when_stream_has_no_usage():
    install(sse(*split_text(OUTPUT, 7)))
    result = interview()
    assert result.usage.calls == 1
    assert result.usage.tokens_in > 100
    assert result.usage.tokens_out == len(OUTPUT) // 4


@pytest.mark.parametrize("cut", range(1, len(REPLY_MARKER)))
def test_marker_cut_between_two_chunks_is_never_delivered(cut):
    # 分隔标记正好被切在两个数据块之间：前半个不能当正文送出去
    position = OUTPUT.index(REPLY_MARKER) + cut
    install(sse(OUTPUT[:position], OUTPUT[position:]))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert "".join(deltas) == REPLY == result.reply
    assert_clean(deltas)
    assert result.brief.industry == "社区烘焙店"


@pytest.mark.parametrize("size", [1, 2, 3, 4, 9, 10, 11, 1000])
def test_any_chunk_size_gives_the_same_result(size):
    upstream = install(sse(*split_text(OUTPUT, size)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 1
    assert "".join(deltas) == REPLY == result.reply
    assert_clean(deltas)
    assert result.brief.industry == "社区烘焙店"


def test_sse_details_are_tolerated():
    # 注释行、event 行、没有 content 的数据块、data: 后面不带空格，都不影响解析；[DONE] 之后的内容不读
    chunk = json.dumps({"choices": [{"delta": {"content": OUTPUT}}]}, ensure_ascii=False)
    body = "\r\n".join(
        [
            ": keep-alive",
            "",
            "event: message",
            'data: {"choices": [{"delta": {"role": "assistant"}}]}',
            "",
            f"data:{chunk}",
            "",
            'data: {"choices": []}',
            "",
            "data: [DONE]",
            "",
            'data: {"choices": [{"delta": {"content": "这一段不应该被读到"}}]}',
            "",
        ]
    )
    install(lambda request: httpx.Response(200, content=body.encode("utf-8"), headers=SSE_HEADERS))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert result.reply == REPLY
    assert "".join(deltas) == REPLY


def test_stream_with_wrong_content_type_is_still_read():
    # 有的网关流照发，只是类型没标成 event-stream
    upstream = install(sse(*split_text(OUTPUT, 6), headers={"content-type": "text/plain"}))
    result = interview()
    assert upstream.calls == 1
    assert result.reply == REPLY
    assert result.brief.industry == "社区烘焙店"


# ---------- 结构化部分缺失或坏了：补一次只要结构化部分的请求 ----------


def test_missing_marker_keeps_the_reply_and_asks_for_the_structure_once():
    upstream = install(sse(*split_text(REPLY, 4)), STRUCT)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 2
    # 正文不重新生成：送出去的就是流里的那一份
    assert "".join(deltas) == REPLY == result.reply
    assert result.brief.industry == "社区烘焙店"
    first, second = upstream.requests
    assert is_stream(first)
    # 补救请求不带流式，用 JSON 模式，并把已经送出的正文放进数据块
    body = request_json(second)
    assert "stream" not in body
    assert body["response_format"] == {"type": "json_object"}
    assert body["model"] == "chat-model"
    assert external_data(second)["reply"] == REPLY
    assert external_data(second)["message"] == "我们是做社区烘焙店的"
    assert result.usage.calls == 2
    assert result.usage.units == 1


@pytest.mark.parametrize(
    "tail",
    [
        '{"brief": {"industry": "社区烘焙店"',
        "这里本来应该是 JSON",
        "[1, 2, 3]",
        '{"ready": true}',
        '{"brief": "社区烘焙店"}',
        "",
    ],
)
def test_broken_structure_uses_the_repair_request(tail):
    upstream = install(sse(*split_text(f"{REPLY}\n{REPLY_MARKER}\n{tail}", 6)), STRUCT)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 2
    assert "".join(deltas) == REPLY == result.reply
    assert_clean(deltas)
    assert result.brief.industry == "社区烘焙店"


@pytest.mark.parametrize(
    "repair",
    [
        "还是不是 JSON",
        "{}",
        raw_response([]),
        raw_response({"error": "down"}, status=500),
        raw_response({"error": "nope"}, status=401),
        httpx.ConnectError("boom"),
    ],
)
def test_repair_failure_means_no_structure_and_no_error(repair):
    install(sse(*split_text(REPLY, 4)), repair)
    known = ai.BrandBrief(industry="咖啡店")
    deltas: list[str] = []
    result = interview(deltas.append, brief=known)
    # 访谈：定位字段不变、ready=False，不抛错
    assert result.reply == REPLY == "".join(deltas)
    assert result.brief == known
    assert result.ready is False


def test_repair_is_asked_only_once():
    upstream = install(sse(REPLY), "不是 JSON", STRUCT)
    result = interview()
    assert upstream.calls == 2
    assert result.brief == ai.BrandBrief()


def test_assistant_without_structure_has_empty_ops_and_actions():
    upstream = install(sse("好的，已改成每天发 2 条。"), "不是 JSON")
    deltas: list[str] = []
    result = assistant(deltas.append)
    assert upstream.calls == 2
    assert result.reply == "好的，已改成每天发 2 条。" == "".join(deltas)
    assert result.ops == ()
    assert result.actions == ()


def test_assistant_repair_request_carries_the_reply_and_returns_ops():
    ops = {"ops": [{"op": "set", "path": "publish.per_day", "value": 2}], "actions": []}
    upstream = install(sse("好的，已改成每天发 2 条。"), json.dumps(ops))
    result = assistant()
    assert result.ops == ({"op": "set", "path": "publish.per_day", "value": 2},)
    assert external_data(upstream.requests[1])["reply"] == "好的，已改成每天发 2 条。"
    assert "stream" not in request_json(upstream.requests[1])


# ---------- 上游不支持流式：退回一次性请求 ----------


def test_upstream_rejecting_stream_falls_back_to_one_shot_request():
    def handler(request):
        if is_stream(request):
            return httpx.Response(400, json={"error": {"message": "stream is not supported"}})
        return chat_response(OUTPUT, usage={"prompt_tokens": 50, "completion_tokens": 20})

    upstream = Upstream(handler)
    install_transport(upstream)
    deltas: list[str] = []
    result = interview(deltas.append)
    # 先带 stream_options 试，400 后去掉再试，仍是 400 才退回一次性请求
    bodies = [request_json(request) for request in upstream.requests]
    assert [(body.get("stream"), "stream_options" in body) for body in bodies] == [(True, True), (True, False), (None, False)]
    assert "response_format" not in bodies[2]
    # 一次性请求拿到后，正文整段交给 on_delta
    assert deltas == [REPLY]
    assert result.reply == REPLY
    assert result.brief.industry == "社区烘焙店"
    assert result.usage == ai.Usage(units=1, calls=1, tokens_in=50, tokens_out=20)


def test_stream_options_rejected_then_stream_without_it_works():
    def handler(request):
        if "stream_options" in request_json(request):
            return httpx.Response(400, json={"error": "unknown parameter stream_options"})
        return httpx.Response(200, content=sse_body(split_text(OUTPUT, 5)), headers=SSE_HEADERS)

    upstream = Upstream(handler)
    install_transport(upstream)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 2
    assert all(is_stream(request) for request in upstream.requests)
    assert len(deltas) > 1
    assert result.reply == REPLY


@pytest.mark.parametrize(
    "not_sse",
    [
        lambda request: chat_response(OUTPUT),
        text_response("<html><body>gateway</body></html>"),
        text_response(""),
        raw_response({"unexpected": True}),
    ],
)
def test_non_sse_response_falls_back_to_one_shot_request(not_sse):
    # 上游回的不是 SSE：退回不带 stream 的一次性请求
    upstream = install(not_sse, OUTPUT)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 2
    assert is_stream(upstream.requests[0])
    assert "stream" not in request_json(upstream.requests[1])
    assert deltas == [REPLY]
    assert result.brief.industry == "社区烘焙店"
    # 两次请求上游都处理了，都计入
    assert result.usage.calls == 2


def test_one_shot_fallback_without_structure_still_repairs():
    # 退回一次性请求后只拿到正文：照样补一次结构化部分
    upstream = install(raw_response({"error": "no stream"}, status=400), raw_response({"error": "no stream"}, status=400), REPLY, STRUCT)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 4
    assert deltas == [REPLY]
    assert result.brief.industry == "社区烘焙店"


def test_one_shot_fallback_retries_bad_body_once_when_stream_unsupported():
    no_stream = raw_response({"error": "no stream"}, status=400)
    upstream = install(no_stream, no_stream, raw_response([]), OUTPUT)
    result = interview()
    assert upstream.calls == 4
    assert result.reply == REPLY
    upstream = install(no_stream, no_stream, raw_response([]))
    with pytest.raises(ai.AiBadOutput):
        interview()
    assert upstream.calls == 4


# ---------- 中途断开 ----------


@pytest.mark.parametrize(
    "first",
    [
        broken_sse(),
        broken_sse("  \n"),
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("timed out"),
        raw_response({"error": "busy"}, status=503),
        raw_response({"error": "slow down"}, status=429),
        sse(),
    ],
)
def test_failure_before_any_text_falls_back_to_one_shot_request(first):
    upstream = install(first, OUTPUT)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 2
    assert "stream" not in request_json(upstream.requests[1])
    assert deltas == [REPLY]
    assert result.reply == REPLY
    assert result.brief.industry == "社区烘焙店"


def test_stream_broken_inside_the_marker_before_any_text_falls_back():
    # 断开时只收到了半个标记，一个字都没送出：按没拿到处理
    upstream = install(broken_sse(REPLY_MARKER[:4]), OUTPUT)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 2
    assert deltas == [REPLY]
    assert result.reply == REPLY


def test_stream_broken_after_some_text_keeps_it_and_repairs_the_structure():
    half = REPLY[:20]
    upstream = install(broken_sse(*split_text(half, 4)), STRUCT, OUTPUT)
    deltas: list[str] = []
    result = interview(deltas.append)
    # 已经送出的正文不重新生成，只补结构化部分
    assert upstream.calls == 2
    assert "".join(deltas) == half == result.reply
    assert external_data(upstream.requests[1])["reply"] == half
    assert result.brief.industry == "社区烘焙店"


def test_stream_broken_inside_the_structure_repairs_it():
    upstream = install(broken_sse(*split_text(f"{REPLY}\n{REPLY_MARKER}\n" + STRUCT[:15], 6)), STRUCT)
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 2
    assert "".join(deltas) == REPLY
    assert_clean(deltas)
    assert result.brief.industry == "社区烘焙店"


def test_error_event_inside_the_stream_counts_as_broken():
    body = sse_body([REPLY[:10]], done=False) + b'data: {"error": {"message": "overloaded"}}\n\n'
    upstream = install(lambda request: httpx.Response(200, content=body, headers=SSE_HEADERS), STRUCT)
    result = interview()
    assert upstream.calls == 2
    assert result.reply == REPLY[:10]
    assert result.brief.industry == "社区烘焙店"


# ---------- 一个字都没拿到 ----------


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("connection refused"),
        httpx.ReadTimeout("timed out"),
        raw_response({"error": "down"}, status=500),
        raw_response({"error": "slow down"}, status=429),
        broken_sse(),
    ],
)
def test_nothing_received_raises_unavailable_after_one_retry(failure):
    upstream = install(failure)
    deltas: list[str] = []
    with pytest.raises(ai.AiUnavailable) as caught:
        interview(deltas.append)
    assert str(caught.value) == MSG_UNAVAILABLE
    # 流式那一次算第一次，退回的一次性请求算重试，一共两次
    assert upstream.calls == 2
    assert deltas == []


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failure_is_not_retried(status):
    upstream = install(raw_response({"error": "invalid key secret"}, status=status))
    with pytest.raises(ai.AiUnavailable) as caught:
        interview()
    assert str(caught.value) == MSG_AUTH
    assert upstream.calls == 1


def test_auth_failure_on_the_fallback_request_is_reported():
    upstream = install(raw_response({"error": "busy"}, status=503), raw_response({"error": "bad key"}, status=401))
    with pytest.raises(ai.AiUnavailable) as caught:
        interview()
    assert str(caught.value) == MSG_AUTH
    assert upstream.calls == 2


@pytest.mark.parametrize("status", [404, 422])
def test_other_client_errors_are_not_retried(status):
    upstream = install(raw_response({"error": "model not found"}, status=status))
    with pytest.raises(ai.AiUnavailable) as caught:
        interview()
    assert str(status) in str(caught.value)
    assert upstream.calls == 1


def test_empty_output_twice_is_bad_output():
    upstream = install(sse(), raw_response({"choices": [{"message": {"content": ""}}]}))
    with pytest.raises(ai.AiBadOutput):
        interview()
    assert upstream.calls == 2


@pytest.mark.parametrize(
    ("config", "message"),
    [
        (chat_cfg(enabled=False), "AI 服务已停用"),
        (chat_cfg(base_url=""), "还没有配置 AI 服务"),
        (ai.LlmConfig("https://llm.example/v1", "k", "", ""), "还没有配置 AI 服务"),
        (chat_cfg(base_url="llm.example/v1"), "AI 服务的接口地址不正确"),
    ],
)
def test_not_ready_config_raises_without_any_request(config, message):
    upstream = install(sse(OUTPUT))
    with pytest.raises(ai.AiUnavailable) as caught:
        interview(config=config)
    assert str(caught.value) == message
    assert upstream.calls == 0


# ---------- on_delta 抛出的异常 ----------


class Interrupted(Exception):
    pass


def test_on_delta_exception_propagates_and_stops_everything():
    upstream = install(sse(*split_text(OUTPUT, 4)), STRUCT)
    seen: list[str] = []

    def on_delta(text):
        seen.append(text)
        if len(seen) == 2:
            raise Interrupted("客户端断开了")

    with pytest.raises(Interrupted):
        interview(on_delta)
    # 异常原样向外抛：不吞、不退回一次性请求、不再调用回调
    assert len(seen) == 2
    assert upstream.calls == 1


def test_on_delta_exception_that_looks_like_a_network_error_is_not_swallowed():
    upstream = install(sse(*split_text(OUTPUT, 4)), OUTPUT)

    def on_delta(text):
        raise httpx.ReadError("调用方自己抛的")

    with pytest.raises(httpx.ReadError):
        interview(on_delta)
    assert upstream.calls == 1


def test_on_delta_exception_in_the_one_shot_fallback_propagates():
    upstream = install(raw_response({"error": "busy"}, status=503), OUTPUT, STRUCT)

    def on_delta(text):
        raise Interrupted()

    with pytest.raises(Interrupted):
        interview(on_delta)
    assert upstream.calls == 2


def test_on_delta_is_optional():
    install(sse(*split_text(OUTPUT, 4)))
    result = interview(None)
    assert result.reply == REPLY


# ---------- 模型不守约定的几种写法 ----------


def test_pure_json_output_is_not_streamed_as_text():
    # 模型一上来就写 JSON：不能把 JSON 一段段送给用户；里面带了 reply 就整段送出
    output = json.dumps({"reply": REPLY, "brief": FIELDS, "ready": False}, ensure_ascii=False)
    upstream = install(sse(*split_text(output, 5)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 1
    assert deltas == [REPLY]
    assert result.reply == REPLY
    assert result.brief.industry == "社区烘焙店"


def test_fenced_json_output_is_not_streamed_as_text():
    output = "```json\n" + json.dumps({"reply": REPLY, "brief": FIELDS}, ensure_ascii=False) + "\n```"
    install(sse(*split_text(output, 3)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert deltas == [REPLY]
    assert result.brief.industry == "社区烘焙店"


@pytest.mark.parametrize("size", [1, 3, 8, 1000])
def test_json_right_after_the_reply_without_marker_is_held_back(size):
    # 忘了写分隔标记，另起一行直接写 JSON：JSON 不送出，照样当结构化部分用
    upstream = install(sse(*split_text(f"{REPLY}\n{STRUCT}", size)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 1
    assert "".join(deltas) == REPLY == result.reply
    assert_clean(deltas)
    assert result.brief.industry == "社区烘焙店"


def test_fenced_json_after_the_marker_is_parsed():
    install(sse(*split_text(f"{REPLY}\n{REPLY_MARKER}\n```json\n{STRUCT}\n```", 5)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert "".join(deltas) == REPLY
    assert result.brief.industry == "社区烘焙店"


def test_marker_on_the_same_line_as_the_reply():
    install(sse(*split_text(f"{REPLY}{REPLY_MARKER}{STRUCT}", 4)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert "".join(deltas) == REPLY == result.reply
    assert result.brief.industry == "社区烘焙店"


def test_structure_without_reply_gets_a_fallback_reply():
    # 模型只写了标记和 JSON，没有正文：按进度补一句固定的话，同样交给 on_delta
    upstream = install(sse(*split_text(f"{REPLY_MARKER}\n{STRUCT}", 4)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert upstream.calls == 1
    assert result.brief.industry == "社区烘焙店"
    assert result.reply
    assert "".join(deltas) == result.reply
    assert "主要卖什么" in result.reply
    assert_clean(deltas)


def test_text_after_the_structure_is_ignored():
    install(sse(*split_text(f"{OUTPUT}\n以上就是全部内容。", 5)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert "".join(deltas) == REPLY
    assert result.brief.industry == "社区烘焙店"


def test_second_marker_is_not_delivered():
    install(sse(*split_text(f"{OUTPUT}\n{REPLY_MARKER}\n{{}}", 5)))
    deltas: list[str] = []
    result = interview(deltas.append)
    assert "".join(deltas) == REPLY
    assert result.brief.industry == "社区烘焙店"


# ---------- ReplySplitter 本身 ----------


def run_splitter(chunks: list[str]) -> tuple[list[str], str, str]:
    deltas: list[str] = []
    splitter = ReplySplitter(deltas.append)
    for chunk in chunks:
        splitter.feed(chunk)
    splitter.finish()
    return deltas, splitter.reply, splitter.tail


def test_splitter_result_does_not_depend_on_where_the_chunks_are_cut():
    text = f"第一段。\n\n第二段，带一个 < 符号和 `代码`。\n{REPLY_MARKER}\n" + '{"ops": []}'
    expected_reply = "第一段。\n\n第二段，带一个 < 符号和 `代码`。"
    for first in range(1, len(text)):
        for second in (first + 1, first + 3, len(text)):
            chunks = [text[:first], text[first:second], text[second:]]
            deltas, reply, tail = run_splitter([chunk for chunk in chunks if chunk])
            assert reply == expected_reply == "".join(deltas), (first, second)
            assert tail == '{"ops": []}', (first, second)


def test_splitter_keeps_inner_whitespace_and_drops_outer_whitespace():
    deltas, reply, tail = run_splitter(["\n\n  你好，", "\n\n", "再见  \n", "\n"])
    assert reply == "你好，\n\n再见"
    assert "".join(deltas) == reply
    assert tail == ""


def test_splitter_releases_text_that_only_looked_like_a_marker():
    deltas, reply, _ = run_splitter(["价格 <", "<", "< 100 元", "，很划算"])
    assert reply == "价格 <<< 100 元，很划算"
    assert "".join(deltas) == reply


def test_splitter_drops_a_truncated_marker_at_the_end():
    deltas, reply, tail = run_splitter(["好的，记下了。", "\n<<<JS"])
    assert reply == "好的，记下了。"
    assert deltas == ["好的，记下了。"]
    assert tail == ""


def test_splitter_drops_truncated_json_after_the_reply():
    deltas, reply, tail = run_splitter(["好的，记下了。\n", '{"brief": {"indus'])
    assert reply == "好的，记下了。"
    assert deltas == ["好的，记下了。"]
    assert tail == ""


def test_splitter_cuts_json_written_on_the_same_line_from_the_final_reply():
    # 没换行就接着写了 JSON：流的过程中拦不住，但最后落库的回复里要去掉，并当作结构化部分
    _, reply, tail = run_splitter(["好的，已经改了。", '{"ops": [], "actions": []}'])
    assert reply == "好的，已经改了。"
    assert json.loads(tail) == {"ops": [], "actions": []}


def test_splitter_removes_a_misspelled_marker_line_from_the_final_reply():
    _, reply, tail = run_splitter(["好的，已经改了。\n<<JSON>>\n", '{"ops": []}'])
    assert reply == "好的，已经改了。"
    assert json.loads(tail) == {"ops": []}


def test_splitter_inline_code_is_not_mistaken_for_a_fence():
    deltas, reply, _ = run_splitter(["可以这样写：\n", "`", "每天发 2 条", "`", " 就行"])
    assert reply == "可以这样写：\n`每天发 2 条` 就行"
    assert "".join(deltas) == reply
