"""拟人操作：逐字输入、曲线移动鼠标、分段滚动。速度由 MK_HUMAN_SPEED 缩放。"""

from __future__ import annotations

import asyncio
import random

from mkrunner.config import env_float


class Human:
    def __init__(self, page, speed: float | None = None):
        self.page = page
        self.speed = speed if speed is not None else env_float("MK_HUMAN_SPEED", 1.0)
        self._x = random.uniform(40, 180)
        self._y = random.uniform(40, 160)

    async def _sleep(self, seconds: float) -> None:
        delay = seconds / self.speed
        if delay > 0:
            await asyncio.sleep(delay)

    async def pause(self, low: float = 0.2, high: float = 0.6) -> None:
        await self._sleep(random.uniform(low, high))

    async def _curve(self, x: float, y: float) -> None:
        sx, sy = self._x, self._y
        cx = (sx + x) / 2 + random.uniform(-36, 36)
        cy = (sy + y) / 2 + random.uniform(-28, 28)
        steps = 8
        for i in range(1, steps + 1):
            t = i / steps
            px = (1 - t) ** 2 * sx + 2 * (1 - t) * t * cx + t**2 * x
            py = (1 - t) ** 2 * sy + 2 * (1 - t) * t * cy + t**2 * y
            await self.page.mouse.move(px, py)
            await self._sleep(random.uniform(0.008, 0.02))
        self._x, self._y = x, y

    async def click(self, locator) -> None:
        try:
            await locator.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        box = None
        try:
            box = await locator.bounding_box()
        except Exception:
            box = None
        if not box:
            await locator.click()
            return
        x = box["x"] + box["width"] * random.uniform(0.3, 0.7)
        y = box["y"] + box["height"] * random.uniform(0.35, 0.7)
        await self._curve(x, y)
        await self._sleep(random.uniform(0.04, 0.12))
        await self.page.mouse.click(x, y)

    async def click_at(self, x: float, y: float) -> None:
        """按页面坐标点一下（找不到可用选择器、只能按位置认的元素，比如登录框角上切换扫码的小图标）。"""
        await self._curve(x, y)
        await self._sleep(random.uniform(0.04, 0.12))
        await self.page.mouse.click(x, y)

    async def type_text(self, locator, text: str) -> None:
        """逐字符插入。中文不拆成按键，直接按字符插入，偶尔停一下。"""
        await self.click(locator)
        for ch in text:
            await self.page.keyboard.insert_text(ch)
            await self._sleep(random.uniform(0.03, 0.11))
            if random.random() < 0.06:
                await self._sleep(random.uniform(0.18, 0.45))
        try:
            await locator.evaluate(
                "el => el.dispatchEvent(new Event('input', {bubbles: true}))"
            )
        except Exception:
            pass

    async def scroll(self, pixels: int = 600) -> None:
        left = abs(int(pixels))
        sign = 1 if pixels >= 0 else -1
        while left > 0:
            step = min(left, random.randint(90, 220))
            await self.page.mouse.wheel(0, sign * step)
            left -= step
            await self._sleep(random.uniform(0.05, 0.16))
