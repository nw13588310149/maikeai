"""小红书创作服务平台上发布图文、视频（契约第 23.4 节）。

来源：流程参考 xiaohongshu-mcp（https://github.com/xpzouying/xiaohongshu-mcp，提交 795641f9ef051d8514b0ded54caf5a1658ce01b2，
Apache-2.0，Copyright xpzouying）的 publish.go、publish_video.go、creator_session.go，
以及 social-auto-upload（https://github.com/dreammis/social-auto-upload，提交 ea113097bd14956975129f0008ecccd221d02218，
MIT，Copyright (c) 2023 dreammis）uploader/xiaohongshu_uploader/main.py 里「等上传成功」「发布后跳到 /publish/success」的判断。
本文件有修改：用 Python 按我们的写任务规矩重写——一次选入全部图片、以页面上明确的完成状态为准等上传、
点发布之前紧挨着 mark_submitted()、点一次不重试（参考仓库里有循环重点发布按钮的写法，没有搬）、确认不了记 uncertain。
没有搬任何签名、自己构造请求的代码（social-auto-upload 的 uploader/xhs_uploader/ 走签名接口，没有看也没有搬）。
选择器初稿在 selectors.json，没有用真实账号校准过。
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from mkrunner.adapters.base import (
    AdapterContext,
    AdapterError,
    BrowserCrashed,
    CancelledJob,
    Rejected,
    ResponseHub,
    SelectorBroken,
    any_visible,
    find_first,
    first_visible,
    page_closed,
    quick_text,
    wait_for_state,
)
from mkrunner.adapters.xhs import parse, urls
from mkrunner.adapters.xhs.common import cap, guard, is_api, open_page, page_failure, response_ok, shot, type_at_end, within
from mkrunner.types import PublishPost, SendResult

# 平台上限。标题 20 字：创作平台标题框旁的计数「x/20」（据参考仓库 publish.go 里读 max_suffix 的写法）；
# 正文 1000 字：正文框超长时的「x/1000」提示（同上，length-error）；话题 10 个：参考仓库 publish.go 的截断。
# 都要在校准时按页面上的提示文字核对。
TITLE_MAX = 20
BODY_MAX = 1000
TOPIC_MAX = 10
# 等平台把文件传完（视频还要等处理）最多这么久，实际还受任务剩余时间限制。
UPLOAD_WAIT_S = 600.0
# 选完文件后这么久还看不到「上传中 / 完成 / 失败」任何一种状态，按页面结构变了处理。
UPLOAD_SILENT_S = 15.0
# 发布按钮从灰变成能点最多等这么久。
SUBMIT_READY_S = 30.0
# 输入话题后等联想列表出现这个话题最多这么久。
TOPIC_WAIT_S = 4.0
# 点发布之后最多等这么久的确认。
PUBLISH_CONFIRM_S = 60.0
# 发布页上同一个标签、同一种文件选择框最多看前面这么多份（2026-12 真实页面上「上传图文」有 3 份）。
COPIES_MAX = 8
# 文件选择框的 accept 里出现这些字样，算收图片 / 收视频。
IMAGE_ACCEPT = ("image", ".jpg", ".jpeg", ".png", ".webp")
VIDEO_ACCEPT = ("video", ".mp4", ".mov")
# 切完标签后，等对应的文件选择框出现最多这么久。
FILE_BOX_WAIT_S = 10.0
UNCONFIRMED = "请到小红书创作服务平台的笔记管理里核对这条有没有发出去"


def fit_post(post: PublishPost) -> tuple[str, str, list[str], list[str]]:
    """按平台上限在本地截断标题、正文、话题，返回 (标题, 正文, 话题, 截断说明)。话题写进正文，也占正文的字数。"""
    notes: list[str] = []
    title = post.title.strip()
    if len(title) > TITLE_MAX:
        notes.append(f"标题 {len(title)} 字，截到 {TITLE_MAX} 字")
        title = title[:TITLE_MAX]
    tags = list(post.hashtags)
    if len(tags) > TOPIC_MAX:
        notes.append(f"话题 {len(tags)} 个，只留前 {TOPIC_MAX} 个")
        tags = tags[:TOPIC_MAX]
    room = max(0, BODY_MAX - sum(len(tag) + 2 for tag in tags) - (1 if tags else 0))
    body = post.body.strip()
    if len(body) > room:
        notes.append(f"正文 {len(body)} 字，截到 {room} 字")
        body = body[:room].rstrip()
    return title, body, tags, notes


async def publish(ctx: AdapterContext, post: PublishPost) -> SendResult:
    """打开发布页 → 切到图文或视频 → 选文件 → 等传完 →（视频）封面 → 标题、正文、话题 → AI 声明
    → 截图 → mark_submitted() → 点发布 → 正向确认。点发布之前出的任何问题都是 failed。
    """
    media = post.media()
    if not media:
        raise AdapterError("internal", "这条内容没有可以上传的图片或视频")
    for ref in post.files():
        if not ref.path or not Path(ref.path).is_file():
            raise AdapterError("internal", "素材文件不在本机，无法上传")
    video = post.format == "video"
    title, body, tags, notes = fit_post(post)
    for note in notes:
        ctx.log.info("超过小红书的上限，已在本地截断：%s", note)
    hub = ResponseHub(ctx.page)
    try:
        await open_page(ctx, urls.publish(), "creator")
        await find_first(ctx, "nav.creator", timeout=cap(ctx, 15))
        await _dismiss_guides(ctx)
        await _open_tab(ctx, "publish.tab_video" if video else "publish.tab_image")
        await _choose_files(ctx, "publish.files_video" if video else "publish.files_image", [ref.path for ref in media], video)
        await _wait_uploaded(ctx, video, len(media))
        if video and post.cover is not None:
            await _set_cover(ctx, post.cover.path)
        await _dismiss_guides(ctx)
        title_box = await find_first(ctx, "publish.title", timeout=cap(ctx, 15))
        await type_at_end(ctx, title_box, title)
        if body or tags:
            body_box = await find_first(ctx, "publish.body", timeout=cap(ctx))
            if body:
                await type_at_end(ctx, body_box, body)
            if tags:
                await _add_topics(ctx, body_box, tags)
        if post.declare_ai:
            await _declare_ai(ctx)
        await _check_lengths(ctx)
        submit = await _ready_submit(ctx)
        # 点发布是收不回来的动作：点之前再做一次拦截检查并截图留证。
        await guard(ctx, "creator")
        await shot(ctx, "publish-ready")
        ctx.raise_if_cancelled()
        mark = len(hub.records)
        ctx.mark_submitted()
        await ctx.human.click(submit)
        return await _confirm(ctx, hub, mark)
    finally:
        hub.detach()


async def _dismiss_guides(ctx: AdapterContext) -> None:
    """发布页上的功能引导卡挡住按钮时点「我知道了」关掉。没有就算了。"""
    guide = await first_visible(ctx, "publish.guide_close")
    if guide is None:
        return
    try:
        await ctx.human.click(guide)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        ctx.log.info("关闭引导卡没有成功: %s", exc.__class__.__name__)


async def _attached(ctx: AdapterContext, key: str, timeout: float) -> Any:
    """按候选链找第一个已经在页面里的元素（文件选择框通常是隐藏的，不要求看得见）。"""
    deadline = time.monotonic() + cap(ctx, timeout)
    candidates = ctx.selectors.candidates(key)
    while True:
        for selector in candidates:
            locator = ctx.page.locator(selector).first
            try:
                if await locator.count() > 0:
                    return locator
            except Exception:
                continue
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            raise SelectorBroken(key, f"找不到元素 {key}（{' | '.join(candidates)}）")
        ctx.raise_if_cancelled()
        await asyncio.sleep(0.15)


async def _on_screen(ctx: AdapterContext, key: str) -> Any:
    """这个键的候选里第一个落在窗口里的元素，没有返回 None。

    发布页上同一个标签有好几份，排在最前面的一份被平台挪到了屏幕外面（坐标是负的）：它算「看得见」，
    点它却没有任何反应。所以这里按位置挑，不按顺序挑。
    """
    for selector in ctx.selectors.candidates(key):
        locator = ctx.page.locator(selector)
        try:
            count = await locator.count()
        except Exception:
            continue
        for index in range(min(count, COPIES_MAX)):
            item = locator.nth(index)
            try:
                box = await item.bounding_box()
            except Exception:
                continue
            if box and box["width"] > 0 and box["height"] > 0 and box["x"] >= 0 and box["y"] >= 0:
                return item
    return None


async def _open_tab(ctx: AdapterContext, key: str) -> None:
    """切到「上传图文」或「上传视频」：点落在窗口里的那一份标签。

    切没切过去不在这里判断，由 _file_box 按文件选择框收什么文件来确认。
    配置的候选一个都不在窗口里时，退回 find_first（它还会试页面语义识别），找不到由它报 SelectorBroken。
    """
    deadline = time.monotonic() + cap(ctx, 4)
    while True:
        ctx.raise_if_cancelled()
        tab = await _on_screen(ctx, key)
        if tab is not None:
            break
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            tab = await find_first(ctx, key, timeout=cap(ctx))
            break
        await asyncio.sleep(0.15)
    await ctx.human.click(tab)


async def _file_box(ctx: AdapterContext, key: str, video: bool) -> Any:
    """当前发布形式的文件选择框（通常是隐藏的，不要求看得见）。

    图文和视频的选择框类名一样，只能看它收什么文件（accept）来分：没切到图文页时页面上只有收视频的那个，
    把图片放进去不会有任何反应。所以对不上就接着等，等不到按「没切过去」报错，不往里放文件。没写 accept 的选择框分不出来，照常用。
    """
    want = VIDEO_ACCEPT if video else IMAGE_ACCEPT
    candidates = ctx.selectors.candidates(key)
    deadline = time.monotonic() + cap(ctx, FILE_BOX_WAIT_S)
    while True:
        wrong = False
        for selector in candidates:
            locator = ctx.page.locator(selector)
            try:
                count = await locator.count()
            except Exception:
                continue
            for index in range(min(count, COPIES_MAX)):
                box = locator.nth(index)
                try:
                    accept = (await box.get_attribute("accept") or "").lower()
                except Exception:
                    continue
                if not accept or any(mark in accept for mark in want):
                    return box
                wrong = True
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            if wrong:
                name = "上传视频" if video else "上传图文"
                raise SelectorBroken(key, f"没有切到「{name}」：页面上的文件选择框收的不是这种文件")
            raise SelectorBroken(key, f"找不到元素 {key}（{' | '.join(candidates)}）")
        ctx.raise_if_cancelled()
        await asyncio.sleep(0.15)


async def _choose_files(ctx: AdapterContext, key: str, paths: list[str], video: bool) -> None:
    """一次把全部文件放进页面的文件选择框，顺序就是 paths 的顺序。浏览器自己读本机文件。"""
    ctx.raise_if_cancelled()
    box = await _file_box(ctx, key, video)
    try:
        await box.set_input_files(paths)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        raise SelectorBroken(key, f"无法在 {key} 里选择文件") from exc


async def _count(ctx: AdapterContext, key: str) -> int:
    for selector in ctx.selectors.candidates(key):
        try:
            found = await ctx.page.locator(selector).count()
        except Exception:
            continue
        if found:
            return found
    return 0


def _not_uploaded(exc: AdapterError) -> AdapterError:
    if exc.code == "timeout":
        return AdapterError("timeout", f"文件没传完：{exc.message}")
    return exc


async def _wait_uploaded(ctx: AdapterContext, video: bool, expected: int) -> None:
    """等页面明确显示文件传完：视频看「上传成功」这类完成状态，图片看预览个数。页面提示上传失败按平台拒绝处理。"""
    if video:
        try:
            await wait_for_state(
                ctx,
                "publish.upload_done",
                fail_keys=("publish.upload_error",),
                busy_keys=("publish.uploading",),
                timeout=UPLOAD_WAIT_S,
                silent_s=UPLOAD_SILENT_S,
                what="视频上传和处理",
            )
        except AdapterError as exc:
            raise _not_uploaded(exc) from exc
        return
    deadline = time.monotonic() + min(UPLOAD_WAIT_S, max(0.5, ctx.remaining()))
    seen = time.monotonic()
    last = -1
    while True:
        ctx.raise_if_cancelled()
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        bad = await first_visible(ctx, "publish.upload_error")
        if bad is not None:
            raise Rejected(await quick_text(bad) or "图片上传失败")
        done = await _count(ctx, "publish.file_item")
        now = time.monotonic()
        if done >= expected and not await any_visible(ctx, "publish.uploading"):
            if done > expected:
                ctx.log.warning("选了 %s 张图，页面上有 %s 张预览", expected, done)
            return
        if done != last or await any_visible(ctx, "publish.uploading"):
            last = done
            seen = now
        elif now - seen > UPLOAD_SILENT_S:
            raise SelectorBroken("publish.file_item", "看不到图片上传的任何进展")
        if now >= deadline:
            raise AdapterError("timeout", f"文件没传完：{expected} 张图只传完 {done} 张")
        await asyncio.sleep(0.2)


async def _set_cover(ctx: AdapterContext, path: str) -> None:
    """给视频换封面。任何一步做不到都只记日志，用平台默认的封面继续发（契约第 23.4 节）。"""
    try:
        opener = await find_first(ctx, "publish.cover_open", timeout=cap(ctx, 4))
        await ctx.human.click(opener)
        tab = await first_visible(ctx, "publish.cover_tab")
        if tab is not None:
            await ctx.human.click(tab)
        box = await _attached(ctx, "publish.cover_input", 4)
        await box.set_input_files([path])
        confirm = await find_first(ctx, "publish.cover_confirm", timeout=cap(ctx, 8))
        await ctx.human.click(confirm)
    except (CancelledJob, BrowserCrashed):
        raise
    except Exception as exc:
        ctx.log.warning("没能设置封面，用平台默认的封面继续: %s", getattr(exc, "message", exc.__class__.__name__))
        await ctx.page.keyboard.press("Escape")


async def _add_topics(ctx: AdapterContext, body_box: Any, tags: list[str]) -> None:
    """在正文末尾另起一段，逐个输入「#话题」，在联想列表里点同名的那一项。没有同名的就留成普通文字。"""
    await ctx.human.click(body_box)
    await ctx.page.keyboard.press("Control+End")
    await ctx.page.keyboard.press("Enter")
    for tag in tags:
        await ctx.page.keyboard.type("#")
        for ch in tag:
            await ctx.page.keyboard.insert_text(ch)
            await ctx.human.pause(0.03, 0.1)
        if not await _pick_topic(ctx, tag):
            ctx.log.info("联想列表里没有话题「%s」，留成普通文字", tag)
            await ctx.page.keyboard.insert_text(" ")


