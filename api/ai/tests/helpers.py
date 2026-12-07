"""AI 模块测试的公用工具：构造配置和产品档案、替换 HTTP 层、拼上游响应。"""

from __future__ import annotations

import json
import re

import httpx

import api.ai as ai
import api.ai.client as client


def cfg(**overrides) -> ai.LlmConfig:
    data = {
        "base_url": "https://llm.example/v1",
        "api_key": "secret",
        "model_score": "score-model",
        "model_draft": "draft-model",
    }
    data.update(overrides)
    return ai.LlmConfig(**data)


def product(**overrides) -> ai.ProductBrief:
    data = {
        "name": "脉客",
        "summary": "社媒获客工具",
        "selling_points": "自动找潜在客户",
        "intent_signals": "问价格\n求推荐",
        "exclude_signals": "同行",
        "tone": "真诚自然",
    }
    data.update(overrides)
    return ai.ProductBrief(**data)


def install_transport(handler) -> None:
    client._transport = httpx.MockTransport(handler)


def chat_response(content, *, usage=None, model="mock-model", status=200) -> httpx.Response:
    """一条正常结构的 chat/completions 响应，content 是模型输出的文本。"""
    body = {"model": model, "choices": [{"message": {"content": content}}]}
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(status, json=body)


def raw_response(body, status=200):
    """处理函数：上游原样返回 body 这个 JSON，不保证是 chat/completions 的结构。"""

    def handler(request):
        return httpx.Response(status, json=body)

    return handler


def text_response(text, status=200):
    """处理函数：上游返回一段不是 JSON 的文本（例如网关的错误页）。"""

    def handler(request):
        return httpx.Response(status, text=text)

    return handler


def request_json(request: httpx.Request) -> dict:
    return json.loads(request.content.decode("utf-8"))


def system_message(request: httpx.Request) -> str:
    return request_json(request)["messages"][0]["content"]


def user_message(request: httpx.Request) -> str:
    return request_json(request)["messages"][1]["content"]


def boundary(request: httpx.Request) -> tuple[str, str]:
    """本次请求的数据块边界标记（开始，结束），从系统提示里读出随机串再拼出来。"""
    token = re.search(r"<<<DATA:([0-9a-f]+)>>>", system_message(request)).group(1)
    return f"<<<DATA:{token}>>>", f"<<<END:{token}>>>"


def data_block_text(request: httpx.Request) -> str:
    """用户消息里数据块的原始文本（第一个开始标记到第一个结束标记之间）。"""
    begin, end = boundary(request)
    user = user_message(request)
    return user[user.index(begin) + len(begin) : user.index(end)].strip()


def external_data(request: httpx.Request) -> dict:
    """数据块里的外部内容（评论、昵称、帖子、对话历史）。"""
    return json.loads(data_block_text(request))


def outside_block(request: httpx.Request) -> str:
    """用户消息里数据块以外的部分。"""
    begin, end = boundary(request)
    user = user_message(request)
    return user[: user.index(begin)] + user[user.index(end) + len(end) :]


def section(request: httpx.Request, title: str) -> str:
    """数据块之外某一段的正文（「【标题】…」那一行之后，到下一段之前）；没有这一段时返回空字符串。"""
    text = "\n" + outside_block(request)
    # 只认写在行首的段落标题；开头那句话里顺带提到的「【任务参数】」不算
    marker = f"\n【{title}】"
    if marker not in text:
        return ""
    body = text.split(marker, 1)[1].split("\n", 1)[1]
    return body.split("\n\n【", 1)[0].strip()


class Upstream:
    """假上游：按顺序回放一组回复，回放完后一直重复最后一个，并记下收到的全部请求。

    回复可以是字符串（当作模型输出的 content）、异常（当作网络错误抛出）或处理函数。
    """

    def __init__(self, *replies):
        self.replies = replies
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(request)
        return chat_response(reply)

    @property
    def calls(self) -> int:
        return len(self.requests)


def install(*replies) -> Upstream:
    upstream = Upstream(*replies)
    install_transport(upstream)
    return upstream


# ---------- 流式（SSE）上游的模拟 ----------

SSE_HEADERS = {"content-type": "text/event-stream; charset=utf-8"}


def sse_body(pieces, *, usage=None, model="mock-model", done=True) -> bytes:
    """把一组文本片段拼成 chat/completions 的 SSE 响应体：每个片段一个数据块，最后可选带 usage 和 [DONE]。"""
    lines = []
    for piece in pieces:
        lines.append("data: " + json.dumps({"model": model, "choices": [{"index": 0, "delta": {"content": piece}}]}, ensure_ascii=False))
    if usage is not None:
        lines.append("data: " + json.dumps({"model": model, "choices": [], "usage": usage}))
    if done:
        lines.append("data: [DONE]")
    return ("\n\n".join(lines) + "\n\n").encode("utf-8")


def sse(*pieces, usage=None, model="mock-model", done=True, headers=None):
    """处理函数：上游按流式返回这些片段。"""

    def handler(request):
        return httpx.Response(200, content=sse_body(pieces, usage=usage, model=model, done=done), headers=headers or SSE_HEADERS)

    return handler


class _BrokenStream(httpx.SyncByteStream):
    """先给出一段数据，然后连接断开。"""

    def __init__(self, data: bytes, error: Exception) -> None:
        self.data = data
        self.error = error

    def __iter__(self):
        if self.data:
            yield self.data
        raise self.error


def broken_sse(*pieces, error=None):
    """处理函数：流式返回这些片段之后连接中断（没有 [DONE]）。"""

    def handler(request):
        stream = _BrokenStream(sse_body(pieces, done=False) if pieces else b"", error or httpx.ReadError("connection reset"))
        return httpx.Response(200, headers=SSE_HEADERS, stream=stream)

    return handler


def is_stream(request: httpx.Request) -> bool:
    return request_json(request).get("stream") is True


def split_text(text: str, size: int) -> list[str]:
    """把一段文本按 size 个字符切开，模拟上游一小块一小块地往回送。"""
    return [text[index : index + size] for index in range(0, len(text), size)]
