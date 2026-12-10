"""小红书适配器的纯函数：接口响应解析、错误码映射、发布内容截断、地址判断（契约第 23.7 节）。

响应的样子是按参考仓库的描述假设的，不是从真实平台保存的；这里验证的是字段缺失、类型不对、空列表时不出错。
"""

from __future__ import annotations

import pytest

from mkrunner.adapters.xhs import parse, urls
from mkrunner.adapters.xhs.publish import BODY_MAX, TITLE_MAX, TOPIC_MAX, fit_post
from mkrunner.types import Item, PublishPost


@pytest.fixture(autouse=True)
def local_entries(monkeypatch):
    # 这个文件不开浏览器，但地址拼出来要指向本机，免得误以为能连到真实平台。
    monkeypatch.setenv("MK_XHS_WEB_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("MK_XHS_CREATOR_URL", "http://127.0.0.2:9")


def test_count_and_time():
    assert parse.count_text("1.2万") == 12000
    assert parse.count_text("10w+") == 100000
    assert parse.count_text("3k") == 3000
    assert parse.count_text("999+") == 999
    assert parse.count_text(42) == 42
    for bad in (None, "", "很多", [], {}, True, -5):
        assert parse.count_text(bad) == 0
    assert parse.iso_time(1700000000000) == "2023-11-14T22:13:20Z"
    assert parse.iso_time(1700000000) == "2023-11-14T22:13:20Z"
    for bad in (None, "", "昨天", 0, -1, True, [], 1e30):
        assert parse.iso_time(bad) is None


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (461, {}, "captcha"),
        (200, {"code": 461}, "captcha"),
        (200, {"code": -100, "success": False, "msg": "登录已过期"}, "need_login"),
        (401, None, "need_login"),
        (200, {"code": 300013, "success": False, "msg": "访问频次异常，请勿频繁操作"}, "rate_limited"),
        (429, {}, "rate_limited"),
        (200, {"code": -1, "success": False, "msg": "账号已被限制评论"}, "account_restricted"),
        (200, {"code": -1, "success": False, "msg": "笔记不存在"}, "target_gone"),
        (200, {"code": -1, "success": False, "msg": "作者已关闭评论"}, "not_allowed"),
        (200, {"code": -1, "success": False, "msg": "内容违规"}, "rejected"),
        (500, "不是 JSON 对象", "rejected"),
        (200, {"code": 12345}, "rejected"),
    ],
)
def test_api_failure_maps_to_contract_codes(status, body, code):
    failure = parse.api_failure(status, body)
    assert failure is not None and failure[0] == code
    assert failure[1]


@pytest.mark.parametrize("body", [{"code": 0, "success": True, "data": {}}, {"success": True}, {}, {"code": 1000}])
def test_api_success_is_not_failure(body):
    assert parse.api_failure(200, body) is None


def test_note_items():
    body = {
        "code": 0,
        "data": {
            "has_more": True,
            "items": [
                {
                    "id": "n1",
                    "model_type": "note",
                    "xsec_token": "tok1",
                    "note_card": {
                        "type": "video",
                        "display_title": "露营装备",
                        "user": {"user_id": "u1", "nickname": "小明", "xsec_token": "ut1"},
                        "interact_info": {"liked_count": "1.2万", "comment_count": "35"},
                    },
                },
                {"id": "hot", "model_type": "hot_query"},
                {"id": "n1", "model_type": "note", "note_card": {}},
                {"model_type": "note", "note_card": {"display_title": "没有编号"}},
                {"id": "n2", "note_card": "不是对象"},
                "不是对象",
                None,
            ],
        },
    }
    items = parse.note_items(body)
    assert [item.platform_item_id for item in items] == ["n1", "n2"]
    first = items[0]
    assert first.title == "露营装备" and first.author_uid == "u1" and first.author_name == "小明"
    assert first.like_count == 12000 and first.comment_count == 35
    assert first.extra == {"xsec_token": "tok1", "kind": "video", "author_xsec_token": "ut1"}
    assert first.url == "http://127.0.0.1:9/explore/n1?xsec_token=tok1&xsec_source=pc_feed"
    assert items[1].title == "" and items[1].extra["kind"] == "post" and items[1].url.endswith("/explore/n2")
    assert parse.has_more(body) is True
    for empty in (None, {}, {"data": None}, {"data": {"items": None}}, {"data": {"items": "x"}}, {"data": {"items": []}}, []):
        assert parse.note_items(empty) == []
        assert parse.has_more(empty) is False
    assert parse.card(first) == {"title": "露营装备", "author": "小明", "summary": "露营装备", "kind": "video", "url": first.url}