async def _pick_topic(ctx: AdapterContext, tag: str) -> bool:
    deadline = time.monotonic() + min(TOPIC_WAIT_S, max(0.3, ctx.remaining()))
    while time.monotonic() < deadline:
        for selector in ctx.selectors.candidates("publish.topic_item"):
            options = ctx.page.locator(selector)
            total = await options.count()
            for index in range(total):
                option = options.nth(index)
                try:
                    label = await within(ctx, option, "publish.topic_name")
                except SelectorBroken:
                    label = option
                name = (await quick_text(label)).lstrip("#＃").strip()
                if name == tag and await option.is_visible():
                    await ctx.human.click(option)
                    return True
            if total:
                break
        await asyncio.sleep(0.15)
    return False


async def _declare_ai(ctx: AdapterContext) -> None:
    """在「内容类型声明」里选「笔记含AI合成内容」。找不到这个选项只记日志，不算失败（契约第 18 节）。"""
    try:
        if await any_visible(ctx, "publish.declare_done"):
            return
        trigger = await find_first(ctx, "publish.declare_open", timeout=cap(ctx, 4))
        await ctx.human.click(trigger)
        option = await find_first(ctx, "publish.declare_ai", timeout=cap(ctx, 4))
        await ctx.human.click(option)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if await any_visible(ctx, "publish.declare_done"):
                return
            await asyncio.sleep(0.15)
        ctx.log.warning("点了「笔记含AI合成内容」，但页面上没有显示已选，继续发布")
    except (CancelledJob, BrowserCrashed):
        raise
    except AdapterError as exc:
        ctx.log.warning("发布页上没有找到 AI 内容声明，跳过声明继续发布: %s", exc.message)


