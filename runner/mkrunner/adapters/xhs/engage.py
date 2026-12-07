"""小红书网页版上的写动作：点赞、收藏、关注、评论、回复评论，以及按话题浏览时顺手做这些动作。

来源：流程参考 xiaohongshu-mcp（https://github.com/xpzouying/xiaohongshu-mcp，提交 795641f9ef051d8514b0ded54caf5a1658ce01b2，
Apache-2.0，Copyright xpzouying）的 comment_feed.go、like_favorite.go，以及 xiaohongshu-skill
（https://github.com/DeliciousBuding/xiaohongshu-skill，提交 0bd4ce40020184b2ca1a802ee7b8ab11363380cf，Apache-2.0）的 interact.py。
本文件有修改：用 Python 按我们的写任务规矩重写（点之前 mark_submitted()、不重试、确认不了记 uncertain）；
没有搬参考仓库里「点了状态没变再点一次」的重试，也没有搬读页面内部状态（__INITIAL_STATE__）判断是否已赞的做法，
改成看按钮状态和页面自己那次请求的响应。选择器初稿在 selectors.json，没有用真实账号校准过。
"""

from __future__ import annotations

import asyncio
import random
import time
from typing import Any

from mkrunner.adapters.base import (
    AdapterContext,
    AdapterError,
    BrowserCrashed,
    BrowseRun,
    ResponseHub,
    TargetGone,
    any_visible,
    find_first,
    first_visible,
    page_closed,
    wait_enabled,
)
from mkrunner.adapters.xhs import parse, urls
from mkrunner.adapters.xhs.common import (
    cap,
    fill_template,
    guard,
    is_api,
    open_page,
    page_failure,
    response_ok,
    type_at_end,
    wait_api,
    wait_either,
    within,
)
from mkrunner.adapters.xhs.read import COMMENT_PAGES, first_comments, next_page, note_url, open_note
from mkrunner.types import BrowseResult, BrowseTarget, Comment, FileRef, Item, SendResult, UserRef

# 点赞、收藏、关注：按钮键、「已…」状态键、页面自己发出的请求。
TOGGLES = {
    "like": ("post.like", "post.liked", urls.API_LIKE),
    "favorite": ("post.favorite", "post.favorited", urls.API_COLLECT),
    "follow": ("post.follow", "post.following", urls.API_FOLLOW),
}
# 找到按钮之后再看这么久：页面有时先画出未点的样子，再改成已点的样子。
SETTLE_S = 0.8
# 点下去之后最多等这么久，看按钮有没有变成「已…」。
TOGGLE_CONFIRM_S = 6.0
TOGGLE_UNCONFIRMED = "点了之后页面没有变化，请到小红书上核对有没有点上"
# 评论、回复点发送之后最多等这么久的确认。
COMMENT_CONFIRM_S = 8.0
COMMENT_UNCONFIRMED = "发送后页面没有出现刚发的内容，请到小红书上核对有没有发出去"
# 浏览：一个话题连着看几屏；没有动作要做的时候，有这么大的概率点开一条看看。
SCREENS_PER_VISIT = 3
PEEK_CHANCE = 0.35


async def _press(ctx: AdapterContext, hub: ResponseHub, button_key: str, on_key: str, api: str) -> SendResult:
    """点一个「点赞 / 收藏 / 关注」按钮，并确认它变成了「已…」。

    点一下是打开、再点一下是取消，所以已经是「已…」的时候不点，直接算成功。
    """
    found = await wait_either(ctx, (on_key, button_key), cap(ctx), broken=button_key)
    if found == button_key:
        await asyncio.sleep(min(SETTLE_S, max(0.0, ctx.remaining() - 1)))
        if await any_visible(ctx, on_key):
            found = on_key
    if found == on_key:
        ctx.log.info("%s 已经是打开的状态，不再点", button_key)
        return SendResult(state="sent")
    button = await find_first(ctx, button_key, timeout=cap(ctx, 3))
    mark = len(hub.records)
    await guard(ctx)
    ctx.raise_if_cancelled()
    ctx.mark_submitted()
    await ctx.human.click(button)
    return await _confirm_toggle(ctx, hub, on_key, api, mark)


