"""把小红书页面自己收到的接口响应转成契约里的结构（契约第 23.7 节：纯函数，不碰页面）。

响应字段按参考仓库 xiaohongshu-mcp（Apache-2.0）types.go、notification.go 里描述的结构和公开资料写的，
没有用真实账号核对过：字段缺失、类型不对一律跳过或给空值，不抛异常。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from mkrunner.adapters.xhs import urls
from mkrunner.types import Comment, Item, Message, Thread, UserRef

# 接口返回的业务码（来自公开资料，未校准）：登录过期、访问频次异常。
CODE_LOGIN = {-100, -101, -104}
CODE_RATE = {300013, 300015}
# 页面被风控时接口直接回这两个 HTTP 状态，并要求做安全验证。
STATUS_CAPTCHA = {461, 471}
_COUNT = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([万wWkK千]?)\+?\s*$")


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, bool)):
        return ""
    return str(value).strip()


def _first(data: dict, *names: str) -> Any:
    for name in names:
        if data.get(name) not in (None, ""):
            return data.get(name)
    return None


def count_text(value: Any) -> int:
    """「1.2万」「10w+」「999+」这类计数转成整数；看不懂的按 0。"""
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(value))
    match = _COUNT.match(_text(value))
    if not match:
        return 0
    number = float(match.group(1))
    unit = match.group(2)
    if unit in ("万", "w", "W"):
        number *= 10000
    elif unit in ("千", "k", "K"):
        number *= 1000
    return int(number)


def iso_time(value: Any) -> str | None:
    """毫秒或秒的时间戳转成 ISO 字符串（UTC）。不是数字返回 None。"""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    if number > 1e11:
        number /= 1000.0
    try:
        moment = datetime.fromtimestamp(number, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.isoformat().replace("+00:00", "Z")


def api_failure(status: int, body: Any) -> tuple[str, str] | None:
    """页面自己那次请求的响应是不是明确的失败。是的话返回 (错误码, 原因)，不是返回 None。"""
    data = _dict(body)
    message = _text(_first(data, "msg", "message", "error"))
    try:
        code = int(data.get("code") or 0)
    except (TypeError, ValueError):
        code = 0
    if status in STATUS_CAPTCHA or code in STATUS_CAPTCHA or "验证" in message:
        return "captcha", message or "出现安全验证"
    if status == 401 or code in CODE_LOGIN or "登录" in message:
        return "need_login", message or "登录已失效"
    if status == 429 or code in CODE_RATE or "频繁" in message or "频次" in message:
        return "rate_limited", message or "操作太频繁"
    if "限制" in message or "封禁" in message:
        return "account_restricted", message
    if "不存在" in message or "已删除" in message or "无法浏览" in message:
        return "target_gone", message
    if "关闭" in message and "评论" in message:
        return "not_allowed", message
    if status >= 400 or data.get("success") is False or code not in (0, 1000):
        return "rejected", message or "平台拒绝了这次操作"
    return None


def has_more(body: Any) -> bool:
    data = _dict(_dict(body).get("data"))
    return bool(_first(data, "has_more", "hasMore"))


def _kind(card: dict) -> str:
    return "video" if _text(card.get("type")) == "video" else "post"


def note_item(raw: Any) -> Item | None:
    """搜索结果、推荐流里的一条笔记。不是笔记（热搜词、推荐词之类）或没有编号的返回 None。"""
    entry = _dict(raw)
    model = _text(entry.get("model_type"))
    if model and model != "note":
        return None
    card = _dict(_first(entry, "note_card", "noteCard"))
    note_id = _text(_first(entry, "id", "note_id")) or _text(_first(card, "note_id", "noteId"))
    if not note_id:
        return None
    token = _text(_first(entry, "xsec_token", "xsecToken"))
    user = _dict(card.get("user"))
    interact = _dict(_first(card, "interact_info", "interactInfo"))
    title = _text(_first(card, "display_title", "displayTitle", "title"))
    extra = {"xsec_token": token, "kind": _kind(card)}
    author_token = _text(_first(user, "xsec_token", "xsecToken"))
    if author_token:
        extra["author_xsec_token"] = author_token
    return Item(
        platform_item_id=note_id,
        url=urls.note(note_id, token),
        title=title,
        content=_text(_first(card, "desc", "content")),
        author_uid=_text(_first(user, "user_id", "userId")),
        author_name=_text(_first(user, "nickname", "nick_name", "nickName")),
        like_count=count_text(_first(interact, "liked_count", "likedCount")),
        comment_count=count_text(_first(interact, "comment_count", "commentCount")),
        published_at=iso_time(_first(card, "time", "publish_time")),
        extra=extra,
    )


def note_items(body: Any) -> list[Item]:
    """搜索接口、推荐流接口、主页作品接口的响应 → 笔记列表（同一编号只留一条）。

    主页作品接口给的是 data.notes，每条直接是笔记卡片本身（没有 note_card 外壳）。
    """
    data = _dict(_dict(body).get("data"))
    rows = _list(data.get("items"))
    for raw in _list(data.get("notes")):
        card = _dict(raw)
        rows.append({"id": _first(card, "note_id", "noteId"), "xsec_token": _first(card, "xsec_token", "xsecToken"), "note_card": card})
    found: list[Item] = []
    seen: set[str] = set()
    for raw in rows:
        item = note_item(raw)
        if item is None or item.platform_item_id in seen:
            continue
        seen.add(item.platform_item_id)
        found.append(item)
    return found


def _user(raw: Any) -> UserRef:
    data = _dict(raw)
    extra = {}
    token = _text(_first(data, "xsec_token", "xsecToken"))
    if token:
        extra["xsec_token"] = token
    return UserRef(
        platform_uid=_text(_first(data, "user_id", "userId", "userid")),
        nickname=_text(_first(data, "nickname", "nick_name", "nickName")),
        avatar_url=_text(_first(data, "image", "avatar", "images")) or None,
        extra=extra,
    )


def _comment(raw: Any, parent: str | None) -> Comment | None:
    data = _dict(raw)
    comment_id = _text(data.get("id"))
    if not comment_id:
        return None
    extra: dict = {}
    if data.get("note_id"):
        extra["note_id"] = _text(data.get("note_id"))
    target = _dict(data.get("target_comment"))
    if target.get("id"):
        extra["reply_to"] = _text(target.get("id"))
    return Comment(
        platform_comment_id=comment_id,
        parent_comment_id=parent,
        user=_user(_first(data, "user_info", "userInfo")),
        content=_text(data.get("content")),
        created_at=iso_time(_first(data, "create_time", "createTime")),
        like_count=count_text(_first(data, "like_count", "likeCount")),
        ip_location=_text(data.get("ip_location")) or None,
        extra=extra,
    )


def comments(body: Any) -> list[Comment]:
    """评论分页接口的响应 → 评论列表。已经展开的楼中楼跟在它的楼层后面，parent_comment_id 是楼层的编号。"""
    found: list[Comment] = []
    for raw in _list(_dict(_dict(body).get("data")).get("comments")):
        top = _comment(raw, None)
        if top is None:
            continue
        found.append(top)
        for sub in _list(_dict(raw).get("sub_comments")):
            child = _comment(sub, top.platform_comment_id)
            if child is not None:
                found.append(child)
    return found


def posted_comment_id(body: Any) -> str:
    """发评论接口成功时返回的新评论编号。"""
    data = _dict(_dict(body).get("data"))
    return _text(_dict(data.get("comment")).get("id")) or _text(data.get("id"))


def published_note_id(body: Any) -> str:
    """发布接口成功时返回的笔记编号。"""
    data = _dict(_dict(body).get("data"))
    return _text(_first(data, "id", "note_id", "noteId"))


def me(body: Any) -> dict | None:
    """网页版、创作平台「当前用户」接口的响应 → {uid, nickname, avatar}。游客或看不懂返回 None。"""
    data = _dict(_dict(body).get("data"))
    if not data or data.get("guest") is True:
        return None
    uid = _text(_first(data, "user_id", "userId", "userid"))
    nickname = _text(_first(data, "nickname", "userName", "user_name", "nickName"))
    if not uid and not nickname:
        return None
    avatar = _first(data, "images", "imageb", "userAvatar", "avatar")
    return {"uid": uid, "nickname": nickname, "avatar": _text(avatar) or None}


def _visible(raw: dict) -> bool:
    for part in ("comment_info", "item_info"):
        status = _text(_dict(_dict(raw.get(part)).get("illegal_info")).get("illegal_status"))
        if status and status != "NORMAL":
            return False
    return True


def mention_threads(body: Any) -> list[Thread]:
    """通知页「评论和@」接口的响应 → 别人在我的笔记下的评论、对我的评论的回复，一条通知一个会话。

    只要 comment/ 开头的通知（@我、点赞之类不要）；评论已被删除、笔记或评论状态不正常的跳过。
    platform_thread_id 和消息编号都是那条评论的编号，回复时照它找评论。
    """
    threads: list[Thread] = []
    data = _dict(_dict(body).get("data"))
    for raw in _list(_first(data, "message_list", "messageList")):
        entry = _dict(raw)
        if not _text(entry.get("type")).startswith("comment/") or not _visible(entry):
            continue
        info = _dict(entry.get("comment_info"))
        comment_id = _text(info.get("id"))
        text = _text(info.get("content"))
        if not comment_id or not text:
            continue
        item = _dict(entry.get("item_info"))
        note_id = _text(item.get("id"))
        thread_item = None
        if note_id and _text(item.get("type")) in ("", "note_info"):
            thread_item = {
                "platform_item_id": note_id,
                "url": urls.note(note_id, _text(item.get("xsec_token"))),
                "title": _text(item.get("content"))[:120],
            }
        threads.append(
            Thread(
                kind="comment",
                platform_thread_id=comment_id,
                peer=_user(_first(entry, "user_info", "user")),
                item=thread_item,
                messages=[Message(platform_msg_id=comment_id, direction="in", text=text, sent_at=iso_time(entry.get("time")))],
            )
        )
    return threads


def card(item: Item) -> dict:
    """浏览时交给控制面判断的一条内容。"""
    return {
        "title": item.title,
        "author": item.author_name,
        "summary": item.content or item.title,
        "kind": "video" if item.extra.get("kind") == "video" else "post",
        "url": item.url,
    }