async def _check_lengths(ctx: AdapterContext) -> None:
    """页面还在提示标题或正文超长：说明本地的上限和平台对不上，不点发布。"""
    for key, what in (("publish.title_over", "标题"), ("publish.body_over", "正文")):
        found = await first_visible(ctx, key)
        if found is not None:
            raise Rejected(f"{what}超过了小红书的字数上限（{await quick_text(found)}）")


async def _enabled(locator: Any) -> bool:
    """发布按钮能不能点：旧版是普通按钮（disabled、aria-disabled、disabled 类名），新版是 xhs-publish-btn（submit-disabled）。"""
    try:
        if await locator.get_attribute("disabled") is not None:
            return False
        for name in ("aria-disabled", "submit-disabled"):
            if (await locator.get_attribute(name) or "").lower() == "true":
                return False
        classes = (await locator.get_attribute("class") or "").split()
        return "disabled" not in classes
    except Exception:
        return False


async def _ready_submit(ctx: AdapterContext) -> Any:
    """等发布按钮能点了再交出来。一直是灰的说明有必填项没好，这时还没提交，记失败。"""
    submit = await find_first(ctx, "publish.submit", timeout=cap(ctx, 15))
    deadline = time.monotonic() + min(SUBMIT_READY_S, max(0.5, ctx.remaining()))
    while not await _enabled(submit):
        ctx.raise_if_cancelled()
        if time.monotonic() >= deadline:
            raise AdapterError("timeout", "发布按钮一直不能点，可能有必填项没填好或者文件没传完")
        await asyncio.sleep(0.2)
    return submit


