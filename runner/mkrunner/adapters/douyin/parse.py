"""把抖音页面自己发出的接口响应转成契约里的 Item、Comment、Profile（契约第 23.7 节）。纯函数，不碰页面。

字段名（aweme_id、desc、statistics、cid、reply_id、sec_uid、status_code 等）参考 dsh_douyin_tools
（https://github.com/kdcadmin/dsh_douyin_tools，提交 5c3a644d3586d81e9473b14ad76b7776d7137b93，MIT License，
Copyright (c) 2026 TiAmoSS）vendor/douyin-mcp/mcp_server.py 的 _parse_aweme、_parse_comment、_parse_search_payload，
按我们的数据结构重写；只解析页面已经收到的响应，没有搬任何自己发请求的代码。字段名都没有用真实账号核对过。

响应不可信：字段缺失、类型不对、列表为空都要能处理，解析不了的条目直接跳过，不抛异常。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from mkrunner.adapters.douyin import urls
from mkrunner.reltime import to_iso
from mkrunner.types import Comment, Item, Profile, UserRef

# aweme_type 是这些值时是图文作品（来自参考仓库的实测注释，未校准），其余按视频处理。
NOTE_TYPES = frozenset({2, 68, 150, 211})

# 页面自己发出的请求，按地址里的这些片段认（只用来认响应，不用来发请求）。
API_SEARCH = ("/aweme/v1/web/search/item", "/aweme/v1/web/general/search", "/aweme/v1/web/search/single")
API_USER_POSTS = ("/aweme/v1/web/aweme/post",)
API_FEED = ("/aweme/v1/web/tab/feed", "/aweme/v1/web/module/feed")
API_DETAIL = ("/aweme/v1/web/aweme/detail",)
API_COMMENTS = ("/aweme/v1/web/comment/list",)
API_COMMENT_PUBLISH = ("/aweme/v1/web/comment/publish",)
API_DIGG = ("/aweme/v1/web/commit/item/digg",)
API_COLLECT = ("/aweme/v1/web/aweme/collect", "/aweme/v1/web/commit/item/collect")
API_FOLLOW = ("/aweme/v1/web/commit/follow/user",)
API_SELF = ("/aweme/v1/web/user/profile/self",)
API_OTHER = ("/aweme/v1/web/user/profile/other",)
API_PUBLISH = ("/aweme/create", "/item/create", "/aweme/publish")


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def _int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(float(str(value).replace(",", "").strip() or 0)))
    except (TypeError, ValueError):
        return 0


def epoch_iso(value: Any) -> str | None:
    """秒级时间戳 → ISO 字符串。不是正数、不像时间戳时返回 None。"""
    seconds = _int(value)
    if seconds <= 0:
        return None
    if seconds > 10_000_000_000:
        seconds //= 1000
    try:
        return to_iso(datetime.fromtimestamp(seconds, tz=timezone.utc))
    except (OverflowError, OSError, ValueError):
        return None


def matches(url: Any, parts: tuple[str, ...]) -> bool:
    text = str(url or "")
    return any(part in text for part in parts)


def status_of(data: Any) -> tuple[int, str]:
    """接口响应里的 (status_code, status_msg)。没有 status_code 按 0（成功）算。"""
    body = _dict(data)
    code = body.get("status_code", 0)
    try:
        number = int(code or 0)
    except (TypeError, ValueError):
        number = -1
    message = _text(body.get("status_msg")) or _text(body.get("message")) or _text(body.get("prompts"))
    return number, message


def _first_url(value: Any) -> str | None:
    for url in _list(_dict(value).get("url_list")):
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            return url
    return None


def item_kind(aweme: dict) -> str:
    try:
        kind = int(aweme.get("aweme_type"))
    except (TypeError, ValueError):
        kind = -1
    if kind in NOTE_TYPES or _list(aweme.get("images")):
        return "note"
    return "video"


def aweme_item(raw: Any) -> Item | None:
    """一条作品（aweme）→ Item。没有作品编号时返回 None。"""
    aweme = _dict(raw)
    aweme_id = _text(aweme.get("aweme_id"))
    if not aweme_id:
        return None
    author = _dict(aweme.get("author"))
    stats = _dict(aweme.get("statistics"))
    desc = _text(aweme.get("desc"))
    title = _text(aweme.get("preview_title")) or (desc.split("\n", 1)[0].strip() if desc else "")
    kind = item_kind(aweme)
    author_uid = _text(author.get("sec_uid")) or _text(author.get("uid"))
    extra = {"kind": "video" if kind == "video" else "note", "aweme_type": aweme.get("aweme_type")}
    if _text(author.get("uid")):
        extra["author_numeric_uid"] = _text(author.get("uid"))
    return Item(
        platform_item_id=aweme_id,
        url=urls.item_page(aweme_id, kind),
        title=title[:120],
        content=desc,
        author_uid=author_uid,
        author_name=_text(author.get("nickname")),
        like_count=_int(stats.get("digg_count")),
        comment_count=_int(stats.get("comment_count")),
        published_at=epoch_iso(aweme.get("create_time")),
        extra=extra,
    )


def search_items(data: Any) -> list[Item]:
    """搜索结果的响应 → Item 列表。综合搜索的每条外面包着 aweme_info，视频搜索直接是 aweme_list。"""
    body = _dict(data)
    found: list[Item] = []
    seen: set[str] = set()
    rows = [_dict(row).get("aweme_info") or _dict(row).get("aweme") for row in _list(body.get("data"))]
    rows += _list(body.get("aweme_list"))
    for raw in rows:
        item = aweme_item(raw)
        if item is None or item.platform_item_id in seen:
            continue
        seen.add(item.platform_item_id)
        found.append(item)
    return found


def feed_items(data: Any) -> list[Item]:
    """推荐流的响应 → Item 列表。直播不算（没法点赞收藏，也不是作品）。"""
    found = []
    for raw in _list(_dict(data).get("aweme_list")):
        aweme = _dict(raw)
        if aweme.get("is_live") or _dict(aweme.get("live_info")) or _dict(aweme.get("room")):
            continue
        item = aweme_item(aweme)
        if item is not None:
            found.append(item)
    return found


def detail_item(data: Any) -> Item | None:
    return aweme_item(_dict(data).get("aweme_detail"))


def user_ref(raw: Any) -> UserRef:
    user = _dict(raw)
    uid = _text(user.get("sec_uid")) or _text(user.get("uid"))
    extra = {}
    if _text(user.get("uid")):
        extra["numeric_uid"] = _text(user.get("uid"))
    if _text(user.get("unique_id")) or _text(user.get("short_id")):
        extra["douyin_id"] = _text(user.get("unique_id")) or _text(user.get("short_id"))
    return UserRef(
        platform_uid=uid,
        nickname=_text(user.get("nickname")),
        avatar_url=_first_url(user.get("avatar_thumb")) or _first_url(user.get("avatar_larger")),
        extra=extra,
    )


def comment_of(raw: Any, aweme_id: str = "") -> Comment | None:
    """一条评论 → Comment。没有评论编号时返回 None。一级评论的 reply_id 是 "0"，转成 None。"""
    data = _dict(raw)
    cid = _text(data.get("cid"))
    if not cid:
        return None
    parent = _text(data.get("reply_id"))
    if parent in ("", "0"):
        parent = None
    extra: dict = {}
    item_id = _text(data.get("aweme_id")) or aweme_id
    if item_id:
        extra["aweme_id"] = item_id
    replies = _int(data.get("reply_comment_total"))
    if replies:
        extra["reply_total"] = replies
    return Comment(
        platform_comment_id=cid,
        parent_comment_id=parent,
        user=user_ref(data.get("user")),
        content=_text(data.get("text")),
        created_at=epoch_iso(data.get("create_time")),
        like_count=_int(data.get("digg_count")),
        ip_location=_text(data.get("ip_label")) or None,
        extra=extra,
    )


def comment_page(data: Any, aweme_id: str = "") -> tuple[list[Comment], bool]:
    """一页评论的响应 → (评论, 还有没有下一页)。"""
    body = _dict(data)
    found = []
    for raw in _list(body.get("comments")):
        comment = comment_of(raw, aweme_id)
        if comment is not None:
            found.append(comment)
    return found, bool(body.get("has_more"))


def published_comment(data: Any) -> tuple[str, str | None]:
    """发评论接口成功时的 (评论编号, 回复的是哪条)。没有编号返回 ("", None)。"""
    comment = _dict(_dict(data).get("comment"))
    parent = _text(comment.get("reply_id")) or _text(comment.get("reply_to_reply_id"))
    return _text(comment.get("cid")), (None if parent in ("", "0") else parent)


def self_profile(data: Any) -> Profile | None:
    """自己的主页资料响应 → Profile。extra 带 sec_uid、douyin_id，能拼出主页地址就带 profile_url。"""
    user = _dict(_dict(data).get("user"))
    if not user:
        return None
    ref = user_ref(user)
    if not ref.platform_uid and not ref.nickname:
        return None
    extra: dict = {}
    sec_uid = _text(user.get("sec_uid"))
    if sec_uid:
        extra["sec_uid"] = sec_uid
        extra["profile_url"] = urls.user_page(sec_uid)
    if ref.extra.get("douyin_id"):
        extra["douyin_id"] = ref.extra["douyin_id"]
    return Profile(platform_uid=ref.platform_uid, nickname=ref.nickname, avatar_url=ref.avatar_url, extra=extra)


def published_id(data: Any) -> str:
    """创作者中心发布接口成功时的作品编号。"""
    body = _dict(data)
    for holder in (body, _dict(body.get("aweme")), _dict(body.get("data")), _dict(body.get("item"))):
        for key in ("aweme_id", "item_id"):
            value = _text(holder.get(key))
            if value:
                return value
    return ""


def douyin_id_from(text: str) -> str:
    """「抖音号：abc123」这类文字里取抖音号。"""
    raw = str(text or "").replace("：", ":")
    if ":" in raw:
        raw = raw.split(":", 1)[1]
    return raw.strip().split()[0] if raw.strip() else ""
