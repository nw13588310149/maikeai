"""小红书适配器：两个面分别扫码登录（二维码回传、刷新、已扫码）、检查登录态、安全验证页。

全部对本机的假设页面跑（tests/fixtures/xhs/），验证的是流程逻辑，不代表选择器对真实页面有效。
"""

from __future__ import annotations

import asyncio

import pytest

from mkrunner.adapters import get_registry
from mkrunner.adapters.base import CaptchaRequired
from tests.fixtures.xhs.site import xhs, xhs_ctx, xhs_site  # noqa: F401
from tests.helpers import wait_until

PNG = b"\x89PNG"


def adapter():
    return get_registry(reload=True)["xhs"]


@pytest.mark.asyncio
async def test_login_scans_creator_then_web(xhs):
    xhs.set(creator_login=False, web_login=False)
    events = []

    async def reporter(stage, png, surface):
        events.append((stage, png, surface))

    def qrs(surface):
        return [png for stage, png, where in events if stage == "qr" and where == surface and png]

    async with xhs_ctx(seconds=120, reporter=reporter) as ctx:
        task = asyncio.create_task(adapter().login(ctx, 80))
        # 创作面默认是短信登录：适配器自己切到扫码，把二维码这个元素截下来回传。
        await wait_until(lambda: qrs("creator"), timeout=30, what="创作面的二维码")
        assert qrs("creator")[0].startswith(PNG)
        # 二维码过期：适配器点「点击刷新」，新的图再报一次。
        xhs.scan("creator", "expire")
        await wait_until(lambda: len(set(qrs("creator"))) >= 2, timeout=20, what="刷新后的二维码")
        xhs.scan("creator", "scan")
        await wait_until(lambda: ("scanned", None, "creator") in events, timeout=20, what="已扫码")
        xhs.scan("creator", "confirm")
        # 创作面登上之后网页版还没有登录态：再扫一次，这次是浏览用的码（要先点「登录」把扫码框打开）。
        await wait_until(lambda: qrs("web"), timeout=40, what="网页版的二维码")
        assert ("opening", None, "web") in events
        xhs.scan("web", "confirm")
        profile = await asyncio.wait_for(task, 60)
    assert profile.platform_uid == "u-me" and profile.nickname == "测试号"
    assert profile.extra == {"surfaces": {"creator": True, "web": True}, "profile_url": xhs.web_url + "/user/profile/u-me"}
    stages = [(stage, surface) for stage, _png, surface in events]
    assert stages[0] == ("opening", "creator")
    assert stages.index(("scanned", "creator")) < stages.index(("opening", "web"))
    # 二维码只经过内存回传：截图目录里没有任何文件。
    assert list(ctx.evidence.paths) == []


@pytest.mark.asyncio
async def test_sms_form_is_not_verification(xhs):
    """创作平台默认的短信登录表单上有「获取验证码」：不能当成平台要求验证去等人，要直接切到扫码把码传上来。"""
    xhs.set(creator_login=False)
    events = []
    calls = []

    async def reporter(stage, png, surface, reason=None):
        events.append((stage, surface, bool(png), reason))

    async with xhs_ctx(seconds=60, reporter=reporter) as ctx:
        ctx.surfaces = ("creator",)

        async def hook(stage, reason):
            calls.append(stage)

        ctx.verify_hook = hook
        task = asyncio.create_task(adapter().login(ctx, 40))
        await wait_until(lambda: any(e[0] == "qr" and e[2] for e in events), timeout=20, what="创作面的二维码")
        xhs.scan("creator", "confirm")
        profile = await asyncio.wait_for(task, 30)
    assert profile.extra["surfaces"] == {"creator": True, "web": False}
    assert calls == []
    assert not any(reason for *_rest, reason in events)


def _png_size(png: bytes) -> tuple[int, int]:
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


@pytest.mark.asyncio
async def test_switch_icon_is_not_the_qr_and_is_clicked_once(xhs):
    """切换图标本身是一张 data: 小图，不能当成二维码回传；二维码加载慢时不能再点图标（会切回手机号）。"""
    xhs.set(creator_login=False)
    events = []

    async def reporter(stage, png, surface, reason=None):
        events.append((stage, png, surface, reason))

    async with xhs_ctx(seconds=60, reporter=reporter) as ctx:
        ctx.surfaces = ("creator",)
        task = asyncio.create_task(adapter().login(ctx, 40))
        await wait_until(lambda: any(e[0] == "qr" and e[1] for e in events), timeout=25, what="创作面的二维码")
        pngs = [e[1] for e in events if e[0] == "qr" and e[1]]
        # 每一张回传的图都是二维码（120 像素见方），没有一张是 40 像素的切换图标
        assert all(min(_png_size(p)) >= 100 for p in pngs), [_png_size(p) for p in pngs]
        # 页面停在扫码模式，没有被来回点回手机号
        assert await ctx.page.is_visible("#scan") and not await ctx.page.is_visible("#phone")
        xhs.scan("creator", "confirm")
        profile = await asyncio.wait_for(task, 30)
    assert profile.extra["surfaces"]["creator"] is True