async def _confirm(ctx: AdapterContext, hub: ResponseHub, mark: int) -> SendResult:
    """点发布之后的正向确认。

    算发出：页面自己的发布请求返回成功；页面跳到了发布成功页；页面上出现「发布成功」。
    算失败：页面自己的请求或页面提示明确失败。到时限都没有：uncertain，交给人核对。
    """
    def answered() -> SendResult | None:
        for rec in list(hub.records)[mark:]:
            if is_api(rec, urls.API_PUBLISH, "POST"):
                response_ok(rec)
                note_id = parse.published_note_id(rec.get("data"))
                return SendResult(state="sent", platform_ref=note_id or None, url=urls.note(note_id) if note_id else "")
        return None

    deadline = time.monotonic() + min(PUBLISH_CONFIRM_S, max(0.8, ctx.remaining()))
    while time.monotonic() < deadline:
        found = answered()
        if found is not None:
            return found
        if urls.is_publish_success_url(ctx.page.url) or await any_visible(ctx, "publish.success"):
            # 页面已经跳到成功页；发布请求的响应往往紧跟着到，稍等一下好拿到笔记编号。
            grace = time.monotonic() + 1.0
            while time.monotonic() < grace:
                await asyncio.sleep(0.1)
                found = answered()
                if found is not None:
                    return found
            return SendResult(state="sent")
        failure = await page_failure(ctx, "creator")
        if failure is not None:
            raise failure
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        await asyncio.sleep(0.15)
    return SendResult(state="uncertain", error_code="timeout", error=f"发布后没有得到确认，{UNCONFIRMED}")
