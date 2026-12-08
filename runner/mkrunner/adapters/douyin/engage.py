"""抖音网页版（浏览面）上的读写动作：搜索、读评论、评论、回复、点赞、收藏、关注、浏览。

流程参考 dsh_douyin_tools（https://github.com/kdcadmin/dsh_douyin_tools，提交 5c3a644d3586d81e9473b14ad76b7776d7137b93，
MIT License，Copyright (c) 2026 TiAmoSS）vendor/douyin-mcp/mcp_server.py 里 _search_core、_comments_core、_like_core、
_comment_core、_feed_core 的页面操作顺序（打开哪个页面、先看哪个状态、点哪里、听页面自己的哪个响应），按我们的
基类和写任务规则重写，有修改。没有搬它在页面里自己 fetch 接口的部分（_fetch_comments_api、_fetch_reply_children、
_publish_reply_api、_note_reply_via_api、douyin_my_posts 里的 fetch），也没有搬任何签名相关的东西：
评论和回复只走页面上的输入框和发送按钮，只读页面自己发出的响应。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from mkrunner.adapters.base import (
    AdapterContext,
    AdapterError,
    BrowserCrashed,
    BrowseRun,
    ResponseHub,
    SelectorBroken,
    UPLOAD_FAILED,
    TargetGone,
    any_visible,
    ensure_safe,
    find_first,
    ai_locator,
    first_visible,
    locator_group,
    page_cap,
    page_closed,
    quick_text,
    safe_text,
    wait_image_preview,
)
from mkrunner.adapters.douyin import parse, urls
from mkrunner.adaptive import semantic_locator
from mkrunner.adapters.douyin.common import (
    UNCONFIRMED,
    cap,
    click,
    failure_from,
    open_web,
    page_failure,
    wait_any,
    wait_out_verify,
)
from mkrunner.reltime import parse_iso
from mkrunner.types import BrowseResult, BrowseTarget, Comment, FileRef, Item, SendResult, UserRef

# 点赞、收藏、关注点下去之后最多等这么久，看按钮有没有变成「已…」。
TOGGLE_CONFIRM_S = 8.0
TOGGLE_UNCONFIRMED = "点了之后页面没有变化，" + UNCONFIRMED
# 评论、回复发出去之后最多等这么久的确认。
COMMENT_CONFIRM_S = 10.0
# 读评论最多往下翻几次（要的条数多时按 page_cap 放宽）；找要回复的那条评论最多翻几次。
COMMENT_PAGES = 10
FIND_SCROLLS = 8
# 搜索、主页作品最多翻几次（同样按要的条数放宽）；一页大约几条。
LIST_PAGES = 4
LIST_PER_PAGE = 10
COMMENTS_PER_PAGE = 10
# 浏览时在一个话题里连着看几屏再换下一个话题。
SCREENS_PER_VISIT = 3
# 点赞、收藏、关注：按钮键、「已…」状态键、页面自己发出的提交请求、作品详情里表示「已经做过」的字段。
# 这些「已…」状态挂在播放器里的按钮上：真实的作品页上它们不可见（宽高是 0），只带 data-e2e-state，
# 所以这几个键只看元素在不在，不看它显不显示（2026-12-04 在真实页面上核对过结构）。
ATTACHED_STATES = frozenset({"post.liked", "post.favorited"})
POST_TOGGLES = {
    "like": ("post.like", "post.liked", parse.API_DIGG, "user_digged"),
    "favorite": ("post.favorite", "post.favorited", parse.API_COLLECT, "collect_stat"),
    "follow": ("post.follow", "post.following", parse.API_FOLLOW, "follow_status"),
}


TOGGLE_NOTES = {"post.like": "点赞", "post.favorite": "收藏", "post.follow": "关注作者", "user.follow": "关注"}


def item_url(item: Item) -> str:
    if item.url:
        return item.url
    if not item.platform_item_id:
        raise AdapterError("internal", "任务的数据不完整：不知道是哪条作品")
    kind = "note" if item.extra.get("kind") == "note" else "video"
    return urls.item_page(item.platform_item_id, kind)


def _scan(hub: ResponseHub, mark: int, parts: tuple[str, ...], method: str | None = None) -> tuple[list[dict], int]:
    """从第 mark 条往后，地址命中 parts 的响应，以及下一次该从第几条接着看。"""
    found = []
    nxt = mark
    for index, rec in enumerate(list(hub.records[mark:]), start=mark):
        if method and rec.get("method") != method:
            continue
        if parse.matches(rec.get("url"), parts):
            found.append(rec)
            nxt = index + 1
    return found, nxt


def _after(hub: ResponseHub, mark: int, parts: tuple[str, ...], method: str | None = None) -> list[dict]:
    return _scan(hub, mark, parts, method)[0]


async def _wait_after(
    ctx: AdapterContext,
    hub: ResponseHub,
    mark: int,
    parts: tuple[str, ...],
    seconds: float,
) -> tuple[list[dict], int]:
    """等页面自己发出的某类响应，返回 (响应, 下一次从第几条接着看)。

    等的时候盯着拦截：验证码、登录弹窗、频繁提示一出现就停。到时限返回空列表。
    """
    deadline = time.monotonic() + cap(ctx, seconds)
    while True:
        found, nxt = _scan(hub, mark, parts)
        if found:
            return found, nxt
        failure = await page_failure(ctx)
        if failure is not None:
            if not await wait_out_verify(ctx, failure):
                raise failure
            # 验证做完了：被拦下的那次请求不会自己补发，重新加载这一页，接着等它的数据
            ctx.note("验证完了，重新加载这一页")
            try:
                await ctx.page.reload(wait_until="domcontentloaded")
            except Exception:
                pass
            deadline = time.monotonic() + cap(ctx, seconds)
            continue
        if page_closed(ctx.page):
            raise BrowserCrashed("浏览器已关闭")
        if time.monotonic() >= deadline:
            return [], mark
        ctx.raise_if_cancelled()
        await asyncio.sleep(0.1)


def _normalize(text: str) -> str:
    """比对评论文字时只看汉字、字母和数字，去掉表情码和空白。"""
    value = re.sub(r"\[[^\]]{1,8}\]", "", str(text or ""))
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", value)


async def first_within(ctx: AdapterContext, root: Any, key: str) -> Any:
    """在某个元素里面按配置候选或页面语义找第一个看得见的元素。"""
    for index, selector in enumerate(ctx.selectors.candidates(key)):
        try:
            locator = root.locator(selector).first
            if await locator.is_visible():
                ctx.hits[key] = index
                return locator
        except Exception:
            continue
    found = await semantic_locator(root, key)
    if found is not None:
        if ctx.hits.get(key) != -1:
            ctx.hits[key] = -1
            ctx.log.info("选择器 %s 的配置候选未命中，改用局部页面语义识别", key)
        return found
    found = await ai_locator(ctx, key, root)
    if found is not None:
        if ctx.hits.get(key) != -2:
            ctx.hits[key] = -2
            ctx.log.info("选择器 %s 的局部页面语义未命中，改用 AI 解析", key)
        return found
    return None


async def is_on(ctx: AdapterContext, key: str) -> bool:
    """「已赞 / 已收藏 / 已关注」这类状态现在是不是打开的。看得见算；ATTACHED_STATES 里的键元素在就算。"""
    if await any_visible(ctx, key):
        return True
    if key not in ATTACHED_STATES:
        return False
    for selector in ctx.selectors.candidates(key):
        try:
            if await ctx.page.locator(selector).count() > 0:
                return True
        except Exception:
            continue
    return False


async def _shown_text(node: Any) -> str:
    """元素上显示出来的文字，去掉里面输入框、编辑框的内容。只读页面，不改页面。"""
    try:
        return str(
            await node.evaluate(
                "el => { const c = el.cloneNode(true);"
                " c.querySelectorAll('[contenteditable],textarea,input').forEach(n => n.remove());"
                " return c.innerText || c.textContent || ''; }"
            )
            or ""
        )
    except Exception:
        return await safe_text(node)


def _too_old(comment: Comment, max_age_days: int) -> bool:
    if not max_age_days or not comment.created_at:
        return False
    try:
        moment = parse_iso(comment.created_at)
    except ValueError:
        return False
    return moment < datetime.now(timezone.utc) - timedelta(days=int(max_age_days))


class Engage:
    """浏览面的全部动作。适配器把对应的方法转给这里。"""

    async def open_item(self, ctx: AdapterContext, item: Item) -> None:
        """打开作品页。哪怕已经停在这一页也重新打开：留在页面上的旧提示会被当成这一次的结果。

        等作品内容或「不存在」的提示出现（内容是页面自己异步加载的），再看有没有验证码之类的拦截。
        """
        ctx.note("打开作品页" + (f"《{item.title[:24]}》" if item.title else ""))
        await open_web(ctx, item_url(item))
        shown = await wait_any(ctx, ("post.missing", "post.like", "post.title", "post.comment_open"), 10.0)
        if shown == "post.missing":
            raise TargetGone("作品不存在或已删除")
        failure = await page_failure(ctx)
        if failure is not None and not await wait_out_verify(ctx, failure):
            raise failure

    async def open_comments(self, ctx: AdapterContext) -> Any:
        """评论区没展开时展开它，返回评论列表。

        图文作品页右侧默认是「相关推荐」，评论在「评论(数字)」标签里，要先点标签；
        视频页点评论图标。两样都没有就点评论图标兜底。
        """
        listing = await first_visible(ctx, "comments.list")
        if listing is not None:
            return listing
        opener = await first_visible(ctx, "post.comment_tab") or await first_visible(ctx, "post.comment_open")
        if opener is not None:
            await click(ctx, opener)
        return await find_first(ctx, "comments.list", timeout=cap(ctx))

    # ---- 搜索 ----

    async def search(self, ctx: AdapterContext, keyword: str, limit: int, sort: str) -> list[Item]:
        if not str(keyword or "").strip():
            raise AdapterError("internal", "搜索任务的数据不完整：没有关键词")
        cap_n = max(1, int(limit or 10))
        hub = ResponseHub(ctx.page)
        try:
            ctx.note(f"搜索关键词「{keyword.strip()[:20]}」")
            await open_web(ctx, urls.search_page(keyword.strip(), sort or "general"))
            found: list[Item] = []
            seen: set[str] = set()
            mark = 0
            for _ in range(page_cap(cap_n, LIST_PER_PAGE, LIST_PAGES)):
                records, mark = await _wait_after(ctx, hub, mark, parse.API_SEARCH, 12.0)
                if not records:
                    break
                more = False
                for rec in records:
                    code, message = parse.status_of(rec.get("data"))
                    if code != 0:
                        raise failure_from(message or "搜索被平台拒绝", status=int(rec.get("status") or 0))
                    more = more or bool((rec.get("data") or {}).get("has_more"))
                    for item in parse.search_items(rec.get("data")):
                        if item.platform_item_id not in seen:
                            seen.add(item.platform_item_id)
                            found.append(item)
                if len(found) >= cap_n or not more or ctx.reading_out_of_time():
                    break
                await ctx.human.scroll(1600)
            if not found and not hub.records:
                return await self._search_dom(ctx, cap_n)
            return found[:cap_n]
        finally:
            hub.detach()

    async def user_posts(self, ctx: AdapterContext, url: str, limit: int) -> list[Item]:
        """打开对标账号的主页（短链会被页面自己跳转过去），读主页自己要回的作品列表，不够再往下滚。"""
        cap_n = max(1, int(limit or 10))
        hub = ResponseHub(ctx.page)
        try:
            ctx.note("进入对方主页，看最近的作品")
            await open_web(ctx, url)
            shown = await wait_any(ctx, ("user.missing", "user.self_name", "user.post_item"), 10.0)
            if shown == "user.missing":
                raise TargetGone("这个用户不存在或已注销")
            found: list[Item] = []
            seen: set[str] = set()
            mark = 0
            for _ in range(page_cap(cap_n, LIST_PER_PAGE, LIST_PAGES)):
                # 作品卡片已经在页面上了，就不用为等响应干等太久。
                patience = 5.0 if await any_visible(ctx, "user.post_item") else 12.0
                records, mark = await _wait_after(ctx, hub, mark, parse.API_USER_POSTS, patience)
                if not records:
                    break
                more = False
                for rec in records:
                    code, message = parse.status_of(rec.get("data"))
                    if code != 0:
                        raise failure_from(message or "读主页作品被平台拒绝", status=int(rec.get("status") or 0))
                    more = more or bool((rec.get("data") or {}).get("has_more"))
                    for item in parse.search_items(rec.get("data")):
                        if item.platform_item_id not in seen:
                            seen.add(item.platform_item_id)
                            found.append(item)
                if len(found) >= cap_n or not more or ctx.reading_out_of_time():
                    break
                await ctx.human.scroll(1600)
            if not found:
                # 主页第一屏的作品可能是随页面一起给的，没有单独的响应：从作品卡片上读编号、地址、标题。
                found = await self._posts_dom(ctx, cap_n)
            if not found and not hub.records:
                raise AdapterError("selector_broken", "主页没有加载出作品列表")
            ctx.note(f"主页上看到 {len(found[:cap_n])} 条作品")
            return found[:cap_n]
        finally:
            hub.detach()

    async def _posts_dom(self, ctx: AdapterContext, limit: int) -> list[Item]:
        """从主页的作品卡片上读作品（互动数、发布时间读不到）。主页上没有作品时返回空列表。"""
        cards = await locator_group(ctx, "user.post_item", visible=True)
        if cards is None:
            return []
        author_uid = urls.sec_uid_from(ctx.page.url)
        name = await first_visible(ctx, "user.self_name")
        author_name = (await quick_text(name)).split("\n", 1)[0][:60] if name is not None else ""
        found: list[Item] = []
        seen: set[str] = set()
        for index in range(min(await cards.count(), limit * 3)):
            card = cards.nth(index)
            link = await first_within(ctx, card, "user.post_link")
            href = await link.get_attribute("href") if link is not None else ""
            match = re.search(r"/(video|note)/(\d+)", str(href or ""))
            if not match or match.group(2) in seen:
                continue
            seen.add(match.group(2))
            kind = "note" if match.group(1) == "note" else "video"
            lines = [line.strip() for line in (await quick_text(card)).split("\n") if line.strip()]
            title = max(lines, key=len)[:120] if lines else ""
            found.append(
                Item(
                    platform_item_id=match.group(2),
                    url=urls.item_page(match.group(2), kind),
                    title=title,
                    content="",
                    author_uid=author_uid,
                    author_name=author_name,
                    like_count=0,
                    comment_count=0,
                    published_at=None,
                    extra={"kind": kind, "source": "dom"},
                )
            )
            if len(found) >= limit:
                break
        return found

    async def _search_dom(self, ctx: AdapterContext, limit: int) -> list[Item]:
        """没等到页面自己的搜索响应时，从结果卡片上读编号、地址、标题（互动数读不到，记 0）。"""
        if await any_visible(ctx, "search.empty"):
            return []
        await find_first(ctx, "search.item", timeout=cap(ctx))
        cards = await locator_group(ctx, "search.item", visible=True)
        if cards is None:
            return []
        found: list[Item] = []
        for index in range(min(await cards.count(), limit * 2)):
            card = cards.nth(index)
            link = await first_within(ctx, card, "search.link")
            href = await link.get_attribute("href") if link is not None else ""
            match = re.search(r"/(video|note)/(\d+)", str(href or ""))
            if not match:
                # 2026-12 的搜索结果是一墙卡片，卡片上没有链接，作品编号写在卡片自己的 id 里（waterfall_item_编号）
                card_id = re.match(r"waterfall_item_(\d+)$", str(await card.get_attribute("id") or ""))
                if not card_id:
                    continue
                match = re.match(r"(video)(\d+)", "video" + card_id.group(1))
            kind = "note" if match.group(1) == "note" else "video"
            found.append(
                Item(
                    platform_item_id=match.group(2),
                    url=urls.item_page(match.group(2), kind),
                    title=(await quick_text(card)).split("\n", 1)[0][:120],
                    content="",
                    author_uid="",
                    author_name="",
                    like_count=0,
                    comment_count=0,
                    published_at=None,
                    extra={"kind": kind, "source": "dom"},
                )
            )
            if len(found) >= limit:
                break
        return found

    # ---- 读评论 ----

    async def fetch_comments(self, ctx: AdapterContext, item: Item, limit: int, max_age_days: int) -> list[Comment]:
        cap_n = max(0, int(limit or 0))
        hub = ResponseHub(ctx.page)
        try:
            await self.open_item(ctx, item)
            if cap_n == 0:
                return []
            try:
                listing = await self.open_comments(ctx)
            except SelectorBroken:
                # 评论列表没显示出来，但页面已经自己拉回了评论数据（图文页常见）：照样读数据
                if not _scan(hub, 0, parse.API_COMMENTS)[0]:
                    raise
                listing = None
            ctx.note("读评论区")
            collected: list[Comment] = []
            seen: set[str] = set()
            mark = 0
            # 每次等下一页时 _wait_after 都盯着验证码、登录框、频繁提示，一出现就停
            for page_no in range(page_cap(cap_n, COMMENTS_PER_PAGE, COMMENT_PAGES)):
                records, mark = await _wait_after(ctx, hub, mark, parse.API_COMMENTS, 10.0)
                if not records:
                    if page_no == 0:
                        dom_comments = await self._comments_dom_fallback(ctx, listing, item.platform_item_id, cap_n, max_age_days)
                        if dom_comments:
                            await asyncio.sleep(0.2)
                            ctx.note(f"从页面元素读到 {len(dom_comments[:cap_n])} 条评论")
                            return dom_comments[:cap_n]
                        if not await any_visible(ctx, "comments.empty"):
                            raise AdapterError("timeout", "没有等到页面自己的评论数据")
                    break
                more = False
                for rec in records:
                    comments, has_more = parse.comment_page(rec.get("data"), item.platform_item_id)
                    more = more or has_more
                    for comment in comments:
                        if comment.platform_comment_id in seen or _too_old(comment, max_age_days):
                            continue
                        seen.add(comment.platform_comment_id)
                        collected.append(comment)
                if len(collected) >= cap_n or not more:
                    break
                if ctx.reading_out_of_time():
                    ctx.note(f"快到任务时限，先交回已读到的 {len(collected)} 条评论")
                    break
                await self._more_comments(ctx, listing)
            ctx.note(f"读到 {len(collected[:cap_n])} 条评论")
            return collected[:cap_n]
        finally:
            hub.detach()

    async def _comments_dom_fallback(self, ctx: AdapterContext, listing: Any, aweme_id: str, limit: int, max_age_days: int) -> list[Comment]:
        collected: list[Comment] = []
        seen: set[str] = set()
        stagnant = 0
        for _ in range(page_cap(limit, COMMENTS_PER_PAGE, COMMENT_PAGES)):
            before = len(collected)
            for comment in await self._comments_dom(ctx, aweme_id, limit, max_age_days):
                if comment.platform_comment_id in seen:
                    continue
                seen.add(comment.platform_comment_id)
                collected.append(comment)
                if len(collected) >= limit:
                    return collected[:limit]
            if len(collected) == before:
                stagnant += 1
                if stagnant >= 2 or listing is None:
                    break
            else:
                stagnant = 0
            await self._more_comments(ctx, listing)
            await asyncio.sleep(0.4)
        return collected[:limit]

    async def _comments_dom(self, ctx: AdapterContext, aweme_id: str, limit: int, max_age_days: int) -> list[Comment]:
        """接口响应改版或被拦截时，从已经渲染的评论卡片读出可见内容。"""
        nodes = await locator_group(ctx, "comments.item", visible=True)
        if nodes is None:
            return []
        found: list[Comment] = []
        seen: set[str] = set()
        for index in range(min(await nodes.count(), max(1, limit) * 3)):
            node = nodes.nth(index)
            try:
                data = await node.evaluate(
                    """el => ({
                        text: el.innerText || el.textContent || '',
                        cid: el.getAttribute('data-cid') || el.getAttribute('data-comment-id') || el.id || '',
                        nickname: el.querySelector("a[href*='/user/'], [data-e2e*='nickname'], [class*='user']")?.innerText || ''
                    })"""
                )
            except Exception:
                continue
            raw_text = str((data or {}).get("text") or "").strip()
            if not raw_text:
                continue
            nickname = str((data or {}).get("nickname") or "").strip()
            content = raw_text.replace(nickname, "", 1).strip() if nickname else raw_text
            if not content:
                continue
            cid = str((data or {}).get("cid") or "").strip()
            if not cid:
                cid = "dom-" + hashlib.sha1(f"{aweme_id}|{nickname}|{content}".encode("utf-8")).hexdigest()[:24]
            if cid in seen:
                continue
            seen.add(cid)
            found.append(
                Comment(
                    platform_comment_id=cid,
                    parent_comment_id=None,
                    user=UserRef(platform_uid="", nickname=nickname),
                    content=content[:2000],
                    created_at=None,
                    like_count=0,
                    ip_location=None,
                    extra={"aweme_id": aweme_id, "source": "dom"},
                )
            )
            if len(found) >= limit:
                break
        return [comment for comment in found if not _too_old(comment, max_age_days)]

    async def _more_comments(self, ctx: AdapterContext, listing: Any) -> None:
        """让页面加载下一页评论：评论区里有「加载更多」就点；没有就把最后一条评论滚进视野再往下滚一点。

        真实页面是滚到底自动加载下一页（滚的是页面中间那个容器，不是整个窗口），所以先把最后一条评论滚进来。
        """
        # 只在评论列表范围内找「加载更多」，避免点到相关推荐区的同名按钮
        more = None
        if listing is not None:
            try:
                from mkrunner.adaptive import semantic_locator

                for selector in ctx.selectors.candidates("comments.more"):
                    try:
                        locator = listing.locator(selector).first
                        if await locator.is_visible():
                            more = locator
                            break
                    except Exception:
                        continue
                if more is None:
                    more = await semantic_locator(listing, "comments.more")
            except Exception:
                more = None
        if more is None:
            more = await first_visible(ctx, "comments.more")
        if more is not None:
            await click(ctx, more)
            return
        try:
            last_group = await locator_group(ctx, "comments.item", visible=True)
            if last_group is None:
                raise RuntimeError("comments not found")
            last = last_group.last
            await last.scroll_into_view_if_needed(timeout=2000)
            await last.hover(timeout=2000)
        except Exception:
            try:
                if listing is not None:
                    await listing.hover(timeout=2000)
            except Exception:
                pass
        await ctx.human.scroll(900)

    # ---- 评论、回复 ----

    async def comment(self, ctx: AdapterContext, item: Item, text: str, images: list[FileRef] | None = None) -> SendResult:
        hub = ResponseHub(ctx.page)
        try:
            await self.open_item(ctx, item)
            return await self.comment_here(ctx, hub, text, images=images)
        finally:
            hub.detach()

    async def comment_here(
        self,
        ctx: AdapterContext,
        hub: ResponseHub,
        text: str,
        *,
        images: list[FileRef] | None = None,
    ) -> SendResult:
        """在已经打开的作品页上发一条评论。"""
        await self.open_comments(ctx)
        ctx.note("在评论框里输入评论")
        field = await first_visible(ctx, "comment.input")
        if field is None:
            # 真实页面上评论框平时只是一行占位文字，点一下才会生成可以打字的编辑框。
            box = await first_visible(ctx, "comment.box")
            if box is not None:
                await click(ctx, box)
            field = await find_first(ctx, "comment.input", timeout=cap(ctx))
        await self._attach_images(ctx, images or (), prefix="comment")
        return await self._send(ctx, hub, field, "comment.submit", text, parent=None, has_images=bool(images))

    async def reply_comment(
        self,
        ctx: AdapterContext,
        item: Item,
        comment: Comment,
        text: str,
        images: list[FileRef] | None = None,
    ) -> SendResult:
        hub = ResponseHub(ctx.page)
        try:
            await self.open_item(ctx, item)
            listing = await self.open_comments(ctx)
            root = await self._find_comment(ctx, listing, comment)
            opener = await first_within(ctx, root, "comment.reply")
            if opener is None:
                raise SelectorBroken("comment.reply", "这条评论上找不到「回复」")
            ctx.note("找到这条评论，点开回复框")
            await click(ctx, opener)
            field = await find_first(ctx, "reply.input", timeout=cap(ctx))
            await self._attach_images(ctx, images or (), prefix="reply")
            return await self._send(
                ctx,
                hub,
                field,
                "reply.submit",
                text,
                parent=comment.platform_comment_id or None,
                has_images=bool(images),
            )
        finally:
            hub.detach()

    async def _attach_images(self, ctx: AdapterContext, images: list[FileRef] | tuple, *, prefix: str) -> None:
        """在评论/回复框里先选附图，等预览出现才算传上去。任何一步不成就整条失败，不只发文字。"""
        from mkrunner.adapters.douyin.publish import choose_files

        paths = [str(ref.path or "") for ref in images]
        if not paths:
            return
        for path in paths:
            if not path:
                raise AdapterError("internal", f"{UPLOAD_FAILED}：素材还没有下载到本机，这条没发")
        ctx.note("在评论框里上传图片")
        # 有的版本要点一下图片按钮，才会出现或激活 file input。
        opener = await first_visible(ctx, f"{prefix}.image")
        if opener is None and prefix == "reply":
            opener = await first_visible(ctx, "comment.image")
        if opener is not None:
            await click(ctx, opener)
        keys = (f"{prefix}.image_input",) if prefix == "comment" else (f"{prefix}.image_input", "comment.image_input")
        for index, key in enumerate(keys):
            try:
                await choose_files(ctx, key, paths)
                break
            except SelectorBroken as exc:
                if index == len(keys) - 1:
                    raise SelectorBroken(key, f"{UPLOAD_FAILED}：评论框里找不到上传图片的按钮，这条没发") from exc
        previews = (f"{prefix}.image_preview",) if prefix == "comment" else (f"{prefix}.image_preview", "comment.image_preview")
        await wait_image_preview(ctx, previews)
        ctx.note("图片已经传上去")

    async def _find_comment(self, ctx: AdapterContext, listing: Any, comment: Comment) -> Any:
        """在评论区里按文字和昵称找到要回复的那条（页面上看不到评论编号）。找不到抛 TargetGone。"""
        want = _normalize(comment.content)
        nick = (comment.user.nickname or "").strip()
        if not want:
            raise AdapterError("internal", "回复任务的数据不完整：不知道原评论说了什么")
        head = want[:24]
        for _ in range(FIND_SCROLLS):
            items = await locator_group(ctx, "comments.item", visible=True)
            if items is None:
                await self._more_comments(ctx, listing)
                await asyncio.sleep(0.3)
                continue
            for index in range(await items.count()):
                node = items.nth(index)
                try:
                    if not await node.is_visible():
                        continue
                except Exception:
                    continue
                raw = await quick_text(node)
                if head and head in _normalize(raw) and (not nick or nick in raw):
                    return node
            await self._more_comments(ctx, listing)
            await asyncio.sleep(0.3)
        raise TargetGone("评论区里找不到要回复的这条评论")

    async def _send(
        self,
        ctx: AdapterContext,
        hub: ResponseHub,
        field: Any,
        submit_key: str,
        text: str,
        *,
        parent: str | None,
        has_images: bool = False,
    ) -> SendResult:
        """输入文字并发出去：点发送之前紧挨着 mark_submitted()，之后只认正向确认，不重试。"""
        body = str(text or "").strip()
        if not body and not has_images:
            raise AdapterError("internal", "要发的内容是空的")
        if body:
            await ctx.human.type_text(field, body)
        await ensure_safe(ctx)
        submit = await first_visible(ctx, submit_key)
        # 评论区里原来就有几条同样的话：发出去之后要多出来才算看到了自己发的。
        before = await self._mine_count(ctx, _normalize(body)) if body else 0
        ctx.raise_if_cancelled()
        mark = len(hub.records)
        ctx.note("发送")
        ctx.mark_submitted()
        if submit is not None:
            await click(ctx, submit)
        else:
            # 抖音的评论框按回车就是发送；发送按钮没找到时按回车，和人的做法一样。
            await ctx.page.keyboard.press("Enter")

        async def resend() -> bool:
            """验证做完之后，这句话还停在输入框里：说明没发出去，再点一次发送。看不出来（只发图）就不点，免得发两遍。"""
            want = _normalize(body)
            if not want:
                return False
            try:
                still = want in _normalize(await field.inner_text(timeout=1500))
            except Exception:
                still = False
            if not still:
                return False
            ctx.note("验证完了，评论还在输入框里，再点一次发送")
            again = await first_visible(ctx, submit_key)
            if again is not None:
                await click(ctx, again)
            else:
                await ctx.page.keyboard.press("Enter")
            return True

        return await self._confirm_comment(ctx, hub, mark, body, parent, before, resend=resend)

    async def _confirm_comment(
        self,
        ctx: AdapterContext,
        hub: ResponseHub,
        mark: int,
        text: str,
        parent: str | None,
        before: int,
        resend: Any = None,
    ) -> SendResult:
        """正向确认：页面自己的发评论请求返回成功并带评论编号，或者评论区里多出了自己刚发的这句。

        请求返回失败、页面出现登录弹窗 / 频繁提示：按明确失败处理。
        弹出验证码、短信验证：停下来叫人处理，处理完接着确认；话还在输入框里就再点一次发送（只补一次）。没人处理才报失败。
        到时限都没有：uncertain。
        """
        deadline = time.monotonic() + cap(ctx, COMMENT_CONFIRM_S)
        want = _normalize(text)
        cid = ""
        verified = False
        resent = False
        while True:
            while time.monotonic() < deadline:
                failure = None
                for rec in _after(hub, mark, parse.API_COMMENT_PUBLISH, "POST"):
                    code, message = parse.status_of(rec.get("data"))
                    status = int(rec.get("status") or 0)
                    if code != 0 or status >= 400:
                        failure = failure_from(message or "评论没有发出去", status=status)
                        break
                    cid, replied = parse.published_comment(rec.get("data"))
                    if cid and parent and replied and replied != parent:
                        return SendResult(state="uncertain", platform_ref=cid, error="平台回执里回复的不是这条评论，" + UNCONFIRMED)
                    if cid:
                        return SendResult(state="sent", platform_ref=cid)
                if failure is None and want and await self._mine_count(ctx, want) > before:
                    # 评论区里已经看到了；页面自己的回执往往晚一点到，稍等一下拿评论编号，等不到也算发出。
                    cid = await self._late_cid(hub, mark)
                    return SendResult(state="sent", platform_ref=cid or None)
                if failure is None:
                    failure = await page_failure(ctx)
                if failure is not None:
                    if not await wait_out_verify(ctx, failure):
                        raise failure
                    # 验证做完了：之前那次被拦下的回执不再算，重新等
                    verified = True
                    mark = len(hub.records)
                    deadline = time.monotonic() + cap(ctx, COMMENT_CONFIRM_S)
                    continue
                if page_closed(ctx.page):
                    raise BrowserCrashed("浏览器已关闭")
                await asyncio.sleep(0.15)
            if verified and not resent and resend is not None:
                resent = True
                mark = len(hub.records)
                if await resend():
                    deadline = time.monotonic() + cap(ctx, COMMENT_CONFIRM_S)
                    continue
            return SendResult(state="uncertain", error_code="timeout", error="发出去之后没有得到确认，" + UNCONFIRMED)

    async def _late_cid(self, hub: ResponseHub, mark: int, seconds: float = 1.5) -> str:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            for rec in _after(hub, mark, parse.API_COMMENT_PUBLISH, "POST"):
                if parse.status_of(rec.get("data"))[0] == 0:
                    return parse.published_comment(rec.get("data"))[0]
            await asyncio.sleep(0.1)
        return ""

    async def _mine_count(self, ctx: AdapterContext, want: str) -> int:
        """评论区里有几条评论含有这句话。输入框里还没发出去的字不算。"""
        if not want:
            return 0
        nodes = await locator_group(ctx, "comment.mine", visible=True)
        if nodes is None:
            return 0
        try:
            count = await nodes.count()
        except Exception:
            return 0
        found = 0
        for index in range(min(count, 200)):
            if want in _normalize(await _shown_text(nodes.nth(index))):
                found += 1
        return found

    # ---- 点赞、收藏、关注 ----

    async def toggle_post(self, ctx: AdapterContext, item: Item, action: str) -> SendResult:
        hub = ResponseHub(ctx.page)
        try:
            await self.open_item(ctx, item)
            return await self.press(ctx, hub, *POST_TOGGLES[action])
        finally:
            hub.detach()

    async def follow(self, ctx: AdapterContext, user: UserRef, item: Item | None) -> SendResult:
        """关注一个人。带着他的作品来的就在作品页上关注作者，否则去他的主页（platform_uid 是 sec_uid）。"""
        hub = ResponseHub(ctx.page)
        try:
            on_post = item is not None and bool(item.url or item.platform_item_id)
            if on_post and (not user.platform_uid or item.author_uid == user.platform_uid):
                await self.open_item(ctx, item)
                return await self.press(ctx, hub, *POST_TOGGLES["follow"])
            if not user.platform_uid:
                raise AdapterError("internal", "关注任务的数据不完整：不知道要关注谁")
            await open_web(ctx, urls.user_page(user.platform_uid))
            shown = await wait_any(ctx, ("user.missing", "user.following", "user.follow"), 10.0)
            if shown == "user.missing":
                raise TargetGone("这个用户不存在或已注销")
            failure = await page_failure(ctx)
            if failure is not None and not await wait_out_verify(ctx, failure):
                raise failure
            return await self.press(ctx, hub, "user.follow", "user.following", parse.API_FOLLOW, "follow_status")
        finally:
            hub.detach()

    async def _already(self, ctx: AdapterContext, hub: ResponseHub, field: str) -> bool:
        """页面自己拿到的作品详情或用户资料里，这个动作是不是已经做过。等不到响应就当不知道（返回 False）。"""
        records, _ = await _wait_after(ctx, hub, 0, parse.API_DETAIL + parse.API_OTHER, 3.0)
        for rec in records:
            data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
            for holder in (data.get("aweme_detail"), data.get("user")):
                if not isinstance(holder, dict):
                    continue
                if field == "follow_status" and isinstance(holder.get("author"), dict):
                    holder = holder["author"]
                try:
                    if int(holder.get(field) or 0) > 0:
                        return True
                except (TypeError, ValueError):
                    continue
        return False

    async def press(self, ctx: AdapterContext, hub: ResponseHub, button_key: str, on_key: str, api: tuple, field: str) -> SendResult:
        """点一个「点赞 / 收藏 / 关注」按钮，并确认它变成了「已…」。

        按钮点一下是打开、再点一下是取消，所以已经是「已…」的时候不能点，直接算成功。
        先看页面自己拿到的详情数据，再看按钮状态，两样都说没做过才点。
        """
        if await self._already(ctx, hub, field):
            ctx.log.info("%s：页面数据显示已经做过，不再点", button_key)
            return SendResult(state="sent")
        deadline = time.monotonic() + cap(ctx)
        button = None
        while time.monotonic() < deadline:
            if await is_on(ctx, on_key):
                ctx.log.info("%s 已经是打开的状态，不再点", button_key)
                return SendResult(state="sent")
            button = await first_visible(ctx, button_key)
            if button is not None:
                break
            ctx.raise_if_cancelled()
            await asyncio.sleep(0.15)
        if button is None:
            raise SelectorBroken(button_key)
        await ensure_safe(ctx)
        ctx.raise_if_cancelled()
        mark = len(hub.records)
        ctx.note(TOGGLE_NOTES.get(button_key, "点一下按钮"))
        ctx.mark_submitted()
        await click(ctx, button)
        return await self._confirm_toggle(ctx, hub, mark, on_key, api)

    async def _confirm_toggle(self, ctx: AdapterContext, hub: ResponseHub, mark: int, on_key: str, api: tuple) -> SendResult:
        """点了之后的正向确认：按钮变成「已…」，或页面自己的请求返回成功。明确失败抛异常；都没有是 uncertain。"""
        deadline = time.monotonic() + cap(ctx, TOGGLE_CONFIRM_S)
        while time.monotonic() < deadline:
            if await is_on(ctx, on_key):
                return SendResult(state="sent")
            for rec in _after(hub, mark, api, "POST"):
                code, message = parse.status_of(rec.get("data"))
                status = int(rec.get("status") or 0)
                if code != 0 or status >= 400:
                    raise failure_from(message, status=status)
                return SendResult(state="sent")
            failure = await page_failure(ctx)
            if failure is not None:
                if not await wait_out_verify(ctx, failure):
                    raise failure
                # 验证做完了：再看一会儿按钮有没有变成「已…」
                deadline = time.monotonic() + cap(ctx, TOGGLE_CONFIRM_S)
                continue
            if page_closed(ctx.page):
                raise BrowserCrashed("浏览器已关闭")
            await asyncio.sleep(0.1)
        return SendResult(state="uncertain", error_code="timeout", error=TOGGLE_UNCONFIRMED)

    # ---- 浏览 ----

    async def browse(self, ctx: AdapterContext, topics: list[str], minutes: int, budget: dict, judge: Any) -> BrowseResult:
        """按话题刷：有话题就看话题的视频搜索结果，没有话题就看推荐流。一屏一屏地看，每屏交给控制面判断，照清单去做。

        时长、预算、问几次都由 BrowseRun 管。途中出现验证码、登录失效、「操作频繁」就立刻停下，已经做的照常上报。
        """
        run = BrowseRun(ctx, topics, minutes, budget, judge)
        lanes = run.topics or [""]
        seen: set[str] = set()
        hub = ResponseHub(ctx.page)
        turn = 0
        empty_rounds = 0
        try:
            while not run.expired():
                topic = lanes[turn % len(lanes)]
                turn += 1
                viewed = await self._browse_lane(ctx, run, hub, topic, seen)
                empty_rounds = 0 if viewed else empty_rounds + 1
                if empty_rounds >= len(lanes) * 2:
                    ctx.log.info("浏览：几个话题都刷不出新内容，提前结束")
                    break
        finally:
            hub.detach()
        return run.finish()

    async def _browse_lane(self, ctx: AdapterContext, run: BrowseRun, hub: ResponseHub, topic: str, seen: set[str]) -> int:
        """在一个话题里连着看几屏，返回看了几条。做过动作之后人已经在作品页上，下一屏要重新打开列表。"""
        parts = parse.API_SEARCH if topic else parse.API_FEED
        reader = parse.search_items if topic else parse.feed_items
        lane_url = urls.search_page(topic, "general", "video") if topic else urls.recommend_page()
        on_lane = False
        mark = 0
        viewed = 0
        for _ in range(SCREENS_PER_VISIT):
            if run.expired():
                break
            if on_lane:
                await ctx.human.scroll(1400)
            else:
                mark = len(hub.records)
                await open_web(ctx, lane_url)
                on_lane = True
            records, mark = await _wait_after(ctx, hub, mark, parts, 12.0)
            if not records:
                await run.dwell(1, 2)
                break
            items = self._fresh(records, seen, reader)
            if not items:
                continue
            viewed += len(items)
            run.seen(len(items))
            await ctx.human.scroll(600)
            await run.dwell()
            cards = [_card(item) for item in items]
            for plan in await run.ask(cards):
                if run.expired():
                    break
                await self._browse_act(ctx, run, hub, items[plan["index"]], plan)
                on_lane = False
        return viewed

    def _fresh(self, records: list[dict], seen: set[str], reader: Any) -> list[Item]:
        """这一屏新出现的内容（之前看过的不算），最多 12 条（一次最多报这么多给控制面）。"""
        items = []
        for rec in records:
            code, message = parse.status_of(rec.get("data"))
            if code != 0:
                raise failure_from(message or "内容没有加载出来", status=int(rec.get("status") or 0))
            for item in reader(rec.get("data")):
                if item.platform_item_id in seen:
                    continue
                seen.add(item.platform_item_id)
                items.append(item)
        return items[:12]

    async def _browse_act(self, ctx: AdapterContext, run: BrowseRun, hub: ResponseHub, item: Item, plan: dict) -> None:
        """浏览中对一条内容做一个动作：打开作品页，看一会儿，再动手。记账、截图、出错后停不停都交给 run.act。"""
        action = plan["action"]
        if action == "follow":
            target = BrowseTarget(kind="user", author=item.author_name, url=urls.user_page(item.author_uid) if item.author_uid else "")
        else:
            target = BrowseTarget(kind="post", title=item.title, author=item.author_name, url=item_url(item))

        async def do() -> SendResult:
            local = ResponseHub(ctx.page)
            try:
                await self.open_item(ctx, item)
                await run.dwell(2, 4)
                if action == "comment":
                    return await self.comment_here(ctx, local, plan["text"])
                return await self.press(ctx, local, *POST_TOGGLES[action])
            finally:
                local.detach()

        await run.act(action, target, plan["reason"], do, text=plan["text"])


def _card(item: Item) -> dict:
    """交给控制面判断的一条内容：标题、作者、摘要、是图文还是视频。"""
    kind = "post" if item.extra.get("kind") == "note" else "video"
    return {"title": item.title, "author": item.author_name, "summary": item.content, "kind": kind, "url": item.url}
