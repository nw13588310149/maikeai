from __future__ import annotations

import contextlib
import json
import os
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from .types import AiBadOutput, AiError, AiUnavailable, LlmConfig, Usage

_transport: httpx.BaseTransport | None = None
_RETRY_SLEEP = 1.0
# 估算用量时一张图片折算成多少个字符（不能按 base64 的长度算，那样会多出几十倍）
_IMAGE_CHARS = 2000

# 一次流式请求的结局
STREAM_DONE = "done"                # 流正常结束
STREAM_BROKEN = "broken"            # 网络错误、超时、5xx、429，或者读到一半断了
STREAM_UNSUPPORTED = "unsupported"  # 上游不支持流式：返回 400，或者回的不是 SSE
_STREAM_REJECTED = "rejected"       # 这一次请求被 400 拒绝（内部用：先去掉 stream_options 再试）

# 给运营人员和商家看的错误文案（契约 12.7）。不带密钥、提示词，也不照搬上游的原始报错
MSG_DISABLED = "AI 服务已停用"
MSG_NOT_CONFIGURED = "还没有配置 AI 服务"
MSG_BAD_URL = "AI 服务的接口地址不正确"
MSG_AUTH = "AI 服务的密钥无效或没有权限"
MSG_UNAVAILABLE = "AI 服务暂时不可用，请稍后再试"
MSG_BAD_RESPONSE = "AI 服务返回的内容格式不对"
MSG_BAD_JSON = "AI 返回的内容不是可识别的 JSON"
MSG_BAD_STRUCTURE = "AI 返回的内容结构不对"


def config_from_settings(llm: dict, api_key: str, env: Mapping[str, str] = os.environ) -> LlmConfig:
    """把站点设置 llm 和环境变量合成一份配置：设置优先，设置为空时回退环境变量。"""
    llm = llm or {}

    def pick(setting_key: str, env_key: str) -> str:
        value = llm.get(setting_key)
        return str(value if value not in (None, "") else env.get(env_key, "")).strip()

    base_url = pick("base_url", "LLM_BASE_URL")
    key = str(api_key or env.get("LLM_API_KEY", "")).strip()
    model_score = pick("model_score", "LLM_MODEL_SCORE")
    model_draft = pick("model_draft", "LLM_MODEL_DRAFT")
    # 两个模型名互为回退：只配了一个时，打分和起草用同一个模型
    if not model_score:
        model_score = model_draft
    if not model_draft:
        model_draft = model_score
    # 对话模型：设置 llm.model_chat，回退环境变量 LLM_MODEL_CHAT，再回退起草模型（契约第 16 节）
    model_chat = pick("model_chat", "LLM_MODEL_CHAT") or model_draft
    # 看图模型：设置 llm.model_vision，回退环境变量 LLM_MODEL_VISION，不再回退（没配就是没有看图能力）
    model_vision = pick("model_vision", "LLM_MODEL_VISION")
    try:
        timeout = float(llm.get("timeout", 30) or 30)
    except (TypeError, ValueError):
        timeout = 30.0
    enabled = _parse_enabled(llm.get("enabled"))
    # 主机名以 .test 结尾或 LLM_FAKE=1 时走假实现，不发网络请求（测试和联调用）
    fake = env.get("LLM_FAKE") == "1" or _hostname(base_url).endswith(".test")
    return LlmConfig(
        base_url=base_url,
        api_key=key,
        model_score=model_score,
        model_draft=model_draft,
        timeout=timeout,
        enabled=enabled,
        fake=fake,
        model_chat=model_chat,
        model_vision=model_vision,
    )


