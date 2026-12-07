"""小红书适配器的读操作：搜索（翻页、按最新、没结果）、看评论（翻页、楼中楼、按时间过滤）、通知页的新评论。

全部对本机的假设页面跑（tests/fixtures/xhs/），数据来自假设页面自己发出的请求；验证的是流程逻辑。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import mkrunner.adapters.xhs.read as read
from mkrunner.adapters import get_registry
from mkrunner.adapters.base import NeedLogin, RateLimited, TargetGone
from mkrunner.adapters.xhs import urls
from mkrunner.types import Item
from tests.fixtures.xhs.site import xhs, xhs_ctx, xhs_site  # noqa: F401


def adapter():
    return get_registry(reload=True)["xhs"]


def note(note_id="n1"):
    return Item(note_id, urls.note(note_id, "tok-" + note_id), "", "", "", "", 0, 0, None, {"xsec_token": "tok-" + note_id})


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(read, "NEXT_PAGE_S", 3.0)


@pytest.mark.asyncio
async def test_search_pages_sorts_and_empty(xhs, quick):
    async with xhs_ctx() as ctx:
        items = await adapter().search(ctx, "露营", 10, "general")
        ids = [item.platform_item_id for item in items]
        # 第一页里的热搜词和重复的笔记不算；滚两次让页面自己要第二、三页。
        assert ids == ["s1-1", "s1-2", "s1-3", "s1-4", "s2-1", "s2-2", "s2-3", "s2-4", "s3-1", "s3-2"]
        first = items[0]
        assert first.title == "露营笔记1-1" and first.author_uid == "u-a1" and first.like_count == 12000
        assert first.url == xhs.web_url + "/explore/s1-1?xsec_token=tok-s1-1&xsec_source=pc_feed"
        assert items[1].extra["kind"] == "video"

        latest = await adapter().search(ctx, "露营", 3, "latest")
        assert [item.platform_item_id for item in latest] == ["t1-1", "t1-2", "t1-3"]

        assert await adapter().search(ctx, "无结果", 5, "general") == []


@pytest.mark.asyncio
async def test_fetch_comments(xhs, quick):
    async with xhs_ctx() as ctx:
        found = await adapter().fetch_comments(ctx, note(), 10, 30)
        # 楼中楼跟在楼层后面；400 天前的那条按 max_age_days 过滤掉；滚动评论区让页面要第二页。
        assert [c.platform_comment_id for c in found] == ["c1", "c1-1", "c2", "c4", "c5"]
        assert found[1].parent_comment_id == "c1"
        assert found[0].user.nickname == "评论人c1" and found[0].ip_location == "上海" and found[0].created_at

        two = await adapter().fetch_comments(ctx, note(), 2, 0)
        assert [c.platform_comment_id for c in two] == ["c1", "c1-1"]
        assert await adapter().fetch_comments(ctx, note(), 0, 0) == []

        xhs.set(no_comments=True)
        assert await adapter().fetch_comments(ctx, note(), 10, 0) == []

        xhs.set(missing=True)
        with pytest.raises(TargetGone) as gone:
            await adapter().fetch_comments(ctx, note(), 10, 0)
        assert "无法浏览" in gone.value.message

        xhs.set(missing=False, web_login=False)
        with pytest.raises(NeedLogin) as relogin:
            await adapter().fetch_comments(ctx, note(), 10, 0)
        assert "网页版" in relogin.value.message


@pytest.mark.asyncio
async def test_sync_inbox_reads_new_comments(xhs):
    since = datetime.now(timezone.utc) - timedelta(days=7)
    async with xhs_ctx() as ctx:
        threads = await adapter().sync_inbox(ctx, since, ["dm", "comment"])
        assert [t.platform_thread_id for t in threads] == ["mc1", "mc2"]
        assert threads[0].peer.nickname == "粉丝一" and threads[0].messages[0].text == "这个多少钱"
        assert threads[0].item["platform_item_id"] == "n-mine-1"
        assert threads[0].item["url"] == urls.note("n-mine-1", "tok-mine-1")
        old = await adapter().sync_inbox(ctx, datetime(2000, 1, 1, tzinfo=timezone.utc), ["comment"])
        assert [t.platform_thread_id for t in old] == ["mc1", "mc2", "mc5"]
        # 小红书没有私信：只要私信时连页面都不打开。
        ctx.page.on("request", lambda request: pytest.fail("不应该打开任何页面"))
        assert await adapter().sync_inbox(ctx, since, ["dm"]) == []


@pytest.mark.asyncio
async def test_feed_rate_limit_is_reported(xhs):
    xhs.set(feed_rate=True)
    async with xhs_ctx() as ctx:
        with pytest.raises(RateLimited):
            await adapter().browse(ctx, [], 1, {}, None)
        assert ctx.partial.viewed == 0