async def _confirm_toggle(ctx: AdapterContext, hub: ResponseHub, on_key: str, api: str, mark: int) -> SendResult:
    """按钮变成「已…」算成功；页面自己的请求或页面提示明确失败算失败；都没有是 uncertain。

    请求成功了但按钮一直没变：页面自己的请求返回成功也是正向确认（契约第 7 节），记成功并写日志。
    """
    deadline = time.monotonic() + min(TOGGLE_CONFIRM_S, max(0.8, ctx.remaining()))
    accepted = False
    while time.monotonic() < deadline:
        if await any_visible(ctx, on_key):
            return SendResult(state="sent")
        for rec in list(hub.records)[mark:]:
            if is_api(rec, api):
                response_ok(rec)
                accepted = True
        failure = await page_failure(ctx)
        if failure is not None:
            raise failure
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        await asyncio.sleep(0.12)
    if accepted:
        ctx.log.info("页面自己的请求已经返回成功，但 %s 没有出现", on_key)
        return SendResult(state="sent")
    return SendResult(state="uncertain", error_code="timeout", error=TOGGLE_UNCONFIRMED)


async def toggle(ctx: AdapterContext, item: Item, action: str) -> SendResult:
    """点赞或收藏一条笔记。每次都重新打开笔记页。"""
    hub = ResponseHub(ctx.page)
    try:
        await open_note(ctx, item)
        return await _press(ctx, hub, *TOGGLES[action])
    finally:
        hub.detach()


async def follow(ctx: AdapterContext, user: UserRef, item: Item | None) -> SendResult:
    """关注一个人。带着他的笔记来的就在笔记页上关注作者，否则去他的主页。"""
    hub = ResponseHub(ctx.page)
    try:
        on_note = item is not None and bool(item.url or item.platform_item_id)
        if on_note and (not user.platform_uid or item.author_uid == user.platform_uid):
            await open_note(ctx, item)
            return await _press(ctx, hub, *TOGGLES["follow"])
        if not user.platform_uid:
            raise AdapterError("internal", "关注任务的数据不完整：不知道要关注谁")
        await open_page(ctx, urls.profile(user.platform_uid, str(user.extra.get("xsec_token") or "")))
        await wait_either(ctx, ("user.name", "user.follow", "user.following"), cap(ctx, 10), broken="user.follow")
        return await _press(ctx, hub, "user.follow", "user.following", urls.API_FOLLOW)
    finally:
        hub.detach()


async def _count_mine(ctx: AdapterContext, text: str) -> int:
    """评论区里内容包含 text 的评论有几条。按候选链取第一个在页面上有元素的写法。"""
    for selector in ctx.selectors.candidates("comment.mine"):
        try:
            nodes = ctx.page.locator(selector)
            if await nodes.count() == 0:
                continue
            return await nodes.filter(has_text=text).count()
        except Exception:
            continue
    return 0


async def _attach_images(ctx: AdapterContext, images: list[FileRef] | tuple, *, prefix: str) -> None:
    """在评论/回复框里先选附图，等预览出现才算传上去。任何一步不成就整条失败，不只发文字。"""
    from mkrunner.adapters.base import UPLOAD_FAILED, SelectorBroken, wait_image_preview
    from mkrunner.adapters.xhs.publish import _choose_files

    paths = [str(ref.path or "") for ref in images]
    if not paths:
        return
    for path in paths:
        if not path:
            raise AdapterError("internal", f"{UPLOAD_FAILED}：素材还没有下载到本机，这条没发")
    ctx.note("在评论框里上传图片")
    opener = await first_visible(ctx, f"{prefix}.image")
    if opener is None and prefix == "reply":
        opener = await first_visible(ctx, "comment.image")
    if opener is not None:
        await ctx.human.click(opener)
    keys = (f"{prefix}.image_input",) if prefix == "comment" else (f"{prefix}.image_input", "comment.image_input")
    for index, key in enumerate(keys):
        try:
            await _choose_files(ctx, key, paths)
            break
        except SelectorBroken as exc:
            if index == len(keys) - 1:
                raise SelectorBroken(key, f"{UPLOAD_FAILED}：评论框里找不到上传图片的按钮，这条没发") from exc
    previews = (f"{prefix}.image_preview",) if prefix == "comment" else (f"{prefix}.image_preview", "comment.image_preview")
    await wait_image_preview(ctx, previews)
    ctx.note("图片已经传上去")


