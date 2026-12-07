import asyncio

import pytest

from mkrunner.adapters.base import AdapterError
from mkrunner.adapters.douyin import parse as dy_parse
from mkrunner.adapters.xhs import parse as xhs_parse
from mkrunner.jobs import CAPABILITY, KINDS, invoke, wrap_result
from mkrunner.types import Item


def test_xhs_profile_notes_are_parsed():
    body = {
        "code": 0,
        "data": {
            "has_more": True,
            "notes": [
                {"note_id": "n1", "xsec_token": "tk1", "display_title": "新店开业", "type": "normal",
                 "user": {"user_id": "u1", "nickname": "同行A"}, "interact_info": {"liked_count": "1.2万"}},
                {"note_id": "n1", "display_title": "重复的"},
                {"display_title": "没有编号"},
            ],
        },
    }
    items = xhs_parse.note_items(body)
    assert [i.platform_item_id for i in items] == ["n1"]
    assert items[0].author_name == "同行A" and items[0].like_count == 12000
    assert items[0].extra["xsec_token"] == "tk1" and "xsec_token=tk1" in items[0].url
    assert xhs_parse.has_more(body)


def test_douyin_profile_posts_reuse_aweme_list():
    data = {"status_code": 0, "has_more": 0, "aweme_list": [{"aweme_id": "7001", "desc": "探店", "author": {"uid": "9", "nickname": "同行B"}, "statistics": {"digg_count": 5, "comment_count": 2}}]}
    items = dy_parse.search_items(data)
    assert [i.platform_item_id for i in items] == ["7001"]
    assert dy_parse.matches("https://www.douyin.com/aweme/v1/web/aweme/post/?sec_user_id=x", dy_parse.API_USER_POSTS)


class _Adapter:
    async def user_posts(self, ctx, url, limit):
        return [Item(platform_item_id="n1", url=url, title="t", content="", author_uid="u", author_name="a", like_count=0, comment_count=0, published_at=None)]


def test_user_posts_job_dispatch():
    assert "user_posts" in KINDS and CAPABILITY["user_posts"] == "user_posts"
    out = asyncio.run(invoke(_Adapter(), "user_posts", None, {"url": "https://xhslink.com/a/1", "limit": 5}))
    result, status, _, _ = wrap_result("user_posts", out, remote=False, storage_state=None)
    assert status == "done" and result["items"][0]["platform_item_id"] == "n1"
    with pytest.raises(AdapterError):
        asyncio.run(invoke(_Adapter(), "user_posts", None, {"url": "abc"}))
