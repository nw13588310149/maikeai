"""任务载荷里的数据结构。时间字段在 JSON 里是 ISO 字符串或 null。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

PUBLISH_FORMATS = ("image_text", "video")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class PayloadError(ValueError):
    """任务载荷不合规：缺字段或类型不对。执行端按 internal 上报失败，不会去碰平台页面。"""


def _extra(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


@dataclass
class UserRef:
    platform_uid: str
    nickname: str
    avatar_url: str | None = None
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "platform_uid": self.platform_uid,
            "nickname": self.nickname,
            "avatar_url": self.avatar_url,
            "extra": self.extra or {},
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "UserRef":
        data = data or {}
        return cls(
            platform_uid=str(data.get("platform_uid") or ""),
            nickname=str(data.get("nickname") or ""),
            avatar_url=data.get("avatar_url"),
            extra=_extra(data.get("extra")),
        )


@dataclass
class Item:
    platform_item_id: str
    url: str
    title: str
    content: str
    author_uid: str
    author_name: str
    like_count: int
    comment_count: int
    published_at: str | None
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "platform_item_id": self.platform_item_id,
            "url": self.url,
            "title": self.title,
            "content": self.content,
            "author_uid": self.author_uid,
            "author_name": self.author_name,
            "like_count": self.like_count,
            "comment_count": self.comment_count,
            "published_at": self.published_at,
            "extra": self.extra or {},
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "Item":
        data = data or {}
        return cls(
            platform_item_id=str(data.get("platform_item_id") or ""),
            url=str(data.get("url") or ""),
            title=str(data.get("title") or ""),
            content=str(data.get("content") or ""),
            author_uid=str(data.get("author_uid") or ""),
            author_name=str(data.get("author_name") or ""),
            like_count=_int(data.get("like_count")),
            comment_count=_int(data.get("comment_count")),
            published_at=data.get("published_at"),
            extra=_extra(data.get("extra")),
        )


@dataclass
class Comment:
    platform_comment_id: str
    parent_comment_id: str | None
    user: UserRef
    content: str
    created_at: str | None
    like_count: int
    ip_location: str | None
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "platform_comment_id": self.platform_comment_id,
            "parent_comment_id": self.parent_comment_id,
            "user": self.user.as_dict(),
            "content": self.content,
            "created_at": self.created_at,
            "like_count": self.like_count,
            "ip_location": self.ip_location,
            "extra": self.extra or {},
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "Comment":
        data = data or {}
        parent = data.get("parent_comment_id")
        return cls(
            platform_comment_id=str(data.get("platform_comment_id") or ""),
            parent_comment_id=None if parent in (None, "") else str(parent),
            user=UserRef.from_dict(data.get("user")),
            content=str(data.get("content") or ""),
            created_at=data.get("created_at"),
            like_count=_int(data.get("like_count")),
            ip_location=data.get("ip_location"),
            extra=_extra(data.get("extra")),
        )


@dataclass
class Profile:
    """账号资料。extra 里的 surfaces 记两个操作面各自有没有登录态（契约第 23.2 节）：{"surfaces": {"creator": bool, "web": bool}}。"""

    platform_uid: str
    nickname: str
    avatar_url: str | None = None
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "platform_uid": self.platform_uid,
            "nickname": self.nickname,
            "avatar_url": self.avatar_url,
            "extra": self.extra or {},
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "Profile":
        data = data or {}
        return cls(
            platform_uid=str(data.get("platform_uid") or ""),
            nickname=str(data.get("nickname") or ""),
            avatar_url=data.get("avatar_url"),
            extra=_extra(data.get("extra")),
        )

    def surfaces(self) -> dict:
        found = self.extra.get("surfaces") if isinstance(self.extra, dict) else None
        return dict(found) if isinstance(found, dict) else {}


@dataclass
class SendResult:
    """写任务的结果。url 只有 publish 任务上报：适配器拿得到作品地址就填，拿不到留空串。"""

    state: str
    platform_ref: str | None = None
    error_code: str | None = None
    error: str | None = None
    url: str = ""

    def as_dict(self) -> dict:
        return {
            "state": self.state,
            "platform_ref": self.platform_ref,
            "error_code": self.error_code,
            "error": self.error,
        }

    def as_publish_dict(self) -> dict:
        """publish 任务的结果：SendResult 的四个字段再加 url。"""
        data = self.as_dict()
        data["url"] = str(self.url or "")
        return data

    @classmethod
    def from_dict(cls, data: dict | None) -> "SendResult":
        data = data or {}
        return cls(
            state=str(data.get("state") or "failed"),
            platform_ref=data.get("platform_ref"),
            error_code=data.get("error_code"),
            error=data.get("error"),
            url=str(data.get("url") or ""),
        )


BROWSE_ACTIONS = ("like", "favorite", "follow", "comment")
# 浏览里一个动作做成之后，记到 BrowseResult 的哪个计数上。
BROWSE_COUNTERS = {"like": "liked", "favorite": "favorited", "follow": "followed", "comment": "commented"}


@dataclass
class BrowseTarget:
    """浏览里一个动作的对象。kind 是 post / comment / user。"""

    kind: str
    title: str = ""
    author: str = ""
    url: str = ""

    def as_dict(self) -> dict:
        return {"kind": self.kind, "title": self.title, "author": self.author, "url": self.url}


@dataclass
class BrowseAction:
    """浏览里做的一个写动作（契约第 28.5 节）。state 是 done / failed / uncertain。"""

    action: str
    state: str
    reason: str
    target: BrowseTarget
    text: str | None = None
    artifact_id: Any = None
    error: str | None = None

    def as_dict(self) -> dict:
        data = {
            "action": self.action,
            "state": self.state,
            "reason": self.reason,
            "target": self.target.as_dict(),
        }
        if self.text is not None:
            data["text"] = self.text
        if self.artifact_id is not None:
            data["artifact_id"] = self.artifact_id
        if self.error:
            data["error"] = self.error
        return data


@dataclass
class BrowseResult:
    """一次浏览做了什么（契约第 28.5 节）。

    minutes 是实际浏览的分钟数，四舍五入成整数，不足一分钟按一分钟。浏览中途出错时，已经记下的部分照常上报。
    topics 只用来拼 summary，不上报。
    """

    minutes: int = 0
    viewed: int = 0
    liked: int = 0
    favorited: int = 0
    followed: int = 0
    commented: int = 0
    summary: str = ""
    actions: list[BrowseAction] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)

    def describe(self) -> str:
        if self.topics:
            head = "按「" + "、".join(self.topics) + "」"
        else:
            head = "在推荐里"
        text = f"{head}看了 {self.viewed} 条内容"
        done = []
        for label, count in (("点赞", self.liked), ("收藏", self.favorited), ("关注", self.followed), ("评论", self.commented)):
            if count:
                done.append(f"{label} {count}")
        if done:
            return text + "，" + "、".join(done)
        return text + "，没有互动"

    def as_dict(self) -> dict:
        return {
            "minutes": self.minutes,
            "viewed": self.viewed,
            "liked": self.liked,
            "favorited": self.favorited,
            "followed": self.followed,
            "commented": self.commented,
            "summary": self.summary or self.describe(),
            "actions": [item.as_dict() for item in self.actions],
        }


def clean_topics(values: Any) -> list[str]:
    """浏览任务的话题：只留非空字符串，去掉首尾空白和重复的。"""
    cleaned: list[str] = []
    if not isinstance(values, list):
        return cleaned
    for value in values:
        topic = str(value or "").strip()
        if topic and topic not in cleaned:
            cleaned.append(topic)
    return cleaned


def _field(data: dict, key: str, where: str) -> Any:
    if key not in data or data[key] is None:
        raise PayloadError(f"发布任务的数据不完整：{where} 缺少 {key}")
    return data[key]


def _text_field(data: dict, key: str, where: str) -> str:
    value = _field(data, key, where)
    if not isinstance(value, str):
        raise PayloadError(f"发布任务的数据不正确：{where}.{key} 应该是字符串")
    return value


@dataclass
class FileRef:
    """发布任务引用的一个素材文件。path 是执行端下载到本机之后填的本地路径，载荷里没有。"""

    asset_id: int | str
    name: str
    mime: str
    size: int
    sha256: str
    path: str = ""

    def as_dict(self) -> dict:
        return {
            "asset_id": self.asset_id,
            "name": self.name,
            "mime": self.mime,
            "size": self.size,
            "sha256": self.sha256,
            "path": self.path,
        }

    @classmethod
    def from_dict(cls, data: Any, where: str = "file") -> "FileRef":
        """从载荷里的一个文件引用构造。载荷不可信：缺字段、类型不对都抛 PayloadError，不猜默认值。"""
        if not isinstance(data, dict):
            raise PayloadError(f"发布任务的数据不正确：{where} 应该是一个文件引用对象")
        asset_id = _field(data, "asset_id", where)
        if isinstance(asset_id, bool) or not isinstance(asset_id, (int, str)):
            raise PayloadError(f"发布任务的数据不正确：{where}.asset_id 应该是整数或字符串")
        if isinstance(asset_id, str):
            asset_id = asset_id.strip()
        if asset_id == "" or (isinstance(asset_id, int) and asset_id <= 0):
            raise PayloadError(f"发布任务的数据不正确：{where}.asset_id 不能为空")
        size = _field(data, "size", where)
        if isinstance(size, bool) or not isinstance(size, int):
            raise PayloadError(f"发布任务的数据不正确：{where}.size 应该是整数（字节数）")
        if size <= 0:
            raise PayloadError(f"发布任务的数据不正确：{where}.size 应该大于 0")
        digest = _text_field(data, "sha256", where).strip().lower()
        if not _SHA256.fullmatch(digest):
            raise PayloadError(f"发布任务的数据不正确：{where}.sha256 应该是 64 位十六进制")
        return cls(
            asset_id=asset_id,
            name=_text_field(data, "name", where).strip(),
            mime=_text_field(data, "mime", where).strip().lower(),
            size=size,
            sha256=digest,
        )


def clean_hashtags(values: list[str]) -> list[str]:
    """话题统一成不带 # 的写法：去掉首尾空白和开头的 #，空的和重复的不要。"""
    cleaned: list[str] = []
    for value in values:
        tag = value.strip().lstrip("#＃").strip()
        if tag and tag not in cleaned:
            cleaned.append(tag)
    return cleaned