async def _send(
    ctx: AdapterContext,
    hub: ResponseHub,
    prefix: str,
    text: str,
    *,
    images: list[FileRef] | None = None,
) -> SendResult:
    """在已经打开的输入框里写好 text（可先附图），点发送，确认。prefix 是 comment 或 reply。"""
    body = text.strip()
    has_images = bool(images)
    if not body and not has_images:
        raise AdapterError("internal", "要发送的内容是空的")
    await _attach_images(ctx, images or (), prefix=prefix)
    field = await find_first(ctx, f"{prefix}.input", timeout=cap(ctx))
    if body:
        await type_at_end(ctx, field, body)
    submit = await find_first(ctx, f"{prefix}.submit", timeout=cap(ctx))
    await wait_enabled(ctx, submit, f"{prefix}.submit")
    before = await _count_mine(ctx, body) if body else 0
    mark = len(hub.records)
    await guard(ctx)
    ctx.raise_if_cancelled()
    ctx.mark_submitted()
    await ctx.human.click(submit)
    return await _confirm_comment(ctx, hub, body, before, mark)


async def _confirm_comment(ctx: AdapterContext, hub: ResponseHub, text: str, before: int, mark: int) -> SendResult:
    """页面自己的发评论请求返回成功，或者评论区里多出一条这个内容，算发出；明确失败抛出去；都没有是 uncertain。"""
    def posted() -> SendResult | None:
        for rec in list(hub.records)[mark:]:
            if is_api(rec, urls.API_COMMENT_POST):
                response_ok(rec)
                return SendResult(state="sent", platform_ref=parse.posted_comment_id(rec.get("data")) or None)
        return None

    deadline = time.monotonic() + min(COMMENT_CONFIRM_S, max(0.8, ctx.remaining()))
    while time.monotonic() < deadline:
        found = posted()
        if found is not None:
            return found
        if await _count_mine(ctx, text) > before:
            # 页面上已经出现了；响应往往紧跟着到，稍等一下好拿到评论编号。
            grace = time.monotonic() + 1.0
            while time.monotonic() < grace:
                await asyncio.sleep(0.1)
                found = posted()
                if found is not None:
                    return found
            return SendResult(state="sent")
        failure = await page_failure(ctx)
        if failure is not None:
            raise failure
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        await asyncio.sleep(0.12)
    return SendResult(state="uncertain", error_code="timeout", error=COMMENT_UNCONFIRMED)


async def _comment_here(
    ctx: AdapterContext,
    hub: ResponseHub,
    text: str,
    *,
    images: list[FileRef] | None = None,
) -> SendResult:
    """在已经打开的笔记页上发一条评论：先点「说点什么」把输入框展开。"""
    opener = await first_visible(ctx, "comment.open")
    if opener is not None:
        await ctx.human.click(opener)
    return await _send(ctx, hub, "comment", text, images=images)


async def comment(ctx: AdapterContext, item: Item, text: str, images: list[FileRef] | None = None) -> SendResult:
    hub = ResponseHub(ctx.page)
    try:
        await open_note(ctx, item)
        return await _comment_here(ctx, hub, text, images=images)
    finally:
        hub.detach()


async def _find_comment(ctx: AdapterContext, hub: ResponseHub, comment_id: str) -> Any:
    """在评论区里找到这条评论：先看已经画出来的，再展开楼中楼，再往下滚让页面加载下一页。"""
    rounds = 0
    while True:
        for selector in fill_template(ctx, "comments.by_id", comment_id):
            node = ctx.page.locator(selector).first
            if await node.count() > 0:
                return node
        expand = await first_visible(ctx, "comments.expand")
        if expand is not None and rounds < COMMENT_PAGES:
            await ctx.human.click(expand)
            await ctx.human.pause(0.5, 1.0)
            rounds += 1
            continue
        if rounds >= COMMENT_PAGES or await any_visible(ctx, "comments.end"):
            break
        rounds += 1
        if await next_page(ctx, hub, urls.API_COMMENTS, "comments.list") is None:
            break
    raise TargetGone("找不到要回复的评论，可能已经被删除")


