"""在静态夹具页上测候选链和等待辅助（契约第 23.7 节）。验证的是流程逻辑，不代表选择器对真实页面有效。"""

from __future__ import annotations

import asyncio
import logging
import time

import pytest

from mkrunner.adapters.base import (
    AdapterError,
    CancelledJob,
    NotAllowed,
    Rejected,
    SelectorBroken,
    any_visible,
    find_first,
    first_visible,
    wait_for_state,
    wait_visible,
)
from tests.helpers import adapter_ctx

SELECTORS = {
    # 第一个候选是改版前的类名，页面上已经没有了。
    "publish.submit": ["button.submit-v1", "role=button[name=\"发布\"]", "button.submit-v2"],
    # 第一个候选能找到元素，但那个元素看不见。
    "page.banner": [".ghost", ".banner-v2"],
    "page.text": "text=看得见的横幅",
    "page.gone": ["#no-such-1", "#no-such-2", "text=页面上没有这句话"],
    "page.late": ["span.late-v1", "span.late-v2"],
    "upload.busy": ["#busy-old", "#busy"],
    "upload.done": ["#done-old", "#done"],
    "upload.error": "#error",
    "start.ok": "#start-ok",
    "start.fail": "#start-fail",
    "start.stuck": "#start-stuck",
    "start.late": "#start-late",
    "nested": {"key": ["#nope", "h1"]},
}


@pytest.mark.asyncio
async def test_find_first_walks_the_candidate_chain(runner_env, fixtures_url, caplog):
    async with adapter_ctx(selectors=SELECTORS, seconds=60) as ctx:
        await ctx.page.goto(fixtures_url + "/fake/states.html", wait_until="domcontentloaded")
        with caplog.at_level(logging.DEBUG, logger="mkrunner.adapters.fake"):
            # 第一个候选失效，回退到第二个（按角色和文字找）。
            button = await find_first(ctx, "publish.submit", timeout=3)
            assert await button.inner_text() == "发布"
            assert ctx.hits["publish.submit"] == 1
            # 第一个候选的元素在页面里但看不见：不算命中，继续往后找。
            banner = await find_first(ctx, "page.banner", timeout=3)
            assert await banner.inner_text() == "看得见的横幅"
            assert ctx.hits["page.banner"] == 1
            # 单个字符串的写法照旧，命中的是第 1 个候选。
            assert await (await wait_visible(ctx, "page.text", timeout=3)).inner_text() == "看得见的横幅"
            assert ctx.hits["page.text"] == 0
            assert await (await find_first(ctx, "nested.key", timeout=3)).inner_text() == "夹具页"
        fallback = [rec.getMessage() for rec in caplog.records if "publish.submit" in rec.getMessage()]
        assert any("第 2 个" in line for line in fallback), fallback
        first = [rec for rec in caplog.records if "page.text" in rec.getMessage()]
        assert first and first[0].levelno == logging.DEBUG and "第 1 个" in first[0].getMessage()

        # 候选全不命中：在给的时限内以 SelectorBroken 失败，带上键名和试过的候选。
        began = time.monotonic()
        with pytest.raises(SelectorBroken) as broken:
            await find_first(ctx, "page.gone", timeout=1.0)
        assert 0.9 <= time.monotonic() - began < 4
        assert broken.value.key == "page.gone"
        assert broken.value.code == "selector_broken"
        assert "page.gone" in broken.value.message and "#no-such-2" in broken.value.message
        # 没配置的键马上失败，不等。
        began = time.monotonic()
        with pytest.raises(SelectorBroken) as missing:
            await find_first(ctx, "no.such.key", timeout=5)
        assert time.monotonic() - began < 0.5
        assert missing.value.key == "no.such.key"
        assert await first_visible(ctx, "page.gone") is None
        assert await any_visible(ctx, "no.such.key") is False
        assert await any_visible(ctx, "page.banner") is True

        # 元素晚一点才出现：等得到，命中的还是第二个候选。
        await (await find_first(ctx, "start.late", timeout=3)).click()
        late = await find_first(ctx, "page.late", timeout=5)
        assert await late.inner_text() == "晚到的元素"
        assert ctx.hits["page.late"] == 1

        # 任务被取消后不再找；任务时限到了报 timeout 而不是「页面变了」。
        ctx.cancel_event.set()
        with pytest.raises(CancelledJob):
            await find_first(ctx, "page.banner", timeout=3)
        ctx.cancel_event.clear()
        ctx.deadline = time.monotonic() - 1
        with pytest.raises(AdapterError) as late_error:
            await find_first(ctx, "page.banner", timeout=3)
        assert late_error.value.code == "timeout"


@pytest.mark.asyncio
async def test_wait_for_state(runner_env, fixtures_url):
    async with adapter_ctx(selectors=SELECTORS, seconds=120) as ctx:
        await ctx.page.goto(fixtures_url + "/fake/states.html", wait_until="domcontentloaded")

        async def press(key):
            await (await find_first(ctx, key, timeout=3)).click()

        async def wait(**changes):
            options = {"fail_keys": ("upload.error",), "busy_keys": ("upload.busy",), "timeout": 10, "what": "素材上传"}
            options.update(changes)
            return await wait_for_state(ctx, "upload.done", **options)

        # 先「进行中」再「完成」：等到完成，返回完成状态的定位器。
        await press("start.ok")
        began = time.monotonic()
        done = await wait(silent_s=3)
        assert await done.inner_text() == "上传完成"
        assert 0.4 <= time.monotonic() - began < 5

        # 中途出现失败状态：立刻失败（不等到时限），原因是页面上的提示。
        await press("start.fail")
        began = time.monotonic()
        with pytest.raises(Rejected) as failed:
            await wait(timeout=30)
        assert time.monotonic() - began < 5
        assert failed.value.message == "文件格式不支持"
        # 失败状态可以换成别的异常。
        with pytest.raises(NotAllowed) as mapped:
            await wait(on_fail=lambda key, text: NotAllowed(f"{key}:{text}"))
        assert mapped.value.message == "upload.error:文件格式不支持"

        # 一直在进行中：到时限报 timeout。
        await press("start.stuck")
        began = time.monotonic()
        with pytest.raises(AdapterError) as stuck:
            await wait(timeout=1.2, silent_s=0.5)
        assert stuck.value.code == "timeout" and "素材上传" in stuck.value.message
        assert 1.0 <= time.monotonic() - began < 5

        # 时限不会超过任务剩下的时间。
        ctx.deadline = time.monotonic() + 1.0
        began = time.monotonic()
        with pytest.raises(AdapterError) as capped:
            await wait(timeout=60)
        assert capped.value.code == "timeout"
        assert time.monotonic() - began < 4
        ctx.deadline = time.monotonic() + 120

        # 等的过程中任务被取消：马上停。
        async def cancel_soon():
            await asyncio.sleep(0.5)
            ctx.cancel_event.set()

        canceller = asyncio.create_task(cancel_soon())
        began = time.monotonic()
        with pytest.raises(CancelledJob):
            await wait(timeout=30)
        await canceller
        assert time.monotonic() - began < 4
        ctx.cancel_event.clear()

        # 完成、进行中、失败三样都看不到：按页面结构变了处理。
        await ctx.page.reload(wait_until="domcontentloaded")
        with pytest.raises(SelectorBroken) as silent:
            await wait(silent_s=0.6)
        assert silent.value.key == "upload.done"
        # 等的状态没有配置选择器：直接是 SelectorBroken。
        with pytest.raises(SelectorBroken):
            await wait_for_state(ctx, "no.such.key", timeout=5)
