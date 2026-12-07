"""把当前页面截成 JPEG，控制在 2MB 以内。"""

from __future__ import annotations

import re
import time
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024


def _safe(name: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_-]+", "-", name or "shot").strip("-")
    return (cleaned or "shot")[:60]


class Evidence:
    def __init__(self, page, directory: Path):
        self.page = page
        self.directory = directory
        self.paths: list[Path] = []

    async def shot(self, name: str) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{int(time.time() * 1000)}-{_safe(name)}.jpg"
        quality = 60
        await self.page.screenshot(path=str(path), type="jpeg", quality=quality, full_page=False)
        while path.stat().st_size > MAX_BYTES and quality > 20:
            quality -= 15
            await self.page.screenshot(path=str(path), type="jpeg", quality=quality, full_page=False)
        if path.stat().st_size > MAX_BYTES:
            await self.page.screenshot(
                path=str(path),
                type="jpeg",
                quality=30,
                full_page=False,
                clip={"x": 0, "y": 0, "width": 800, "height": 600},
            )
        self.paths.append(path)
        return path