def _parse_enabled(value: Any) -> bool:
    """llm.enabled 的取值（契约 12.7）：布尔值，或字符串 true / false / 1 / 0（不区分大小写）；缺省视为启用。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        # 只有明确写了 false / 0 才算停用；空字符串和认不出的写法按缺省处理
        return value.strip().lower() not in ("false", "0")
    return True


def _hostname(base_url: str) -> str:
    # 地址写错了（比如方括号不成对）时 urlparse 会抛 ValueError，这里只取主机名，取不出就当没有
    try:
        return urlparse(base_url).hostname or ""
    except ValueError:
        return ""


def chat_json(
    cfg: LlmConfig,
    *,
    model: str,
    prompt: Callable[[], tuple[str, Any]],
    parse: Callable[[Any], Any] | None = None,
) -> tuple[Any, Usage, str]:
    """调模型并把输出解析成结果，返回（结果，用量，实际模型名）。

    prompt 每调用一次给出一份（系统提示，用户消息）。重试时会重新调用它，这样数据块的随机边界每次请求都是新的。
    用户消息一般是字符串；看图时是 OpenAI 兼容的多模态数组（文字加 image_url）。
    parse 把模型给出的 JSON 转成调用方要的结果，结构不对时抛 AiBadOutput；不传则原样返回解析出的 JSON。
    对外只抛 AiError 的子类：网络、超时、5xx、配置问题抛 AiUnavailable，输出无法解析抛 AiBadOutput。
    """
    _ensure_ready(cfg, model)
    usage_total = Usage()
    last_error: AiBadOutput | None = None
    # 输出无法解析时最多重试一次，仍失败抛 AiBadOutput（契约 12.7）。无法解析包括三种情况：
    # 上游响应体不是预期结构；模型输出不是合法 JSON；是合法 JSON 但结构不对（parse 抛 AiBadOutput）。
    # 凡是拿到了上游响应的调用，用量都如实计入。
    for _ in range(2):
        system, user = prompt()
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        data = _post_chat(cfg, model, messages)
        usage_total = _add_usage(usage_total, _usage_from_response(data, messages))
        try:
            value = _parse_json_value(_content_from_response(data))
            result = _apply_parse(parse, value)
        except AiBadOutput as exc:
            last_error = exc
            continue
        return result, usage_total, _model_name(data, model)
    raise last_error or AiBadOutput(MSG_BAD_JSON)


def test_connection(cfg: LlmConfig) -> dict:
    """发一条极短的请求检查连通性，返回 {ok, model, latency_ms, error}，不抛异常。"""
    model = cfg.model_draft or cfg.model_score
    if cfg.fake:
        return {"ok": True, "model": model or "fake", "latency_ms": 0, "error": ""}
    started = time.perf_counter()
    error = ""
    try:
        _, _, model = chat_json(cfg, model=model, prompt=_ping_prompt)
    except AiError as exc:
        # 与正式调用用同一套文案：已停用、还没有配置、密钥无效等
        error = str(exc)
    except Exception:  # noqa: BLE001 - 这个函数约定不抛异常
        error = "AI 服务测试失败，请检查配置"
    latency_ms = int((time.perf_counter() - started) * 1000)
    return {"ok": not error, "model": model, "latency_ms": latency_ms, "error": error}


def _ping_prompt() -> tuple[str, str]:
    # 连通性测试用的极短请求
    return "只输出 JSON：{\"ok\":true}", "请返回 {\"ok\":true}"


def _ensure_ready(cfg: LlmConfig, model: str) -> None:
    if cfg.fake:
        return
    # 停用优先于未配置：后台关掉开关时，不管其他项填没填都提示已停用
    if not cfg.enabled:
        raise AiUnavailable(MSG_DISABLED)
    base_url = (cfg.base_url or "").strip()
    if not base_url or not (model or "").strip():
        raise AiUnavailable(MSG_NOT_CONFIGURED)
    try:
        parsed = urlparse(base_url)
    except ValueError as exc:
        raise AiUnavailable(MSG_BAD_URL) from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise AiUnavailable(MSG_BAD_URL)
    # api_key 允许为空（自建服务不需要密钥）。填了但混进中文、空格或换行（多半是粘贴带进来的）时请求头发不出去，按密钥无效提示
    key = cfg.api_key or ""
    if not key.isascii() or not key.isprintable() or " " in key:
        raise AiUnavailable(MSG_AUTH)


def _post_chat(cfg: LlmConfig, model: str, messages: list[dict], *, json_mode: bool = True, retry: bool = True) -> Any:
    """发一次 chat/completions 请求，返回响应体解析出的 JSON；响应体不是 JSON 时返回 None。

    json_mode 为假时不带 response_format（流式对话退回一次性请求时用，那里的输出是「正文 + 分隔标记 + JSON」）。
    retry 为假时网络错误、超时、5xx、429 不再重试（调用方已经试过一次）。
    """
    url, headers = _endpoint(cfg)
    payload = {"model": model, "messages": messages, "response_format": {"type": "json_object"}}
    retried = not retry
    while True:
        body = payload if json_mode else {key: value for key, value in payload.items() if key != "response_format"}
        failure: Exception | None = None
        status = 0
        try:
            with httpx.Client(timeout=_timeout(cfg), transport=_transport) as client:
                response = client.post(url, headers=headers, json=body)
            status = response.status_code
        except httpx.HTTPError as exc:
            # 连不上、超时、连接中断等，下面按可重试处理
            failure = exc
        except (httpx.InvalidURL, ValueError) as exc:
            raise AiUnavailable(MSG_BAD_URL) from exc
        if failure is None:
            if 200 <= status < 300:
                return _json_body(response)
            # 上游不认 response_format 而返回 400 时，去掉这个参数重发一次（不算重试）
            if status == 400 and json_mode:
                json_mode = False
                continue
            # 密钥不对或没有权限，重试也没用
            if status in (401, 403):
                raise AiUnavailable(MSG_AUTH)
            # 其余 4xx（以及没有跟随的重定向）是请求或配置的问题，同样不重试
            if status != 429 and status < 500:
                raise AiUnavailable(f"AI 服务返回错误（HTTP {status}），请检查接口地址和模型名")
        # 网络错误、超时、5xx、429 重试 1 次（间隔约 1 秒），仍失败抛 AiUnavailable
        if retried:
            raise AiUnavailable(MSG_UNAVAILABLE) from failure
        retried = True
        time.sleep(_RETRY_SLEEP)


def _endpoint(cfg: LlmConfig) -> tuple[str, dict]:
    """chat/completions 的地址和请求头。"""
    url = cfg.base_url.strip().rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    # 没有密钥时不带 Authorization 头
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    return url, headers


@dataclass(frozen=True)
class StreamEnd:
    """一次流式请求的结局。usage 是这次请求要计入的用量，没拿到上游的内容时为 None。"""

    state: str
    usage: Usage | None = None
    model: str = ""


def stream_chat(cfg: LlmConfig, model: str, messages: list[dict], on_content: Callable[[str], None]) -> StreamEnd:
    """用 stream: true 调一次 chat/completions，模型输出的增量逐段交给 on_content。

    只发这一轮，不重试、不退回一次性请求：结局交给调用方决定下一步（见 streaming.chat_reply）。
    - 请求里带 stream_options.include_usage，让上游在流的最后给出用量；上游因此报 400 时去掉这一项重发一次，
      仍是 400 就当作上游不支持流式。
    - 401 / 403 抛 AiUnavailable（密钥无效），其余 4xx 同样直接抛，都不重试。
    - on_content 抛出的异常原样向外抛。
    """
    url, headers = _endpoint(cfg)
    payload = {"model": model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}}
    with_usage = True
    while True:
        body = payload if with_usage else {key: value for key, value in payload.items() if key != "stream_options"}
        end = _stream_once(cfg, url, headers, body, on_content)
        if end.state != _STREAM_REJECTED:
            return end
        if not with_usage:
            return StreamEnd(state=STREAM_UNSUPPORTED)
        with_usage = False


def _stream_once(cfg: LlmConfig, url: str, headers: dict, body: dict, on_content: Callable[[str], None]) -> StreamEnd:
    """发一次流式请求并读完。只有建立连接和读数据时的网络错误算「中断」；回调里抛出的异常不在这里拦。"""
    with contextlib.ExitStack() as stack:
        try:
            client = stack.enter_context(httpx.Client(timeout=_timeout(cfg), transport=_transport))
            response = stack.enter_context(client.stream("POST", url, headers=headers, json=body))
        except httpx.HTTPError:
            return StreamEnd(state=STREAM_BROKEN)
        except (httpx.InvalidURL, ValueError) as exc:
            raise AiUnavailable(MSG_BAD_URL) from exc
        status = response.status_code
        if 200 <= status < 300:
            return _consume_stream(response, body, on_content)
        if status == 400:
            return StreamEnd(state=_STREAM_REJECTED)
        # 密钥不对或没有权限，重试也没用
        if status in (401, 403):
            raise AiUnavailable(MSG_AUTH)
        # 其余 4xx（以及没有跟随的重定向）是请求或配置的问题
        if status != 429 and status < 500:
            raise AiUnavailable(f"AI 服务返回错误（HTTP {status}），请检查接口地址和模型名")
        return StreamEnd(state=STREAM_BROKEN)


def _consume_stream(response: httpx.Response, body: dict, on_content: Callable[[str], None]) -> StreamEnd:
    """读一个 2xx 的流式响应：逐行解析 SSE，取 choices[0].delta.content 交给 on_content。"""
    messages = body["messages"]
    if "event-stream" in response.headers.get("content-type", "").lower():
        lines = response.iter_lines()
    else:
        # 类型不是 SSE：整个读下来看一眼。有的网关流照发、只是类型没标对；真不是流式的由调用方退回一次性请求
        try:
            text = response.read().decode("utf-8", errors="replace")
        except httpx.HTTPError:
            return StreamEnd(state=STREAM_BROKEN)
        if not text.lstrip().startswith("data:"):
            # 这次请求上游已经处理过了，用量照样计入
            return StreamEnd(state=STREAM_UNSUPPORTED, usage=_usage_from_response(_loads(text), messages))
        lines = iter(text.splitlines())
    events = _sse_events(lines)
    pieces: list[str] = []
    usage_raw: Any = None
    model_name = ""
    state = STREAM_DONE
    while True:
        try:
            event = next(events)
        except StopIteration:
            break
        except httpx.HTTPError:
            # 读到一半连接断了或者超时
            state = STREAM_BROKEN
            break
        # 有的服务商把错误放在流里发过来
        if event.get("error") and not event.get("choices"):
            state = STREAM_BROKEN
            break
        if isinstance(event.get("usage"), dict):
            usage_raw = event["usage"]
        if isinstance(event.get("model"), str) and event["model"]:
            model_name = event["model"]
        delta = _delta_text(event)
        if delta:
            pieces.append(delta)
            on_content(delta)
    received = "".join(pieces)
    if state == STREAM_BROKEN and not received:
        return StreamEnd(state=state)
    return StreamEnd(state=state, usage=_usage_from_stream(usage_raw, messages, received), model=model_name or body["model"])


def _sse_events(lines: Iterator[str]) -> Iterator[dict]:
    """把 SSE 的行解析成一个个 JSON 数据块：只认 data: 行，遇到 data: [DONE] 结束。"""
    buffer = ""
    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        if not line:
            # 空行是两个事件之间的分隔
            buffer = ""
            continue
        # 注释行（: keep-alive）、event:、id: 这些都用不上
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        buffer = f"{buffer}\n{data}" if buffer else data
        value = _loads(buffer)
        if value is None:
            # 一个事件的数据分成了几行，接着攒
            continue
        buffer = ""
        if isinstance(value, dict):
            yield value


def _loads(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _delta_text(event: dict) -> str:
    try:
        content = event["choices"][0]["delta"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    return content if isinstance(content, str) else ""


def _usage_from_stream(usage: Any, messages: list[dict], received: str) -> Usage:
    """流式请求的用量：上游在流的最后给了 usage 就用，没给（或给的不是数字）按字符数估算，与一次性请求的做法一致。"""
    tokens_in = None
    tokens_out = None
    if isinstance(usage, dict):
        tokens_in = _token_count(usage.get("prompt_tokens"))
        tokens_out = _token_count(usage.get("completion_tokens"))
    if tokens_in is None:
        tokens_in = max(1, _prompt_chars(messages) // 4)
    if tokens_out is None:
        tokens_out = max(1, len(received) // 4)
    return Usage(calls=1, tokens_in=tokens_in, tokens_out=tokens_out)


def _timeout(cfg: LlmConfig) -> float:
    try:
        value = float(cfg.timeout)
    except (TypeError, ValueError):
        return 30.0
    if not 0 < value <= 600:
        return 30.0
    return value


def _json_body(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _content_from_response(data: Any) -> str:
    # 上游响应体不是预期结构（返回数组、缺字段、内容为空）一律算无法解析
    if not isinstance(data, dict):
        raise AiBadOutput(MSG_BAD_RESPONSE)
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AiBadOutput(MSG_BAD_RESPONSE) from exc
    if not isinstance(content, str) or not content.strip():
        raise AiBadOutput(MSG_BAD_RESPONSE)
    return content


def _parse_json_value(content: str) -> Any:
    """从模型输出里取出 JSON 对象或数组，容忍代码块包裹和前后的解释文字。"""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            parsed, _ = decoder.raw_decode(text[index:])
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
        # 数组只认像结果列表的（非空，元素是对象或字符串），避免把解释文字里的「[1]」当成输出
        if isinstance(parsed, list) and parsed and all(isinstance(item, (dict, str)) for item in parsed):
            return parsed
    raise AiBadOutput(MSG_BAD_JSON)


def _apply_parse(parse: Callable[[Any], Any] | None, value: Any) -> Any:
    if parse is None:
        return value
    try:
        return parse(value)
    except AiBadOutput:
        raise
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        # 模型给的结构出乎意料、取值时出错，同样算无法解析，不让原始异常漏出去
        raise AiBadOutput(MSG_BAD_STRUCTURE) from exc


def _usage_from_response(data: Any, messages: list[dict]) -> Usage:
    usage = data.get("usage") if isinstance(data, dict) else None
    tokens_in = None
    tokens_out = None
    if isinstance(usage, dict):
        tokens_in = _token_count(usage.get("prompt_tokens"))
        tokens_out = _token_count(usage.get("completion_tokens"))
    # 上游没给 usage（或给的不是数字）时按字符数粗略估算
    if tokens_in is None:
        tokens_in = max(1, _prompt_chars(messages) // 4)
    if tokens_out is None:
        output_chars = len(json.dumps(data, ensure_ascii=False)) if isinstance(data, dict) else 0
        tokens_out = max(1, output_chars // 4)
    return Usage(calls=1, tokens_in=tokens_in, tokens_out=tokens_out)


def _prompt_chars(messages: list[dict]) -> int:
    """估算用量时提示词算多少个字符。多模态消息只数文字部分，每张图按固定字符数折算。"""
    total = 0
    for message in messages:
        content = message.get("content", "")
        if not isinstance(content, list):
            total += len(str(content))
            continue
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                total += len(str(part.get("text", "")))
            else:
                total += _IMAGE_CHARS
    return total


def _token_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 <= value < 10**9:
        return None
    return int(value)


def _model_name(data: Any, model: str) -> str:
    name = data.get("model") if isinstance(data, dict) else None
    if isinstance(name, str) and name:
        return name
    return model


def _add_usage(a: Usage, b: Usage) -> Usage:
    return Usage(calls=a.calls + b.calls, tokens_in=a.tokens_in + b.tokens_in, tokens_out=a.tokens_out + b.tokens_out)
