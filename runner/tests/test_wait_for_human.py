import asyncio
import logging
import time

from mkrunner.adapters import base
from mkrunner.adapters.base import AdapterContext


class _Page:
    url = "https://www.douyin.com"

    def is_closed(self):
        return False


def _ctx(hook):
    return AdapterContext(
        account_id=1,
        platform="douyin",
        page=_Page(),
        context=None,
        selectors=None,
        human=None,
        evidence=None,
        log=logging.getLogger("test"),
        remote=False,
        deadline=time.monotonic() + 30,
        verify_hook=hook,
    )


def test_waits_until_cleared_and_extends_deadline(monkeypatch):
    calls = []

    async def hook(stage, reason):
        calls.append((stage, reason))

    ctx = _ctx(hook)
    before = ctx.deadline
    checks = iter([True, True, False])

    async def blocked():
        return next(checks)

    monkeypatch.setattr(base.asyncio, "sleep", _fast_sleep)
    assert asyncio.run(ctx.wait_for_human("短信验证", blocked)) is True
    assert [c[0] for c in calls] == ["start", "done"]
    assert calls[0][1] == "短信验证"
    assert ctx.deadline >= before


def test_gives_up_after_wait_limit(monkeypatch):
    stages = []

    async def hook(stage, reason):
        stages.append(stage)

    monkeypatch.setattr(base, "VERIFY_WAIT_S", 0.05)
    ctx = _ctx(hook)

    async def blocked():
        await asyncio.sleep(0.02)
        return True

    assert asyncio.run(ctx.wait_for_human("验证码", blocked)) is False
    assert stages == ["start", "timeout"]


def test_no_hook_means_no_waiting():
    ctx = _ctx(None)

    async def blocked():
        raise AssertionError("不该去看页面")

    assert asyncio.run(ctx.wait_for_human("验证码", blocked)) is False


_real_sleep = asyncio.sleep


async def _fast_sleep(seconds):
    await _real_sleep(0)


def test_ensure_safe_allows_login_wall_when_allow_login(monkeypatch):
    async def fake_any_visible(ctx, key):
        return key == "login.wall"

    monkeypatch.setattr(base, "any_visible", fake_any_visible)
    ctx = _ctx(None)

    asyncio.run(base.ensure_safe(ctx, allow_login=True))

    try:
        asyncio.run(base.ensure_safe(ctx, allow_login=False))
    except base.NeedLogin:
        pass
    else:
        raise AssertionError("allow_login=False 时看到 login.wall 应当抛出 NeedLogin")
