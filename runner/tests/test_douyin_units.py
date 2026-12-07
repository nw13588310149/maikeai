"""抖音适配器的纯逻辑测试：选择器文件、响应解析、入口地址、本地截断、载荷到适配器方法的转交、源码里不许出现的东西。不开浏览器。"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

import pytest

from mkrunner.adapters import get_registry
from mkrunner.adapters.base import (
    CAPABILITIES,
    AccountRestricted,
    AdapterContext,
    AdapterError,
    CaptchaRequired,
    NeedLogin,
    NotAllowed,
    RateLimited,
    Rejected,
    TargetGone,
    Unsupported,
)
from mkrunner.adapters.douyin import ADAPTER, DouyinAdapter, parse, urls
from mkrunner.adapters.douyin.common import failure_from
from mkrunner.adapters.douyin.publish import BODY_MAX, TAGS_MAX, TITLE_MAX, limits
from mkrunner.jobs import invoke
from mkrunner.selectors import SelectorMap, load_defaults
from mkrunner.types import FileRef, Item, PublishPost, UserRef

SOURCE = Path(ADAPTER.selectors_file).parent
GROUPS = ("login", "captcha", "toast", "nav", "publish", "search", "post", "comments", "reply", "comment", "user")
# 代码和契约要求一定要有的键（契约第 7、23.3、28.6 节；login.qr、captcha.mask 等是基类的通用流程用的）。
REQUIRED = (
    "login.qr", "login.scanned", "login.refresh", "login.to_qr", "login.wall", "login.panel",
    "captcha.mask", "toast.rate", "toast.restricted", "toast.error",
    "nav.avatar", "nav.login", "nav.creator",
    "search.item", "search.link",
    "post.like", "post.liked", "post.favorite", "post.favorited", "post.follow", "post.following", "post.missing",
    "user.follow", "user.following",
    "comments.list", "comments.item", "comment.input", "comment.submit", "comment.reply",
    "comment.image", "comment.image_input", "comment.image_preview",
    "reply.input", "reply.submit", "reply.image", "reply.image_input", "reply.image_preview",
    "publish.title", "publish.body", "publish.video_input", "publish.image_input", "publish.upload_done",
    "publish.uploading", "publish.upload_error", "publish.declare_ai", "publish.submit",
)


def raw_selectors() -> dict:
    return json.loads(Path(ADAPTER.selectors_file).read_text(encoding="utf-8"))


def _class_like(selector: str) -> bool:
    return "[class" in selector or bool(re.match(r"^[a-z]*\.[A-Za-z_-]", selector))


def test_selectors_file_loads_and_has_every_key():
    data = raw_selectors()
    mapping = SelectorMap(load_defaults(ADAPTER.selectors_file))
    for key in REQUIRED:
        assert mapping.candidates(key), key
    for key, value in data.items():
        assert key.split(".", 1)[0] in GROUPS, key
        assert isinstance(value, list) and value, key
        assert all(isinstance(item, str) and item.strip() for item in value), key
        assert len(set(value)) == len(value), key
        # 候选链里 data-e2e 这类语义稳定的写法排在类名前面。
        semantic = [index for index, item in enumerate(value) if "data-e2e" in item]
        classes = [index for index, item in enumerate(value) if _class_like(item)]
        if semantic and classes:
            assert min(semantic) < min(classes), key


def test_every_key_used_in_code_is_in_the_selectors_file():
    keys = set(raw_selectors())
    pattern = re.compile(r"[\"']((?:%s)\.[a-z_]+)[\"']" % "|".join(GROUPS))
    used = set()
    for path in SOURCE.glob("*.py"):
        for found in pattern.findall(path.read_text(encoding="utf-8")):
            used.add(found)
    assert used, "源码里没找到任何选择器键"
    assert used - keys == set()


def test_no_signing_or_hand_made_requests_in_the_adapter():
    """只操作页面、读页面自己的响应：源码里不能出现自己发请求、签名、指纹相关的东西；平台地址只在 urls.py。"""
    banned = ("fetch(", "XMLHttpRequest", "byted_acrawler", "X-Bogus", "a_bogus", "msToken", "_signature", "add_init_script")
    for path in SOURCE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        body = re.sub(r'"""[\s\S]*?"""', "", code)
        for word in banned:
            assert word not in body, f"{path.name} 里出现了 {word}"
        if path.name != "urls.py":
            assert not re.search(r"douyin\.com(?!\w)", body), path.name
        assert "evaluate(" not in body or path.name == "engage.py", path.name


def test_capabilities_and_registration():
    assert get_registry(reload=True)["douyin"].platform == "douyin"
    assert ADAPTER.capabilities <= CAPABILITIES
    assert ADAPTER.capabilities == {"publish", "search", "user_posts", "comments", "reply", "comment", "browse", "like", "favorite", "follow"}
    assert "dm" not in ADAPTER.capabilities and "inbox" not in ADAPTER.capabilities
    assert ADAPTER.is_login_url("https://creator.douyin.com/") is True
    assert ADAPTER.is_login_url("https://creator.douyin.com/creator-micro/home") is False
    assert ADAPTER.is_login_url("https://www.douyin.com/") is False
    pages = ADAPTER.probe_pages()
    assert {page.surface for page in pages} == {"creator", "web"}
    mapping = SelectorMap(load_defaults(ADAPTER.selectors_file))
    for page in pages:
        assert all(mapping.candidates(key) or any(k.startswith(key + ".") for k in mapping.keys()) for key in page.groups), page.name


@pytest.mark.asyncio
async def test_dm_and_inbox_are_not_supported():
    with pytest.raises(Unsupported):
        await ADAPTER.send_dm(None, UserRef(platform_uid="x", nickname=""), "你好", None)
    with pytest.raises(Unsupported):
        await ADAPTER.sync_inbox(None, None, ["dm"])


def test_urls():
    assert urls.creator_login() == "https://creator.douyin.com/"
    assert urls.upload_page() == "https://creator.douyin.com/creator-micro/content/upload"
    assert urls.item_page("123") == "https://www.douyin.com/video/123"
    assert urls.item_page("123", "note") == "https://www.douyin.com/note/123"
    assert urls.search_page("探店", "latest").startswith("https://www.douyin.com/search/%E6%8E%A2%E5%BA%97?")
    assert "sort_type=1" in urls.search_page("探店", "latest") and "sort_type" not in urls.search_page("探店")
    assert urls.is_creator_login("https://creator.douyin.com") and urls.is_creator_login("https://creator.douyin.com/?from=x")
    assert not urls.is_creator_login("https://creator.douyin.com/creator-micro/content/upload")
    assert not urls.is_creator_login("https://www.douyin.com/")
    assert urls.is_manage("https://creator.douyin.com/creator-micro/content/manage?enter_from=publish")
    assert urls.sec_uid_from("https://www.douyin.com/user/MS4wABC?from=tab") == "MS4wABC"
    assert urls.sec_uid_from("https://www.douyin.com/user/self") == ""
    assert urls.sec_uid_from("") == ""


def aweme(**changes) -> dict:
    data = {
        "aweme_id": "7300",
        "aweme_type": 0,
        "desc": "标题第一行\n正文第二行",
        "create_time": 1764000000,
        "author": {"nickname": "作者", "sec_uid": "MS4wA", "uid": "42"},
        "statistics": {"digg_count": "1,234", "comment_count": 5},
    }
    data.update(changes)
    return data


def test_parse_search_and_feed():
    good = parse.search_items({"data": [{"aweme_info": aweme()}, {"aweme_info": aweme(aweme_id="7301", aweme_type=68)}]})
    assert [entry.platform_item_id for entry in good] == ["7300", "7301"]
    first = good[0]
    assert first.title == "标题第一行" and first.content == "标题第一行\n正文第二行"
    assert first.author_uid == "MS4wA" and first.author_name == "作者" and first.extra["author_numeric_uid"] == "42"
    assert first.like_count == 1234 and first.comment_count == 5
    assert first.published_at.startswith("2025-11-24") and first.url == urls.item_page("7300")
    assert good[1].extra["kind"] == "note" and good[1].url == urls.item_page("7301", "note")
    # 视频搜索直接是 aweme_list；重复的去掉。
    assert len(parse.search_items({"aweme_list": [aweme(), aweme()]})) == 1
    # 字段缺失、类型不对、空列表：跳过，不抛异常。
    messy = {"data": [None, 3, {"aweme_info": "x"}, {"aweme_info": {"desc": "没有编号"}}, {"aweme_info": aweme(statistics="坏", author=[])}]}
    rows = parse.search_items(messy)
    assert len(rows) == 1 and rows[0].like_count == 0 and rows[0].author_name == ""
    assert parse.search_items({}) == [] and parse.search_items(None) == [] and parse.search_items({"data": "x"}) == []
    assert parse.search_items({"data": []}) == []
    # 推荐流里的直播跳过。
    feed = parse.feed_items({"aweme_list": [aweme(), aweme(aweme_id="7302", is_live=True), aweme(aweme_id="7303", room={"id": 1})]})
    assert [entry.platform_item_id for entry in feed] == ["7300"]
    assert parse.feed_items({"aweme_list": None}) == []
    assert parse.detail_item({"aweme_detail": aweme()}).platform_item_id == "7300"
    assert parse.detail_item({"aweme_detail": None}) is None
    assert parse.aweme_item(aweme(create_time="不是时间")).published_at is None
    assert parse.aweme_item(aweme(desc=None, preview_title="预览标题")).title == "预览标题"


def test_parse_comments_and_profile():
    raw = {
        "cid": "c1",
        "text": "多少钱",
        "reply_id": "0",
        "create_time": 1764000000,
        "digg_count": 3,
        "ip_label": "上海",
        "reply_comment_total": 2,
        "user": {"nickname": "小王", "sec_uid": "MS4wU", "uid": "9", "avatar_thumb": {"url_list": ["https://a/1.jpg"]}},
    }
    comments, more = parse.comment_page({"comments": [raw, {"cid": ""}, None, dict(raw, cid="c2", reply_id="c1")], "has_more": 1}, "7300")
    assert more is True and [c.platform_comment_id for c in comments] == ["c1", "c2"]
    first = comments[0]
    assert first.parent_comment_id is None and comments[1].parent_comment_id == "c1"
    assert first.user.platform_uid == "MS4wU" and first.user.nickname == "小王" and first.user.avatar_url == "https://a/1.jpg"
    assert first.user.extra["numeric_uid"] == "9"
    assert first.content == "多少钱" and first.like_count == 3 and first.ip_location == "上海" and first.created_at
    assert first.extra == {"aweme_id": "7300", "reply_total": 2}
    assert parse.comment_page({}, "") == ([], False)
    assert parse.comment_page({"comments": "坏"}, "") == ([], False)
    bare = parse.comment_of({"cid": 5, "user": None, "ip_label": None})
    assert bare.platform_comment_id == "5" and bare.user.platform_uid == "" and bare.ip_location is None

    assert parse.published_comment({"status_code": 0, "comment": {"cid": "c9", "reply_id": "c1"}}) == ("c9", "c1")
    assert parse.published_comment({"comment": {"cid": "c9", "reply_id": "0"}}) == ("c9", None)
    assert parse.published_comment({}) == ("", None)
    assert parse.status_of({"status_code": 2154, "status_msg": "操作过于频繁"}) == (2154, "操作过于频繁")
    assert parse.status_of({}) == (0, "") and parse.status_of(None) == (0, "")
    assert parse.status_of({"status_code": "x"})[0] == -1

    profile = parse.self_profile({"user": {"nickname": "我", "sec_uid": "MS4wME", "unique_id": "dy01", "uid": "1"}})
    assert profile.platform_uid == "MS4wME" and profile.nickname == "我"
    assert profile.extra == {"sec_uid": "MS4wME", "profile_url": urls.user_page("MS4wME"), "douyin_id": "dy01"}
    assert parse.self_profile({}) is None and parse.self_profile({"user": {}}) is None
    assert parse.published_id({"aweme_id": "1"}) == "1"
    assert parse.published_id({"data": {"item_id": "2"}}) == "2" and parse.published_id({"status_code": 0}) == ""
    assert parse.douyin_id_from("抖音号：dy_test_01") == "dy_test_01"
    assert parse.douyin_id_from("抖音号: abc 其他") == "abc" and parse.douyin_id_from("") == ""
    assert parse.epoch_iso(1764000000000) == parse.epoch_iso(1764000000)
    assert parse.epoch_iso(0) is None and parse.epoch_iso(None) is None


def test_failure_mapping():
    assert isinstance(failure_from("用户未登录"), NeedLogin)
    assert isinstance(failure_from("操作过于频繁，请稍后再试"), RateLimited)
    assert isinstance(failure_from("请完成验证"), CaptchaRequired)
    assert isinstance(failure_from("账号已被限制"), AccountRestricted)
    assert isinstance(failure_from("作品不存在"), TargetGone)
    assert isinstance(failure_from("作者关闭了评论"), NotAllowed)
    assert isinstance(failure_from("内容违反社区规定"), Rejected)
    assert isinstance(failure_from("", status=429), RateLimited)
    assert failure_from("").message == "平台拒绝了这次操作"


def _ref(name: str) -> FileRef:
    return FileRef(asset_id=1, name=name, mime="", size=1, sha256="0" * 64, path="")


def test_publish_limits_truncate_locally(caplog):
    long_title = "标" * 50
    tags = ["a b", "c", "d", "e", "f", "g", "  "]
    video = PublishPost(format="video", title=long_title, body="正" * 1200, hashtags=tags, video=_ref("v.mp4"))
    with caplog.at_level(logging.INFO):
        title, body, tags = limits(video, logging.getLogger("t"))
    assert title == long_title[: TITLE_MAX["video"]] and len(body) == BODY_MAX
    assert tags == ["ab", "c", "d", "e", "f"] and len(tags) == TAGS_MAX
    assert any("截断" in rec.getMessage() for rec in caplog.records)
    note = PublishPost(format="image_text", title="一" * 25, body="", images=[_ref("1.jpg")])
    assert limits(note)[0] == "一" * TITLE_MAX["image_text"]
    short = PublishPost(format="video", title=" 短标题 ", body="正文", hashtags=["探店"], video=_ref("v.mp4"))
    assert limits(short) == ("短标题", "正文", ["探店"])


class Recorder(DouyinAdapter):
    """把转交给各模块的参数记下来，不碰页面。"""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple] = []

        class Stub:
            def __getattr__(inner, name):
                async def call(*args):
                    self.seen.append((name, args[1:]))
                    return "ok"

                return call

        self.engage = Stub()
        self.publisher = Stub()


def _ctx() -> AdapterContext:
    return AdapterContext(
        account_id="a",
        platform="douyin",
        page=None,
        context=None,
        selectors=SelectorMap({}),
        human=None,
        evidence=None,
        log=logging.getLogger("t"),
        remote=False,
        deadline=time.monotonic() + 10,
    )


@pytest.mark.asyncio
async def test_job_payloads_reach_the_adapter():
    adapter = Recorder()
    ctx = _ctx()
    raw_item = {"platform_item_id": "7300", "url": "https://www.douyin.com/video/7300", "author_uid": "MS4wA", "like_count": "3"}
    await invoke(adapter, "like", ctx, {"item": raw_item})
    await invoke(adapter, "favorite", ctx, {"item": raw_item})
    await invoke(adapter, "follow", ctx, {"user": {"platform_uid": "MS4wA", "nickname": "作者"}, "item": raw_item})
    await invoke(adapter, "follow", ctx, {"user": {"platform_uid": "MS4wB"}})
    await invoke(adapter, "comment", ctx, {"item": raw_item, "text": "好看"})
    target = {"platform_comment_id": "c1", "content": "多少钱"}
    await invoke(adapter, "reply_comment", ctx, {"item": raw_item, "comment": target, "text": "私信"})
    await invoke(adapter, "search", ctx, {"keyword": "探店", "limit": 3, "sort": "latest"})
    await invoke(adapter, "fetch_comments", ctx, {"item": raw_item, "limit": 20, "max_age_days": 7})
    await invoke(adapter, "browse", ctx, {"topics": ["探店", " ", "探店"], "minutes": 2, "budget": {"like": 1}})
    names = [name for name, _ in adapter.seen]
    assert names == ["toggle_post", "toggle_post", "follow", "follow", "comment", "reply_comment", "search", "fetch_comments", "browse"]
    like_item, action = adapter.seen[0][1]
    assert isinstance(like_item, Item) and like_item.platform_item_id == "7300" and like_item.like_count == 3 and action == "like"
    assert adapter.seen[1][1][1] == "favorite"
    user, item = adapter.seen[2][1]
    assert user.platform_uid == "MS4wA" and item.author_uid == "MS4wA"
    assert adapter.seen[3][1][1] is None
    assert adapter.seen[5][1][1].platform_comment_id == "c1" and adapter.seen[5][1][2] == "私信"
    assert adapter.seen[6][1] == ("探店", 3, "latest")
    assert adapter.seen[7][1][1:] == (20, 7)
    assert adapter.seen[8][1][:3] == (["探店"], 2, {"like": 1})

    # 发布：载荷不合规按 internal 失败，不会去碰页面；素材没下到本机也不行。
    with pytest.raises(AdapterError) as bad:
        await invoke(adapter, "publish", ctx, {"post": {"format": "video", "title": "t", "body": ""}})
    assert bad.value.code == "internal" and "视频" in bad.value.message
    sha = "a" * 64
    image = {"asset_id": 1, "name": "1.jpg", "mime": "image/jpeg", "size": 9, "sha256": sha}
    good = {"post": {"format": "image_text", "title": "t", "body": "b", "images": [image]}}
    with pytest.raises(AdapterError) as missing:
        await invoke(adapter, "publish", ctx, good)
    assert "本机" in missing.value.message
    with pytest.raises(AdapterError):
        await invoke(adapter, "browse", ctx, {"topics": [], "minutes": 0})
    assert len(adapter.seen) == 9