def test_comments():
    body = {
        "data": {
            "has_more": False,
            "comments": [
                {
                    "id": "c1",
                    "note_id": "n1",
                    "content": "在哪买",
                    "create_time": 1700000000000,
                    "like_count": "12",
                    "ip_location": "上海",
                    "user_info": {"user_id": "u9", "nickname": "路人", "image": "http://img"},
                    "sub_comments": [
                        {"id": "c1-1", "content": "同问", "target_comment": {"id": "c1"}, "user_info": {"user_id": "u8"}},
                        {"content": "没有编号的回复"},
                        "坏数据",
                    ],
                },
                {"id": "c2", "content": None, "create_time": "坏时间", "like_count": None, "user_info": "坏数据", "sub_comments": "坏数据"},
                {"content": "没有编号"},
                42,
            ],
        }
    }
    found = parse.comments(body)
    assert [c.platform_comment_id for c in found] == ["c1", "c1-1", "c2"]
    top, sub, odd = found
    assert top.parent_comment_id is None and top.user.platform_uid == "u9" and top.user.avatar_url == "http://img"
    assert top.created_at == "2023-11-14T22:13:20Z" and top.like_count == 12 and top.ip_location == "上海"
    assert top.extra == {"note_id": "n1"}
    assert sub.parent_comment_id == "c1" and sub.extra == {"reply_to": "c1"} and sub.created_at is None
    assert odd.content == "" and odd.user.platform_uid == "" and odd.created_at is None and odd.ip_location is None
    for empty in (None, {}, {"data": {"comments": None}}, {"data": []}, "x"):
        assert parse.comments(empty) == []
    assert parse.posted_comment_id({"data": {"comment": {"id": "new-1"}}}) == "new-1"
    assert parse.posted_comment_id({"data": {"id": 7}}) == "7"
    assert parse.posted_comment_id({}) == "" and parse.posted_comment_id(None) == ""
    assert parse.published_note_id({"data": {"id": "n-9"}}) == "n-9"
    assert parse.published_note_id({"data": {"noteId": "n-8"}}) == "n-8"
    assert parse.published_note_id({"success": True}) == ""


def test_me():
    assert parse.me({"data": {"user_id": "u1", "nickname": "测试号", "images": "http://a"}}) == {
        "uid": "u1",
        "nickname": "测试号",
        "avatar": "http://a",
    }
    assert parse.me({"data": {"userId": "u2", "userName": "创作者", "userAvatar": ""}}) == {"uid": "u2", "nickname": "创作者", "avatar": None}
    for none in ({"data": {"guest": True, "user_id": "x"}}, {"data": {}}, {}, None, {"data": "坏"}):
        assert parse.me(none) is None


def test_mention_threads():
    body = {
        "data": {
            "message_list": [
                {
                    "type": "comment/item",
                    "time": 1700000000,
                    "user_info": {"userid": "u1", "nickname": "粉丝", "xsec_token": "t"},
                    "comment_info": {"id": "mc1", "content": "多少钱"},
                    "item_info": {"id": "n1", "type": "note_info", "content": "我的笔记", "xsec_token": "nt"},
                },
                {"type": "comment/comment", "comment_info": {"id": "mc2", "content": "回复"}, "item_info": {"id": "x", "type": "other"}},
                {"type": "mention/comment", "comment_info": {"id": "mc3", "content": "@我"}},
                {"type": "comment/item", "comment_info": {"id": "mc4", "content": "删了", "illegal_info": {"illegal_status": "DELETE"}}},
                {"type": "comment/item", "comment_info": {"id": "mc5", "content": ""}},
                {"type": "comment/item", "comment_info": "坏数据"},
                "坏数据",
            ]
        }
    }
    threads = parse.mention_threads(body)
    assert [t.platform_thread_id for t in threads] == ["mc1", "mc2"]
    first = threads[0].as_dict()
    assert first["kind"] == "comment" and first["peer"]["platform_uid"] == "u1" and first["peer"]["extra"] == {"xsec_token": "t"}
    assert first["item"] == {"platform_item_id": "n1", "url": urls.note("n1", "nt"), "title": "我的笔记"}
    assert first["messages"] == [{"platform_msg_id": "mc1", "direction": "in", "text": "多少钱", "sent_at": "2023-11-14T22:13:20Z"}]
    assert threads[1].item is None and threads[1].messages[0].sent_at is None
    for empty in (None, {}, {"data": {"message_list": None}}, {"data": {"messageList": []}}):
        assert parse.mention_threads(empty) == []