@pytest.mark.asyncio
async def test_plain_login_page_switches_by_position_and_reads_qr_by_shape(xhs):
    """类名全变了：按位置点登录框右上角的图标切到扫码，二维码按形状认出来，照样传到网页上。"""
    xhs.set(creator_login=False, creator_switch="plain")
    events = []

    async def reporter(stage, png, surface, reason=None):
        events.append((stage, png, surface, reason))

    async with xhs_ctx(seconds=60, reporter=reporter) as ctx:
        ctx.surfaces = ("creator",)
        task = asyncio.create_task(adapter().login(ctx, 40))
        await wait_until(lambda: any(e[0] == "qr" and e[1] for e in events), timeout=25, what="按形状认出的二维码")
        assert ctx.hits.get("login.qr") == -3
        png = next(e[1] for e in events if e[0] == "qr" and e[1])
        assert png.startswith(PNG)
        xhs.scan("creator", "expire")
        await wait_until(lambda: len({e[1] for e in events if e[0] == "qr" and e[1]}) >= 2, timeout=20, what="刷新后的二维码")
        xhs.scan("creator", "confirm")
        profile = await asyncio.wait_for(task, 30)
    assert profile.extra["surfaces"]["creator"] is True
    assert list(ctx.evidence.paths) == []


@pytest.mark.asyncio
async def test_verify_after_scan_waits_for_human_and_tells_web(xhs):
    """扫码确认后平台又要短信验证：告诉网页要去电脑上验证，等人处理完接着登上，不算失败。"""
    from mkrunner.adapters.base import VERIFY_HINT

    xhs.set(creator_login=False, creator_verify=True)
    events = []
    calls = []

    async def reporter(stage, png, surface, reason=None):
        events.append((stage, surface, reason))

    async with xhs_ctx(seconds=60, reporter=reporter) as ctx:
        ctx.surfaces = ("creator",)

        async def hook(stage, reason):
            calls.append(stage)

        ctx.verify_hook = hook
        task = asyncio.create_task(adapter().login(ctx, 40))
        await wait_until(lambda: any(e[0] == "qr" for e in events), timeout=20, what="创作面的二维码")
        xhs.scan("creator", "scan")
        await wait_until(lambda: ("scanned", "creator", None) in events, timeout=20, what="已扫码")
        xhs.scan("creator", "confirm")
        await wait_until(lambda: "start" in calls, timeout=20, what="等人验证")
        assert ("scanned", "creator", VERIFY_HINT) in events
        await ctx.page.click("#verify-ok")
        profile = await asyncio.wait_for(task, 30)
    assert calls == ["start", "done"]
    assert profile.extra["surfaces"]["creator"] is True


@pytest.mark.asyncio
async def test_login_only_web_counts(xhs, monkeypatch):
    """创作面一直没扫：时间到了只算这一面没登上，接着给网页版的码；只登上网页版也算登录成功。"""
    import mkrunner.adapters.xhs as module

    monkeypatch.setattr(module, "CREATOR_SHARE", 0.3)
    xhs.set(creator_login=False, web_login=False)
    events = []

    async def reporter(stage, png, surface):
        events.append((stage, surface, bool(png)))

    async with xhs_ctx(seconds=90, reporter=reporter) as ctx:
        task = asyncio.create_task(adapter().login(ctx, 30))
        await wait_until(lambda: ("qr", "web", True) in events, timeout=40, what="网页版的二维码")
        xhs.scan("web", "confirm")
        profile = await asyncio.wait_for(task, 40)
    assert ("qr", "creator", True) in events
    assert profile.extra["surfaces"] == {"creator": False, "web": True}
    assert profile.platform_uid == "u-me"


@pytest.mark.asyncio
async def test_check_session_reports_each_surface(xhs):
    async with xhs_ctx() as ctx:
        both = await adapter().check_session(ctx)
        assert both.extra == {"surfaces": {"creator": True, "web": True}, "profile_url": xhs.web_url + "/user/profile/u-me"}
        assert (both.platform_uid, both.nickname) == ("u-me", "测试号")

        xhs.set(creator_login=False)
        web_only = await adapter().check_session(ctx)
        assert web_only.extra["surfaces"] == {"creator": False, "web": True}

        xhs.set(creator_login=True, web_login=False)
        creator_only = await adapter().check_session(ctx)
        assert creator_only.extra == {"surfaces": {"creator": True, "web": False}}
        assert (creator_only.platform_uid, creator_only.nickname) == ("u-me", "创作者昵称")

        xhs.set(creator_login=False, web_login=False)
        assert await adapter().check_session(ctx) is None


@pytest.mark.asyncio
async def test_captcha_page_stops_session_check(xhs):
    xhs.set(nav="captcha")
    async with xhs_ctx() as ctx:
        with pytest.raises(CaptchaRequired):
            await adapter().check_session(ctx)