@dataclass
class PublishPost:
    """一条要发布的内容（契约第 18 节）。图文用 images，视频用 video；cover 可以没有。"""

    format: str
    title: str
    body: str
    hashtags: list[str] = field(default_factory=list)
    images: list[FileRef] = field(default_factory=list)
    video: FileRef | None = None
    cover: FileRef | None = None
    declare_ai: bool = False

    def media(self) -> list[FileRef]:
        """要放进平台「选择文件」里的文件：图文是全部图片（按顺序），视频是那一个视频。"""
        if self.format == "video":
            return [self.video] if self.video is not None else []
        return list(self.images)

    def files(self) -> list[FileRef]:
        """这条内容引用的全部文件（图片、视频、封面），发布前都要下载到本机。"""
        found = list(self.images)
        if self.video is not None:
            found.append(self.video)
        if self.cover is not None:
            found.append(self.cover)
        return found

    def as_dict(self) -> dict:
        return {
            "format": self.format,
            "title": self.title,
            "body": self.body,
            "hashtags": list(self.hashtags),
            "images": [ref.as_dict() for ref in self.images],
            "video": self.video.as_dict() if self.video is not None else None,
            "cover": self.cover.as_dict() if self.cover is not None else None,
            "declare_ai": self.declare_ai,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "PublishPost":
        """从载荷的 post 构造。载荷不可信：缺字段、类型不对、内容形式和文件对不上都抛 PayloadError。"""
        if not isinstance(data, dict):
            raise PayloadError("发布任务的数据不正确：post 应该是一个对象")
        kind = _text_field(data, "format", "post")
        if kind not in PUBLISH_FORMATS:
            raise PayloadError("发布任务的数据不正确：post.format 只能是 image_text 或 video")
        title = _text_field(data, "title", "post").strip()
        body = _text_field(data, "body", "post").replace("\r\n", "\n").replace("\r", "\n").strip()
        tags = data.get("hashtags")
        if tags is None:
            tags = []
        if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
            raise PayloadError("发布任务的数据不正确：post.hashtags 应该是字符串列表")
        raw_images = data.get("images")
        if raw_images is None:
            raw_images = []
        if not isinstance(raw_images, list):
            raise PayloadError("发布任务的数据不正确：post.images 应该是文件引用列表")
        images = [FileRef.from_dict(raw, f"post.images[{index}]") for index, raw in enumerate(raw_images)]
        video = None
        if data.get("video") is not None:
            video = FileRef.from_dict(data["video"], "post.video")
        cover = None
        if data.get("cover") is not None:
            cover = FileRef.from_dict(data["cover"], "post.cover")
        declare_ai = data.get("declare_ai")
        if declare_ai is None:
            declare_ai = False
        if not isinstance(declare_ai, bool):
            raise PayloadError("发布任务的数据不正确：post.declare_ai 应该是 true 或 false")
        # 内容形式决定必须有哪些文件：图文至少一张图，视频必须有视频文件。
        if kind == "image_text" and not images:
            raise PayloadError("发布任务的数据不完整：图文内容至少要有一张图片（post.images）")
        if kind == "video" and video is None:
            raise PayloadError("发布任务的数据不完整：视频内容缺少视频文件（post.video）")
        return cls(
            format=kind,
            title=title,
            body=body,
            hashtags=clean_hashtags(tags),
            images=images,
            video=video,
            cover=cover,
            declare_ai=declare_ai,
        )

    @classmethod
    def from_payload(cls, payload: Any) -> "PublishPost":
        """从 publish 任务的整个载荷 `{publication_id, post}` 里取出 post 并构造。"""
        if not isinstance(payload, dict):
            raise PayloadError("发布任务的数据不正确：载荷应该是一个对象")
        return cls.from_dict(_field(payload, "post", "载荷"))


@dataclass
class Message:
    platform_msg_id: str
    direction: str
    text: str
    sent_at: str | None

    def as_dict(self) -> dict:
        return {
            "platform_msg_id": self.platform_msg_id,
            "direction": self.direction,
            "text": self.text,
            "sent_at": self.sent_at,
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "Message":
        data = data or {}
        return cls(
            platform_msg_id=str(data.get("platform_msg_id") or ""),
            direction=str(data.get("direction") or "in"),
            text=str(data.get("text") or ""),
            sent_at=data.get("sent_at"),
        )


@dataclass
class Thread:
    kind: str
    platform_thread_id: str
    peer: UserRef
    item: dict | None
    messages: list[Message] = field(default_factory=list)

    def as_dict(self) -> dict:
        item = None
        if self.item:
            item = {
                "platform_item_id": self.item.get("platform_item_id"),
                "url": self.item.get("url"),
                "title": self.item.get("title"),
            }
        return {
            "kind": self.kind,
            "platform_thread_id": self.platform_thread_id,
            "peer": self.peer.as_dict(),
            "item": item,
            "messages": [m.as_dict() for m in self.messages],
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "Thread":
        data = data or {}
        return cls(
            kind=str(data.get("kind") or "dm"),
            platform_thread_id=str(data.get("platform_thread_id") or ""),
            peer=UserRef.from_dict(data.get("peer")),
            item=data.get("item") if isinstance(data.get("item"), dict) else None,
            messages=[Message.from_dict(m) for m in (data.get("messages") or [])],
        )


def to_plain(obj: Any) -> Any:
    if hasattr(obj, "as_dict"):
        return obj.as_dict()
    if isinstance(obj, list):
        return [to_plain(x) for x in obj]
    if isinstance(obj, dict):
        return {k: to_plain(v) for k, v in obj.items()}
    return obj
