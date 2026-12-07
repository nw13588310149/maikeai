"""工作台流式事件编码。"""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from ..ai import AiError, OnDelta
from ..core.errors import AppError

log = logging.getLogger("flow.stream")

STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def encode(event: str, data: dict[str, Any]) -> str:
    """把一个事件编码成浏览器可消费的 SSE 文本。"""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


def events(items: Iterable[tuple[str, dict[str, Any]]]) -> Iterator[str]:
    """编码事件序列。"""
    for event_name, data in items:
        yield encode(event_name, data)


def error_event(exc: Exception) -> str:
    """把异常变成给商家看的 error 事件：业务错误带原来的错误码和文案，其余只说一句能照做的话。"""
    if isinstance(exc, AppError):
        return encode("error", {"code": exc.code, "message": exc.message})
    if isinstance(exc, AiError):
        return encode("error", {"code": exc.code, "message": "AI 暂时没有回应，请稍后再试一次"})
    return encode("error", {"code": "flow_error", "message": "这一步没有完成，请稍后重试"})


def safe_stream(factory) -> Iterator[str]:
    """把生成器异常转成 error，并保证每条流都有 done。客户端已经断开（生成器被关闭）时不再往外写。"""
    try:
        yield from factory()
    except GeneratorExit:
        raise
    except Exception as exc:
        if not isinstance(exc, (AppError, AiError)):
            log.exception("流式接口出错")
        yield error_event(exc)
    yield encode("done", {})


def stream_call(call: Callable[[OnDelta], Any]) -> Iterator[tuple[str, Any]]:
    """跑一次带流式回调的模型调用，回复的增量一到就交出来，不等整轮结束。

    `call(on_delta)` 在工作线程里执行（它只调模型，不碰数据库会话）。依次产出 `("delta", 文本)`，
    最后产出 `("result", call 的返回值)`；`call` 抛的异常在这里原样抛出。
    """
    box: queue.Queue[tuple[str, Any]] = queue.Queue()

    def work() -> None:
        try:
            box.put(("result", call(lambda text: box.put(("delta", text)))))
        except BaseException as exc:  # 包括模型库抛的任何错：都交回主线程处理
            box.put(("error", exc))

    threading.Thread(target=work, name="flow-stream-call", daemon=True).start()
    while True:
        kind, value = box.get()
        if kind == "error":
            raise value
        yield kind, value
        if kind == "result":
            return
