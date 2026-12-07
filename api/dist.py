"""执行端安装包的下载目录（契约第 24.6 节）。

打包工具把 Windows 包、Mac 包和 `runner-latest.json` 写在 `DIST_DIR`（默认 `var/dist`）；
控制面把这个目录只读挂在 `/download/` 下，只放行安装包这一种文件名。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .core.config import MARKETING_DIR
from .core.errors import NotFound

PACKAGE_RE = re.compile(r"maike-runner-(?:win|mac-arm64|mac-x64)-[A-Za-z0-9._-]+\.zip")
MAC_ARCHES = ("arm64", "x64")


def dist_dir() -> Path:
    return Path(os.environ.get("DIST_DIR") or MARKETING_DIR / "var" / "dist")


def _read_latest() -> dict[str, Any] | None:
    try:
        data = json.loads((dist_dir() / "runner-latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _sha256(value: Any) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value):
        return value
    return None


def _size(value: Any, path: Path) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    try:
        found = path.stat().st_size
    except OSError:
        return None
    return found if found > 0 else None


def latest_package() -> dict[str, Any] | None:
    """读 `runner-latest.json` 里的 Windows 包；没有、读不了、文件名不合规矩都当没有。"""
    data = _read_latest()
    name = data.get("file") if data else None
    if not isinstance(name, str) or not name.startswith("maike-runner-win-") or not PACKAGE_RE.fullmatch(name):
        return None
    return {
        "file": name,
        "version": str(data.get("version") or "")[:20],
        "size": _size(data.get("size"), dist_dir() / name),
        "sha256": _sha256(data.get("sha256")),
    }


def mac_packages() -> list[dict[str, Any]]:
    """`runner-latest.json` 的 mac 数组里、磁盘上真有的那几份。芯片只认 arm64 和 x64。"""
    data = _read_latest()
    if not data:
        return []
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in data.get("mac") or []:
        if not isinstance(item, dict):
            continue
        arch = item.get("arch")
        name = item.get("file")
        if arch not in MAC_ARCHES or arch in seen or not isinstance(name, str):
            continue
        if not name.startswith(f"maike-runner-mac-{arch}-") or not PACKAGE_RE.fullmatch(name):
            continue
        path = (dist_dir() / name).resolve()
        try:
            if path.parent != dist_dir().resolve() or not path.is_file():
                continue
        except OSError:
            continue
        seen.add(arch)
        found.append({"arch": arch, "file": name, "size": _size(item.get("size"), path), "sha256": _sha256(item.get("sha256"))})
    return sorted(found, key=lambda item: item["arch"])


def mount_download(app: FastAPI) -> None:
    @app.get("/download/{name}", include_in_schema=False)
    def download(name: str) -> FileResponse:
        target = dist_dir() / name
        # 文件名整个要匹配安装包的写法，所以带不进目录分隔符和 ..
        if not PACKAGE_RE.fullmatch(name) or not target.is_file():
            raise NotFound("安装包不存在")
        return FileResponse(target, media_type="application/zip", filename=name)
