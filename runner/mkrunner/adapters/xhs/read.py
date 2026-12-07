"""小红书网页版上的读操作：搜索笔记、看一条笔记下的评论、读通知页里别人对我的笔记的新评论。

数据都来自页面自己发出的请求的响应（ResponseHub），翻页靠像人一样滚动让页面自己去要下一页。
流程参考 xiaohongshu-mcp（Apache-2.0）search.go、feed_detail.go、notification.go 的操作顺序，用 Python 重写，
没有搬它读页面内部状态（__INITIAL_STATE__）的做法。没有用真实账号校准过。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from mkrunner.adapters.base import (
    AdapterContext,
    AdapterError,
    ResponseHub,
    TargetGone,
    any_visible,
    find_first,
    first_visible,
    page_cap,
    quick_text,
)
from mkrunner.adapters.xhs import parse, urls
from mkrunner.adapters.xhs.common import cap, open_page, page_failure, wait_api, wait_either
from mkrunner.reltime import parse_iso
from mkrunner.types import Comment, Item, Thread

# 搜索结果、评论、通知最多再往下翻几页；要的条数多时按 page_cap 放宽。
SEARCH_PAGES = 4
COMMENT_PAGES = 8
INBOX_PAGES = 3
# 一页大约几条，用来按要的条数估翻几页。
SEARCH_PER_PAGE = 20
COMMENTS_PER_PAGE = 10
# 滚动之后等页面要下一页一共最多这么久，分几次滚，等不到就当到底了。
NEXT_PAGE_S = 9.0
SCROLL_TRIES = 3


def note_url(item: Item) -> str:
    if item.url:
        return item.url
    if not item.platform_item_id:
        raise AdapterError("internal", "任务数据不完整：没有笔记地址也没有笔记编号")
    return urls.note(item.platform_item_id, str(item.extra.get("xsec_token") or ""))


async def open_note(ctx: AdapterContext, item: Item) -> None:
    """打开笔记页，确认它还在（被删、私密、违规的笔记页面上有专门的提示）。"""
    await open_page(ctx, note_url(item))
    found = await wait_either(ctx, ("post.missing", "post.like", "post.title"), cap(ctx, 10), broken="post.like")
    if found == "post.missing":
        tip = await first_visible(ctx, "post.missing")
        text = await quick_text(tip) if tip is not None else ""
        raise TargetGone(text or "笔记不存在或已删除")


async def _scroll_more(ctx: AdapterContext, area_key: str | None, pixels: int = 1200) -> None:
    """往下滚一段，让页面自己去加载下一页。area_key 给了就先把鼠标挪到那块区域上（评论区在笔记页里是单独滚动的）。"""
    if area_key:
        area = await first_visible(ctx, area_key)
        if area is not None:
            try:
                await area.hover(timeout=2000)
            except Exception as exc:
                ctx.log.info("鼠标没能挪到 %s 上: %s", area_key, exc.__class__.__name__)
    await ctx.human.scroll(pixels)
    await ctx.human.pause(0.4, 1.0)


async def next_page(ctx: AdapterContext, hub: ResponseHub, fragment: str, area_key: str | None) -> dict | None:
    """往下滚，等页面要回下一页；一次没滚到底就再滚，最多 SCROLL_TRIES 次。等不到返回 None（到底了或者页面没有再加载）。"""
    mark = len(hub.records)
    for _ in range(SCROLL_TRIES):
        await _scroll_more(ctx, area_key)
        try:
            return await wait_api(ctx, hub, fragment, after=mark, timeout=NEXT_PAGE_S / SCROLL_TRIES)
        except AdapterError as exc:
            if exc.code != "timeout":
                raise
    return None


async def _sort_latest(ctx: AdapterContext, hub: ResponseHub) -> dict | None:
    """搜索结果按最新排：把鼠标移到「筛选」上，点「最新」，等页面重新要第一页。做不到返回 None，沿用综合排序。"""
    try:
        trigger = await find_first(ctx, "search.filter", timeout=cap(ctx, 5))
        await trigger.hover(timeout=3000)
        option = await find_first(ctx, "search.latest", timeout=cap(ctx, 4))
        mark = len(hub.records)
        await ctx.human.click(option)
        return await wait_api(ctx, hub, urls.API_SEARCH, after=mark, timeout=10)
    except AdapterError as exc:
        if exc.code not in ("selector_broken", "timeout"):
            raise
        ctx.log.warning("没能切到按最新排序，沿用综合排序: %s", exc.message)
        return None
    except Exception as exc:
        ctx.log.warning("没能切到按最新排序，沿用综合排序: %s", exc.__class__.__name__)
        return None


async def search(ctx: AdapterContext, keyword: str, limit: int, sort: str) -> list[Item]:
    want = max(1, int(limit or 10))
    hub = ResponseHub(ctx.page)
    try:
        await open_page(ctx, urls.search(keyword))
        rec = await wait_api(ctx, hub, urls.API_SEARCH)
        if sort == "latest":
            rec = await _sort_latest(ctx, hub) or rec
        found: list[Item] = []
        seen: set[str] = set()
        pages = 0
        max_pages = page_cap(want, SEARCH_PER_PAGE, SEARCH_PAGES)
        while True:
            for item in parse.note_items(rec.get("data")):
                if item.platform_item_id not in seen:
                    seen.add(item.platform_item_id)
                    found.append(item)
            if len(found) >= want or not parse.has_more(rec.get("data")) or pages >= max_pages or ctx.reading_out_of_time():
                break
            pages += 1
            following = await next_page(ctx, hub, urls.API_SEARCH, None)
            if following is None:
                break
            rec = following
        if found:
            # 页面确实把结果画出来了，说明拿到的是这个页面自己的数据。
            await find_first(ctx, "search.item", timeout=cap(ctx))
        return found[:want]
    finally:
        hub.detach()


async def user_posts(ctx: AdapterContext, url: str, limit: int) -> list[Item]:
    """打开对标账号的主页（短链会被页面自己跳转过去），读主页自己要回的作品列表，不够再往下滚。"""
    want = max(1, int(limit or 10))
    hub = ResponseHub(ctx.page)
    try:
        await open_page(ctx, url)
        rec = await wait_api(ctx, hub, urls.API_USER_POSTED)
        found: list[Item] = []
        seen: set[str] = set()
        pages = 0
        max_pages = page_cap(want, SEARCH_PER_PAGE, SEARCH_PAGES)
        while True:
            for item in parse.note_items(rec.get("data")):
                if item.platform_item_id not in seen:
                    seen.add(item.platform_item_id)
                    found.append(item)
            if len(found) >= want or not parse.has_more(rec.get("data")) or pages >= max_pages or ctx.reading_out_of_time():
                break
            pages += 1
            following = await next_page(ctx, hub, urls.API_USER_POSTED, None)
            if following is None:
                break
            rec = following
        return found[:want]
    finally:
        hub.detach()


def _too_old(comment: Comment, max_age_days: int) -> bool:
    if not max_age_days or not comment.created_at:
        return False
    try:
        moment = parse_iso(comment.created_at)
    except ValueError:
        return False
    return moment < datetime.now(timezone.utc) - timedelta(days=int(max_age_days))


async def first_comments(ctx: AdapterContext, hub: ResponseHub) -> dict | None:
    """等笔记页自己要回第一页评论。评论区写着「还没有评论」时返回 None。"""
    try:
        return await wait_api(ctx, hub, urls.API_COMMENTS, timeout=12)
    except AdapterError as exc:
        if exc.code == "timeout" and await any_visible(ctx, "comments.empty"):
            return None
        raise


async def fetch_comments(ctx: AdapterContext, item: Item, limit: int, max_age_days: int) -> list[Comment]:
    want = max(0, int(limit or 0))
    hub = ResponseHub(ctx.page)
    try:
        await open_note(ctx, item)
        if want == 0:
            return []
        rec = await first_comments(ctx, hub)
        if rec is None:
            return []
        await find_first(ctx, "comments.list", timeout=cap(ctx))
        collected: list[Comment] = []
        seen: set[str] = set()
        pages = 0
        max_pages = page_cap(want, COMMENTS_PER_PAGE, COMMENT_PAGES)
        while True:
            for comment in parse.comments(rec.get("data")):
                if comment.platform_comment_id in seen or _too_old(comment, max_age_days):
                    continue
                seen.add(comment.platform_comment_id)
                collected.append(comment)
            if len(collected) >= want or not parse.has_more(rec.get("data")) or pages >= max_pages:
                break
            if ctx.reading_out_of_time():
                ctx.log.info("快到任务时限，读到 %d 条评论先交回去", len(collected))
                break
            if await any_visible(ctx, "comments.end"):
                break
            # 翻页多了容易被拦：验证码、频繁、登录框一出现就停，不再往下翻
            failure = await page_failure(ctx)
            if failure is not None and failure.code != "rejected":
                raise failure
            pages += 1
            following = await next_page(ctx, hub, urls.API_COMMENTS, "comments.list")
            if following is None:
                break
            rec = following
        return collected[:want]
    finally:
        hub.detach()


def _since_filter(threads: list[Thread], since: datetime) -> list[Thread]:
    kept = []
    for thread in threads:
        stamp = thread.messages[0].sent_at if thread.messages else None
        if stamp:
            try:
                if parse_iso(stamp) < since:
                    continue
            except ValueError:
                pass
        kept.append(thread)
    return kept


async def sync_inbox(ctx: AdapterContext, since: datetime, kinds: list[str]) -> list[Thread]:
    """读通知页「评论和@」里别人在我的笔记下的评论和对我的评论的回复。小红书不做私信，dm 一律没有。"""
    if "comment" not in (kinds or ["comment"]):
        return []
    hub = ResponseHub(ctx.page)
    try:
        await open_page(ctx, urls.notifications())
        tab = await first_visible(ctx, "inbox.tab_comment")
        mark = 0
        if tab is not None and not await any_visible(ctx, "inbox.tab_comment_active"):
            mark = len(hub.records)
            await ctx.human.click(tab)
        rec = await wait_api(ctx, hub, urls.API_MENTIONS, after=mark)
        threads: list[Thread] = []
        seen: set[str] = set()
        pages = 0
        while True:
            batch = parse.mention_threads(rec.get("data"))
            for thread in batch:
                if thread.platform_thread_id not in seen:
                    seen.add(thread.platform_thread_id)
                    threads.append(thread)
            kept = _since_filter(batch, since)
            # 这一页里已经有早于 since 的了，再往下翻都是更早的。
            if len(kept) < len(batch) or not parse.has_more(rec.get("data")) or pages >= INBOX_PAGES:
                break
            pages += 1
            following = await next_page(ctx, hub, urls.API_MENTIONS, None)
            if following is None:
                break
            rec = following
        return _since_filter(threads, since)
    finally:
        hub.detach()