def _post(title, body, tags):
    return PublishPost(format="image_text", title=title, body=body, hashtags=tags)


def test_fit_post_truncates_to_platform_limits():
    title, body, tags, notes = fit_post(_post("短标题", "正文", ["露营"]))
    assert (title, body, tags, notes) == ("短标题", "正文", ["露营"], [])
    long_tags = [f"话题{i}" for i in range(TOPIC_MAX + 3)]
    title, body, tags, notes = fit_post(_post("标" * (TITLE_MAX + 5), "字" * (BODY_MAX + 50), long_tags))
    assert len(title) == TITLE_MAX
    assert tags == long_tags[:TOPIC_MAX]
    # 话题写进正文，也占字数。
    assert len(body) + sum(len(tag) + 2 for tag in tags) + 1 <= BODY_MAX
    assert len(notes) == 3 and all("截" in note or "只留" in note for note in notes)


def test_urls(monkeypatch):
    assert urls.home() == "http://127.0.0.1:9/explore"
    expected = "http://127.0.0.1:9/search_result?keyword=%E9%9C%B2%E8%90%A5+%E8%A3%85%E5%A4%87&source=web_explore_feed&type=51"
    assert urls.search("露营 装备") == expected
    assert urls.profile("u1") == "http://127.0.0.1:9/user/profile/u1"
    assert urls.publish() == "http://127.0.0.2:9/publish/publish?source=official"
    assert urls.is_captcha_url("http://127.0.0.1:9/website-login/captcha?redirectPath=x")
    assert not urls.is_login_url("http://127.0.0.1:9/website-login/captcha")
    assert urls.is_login_url("http://127.0.0.1:9/website-login/error")
    # 登录页的查询串里带着验证页的路径，不算验证页（参考仓库 page_check.go 的教训）。
    assert not urls.is_captcha_url("http://127.0.0.1:9/website-login?redirectPath=/website-login/captcha")
    assert urls.is_login_url("http://127.0.0.2:9/login")
    assert not urls.is_login_url("http://127.0.0.1:9/login/other") and not urls.is_login_url("http://127.0.0.1:9/explore")
    assert urls.is_publish_success_url("http://127.0.0.2:9/publish/success?x=1")
    assert not urls.is_publish_success_url("http://127.0.0.1:9/publish/success")
    assert urls.note_id_from("http://127.0.0.1:9/explore/abc?xsec_token=t") == "abc"
    assert urls.note_id_from("http://127.0.0.1:9/search_result/def") == "def"
    assert urls.uid_from("/user/profile/u-7?xsec_token=x") == "u-7" and urls.uid_from("/explore") == ""
    # 不设环境变量时就是平台自己的地址（只用于拼地址，测试不会去连）。
    monkeypatch.delenv("MK_XHS_WEB_URL")
    monkeypatch.delenv("MK_XHS_CREATOR_URL")
    assert urls.home() == "https://www.xiaohongshu.com/explore"
    assert urls.publish().startswith("https://creator.xiaohongshu.com/publish/publish")


def test_item_without_url_uses_token():
    from mkrunner.adapters.xhs.read import note_url

    item = Item("n5", "", "", "", "", "", 0, 0, None, {"xsec_token": "tk"})
    assert note_url(item) == urls.note("n5", "tk")
    with pytest.raises(Exception) as missing:
        note_url(Item("", "", "", "", "", "", 0, 0, None, {}))
    assert getattr(missing.value, "code", "") == "internal"
