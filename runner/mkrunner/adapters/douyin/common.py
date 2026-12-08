"""抖音适配器各模块共用的常量和小工具：时限、两个面的登录检查、失败提示的归类、页面上的拦截提示。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from mkrunner.adapters.base import (
    AccountRestricted,
    AdapterContext,
    AdapterError,
    BrowserCrashed,
    CaptchaRequired,
    NeedLogin,
    NotAllowed,
    RateLimited,
    Rejected,
    SelectorBroken,
    TargetGone,
    any_visible,
    first_visible,
    goto,
    page_closed,
    quick_text,
)
from mkrunner.adapters.douyin import urls

# 两个面登录失效时给商家看的话：说清楚要重新扫哪个码（契约第 23.2 节）。
CREATOR_EXPIRED = "抖音创作者中心的登录已失效，请重新扫码登录（创作用的那个二维码）"
WEB_EXPIRED = "抖音网页版的登录已失效，请重新扫码登录（浏览用的那个二维码）"
UNCONFIRMED = "请到抖音上核对有没有成功"


def cap(ctx: AdapterContext, seconds: float = 8.0) -> float:
    """一次等待最多等多久：不超过 seconds，也不超过任务剩下的时间。"""
    return min(seconds, max(0.4, ctx.remaining()))


def failure_from(message: str, *, status: int = 0) -> AdapterError:
    """把平台给的失败提示归成契约的错误码。看不出是哪一类的，按平台拒绝（rejected）处理。"""
    text = str(message or "")
    if status in (401, 403) or "登录" in text:
        return NeedLogin(text or "登录已失效")
    if status == 429 or "频繁" in text or "太快" in text:
        return RateLimited(text or "操作太频繁")
    if "验证" in text:
        return CaptchaRequired(text)
    if "限制" in text or "封禁" in text or "禁言" in text:
        return AccountRestricted(text)
    if "不存在" in text or "已删除" in text or "已失效" in text:
        return TargetGone(text)
    if "关闭" in text or "不允许" in text or "权限" in text or "仅" in text:
        return NotAllowed(text)
    return Rejected(text or "平台拒绝了这次操作")


async def _verify_visible(ctx: AdapterContext) -> bool:
    return await any_visible(ctx, "captcha.mask") or await any_visible(ctx, "login.verify")


async def page_failure(ctx: AdapterContext) -> AdapterError | None:
    """页面上有没有明确的失败或拦截：验证码/短信验证、登录弹窗、频繁、受限、其他失败提示。没有返回 None。"""
    if await _verify_visible(ctx):
        return CaptchaRequired("出现验证码或身份验证，需要人工处理")
    if await any_visible(ctx, "login.panel") or await any_visible(ctx, "login.wall"):
        return NeedLogin(WEB_EXPIRED if urls.on_web(ctx.page.url) else CREATOR_EXPIRED)
    found = await first_visible(ctx, "toast.rate")
    if found is not None:
        return RateLimited(await quick_text(found) or "操作太频繁")
    found = await first_visible(ctx, "toast.restricted")
    if found is not None:
        return AccountRestricted(await quick_text(found) or "账号被平台限制")
    found = await first_visible(ctx, "toast.error")
    if found is not None:
        return failure_from(await quick_text(found))
    return None


async def wait_out_verify(ctx: AdapterContext, failure: AdapterError | None) -> bool:
    """页面上的拦截是验证码、短信验证：叫人在浏览器窗口里处理完，处理完返回 True。

    别的拦截（登录失效、频繁、受限）、读任务（没人接手）、等满时限都返回 False，调用方照旧把 failure 报上去。
    """
    if not isinstance(failure, CaptchaRequired):
        return False
    return await ctx.wait_for_human(failure.message, lambda: _verify_visible(ctx))


async def wait_either(ctx: AdapterContext, yes_key: str, no_key: str, seconds: float) -> bool | None:
    """等两个状态之一出现：yes_key 先出现返回 True，no_key 先出现返回 False，到时限都没有返回 None。"""
    deadline = time.monotonic() + cap(ctx, seconds)
    while True:
        ctx.raise_if_cancelled()
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if await any_visible(ctx, yes_key):
            return True
        if await any_visible(ctx, no_key):
            return False
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(0.15)


async def wait_any(ctx: AdapterContext, keys: tuple[str, ...], seconds: float) -> str | None:
    """等 keys 里任何一个出现，返回先出现的那个键（同时出现时按 keys 的顺序）；到时限都没有返回 None。"""
    deadline = time.monotonic() + cap(ctx, seconds)
    while True:
        ctx.raise_if_cancelled()
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        for key in keys:
            if await any_visible(ctx, key):
                return key
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(0.15)


async def open_web(ctx: AdapterContext, url: str) -> None:
    """打开网页版的一个页面并确认网页版还登着。没登录时抛 NeedLogin，文案说明要重新扫浏览用的码。"""
    try:
        await goto(ctx, url)
    except NeedLogin as exc:
        raise NeedLogin(WEB_EXPIRED) from exc
    # 没登录时真实页面会自己弹出登录框，页头上是「登录」；登着的时候页头上是自己的头像。
    shown = await wait_any(ctx, ("login.panel", "nav.login", "nav.avatar"), 10.0)
    if shown in ("login.panel", "nav.login"):
        raise NeedLogin(WEB_EXPIRED)
    if shown is None:
        raise SelectorBroken("nav.avatar", "网页版上既看不到头像也看不到登录按钮，页面可能改版了")


async def open_creator(ctx: AdapterContext, url: str) -> None:
    """打开创作者中心的一个页面。被带回登录页时抛 NeedLogin，文案说明要重新扫创作用的码。"""
    try:
        await goto(ctx, url)
    except NeedLogin as exc:
        raise NeedLogin(CREATOR_EXPIRED) from exc
    if urls.is_creator_login(ctx.page.url):
        raise NeedLogin(CREATOR_EXPIRED)


async def click(ctx: AdapterContext, locator: Any) -> None:
    try:
        await ctx.human.click(locator)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        raise


async def type_more(ctx: AdapterContext, text: str) -> None:
    """在已经有光标的输入框里接着打字（不再点一下输入框，免得光标跳到中间）。按键之间的停顿随拟人速度缩放。"""
    speed = max(0.01, float(getattr(ctx.human, "speed", 1.0) or 1.0))
    await ctx.page.keyboard.type(text, delay=max(0.0, 45.0 / speed))


def clip(text: str, limit: int) -> str:
    value = str(text or "")
    return value if len(value) <= limit else value[:limit]