async def reply_comment(
    ctx: AdapterContext,
    item: Item,
    target: Comment,
    text: str,
    images: list[FileRef] | None = None,
) -> SendResult:
    if not target.platform_comment_id:
        raise AdapterError("internal", "回复任务的数据不完整：没有评论编号")
    hub = ResponseHub(ctx.page)
    try:
        await open_note(ctx, item)
        if await first_comments(ctx, hub) is None:
            raise TargetGone("这条笔记下面没有评论了")
        root = await _find_comment(ctx, hub, target.platform_comment_id)
        opener = await within(ctx, root, "comment.reply")
        await ctx.human.click(opener)
        return await _send(ctx, hub, "reply", text, images=images)
    finally:
        hub.detach()


async def browse(ctx: AdapterContext, topics: list[str], minutes: int, budget: dict, judge: Any) -> BrowseResult:
    """按话题刷笔记：有话题就看话题的搜索结果，没有就看首页推荐。一屏一屏地看，每屏交给控制面判断，照着做。

    话题轮着看，每个话题连着看几屏；动作做完人已经在笔记页上，下一轮重新打开列表。
    途中出现验证码、登录失效、「操作频繁」就立刻停下，已经做的照常上报（BrowseRun 管账）。
    """
    run = BrowseRun(ctx, topics, minutes, budget, judge)
    lanes = run.topics or [""]
    turn = 0
    while not run.expired():
        topic = lanes[turn % len(lanes)]
        turn += 1
        await _browse_lane(ctx, run, topic)
    return run.finish()


async def _browse_lane(ctx: AdapterContext, run: BrowseRun, topic: str) -> None:
    fragment = urls.API_SEARCH if topic else urls.API_HOMEFEED
    hub = ResponseHub(ctx.page)
    try:
        await open_page(ctx, urls.search(topic) if topic else urls.home())
        rec = await wait_api(ctx, hub, fragment)
        seen: set[str] = set()
        for _ in range(SCREENS_PER_VISIT):
            if run.expired():
                return
            items = [item for item in parse.note_items(rec.get("data")) if item.platform_item_id not in seen]
            if not items:
                await run.dwell(1, 2)
                return
            seen.update(item.platform_item_id for item in items)
            await find_first(ctx, "feed.item", timeout=cap(ctx))
            run.seen(len(items))
            await ctx.human.scroll(random.randint(500, 900))
            await run.dwell()
            plans = await run.ask([parse.card(item) for item in items])
            if plans:
                for plan in plans:
                    if run.expired():
                        break
                    await _browse_act(ctx, run, items[plan["index"]], plan)
                return
            if random.random() < PEEK_CHANCE:
                await _peek(ctx, run, random.choice(items))
                return
            if not parse.has_more(rec.get("data")):
                return
            following = await next_page(ctx, hub, fragment, None)
            if following is None:
                return
            rec = following
    finally:
        hub.detach()


async def _peek(ctx: AdapterContext, run: BrowseRun, item: Item) -> None:
    """点开一条看一会儿，不做任何动作。"""
    try:
        await open_note(ctx, item)
    except TargetGone:
        return
    await ctx.human.scroll(random.randint(300, 700))
    await run.dwell(3, 8)


async def _browse_act(ctx: AdapterContext, run: BrowseRun, item: Item, plan: dict) -> None:
    """浏览中对一条笔记做一个动作：打开笔记，看一会儿，再动手。记账、截图、出错后停不停交给 run.act。"""
    action = plan["action"]
    if action == "follow":
        target = BrowseTarget(kind="user", author=item.author_name, url=urls.profile(item.author_uid) if item.author_uid else "")
    else:
        target = BrowseTarget(kind="post", title=item.title, author=item.author_name, url=note_url(item))

    async def do() -> SendResult:
        hub = ResponseHub(ctx.page)
        try:
            await open_note(ctx, item)
            await run.dwell(2, 4)
            if action == "comment":
                return await _comment_here(ctx, hub, plan["text"])
            return await _press(ctx, hub, *TOGGLES[action])
        finally:
            hub.detach()

    await run.act(action, target, plan["reason"], do, text=plan["text"])
