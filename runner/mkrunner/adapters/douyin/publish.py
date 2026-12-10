"""抖音创作者中心（创作面）的发布：视频、图文（契约第 23.4 节）。

流程参考 social-auto-upload（https://github.com/dreammis/social-auto-upload，提交 ea113097bd14956975129f0008ecccd221d02218，
MIT License，Copyright (c) 2023 dreammis）uploader/douyin_uploader/main.py 的 DouYinVideo.upload、DouYinNote.upload_note_content、
fill_title_and_description、set_thumbnail、set_self_declaration：打开上传页 → 选文件 → 等进入编辑页 → 填标题、正文、话题
→ 等「重新上传」出现（视频传完）→ 封面 → 自主声明「内容由AI生成」→ 点「发布」→ 跳到作品管理页。按我们的基类和写任务
规则重写，有修改：点发布只点一次、不重试；不删页面元素、不派发伪造事件；短信验证、滑块出现就停下交给人。
标题、正文、图片数量的上限也取自该文件（它按页面提示写的），校准时以页面上的字数提示为准。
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
    ensure_safe,
    find_first,
    first_visible,
    locator_group,
    page_closed,
    quick_text,
    wait_enabled,
    wait_for_state,
)
from mkrunner.adapters.douyin import parse, urls
from mkrunner.adapters.douyin.common import UNCONFIRMED, cap, click, clip, failure_from, open_creator, page_failure, type_more, wait_out_verify
from mkrunner.adapters.douyin.engage import first_within
from mkrunner.types import PublishPost, SendResult

# 上限（来源见文件头）：视频标题 30 字、图文标题 20 字、正文 1000 字、图文最多 35 张；话题按 5 个算。
TITLE_MAX = {"video": 30, "image_text": 20}
BODY_MAX = 1000
TAGS_MAX = 5
IMAGES_MAX = 35
# 选完文件后最多等多久进入编辑页；等文件传完最多等多久（实际还受任务剩余时间限制）。
EDITOR_WAIT_S = 120.0
UPLOAD_WAIT_S = 1200.0
# 这么久看不到「上传中 / 已完成 / 失败」任何一种状态，按页面结构变了处理。
UPLOAD_SILENT_S = 20.0
# 点发布之后最多等这么久的确认。
PUBLISH_CONFIRM_S = 120.0
NOT_UPLOADED = "文件没传完"


def limits(post: PublishPost, log: Any = None) -> tuple[str, str, list[str]]:
    """按抖音的上限在本地截断标题、正文、话题（契约第 23.4 节：截断并记日志，不因此失败）。"""
    title_max = TITLE_MAX.get(post.format, 30)
    title = clip(post.title.strip(), title_max)
    body = clip(post.body.strip(), BODY_MAX)
    tags = ["".join(tag.split()) for tag in post.hashtags]
    tags = [tag for tag in tags if tag][:TAGS_MAX]
    if log is not None:
        if title != post.title.strip():
            log.info("标题超过 %s 字，已截断", title_max)
        if body != post.body.strip():
            log.info("正文超过 %s 字，已截断", BODY_MAX)
        if len(tags) < len([tag for tag in post.hashtags if tag.strip()]):
            log.info("话题超过 %s 个，只用前 %s 个", TAGS_MAX, TAGS_MAX)
    return title, body, tags


async def _attached(ctx: AdapterContext, key: str, *, root: Any = None) -> Any:
    """按候选链找页面里的元素，候选失效时改用本地页面语义。"""
    deadline = time.monotonic() + cap(ctx)
    while True:
        locator = await locator_group(ctx, key, root=root)
        if locator is not None:
            return locator.first
        if time.monotonic() >= deadline:
            raise SelectorBroken(key, f"页面上没有 {key}")
        ctx.raise_if_cancelled()
        await asyncio.sleep(0.15)


_TRIGGER_FOR = {
    "publish.video_input": "publish.video_trigger",
    "publish.image_input": "publish.image_trigger",
}


async def _find_in_frames(ctx: AdapterContext, key: str) -> Any:
    """新版上传页有时把上传组件嵌在子 iframe 里，主页面找不到时补扫一遍子 frame。"""
    frames = getattr(ctx.page, "frames", None) or ()
    main = getattr(ctx.page, "main_frame", None)
    for frame in frames:
        if frame is main:
            continue
        locator = await locator_group(ctx, key, root=frame)
        if locator is not None:
            return locator.first
    return None


async def _choose_via_trigger(ctx: AdapterContext, key: str, paths: list[str]) -> bool:
    """点击上传按钮并通过 filechooser 填入文件；没有配置触发按钮或未找到按钮时返回 False。"""
    trigger_key = _TRIGGER_FOR.get(key)
    if not trigger_key or not hasattr(ctx.page, "expect_file_chooser"):
        return False
    trigger = await first_visible(ctx, trigger_key)
    if trigger is None:
        return False
    try:
        async with ctx.page.expect_file_chooser(timeout=int(cap(ctx, 15) * 1000)) as fc_info:
            await click(ctx, trigger)
        chooser = await fc_info.value
        await chooser.set_files(paths)
        return True
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        raise SelectorBroken(key, f"点击上传按钮后没有弹出文件选择框（{key}）") from exc


async def choose_files(ctx: AdapterContext, key: str, paths: list[str], *, root: Any = None) -> None:
    """用页面上的文件选择框选文件。传的是本机路径，浏览器自己去读文件，大视频不经过执行端的内存。

    页面没有直接挂出 <input type=file> 或节点在重绘时失效，自动回退到 expect_file_chooser 点击上传按钮。
    """
    for path in paths:
        if not path or not Path(path).is_file():
            raise AdapterError("internal", "素材文件不在本机，无法上传")
    ctx.raise_if_cancelled()
    locator = None
    try:
        locator = await _attached(ctx, key, root=root)
    except SelectorBroken:
        if root is None:
            locator = await _find_in_frames(ctx, key)
        if locator is None:
            if await _choose_via_trigger(ctx, key, paths):
                return
            raise
    try:
        await locator.set_input_files(paths)
    except Exception as exc:
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭") from exc
        if root is None and await _choose_via_trigger(ctx, key, paths):
            return
        raise SelectorBroken(key, f"无法在 {key} 里选择文件") from exc


async def _fill(ctx: AdapterContext, field: Any, text: str) -> None:
    """点进输入框，清掉原有内容，再打字。"""
    await click(ctx, field)
    await ctx.page.keyboard.press("Control+A")
    await ctx.page.keyboard.press("Delete")
    if text:
        await type_more(ctx, text)


class Publisher:
    async def publish(self, ctx: AdapterContext, post: PublishPost) -> SendResult:
        """打开上传页（导航后做拦截检查）→ 选文件 → 填标题、正文、话题 → 等上传完成 → 封面 → AI 声明
        → 截图 → mark_submitted() → 点发布 → 正向确认。

        点发布之前出的任何问题都是 failed；之后只有平台明确拒绝才是 failed，确认不了是 uncertain。
        """
        media = post.media()
        if not media:
            raise AdapterError("internal", "这条内容没有可以上传的图片或视频")
        if post.format == "image_text" and len(media) > IMAGES_MAX:
            raise Rejected(f"抖音图文一次最多 {IMAGES_MAX} 张图片，这条有 {len(media)} 张")
        title, body, tags = limits(post, ctx.log)
        hub = ResponseHub(ctx.page)
        try:
            await open_creator(ctx, urls.upload_page())
            if post.format == "image_text":
                await click(ctx, await find_first(ctx, "publish.tab_image", timeout=cap(ctx, 15)))
                await choose_files(ctx, "publish.image_input", [ref.path for ref in media])
            else:
                await choose_files(ctx, "publish.video_input", [ref.path for ref in media])
            field = await find_first(ctx, "publish.title", timeout=cap(ctx, EDITOR_WAIT_S))
            await self._fill_text(ctx, field, title, body, tags)
            if post.format == "image_text":
                await self._wait_images(ctx, len(media))
                if post.cover is not None:
                    ctx.log.info("图文的封面就是第一张图，不另外设置封面")
            else:
                await self._wait_video(ctx)
                if post.cover is not None:
                    await self._set_cover(ctx, post.cover.path)
            if post.declare_ai:
                await self._declare_ai(ctx)
            submit = await find_first(ctx, "publish.submit", timeout=cap(ctx))
            await wait_enabled(ctx, submit, "publish.submit")
            # 确认没有封面/声明弹窗盖在发布按钮上，否则不越过提交界线
            if await any_visible(ctx, "publish.cover_modal"):
                await self._close_layer(ctx, "publish.cover_modal")
            if await any_visible(ctx, "publish.cover_modal"):
                raise SelectorBroken("publish.cover_done", "封面弹窗未能关闭，暂时没有点击发布")
            # 点发布是收不回来的动作，点之前再做一次拦截检查并截图留证。
            await ensure_safe(ctx)
            failure = await page_failure(ctx)
            if failure is not None and not await wait_out_verify(ctx, failure):
                raise failure
            await self._evidence(ctx)
            ctx.raise_if_cancelled()
            mark = len(hub.records)
            ctx.mark_submitted()
            await click(ctx, submit)
            return await self._confirm(ctx, hub, mark, title, post.format)
        finally:
            hub.detach()

    async def _fill_text(self, ctx: AdapterContext, field: Any, title: str, body: str, tags: list[str]) -> None:
        if title:
            await _fill(ctx, field, title)
            try:
                filled = (await field.input_value()).strip()
            except Exception:
                filled = (await quick_text(field)).strip()
            if filled != title.strip():
                raise SelectorBroken("publish.title", "标题没有填进去，发布页可能改版了")
        if not body and not tags:
            return
        editor = await find_first(ctx, "publish.body", timeout=cap(ctx))
        await _fill(ctx, editor, body)
        for tag in tags:
            # 话题是在正文末尾打「#话题」再按空格，页面自己会把它变成话题（和人的做法一样）。
            await type_more(ctx, " #" + tag)
            await ctx.human.pause(0.3, 0.7)
            await ctx.page.keyboard.press("Space")
        # 收起话题联想的下拉，免得挡住后面的按钮。
        await ctx.page.keyboard.press("Escape")

    async def _wait_video(self, ctx: AdapterContext) -> None:
        """等视频上传和转码完成：以页面上明确的完成状态为准（publish.upload_done）。失败提示出现就失败。"""
        try:
            await wait_for_state(
                ctx,
                "publish.upload_done",
                fail_keys=("publish.upload_error",),
                busy_keys=("publish.uploading",),
                timeout=UPLOAD_WAIT_S,
                silent_s=UPLOAD_SILENT_S,
                what="视频上传",
            )
        except AdapterError as exc:
            if exc.code == "timeout":
                raise AdapterError("timeout", f"{NOT_UPLOADED}：在任务时限内没有等到视频上传完成") from exc
            raise

    async def _wait_images(self, ctx: AdapterContext, expected: int) -> None:
        """等图片都传完：页面上的图片个数够了、而且没有「上传中」。平台悄悄丢掉不认的图时，按拒绝处理。"""
        budget = min(UPLOAD_WAIT_S, max(0.5, ctx.remaining()))
        deadline = time.monotonic() + budget
        seen = time.monotonic()
        image_items = None
        while True:
            ctx.raise_if_cancelled()
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭")
            if image_items is None:
                image_items = await locator_group(ctx, "publish.image_item", visible=False)
            bad = await first_visible(ctx, "publish.upload_error")
            if bad is not None:
                raise Rejected(await quick_text(bad) or "图片上传失败")
            count = await image_items.count() if image_items is not None else 0
            busy = await any_visible(ctx, "publish.uploading")
            now = time.monotonic()
            if count and not busy:
                if count != expected:
                    raise Rejected(f"选了 {expected} 张图片，页面只收下 {count} 张")
                return
            if count or busy:
                seen = now
            elif now - seen > UPLOAD_SILENT_S:
                raise SelectorBroken("publish.image_item", "看不到图片上传的任何状态")
            if now >= deadline:
                raise AdapterError("timeout", f"{NOT_UPLOADED}：在任务时限内没有等到图片上传完成")
            await asyncio.sleep(0.2)

    async def _set_cover(self, ctx: AdapterContext, path: str) -> None:
        """设置视频封面。设置不了只记日志继续（契约第 23.4 节），但不能把封面弹窗留在页面上挡住发布按钮。"""
        try:
            entry = await first_visible(ctx, "publish.cover_entry")
            if entry is None:
                ctx.log.warning("发布页上没有找到设置封面的入口，用平台默认封面")
                return
            await click(ctx, entry)
            modal = await find_first(ctx, "publish.cover_modal", timeout=cap(ctx))
            await choose_files(ctx, "publish.cover_input", [path], root=modal)
            await asyncio.sleep(0.6)
            # 新版封面设置可能有两层（裁剪/编辑竖封面 + 外层封面确认），逐层点「完成」直到弹窗消失
            for _ in range(2):
                top = await first_visible(ctx, "publish.cover_modal")
                if top is None:
                    break
                done = await first_within(ctx, top, "publish.cover_done")
                if done is None:
                    done = await first_visible(ctx, "publish.cover_done")
                if done is None:
                    break
                await wait_enabled(ctx, done, "publish.cover_done")
                await click(ctx, done)
                await asyncio.sleep(0.5)
        except (CancelledJob, BrowserCrashed):
            raise
        except Exception as exc:
            ctx.log.warning("封面没有设置成功，用平台默认封面: %s", getattr(exc, "message", exc.__class__.__name__))
        await self._close_layer(ctx, "publish.cover_modal")

    async def _declare_ai(self, ctx: AdapterContext) -> None:
        """自主声明里选「内容由AI生成」。找不到这个选项只记日志，不算失败（契约第 18 节）。"""
        try:
            entry = await first_visible(ctx, "publish.declare_entry")
            if entry is None:
                ctx.log.warning("发布页上没有找到「自主声明」入口，跳过声明继续发布")
                return
            await click(ctx, entry)
            dialog = await find_first(ctx, "publish.declare_dialog", timeout=cap(ctx, 6))
            option = await first_within(ctx, dialog, "publish.declare_ai")
            if option is None:
                ctx.log.warning("声明弹窗里没有「内容由AI生成」，跳过声明继续发布")
            else:
                await click(ctx, option)
                confirm = await first_within(ctx, dialog, "publish.declare_confirm")
                if confirm is not None:
                    await click(ctx, confirm)
        except (CancelledJob, BrowserCrashed):
            raise
        except Exception as exc:
            ctx.log.warning("勾选「内容由AI生成」没有成功，继续发布: %s", getattr(exc, "message", exc.__class__.__name__))
        await self._close_layer(ctx, "publish.declare_dialog")
        if await any_visible(ctx, "publish.declared"):
            ctx.log.info("已经声明「内容由AI生成」")

    async def _close_layer(self, ctx: AdapterContext, key: str) -> None:
        """弹窗还开着就先点关闭按钮，再按 Esc，确保不挡住后面的发布按钮。"""
        deadline = time.monotonic() + cap(ctx, 2.0)
        tried_close = False
        pressed = False
        while await any_visible(ctx, key):
            if time.monotonic() >= deadline:
                if key == "publish.cover_modal" and not tried_close:
                    close_btn = await first_visible(ctx, "publish.cover_close")
                    tried_close = True
                    if close_btn is not None:
                        try:
                            await click(ctx, close_btn)
                        except Exception:
                            pass
                        deadline = time.monotonic() + cap(ctx, 1.5)
                        continue
                if pressed:
                    ctx.log.warning("%s 关不掉，可能挡住后面的按钮", key)
                    return
                await ctx.page.keyboard.press("Escape")
                pressed = True
                deadline = time.monotonic() + cap(ctx, 2.0)
            await asyncio.sleep(0.15)

    async def _evidence(self, ctx: AdapterContext) -> None:
        """点发布之前把填好的页面截下来。截图失败只记日志，不拦着发布。"""
        try:
            await ctx.shot("publish-form")
        except Exception as exc:
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭") from exc
            ctx.log.warning("发布前截图失败: %s", exc)

    async def _confirm(self, ctx: AdapterContext, hub: ResponseHub, mark: int, title: str, fmt: str) -> SendResult:
        """点发布之后的正向确认（契约第 23.4 节，三选一）。

        算发出：页面自己的发布请求返回成功并带作品编号；跳到作品管理页并且列表里有这个标题；页面出现发布成功的提示。
        算失败：接口或页面给了明确的失败提示（包括「请设置封面后再发布」、验证码、频繁）。到时限都没有：uncertain。
        """
        deadline = time.monotonic() + cap(ctx, PUBLISH_CONFIRM_S)
        while time.monotonic() < deadline:
            for rec in hub.records[mark:]:
                if rec.get("method") != "POST" or not parse.matches(rec.get("url"), parse.API_PUBLISH):
                    continue
                code, message = parse.status_of(rec.get("data"))
                status = int(rec.get("status") or 0)
                if code != 0 or status >= 400:
                    raise failure_from(message or "平台拒绝了这条内容", status=status)
                item_id = parse.published_id(rec.get("data"))
                if item_id:
                    await self._landing(ctx)
                    kind = "note" if fmt == "image_text" else "video"
                    return SendResult(state="sent", platform_ref=item_id, url=urls.item_page(item_id, kind))
            if urls.is_manage(ctx.page.url) and await self._listed(ctx, title):
                return SendResult(state="sent")
            if await any_visible(ctx, "publish.success"):
                return SendResult(state="sent")
            blocked = await first_visible(ctx, "publish.need_cover")
            if blocked is not None:
                raise Rejected(await quick_text(blocked) or "平台要求先设置封面")
            failure = await page_failure(ctx)
            if failure is not None:
                if not await wait_out_verify(ctx, failure):
                    raise failure
                # 验证做完了：再等一会儿发布结果
                deadline = time.monotonic() + cap(ctx, PUBLISH_CONFIRM_S)
                continue
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭")
            await asyncio.sleep(0.2)
        return SendResult(state="uncertain", error_code="timeout", error="发布后没有得到确认，" + UNCONFIRMED)

    async def _landing(self, ctx: AdapterContext, seconds: float = 6.0) -> None:
        """发布请求已经明确成功：再等一下页面自己跳到作品管理页，让最后那张截图拍到结果。等不到也算发出。"""
        deadline = time.monotonic() + cap(ctx, seconds)
        while time.monotonic() < deadline:
            if urls.is_manage(ctx.page.url):
                try:
                    await ctx.page.wait_for_load_state("domcontentloaded", timeout=int(cap(ctx, 5.0) * 1000))
                except Exception:
                    pass
                return
            if page_closed(ctx.page):
                return
            await asyncio.sleep(0.15)
        ctx.log.info("发布接口已返回成功，但没有等到作品管理页")

    async def _listed(self, ctx: AdapterContext, title: str) -> bool:
        """作品管理页的列表里有没有这个标题。"""
        want = title.strip()
        if not want:
            return False
        items = await locator_group(ctx, "publish.manage_item", visible=False)
        if items is None:
            return False
        try:
            count = await items.count()
        except Exception:
            return False
        for index in range(min(count, 30)):
            if want in await quick_text(items.nth(index)):
                return True
        return False
