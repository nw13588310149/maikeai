"""流式解析发布页提交的 multipart 表单。

文本字段留在内存里（有上限）；文件边收边算大小和 sha256，内容不保存、也不整个读进内存。
"""

from __future__ import annotations

import hashlib

from fastapi import Request

try:
    from python_multipart.multipart import FormParserError, MultipartParser, parse_options_header
except ImportError:  # python-multipart 0.0.12 及更早的版本用的是这个包名
    from multipart.multipart import FormParserError, MultipartParser, parse_options_header

MAX_FIELD_BYTES = 64 * 1024
MAX_PARTS = 64


class FormError(ValueError):
    """表单不合规。文案直接显示在页面上。"""


def _base_name(raw: str) -> str:
    """浏览器有时会带上路径，只留最后一段。"""
    return raw.replace("\\", "/").rsplit("/", 1)[-1].strip()


class StreamForm:
    """一次提交解析出来的内容：fields 是文本字段，files 是收到的文件（field, name, mime, size, sha256）。"""

    def __init__(self, boundary: bytes):
        self.fields: dict[str, str] = {}
        self.files: list[dict] = []
        self._parts = 0
        self._header_name = bytearray()
        self._header_value = bytearray()
        self._headers: dict[str, bytes] = {}
        self._field = ""
        self._text: bytearray | None = None
        self._file: dict | None = None
        self._digest = hashlib.sha256()
        self.parser = MultipartParser(
            boundary,
            {
                "on_part_begin": self._part_begin,
                "on_header_field": self._on_header_name,
                "on_header_value": self._on_header_value,
                "on_header_end": self._header_end,
                "on_headers_finished": self._headers_finished,
                "on_part_data": self._part_data,
                "on_part_end": self._part_end,
            },
        )

    def text(self, name: str) -> str:
        return self.fields.get(name, "")

    def files_of(self, name: str) -> list[dict]:
        return [dict(item) for item in self.files if item["field"] == name]

    def _part_begin(self) -> None:
        self._parts += 1
        if self._parts > MAX_PARTS:
            raise FormError("一次提交的内容太多")
        self._headers = {}
        self._header_name = bytearray()
        self._header_value = bytearray()
        self._field = ""
        self._text = None
        self._file = None

    def _on_header_name(self, data: bytes, start: int, end: int) -> None:
        self._header_name += data[start:end]

    def _on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._header_value += data[start:end]

    def _header_end(self) -> None:
        name = bytes(self._header_name).decode("latin-1").strip().lower()
        self._headers[name] = bytes(self._header_value)
        self._header_name = bytearray()
        self._header_value = bytearray()

    def _headers_finished(self) -> None:
        _kind, options = parse_options_header(self._headers.get("content-disposition", b""))
        self._field = options.get(b"name", b"").decode("utf-8", "replace")
        filename = options.get(b"filename")
        if filename is None:
            self._text = bytearray()
            return
        mime, _options = parse_options_header(self._headers.get("content-type", b""))
        self._digest = hashlib.sha256()
        self._file = {
            "field": self._field,
            "name": _base_name(filename.decode("utf-8", "replace")),
            "mime": mime.decode("latin-1").strip().lower(),
            "size": 0,
        }

    def _part_data(self, data: bytes, start: int, end: int) -> None:
        if self._file is not None:
            # 文件内容只过一遍摘要，不留。
            self._digest.update(memoryview(data)[start:end])
            self._file["size"] += end - start
            return
        if self._text is None:
            return
        self._text += data[start:end]
        if len(self._text) > MAX_FIELD_BYTES:
            raise FormError("填写的内容太长")

    def _part_end(self) -> None:
        if self._file is not None:
            item = self._file
            self._file = None
            # 没选文件的文件框会提交一个没有名字的空文件，跳过。
            if not item["name"] and item["size"] == 0:
                return
            item["sha256"] = self._digest.hexdigest()
            self.files.append(item)
            return
        if self._text is not None:
            self.fields[self._field] = bytes(self._text).decode("utf-8", "replace")
            self._text = None


async def read_form(request: Request) -> StreamForm:
    """把请求体按 multipart 流式读完。格式不对抛 FormError；出错后仍把剩下的请求体读掉，好让浏览器收到答复。"""
    kind, options = parse_options_header(request.headers.get("content-type") or "")
    boundary = options.get(b"boundary")
    if kind != b"multipart/form-data" or not boundary:
        async for _chunk in request.stream():
            continue
        raise FormError("表单格式不正确")
    form = StreamForm(boundary)
    failure: FormError | None = None
    async for chunk in request.stream():
        if failure is not None or not chunk:
            continue
        try:
            form.parser.write(chunk)
        except FormError as exc:
            failure = exc
        except FormParserError:
            failure = FormError("表单格式不正确")
    if failure is None:
        try:
            form.parser.finalize()
        except FormParserError:
            failure = FormError("表单格式不正确")
    if failure is not None:
        raise failure
    return form
