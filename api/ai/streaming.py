"""流式对话的输出约定和兜底（契约第 16 节）。

约定：模型先写给用户看的回复正文，再单独一行写分隔标记，最后写一个 JSON 对象（结构化部分）。
正文边到边交给 on_delta；分隔标记和它后面的内容不送出，标记被切在两个数据块之间时也不会漏出一部分。
上游不支持流式、中途断开、结构化部分缺失时怎么办，见 chat_reply。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from . import client as _client
from .types import AiBadOutput, AiError, LlmConfig, OnDelta, Usage, add_usage

# 正文与结构化部分之间的分隔标记，固定写法，提示词里要求模型单独一行输出
REPLY_MARKER = "<<<JSON>>>"

_TEXT = "text"        # 还在正文里
_MARKED = "marked"    # 见到了分隔标记
_GUESSED = "guessed"  # 没见到标记，但后面另起一行开始写 JSON 了

_FENCE = "```"
# 另起一行以花括号或代码围栏开头：模型忘了写分隔标记、直接开始写 JSON 时的样子
_GUESS_LATER_RE = re.compile(r"\n[ \t]*(\{|```)")
_GUESS_FIRST_RE = re.compile(r"[ \t]*(\{|```)")
# 行首的一两个反引号，可能是代码围栏的开头
_FENCE_START_RE = re.compile(r"\n[ \t]*`{1,2}$")
# 正文最后一行如果只是一个写走样的分隔标记（比如少了一个尖括号），收尾时去掉
_BROKEN_MARKER_RE = re.compile(r"\n?[ \t]*[<>\[\]=#*\-_ ]*JSON[<>\[\]=#*\-_ ]*$", re.IGNORECASE)


class ReplySplitter:
    """把模型的输出分成「给用户看的正文」和「结构化部分」，正文边到边送出。

    除了约定的写法，还兜住几种不守约定的情况，免得把 JSON 送到用户眼前：
    一上来就写 JSON、忘了写分隔标记直接另起一行写 JSON、把 JSON 包在代码围栏里。
    """

    def __init__(self, on_delta: OnDelta | None) -> None:
        self._on_delta = on_delta
        # 还不能确定要不要送出的结尾：空白，或者可能是分隔标记、代码围栏开头的片段
        self._pending = ""
        self._sent: list[str] = []
        self._held: list[str] = []
        self._mode = _TEXT
        # 结构化部分的原文，finish 之后才有
        self.tail = ""

    @property
    def delivered(self) -> bool:
        """有没有正文已经送出去了。"""
        return bool(self._sent)

    @property
    def reply(self) -> str:
        return "".join(self._sent)

    def feed(self, chunk: str) -> None:
        """喂进一段模型输出。能确定是正文的部分立刻送出，其余先留着。"""
        if not chunk:
            return
        if self._mode != _TEXT:
            self._held.append(chunk)
            return
        pending = self._pending + chunk
        if not self._sent:
            # 正文开头的空白不要
            pending = pending.lstrip()
        boundary = self._boundary(pending)
        if boundary is not None:
            start, end, mode = boundary
            self._pending = ""
            self._mode = mode
            self._held.append(pending[end:])
            self._emit(pending[:start].rstrip())
            return
        keep = self._safe_length(pending)
        self._pending = pending[keep:]
        self._emit(pending[:keep])

    def finish(self) -> None:
        """输出结束时调用一次：定下结构化部分的原文。留着没送的只可能是空白或半个标记，都不要。"""
        held = "".join(self._held)
        self._held = []
        self._pending = ""
        if self._mode == _MARKED:
            self.tail = held.strip()
            return
        if self._mode == _GUESSED:
            self._finish_guessed(held)
            return
        self._cut_trailing_json()

    def _boundary(self, pending: str) -> tuple[int, int, str] | None:
        """正文到哪里为止：返回（正文结束的位置，结构化部分开始的位置，分界的方式）。"""
        found: tuple[int, int, str] | None = None
        index = pending.find(REPLY_MARKER)
        if index >= 0:
            found = (index, index + len(REPLY_MARKER), _MARKED)
        match = _GUESS_LATER_RE.search(pending)
        if match is None and not self._sent:
            # 还没有送出任何正文：整个输出一上来就是 JSON
            match = _GUESS_FIRST_RE.match(pending)
        if match is not None and (found is None or match.start() < found[0]):
            found = (match.start(), match.start(1), _GUESSED)
        return found

    def _safe_length(self, pending: str) -> int:
        """pending 开头有多少个字符可以放心送出。

        结尾的空白先留着（分隔标记前面的换行不能送出去）；结尾可能是分隔标记或代码围栏的开头时，这一段也留着，
        等后面的内容来了再判断。
        """
        text = pending.rstrip()
        keep = len(text)
        for size in range(min(len(REPLY_MARKER) - 1, keep), 0, -1):
            if REPLY_MARKER.startswith(text[keep - size :]):
                keep -= size
                break
        else:
            match = _FENCE_START_RE.search(text)
            if match is not None:
                keep = match.start()
            elif not self._sent and text and _FENCE.startswith(text):
                keep = 0
        return len(pending[:keep].rstrip())

    def _emit(self, text: str) -> None:
        if not text:
            return
        self._sent.append(text)
        if self._on_delta is not None:
            # 回调抛出的异常原样向外抛，调用方用它来中断
            self._on_delta(text)

    def _finish_guessed(self, held: str) -> None:
        """没见到分隔标记、后面像是 JSON 的那一段：是完整的 JSON 就当结构化部分，不是就丢掉（多半是被截断的）。"""
        if REPLY_MARKER in held:
            # 标记写在了代码围栏里面：标记之后的才是结构化部分
            held = held.split(REPLY_MARKER, 1)[1]
        value = _json_object(held)
        if value is None:
            return
        self.tail = held.strip()
        if self._sent:
            # 标记写走样时那一行已经当正文送出去了：最后落库的回复里把它去掉
            cleaned = _BROKEN_MARKER_RE.sub("", "".join(self._sent)).rstrip()
            self._sent = [cleaned] if cleaned else []
            return
        # 整个输出就是一个 JSON：里面带了 reply 的话，把它当正文整段送出
        reply = value.get("reply")
        if isinstance(reply, str):
            self._emit(reply.strip())

    def _cut_trailing_json(self) -> None:
        """没见到分隔标记：正文末尾如果跟着一个完整的 JSON 对象（没换行就接着写了），把它切下来当结构化部分。"""
        text = "".join(self._sent)
        decoder = json.JSONDecoder()
        index = text.find("{")
        while index >= 0:
            try:
                value, end = decoder.raw_decode(text[index:])
            except ValueError:
                value, end = None, 0
            if isinstance(value, dict) and not text[index + end :].strip(" \t\r\n`"):
                self.tail = text[index : index + end]
                cleaned = text[:index].rstrip()
                self._sent = [cleaned] if cleaned else []
                return
            index = text.find("{", index + 1)


@dataclass(frozen=True)
class ReplyOutcome:
    """一轮流式对话的结果。value 是 parse 给出的结构化结果；拿不到结构化结果时为 None。"""

    reply: str
    value: Any
    usage: Usage
    model: str


def chat_reply(
    cfg: LlmConfig,
    *,
    model: str,
    prompt: Callable[[], tuple[str, str]],
    repair_prompt: Callable[[str], tuple[str, str]],
    parse: Callable[[Any], Any],
    on_delta: OnDelta | None = None,
) -> ReplyOutcome:
    """流式对话的一轮：正文边到边交给 on_delta，结构化部分解析好一并返回。

    prompt 给出主请求的（系统提示，用户消息）；repair_prompt(已经送出的正文) 给出只要结构化部分的补救请求；
    parse 把结构化部分的 JSON 转成结果，结构不对时抛 AiBadOutput。几种情况的处理：
    - 上游不支持流式（返回 400、回的不是 SSE），或者出错、中断时一个字都还没送出：退回不带 stream 的一次性请求，
      正文整段交给 on_delta。流式那一次出错算已经试过一次，一次性请求不再重试。
    - 正文已经送出（哪怕只送了一半就断了），结构化部分缺失或解析不了：不重新生成正文，补一次只要结构化部分的请求；
      仍拿不到时 value 为 None，不抛错。
    - 一个字都没拿到：网络、超时、5xx 抛 AiUnavailable；上游给的内容没法用抛 AiBadOutput。401 / 403 不重试。
    - on_delta 抛出的异常原样向外抛。
    """
    _client._ensure_ready(cfg, model)
    usage = Usage()
    splitter = ReplySplitter(on_delta)
    end = _client.stream_chat(cfg, model, _messages(prompt), splitter.feed)
    if end.usage is not None:
        usage = add_usage(usage, end.usage)
    model_name = end.model or model
    splitter.finish()
    value = _parse_tail(splitter.tail, parse)
    if not splitter.delivered and value is None:
        if end.state == _client.STREAM_BROKEN:
            time.sleep(_client._RETRY_SLEEP)
        # 只有「上游不支持流式」时一次性请求才按平常的规矩重试；其余情况流式那一次已经算试过了
        second_chance = end.state == _client.STREAM_UNSUPPORTED
        splitter, value, one_usage, model_name = _one_shot(cfg, model, prompt, parse, on_delta, second_chance)
        usage = add_usage(usage, one_usage)
    reply = splitter.reply
    if value is None:
        # 走到这里正文一定已经给用户了：不重新生成，只补结构化部分
        value, repair_usage = _repair(cfg, model, partial(repair_prompt, reply), parse)
        usage = add_usage(usage, repair_usage)
    return ReplyOutcome(reply=reply, value=value, usage=usage, model=model_name)


def _messages(prompt: Callable[[], tuple[str, str]]) -> list[dict]:
    # 每发一次请求都重新拼提示词，数据块的随机边界每次都是新的
    system, user = prompt()
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _one_shot(
    cfg: LlmConfig,
    model: str,
    prompt: Callable[[], tuple[str, str]],
    parse: Callable[[Any], Any],
    on_delta: OnDelta | None,
    second_chance: bool,
) -> tuple[ReplySplitter, Any, Usage, str]:
    """不带 stream 的一次性请求，输出的约定与流式相同；拿到后把正文整段交给 on_delta。

    返回（分好的输出，结构化结果或 None，用量，模型名）。正文和结构化部分都拿不到时抛 AiBadOutput。
    """
    usage = Usage()
    error = AiBadOutput(_client.MSG_BAD_RESPONSE)
    for _ in range(2 if second_chance else 1):
        messages = _messages(prompt)
        data = _client._post_chat(cfg, model, messages, json_mode=False, retry=second_chance)
        usage = add_usage(usage, _client._usage_from_response(data, messages))
        try:
            content = _client._content_from_response(data)
        except AiBadOutput as exc:
            error = exc
            continue
        splitter = ReplySplitter(on_delta)
        splitter.feed(content)
        splitter.finish()
        value = _parse_tail(splitter.tail, parse)
        if splitter.delivered or value is not None:
            return splitter, value, usage, _client._model_name(data, model)
    raise error


def _repair(cfg: LlmConfig, model: str, prompt: Callable[[], tuple[str, str]], parse: Callable[[Any], Any]) -> tuple[Any, Usage]:
    """补一次只要结构化部分的请求（JSON 模式，不带流式）。拿不到就返回 None，任何 AI 错误都不向外抛。"""
    messages = _messages(prompt)
    try:
        data = _client._post_chat(cfg, model, messages)
    except AiError:
        return None, Usage()
    usage = _client._usage_from_response(data, messages)
    try:
        value = _client._apply_parse(parse, _client._parse_json_value(_client._content_from_response(data)))
    except AiBadOutput:
        return None, usage
    return value, usage


def _parse_tail(tail: str, parse: Callable[[Any], Any]) -> Any:
    """解析结构化部分的原文；没有、不是 JSON、结构不对都返回 None。"""
    if not tail:
        return None
    try:
        return _client._apply_parse(parse, _client._parse_json_value(tail))
    except AiBadOutput:
        return None


def _json_object(text: str) -> dict | None:
    try:
        value = _client._parse_json_value(text)
    except AiBadOutput:
        return None
    return value if isinstance(value, dict) else None
