"""probe 的纯逻辑测试：不开浏览器。"""

from __future__ import annotations

import pytest

from mkrunner.probe import qr_showing


class StubLocator:
    def __init__(self, count: int, visible: bool, broken: bool = False):
        self._count = count
        self._visible = visible
        self._broken = broken

    @property
    def first(self) -> "StubLocator":
        return self

    async def count(self) -> int:
        if self._broken:
            raise RuntimeError("选择器写错了")
        return self._count

    async def is_visible(self) -> bool:
        return self._visible


class StubPage:
    def __init__(self, nodes: dict[str, StubLocator]):
        self.nodes = nodes

    def locator(self, selector: str) -> StubLocator:
        return self.nodes.get(selector, StubLocator(0, False))


@pytest.mark.asyncio
async def test_qr_showing_only_counts_visible_codes():
    page = StubPage(
        {
            # 扫码框收起时二维码图片还在页面里，只是看不见：不算。
            "img[aria-label='二维码']": StubLocator(1, False),
            "bad[": StubLocator(0, False, broken=True),
            "#qr": StubLocator(1, True),
        }
    )
    assert await qr_showing(page, []) is False
    assert await qr_showing(page, ["#nothing"]) is False
    assert await qr_showing(page, ["img[aria-label='二维码']"]) is False
    assert await qr_showing(page, ["bad[", "img[aria-label='二维码']"]) is False
    assert await qr_showing(page, ["bad[", "img[aria-label='二维码']", "#qr"]) is True
