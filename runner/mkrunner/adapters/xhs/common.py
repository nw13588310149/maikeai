"""小红书适配器里几个模块共用的页面操作：打开页面并做拦截检查、等页面自己的接口响应、读页面上的失败提示。

只操作页面、读取页面自己发出的接口响应；这里没有任何主动请求。
"""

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
    ResponseHub,
    SelectorBroken,
    TargetGone,
    any_visible,
    ensure_safe,
    first_visible,
    goto,
    login_verify_shown,
    page_closed,
    quick_text,
)
from mkrunner.adapters.xhs import parse, urls

# 每个面登录失效时告诉商家要重新扫哪个码（契约第 23.2 节）。
RELOGIN = {
    "web": "小红书网页版的登录已失效，请重新扫码登录（浏览、评论用的那个码）",
    "creator": "小红书创作服务平台的登录已失效，请重新扫码登录（发布用的那个码）",
}
# 等页面自己的接口响应最多这么久。
API_WAIT_S = 15.0


def cap(ctx: AdapterContext, seconds: float = 8.0) -> float:
    return min(seconds, max(0.4, ctx.remaining()))


def error_from(code: str, message: str) -> AdapterError:
    """错误码 → 对应的异常。"""
    kinds = {
        "captcha": CaptchaRequired,
        "need_login": NeedLogin,
        "rate_limited": RateLimited,
        "account_restricted": AccountRestricted,
        "target_gone": TargetGone,
        "not_allowed": NotAllowed,
    }
    kind = kinds.get(code)
    if kind is not None:
        return kind(message) if message else kind()
    return Rejected(message or "平台拒绝了这次操作")


async def _captcha_active(ctx: AdapterContext) -> bool:
    return (
        urls.is_captcha_url(ctx.page.url)
        or await any_visible(ctx, "captcha.mask")
        or await login_verify_shown(ctx)
    )


async def guard(ctx: AdapterContext, surface: str = "web") -> None:
    """拦截检查：安全验证页或验证码、被带到登录页或弹出登录框、操作频繁、账号受限。"""
    if urls.is_captcha_url(ctx.page.url):
        if not await ctx.wait_for_human(
            "小红书要求安全验证，请在电脑上的浏览器窗口里人工处理",
            lambda: _captcha_active(ctx),
        ):
            raise CaptchaRequired("小红书要求安全验证，请在电脑上的浏览器窗口里人工处理")
    try:
        await ensure_safe(ctx)
    except NeedLogin as exc:
        raise NeedLogin(RELOGIN.get(surface, exc.message)) from exc
    if await any_visible(ctx, "login.modal"):
        raise NeedLogin(RELOGIN.get(surface, "需要重新登录"))


async def open_page(ctx: AdapterContext, url: str, surface: str = "web") -> None:
    """重新打开一个页面（哪怕已经停在这一页）：留在页面上的旧提示会被当成这一次的结果。"""
    try:
        await goto(ctx, url)
    except NeedLogin as exc:
        raise NeedLogin(RELOGIN.get(surface, exc.message)) from exc
    await guard(ctx, surface)


def response_ok(rec: dict) -> None:
    """页面自己那次请求的响应如果是明确的失败，按错误码抛出去。"""
    failure = parse.api_failure(int(rec.get("status") or 0), rec.get("data"))
    if failure is not None:
        raise error_from(*failure)


def is_api(rec: dict, fragment: str, method: str | None = None) -> bool:
    if method and rec.get("method") != method:
        return False
    return urls.path_has(str(rec.get("url") or ""), fragment)


async def wait_api(
    ctx: AdapterContext,
    hub: ResponseHub,
    fragment: str,
    *,
    surface: str = "web",
    after: int = 0,
    timeout: float = API_WAIT_S,
    check: bool = True,
) -> dict:
    """等页面自己发出的某个请求的响应（只看 hub.records 里第 after 条以后的）。

    等的同时盯着拦截：验证码、登录框、频繁提示一出现就停。check 为真时响应本身是失败也抛出去。
    """
    deadline = time.monotonic() + cap(ctx, timeout)
    while True:
        for rec in list(hub.records)[after:]:
            if is_api(rec, fragment):
                if check:
                    response_ok(rec)
                return rec
        await guard(ctx, surface)
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            raise AdapterError("timeout", "没有等到页面自己的接口响应")
        await asyncio.sleep(0.12)


async def page_failure(ctx: AdapterContext, surface: str = "web") -> AdapterError | None:
    """页面上有没有明确的失败提示：验证码、登录框、频繁、受限、普通失败提示。"""
    if urls.is_captcha_url(ctx.page.url) or await any_visible(ctx, "captcha.mask"):
        return CaptchaRequired("小红书要求安全验证，请在电脑上的浏览器窗口里人工处理")
    if ctx.at_login(ctx.page.url) or await any_visible(ctx, "login.modal") or await any_visible(ctx, "login.wall"):
        return NeedLogin(RELOGIN.get(surface, "需要重新登录"))
    for key, code in (("toast.rate", "rate_limited"), ("toast.restricted", "account_restricted"), ("toast.error", "rejected")):
        found = await first_visible(ctx, key)
        if found is not None:
            return error_from(code, await quick_text(found))
    return None


async def wait_either(ctx: AdapterContext, keys: tuple[str, ...], timeout: float, surface: str = "web", broken: str = "") -> str:
    """等这几个键里任何一个出现，返回先出现的那个键（同时出现时按 keys 的顺序）。

    都没出现按页面结构变了处理，报 broken 指定的键（不给就报第一个）。
    """
    deadline = time.monotonic() + cap(ctx, timeout)
    while True:
        for key in keys:
            if await any_visible(ctx, key):
                return key
        await guard(ctx, surface)
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            raise SelectorBroken(broken or keys[0], f"找不到元素 {' / '.join(keys)}")
        ctx.raise_if_cancelled()
        await asyncio.sleep(0.12)


async def within(ctx: AdapterContext, root: Any, key: str) -> Any:
    """在某个元素里面按候选链找子元素（比如某条评论里的「回复」），返回第一个在页面里的。都没有抛 SelectorBroken。

    不要求看得见：有的按钮要鼠标移上去才显示，点击时会先滚动过去。
    """
    candidates = ctx.selectors.candidates(key)
    for selector in candidates:
        locator = root.locator(selector).first
        try:
            if await locator.count() > 0:
                return locator
        except Exception:
            continue
    raise SelectorBroken(key, f"找不到元素 {key}（{' | '.join(candidates)}）")


def fill_template(ctx: AdapterContext, key: str, value: str) -> list[str]:
    """带 {id} 占位的选择器（比如按编号找评论），把占位换成实际值。值里的引号去掉，不让它改变选择器的结构。"""
    safe = str(value or "").replace("'", "").replace('"', "").replace("\\", "")
    return [candidate.replace("{id}", safe) for candidate in ctx.selectors.candidates(key)]


async def type_at_end(ctx: AdapterContext, locator: Any, text: str) -> None:
    """在输入框（包括可编辑的富文本框）末尾逐字输入：先点进去，再把光标挪到最后。"""
    await ctx.human.click(locator)
    await ctx.page.keyboard.press("Control+End")
    for ch in text:
        await ctx.page.keyboard.insert_text(ch)
        await ctx.human.pause(0.03, 0.11)


async def shot(ctx: AdapterContext, name: str) -> None:
    """截图留证。截图失败只记日志，不影响流程。"""
    try:
        await ctx.shot(name)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        ctx.log.warning("截图失败: %s", exc.__class__.__name__)
