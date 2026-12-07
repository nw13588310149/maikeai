"""选择器：包内 selectors.json 是默认值，控制面按点分键覆盖。

一个键的值可以是一个选择器字符串，也可以是按优先级排列的字符串数组（候选链，契约第 23.3 节）。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger("mkrunner.selectors")


def _clean(value: Any) -> str | list[str] | None:
    """字符串原样保留；数组只留非空字符串。其他类型不认。"""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return None


class SelectorMap:
    def __init__(self, data: dict | None):
        self.data: dict[str, str | list[str]] = {}
        self._flatten("", data or {})

    def _flatten(self, prefix: str, obj: dict) -> None:
        for key, value in obj.items():
            dotted = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, dict):
                self._flatten(dotted, value)
                continue
            cleaned = _clean(value)
            if cleaned is not None:
                self.data[dotted] = cleaned

    def candidates(self, key: str) -> list[str]:
        """这个键的全部候选，按优先级排列。没有配置时返回空列表。"""
        value = self.data.get(key)
        if isinstance(value, list):
            return list(value)
        if value:
            return [value]
        return []

    def has(self, key: str) -> bool:
        return bool(self.candidates(key))

    def keys(self) -> list[str]:
        return sorted(self.data)

    def sel(self, key: str) -> str:
        """第一个候选。没有配置时抛 SelectorBroken。"""
        # 延迟导入，避免和适配器包循环。
        from mkrunner.adapters.base import SelectorBroken

        found = self.candidates(key)
        if not found:
            raise SelectorBroken(key)
        return found[0]


def load_defaults(path: Path | None) -> dict:
    if path is None or not Path(path).exists():
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        log.exception("读取选择器失败: %s", path)
        return {}
    return data if isinstance(data, dict) else {}


def merge_selectors(defaults: dict, overlay: dict | None) -> dict[str, str | list[str]]:
    """按键合并，下发的值整体覆盖内置值（数组不和内置的候选拼接）。两边都可以是点分键，也可以是嵌套对象。"""
    merged = dict(SelectorMap(defaults).data)
    merged.update(SelectorMap(overlay).data)
    return merged


class SelectorStore:
    def __init__(self, directory: Path, registry: dict):
        self.directory = directory
        self.registry = registry
        self.overlay: dict[str, dict] = {}
        self.versions: dict[str, int] = {}
        self.directory.mkdir(parents=True, exist_ok=True)
        self.load_cache()

    def load_cache(self) -> None:
        for path in self.directory.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            self.overlay[path.stem] = data.get("config") or {}
            try:
                self.versions[path.stem] = int(data.get("version") or 0)
            except (TypeError, ValueError):
                self.versions[path.stem] = 0

    def save(self, platform: str, version: int, config: dict | None) -> None:
        self.overlay[platform] = config or {}
        self.versions[platform] = int(version)
        path = self.directory / f"{platform}.json"
        path.write_text(
            json.dumps(
                {"version": int(version), "config": config or {}},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def for_platform(self, platform: str) -> SelectorMap:
        adapter = self.registry.get(platform)
        defaults = load_defaults(getattr(adapter, "selectors_file", None) if adapter else None)
        return SelectorMap(merge_selectors(defaults, self.overlay.get(platform)))

    async def sync(self, client, advertised: dict) -> None:
        for platform, version in (advertised or {}).items():
            try:
                remote = int(version)
            except (TypeError, ValueError):
                continue
            have = int(self.versions.get(platform, 0))
            if remote == have and platform in self.overlay:
                continue
            data = await client.selectors(platform, have)
            if not isinstance(data, dict):
                continue
            if data.get("config") is None:
                continue
            config = data.get("config") or {}
            if not isinstance(config, dict):
                continue
            self.save(platform, int(data.get("version") or remote), config)
            log.info("已更新 %s 选择器到版本 %s", platform, self.versions[platform])
