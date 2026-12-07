"""把库里的行还原成下发给执行端的结构（契约第 6 节「任务种类」）。

采集时把执行端上报的 `Item` / `Comment` / `UserRef` 拆进 `items`、`leads` 表；
发送时由这里原样拼回去，`extra` 一字不改地带回（那是适配器重新找到这条内容要用的参数）。

函数签名由总控定，实现归「调度」任务；签名需要调整时在交付说明里提出。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..content.assets import asset_ref, get_asset
from ..core.errors import AppError
from ..core.util import iso
from . import consts
from .models import Item, Lead, OutreachAction


def _file_ref(asset) -> dict[str, Any]:
    """执行端用的文件引用（与 content.publishing.file_ref 同形；本地写一份避免循环导入）。"""
    return {"asset_id": asset.id, "name": asset.name, "mime": asset.mime, "size": int(asset.size or 0), "sha256": asset.sha256}


def item_payload(item: Item) -> dict[str, Any]:
    """`Item = {platform_item_id, url, title, content, author_uid, author_name, like_count, comment_count, published_at, extra}`。"""
    return {
        "platform_item_id": item.platform_item_id,
        "url": item.url,
        "title": item.title,
        "content": item.content,
        "author_uid": item.author_uid,
        "author_name": item.author_name,
        "like_count": int(item.like_count or 0),
        "comment_count": int(item.comment_count or 0),
        "published_at": iso(item.published_at),
        "extra": item.extra or {},
    }


def user_payload(lead: Lead) -> dict[str, Any]:
    """`UserRef = {platform_uid, nickname, avatar_url, extra}`，取自线索的 `platform_uid / nickname / avatar_url / user_extra`。"""
    return {
        "platform_uid": lead.platform_uid,
        "nickname": lead.nickname,
        "avatar_url": lead.avatar_url,
        "extra": lead.user_extra or {},
    }


def comment_payload(lead: Lead) -> dict[str, Any]:
    """`Comment = {platform_comment_id, parent_comment_id, user, content, created_at, like_count, ip_location, extra}`。

    `created_at` 取 `content_at`（ISO 字符串或 None），`extra` 取 `comment_extra`。只用于 `source=comment` 的线索。
    """
    return {
        "platform_comment_id": lead.platform_comment_id,
        "parent_comment_id": lead.parent_comment_id,
        "user": user_payload(lead),
        "content": lead.content,
        "created_at": iso(lead.content_at),
        "like_count": int(lead.like_count or 0),
        "ip_location": lead.ip_location,
        "extra": lead.comment_extra or {},
    }


def action_image_refs(db: Session, action: OutreachAction) -> list[dict[str, Any]]:
    """动作附图的 FileRef 列表（下发给执行端）。素材被删或不存在时跳过。"""
    if action.kind not in consts.ACTION_IMAGE_KINDS:
        return []
    refs: list[dict[str, Any]] = []
    for asset_id in list(action.image_ids or ())[: consts.MAX_COMMENT_IMAGES]:
        try:
            asset = get_asset(db, action.workspace_id, int(asset_id), include_deleted=True)
        except Exception:
            continue
        if asset.kind != "image":
            continue
        refs.append(_file_ref(asset))
    return refs


def action_images_out(db: Session, action: OutreachAction) -> list[dict[str, Any]]:
    """商家端接口里的附图：AssetRef 列表。"""
    if action.kind not in consts.ACTION_IMAGE_KINDS:
        return []
    out: list[dict[str, Any]] = []
    for asset_id in list(action.image_ids or ())[: consts.MAX_COMMENT_IMAGES]:
        try:
            asset = get_asset(db, action.workspace_id, int(asset_id))
        except Exception:
            continue
        if asset.kind != "image":
            continue
        out.append(asset_ref(asset))
    return out


def resolve_image_ids(db: Session, workspace_id: int, kind: str, image_ids: list[int] | None) -> list[int]:
    """校验并规范化附图 id：只收图片、属于本工作区、去重、最多 MAX_COMMENT_IMAGES 张。"""
    if kind not in consts.ACTION_IMAGE_KINDS:
        if image_ids:
            raise AppError("私信不能带图片", code="images_not_allowed", fields={"image_ids": "私信不能带图片"})
        return []
    if not image_ids:
        return []
    ids = list(dict.fromkeys(int(value) for value in image_ids))
    if len(ids) > consts.MAX_COMMENT_IMAGES:
        raise AppError(
            f"评论一次最多带 {consts.MAX_COMMENT_IMAGES} 张图",
            code="too_many_images",
            fields={"image_ids": f"最多 {consts.MAX_COMMENT_IMAGES} 张"},
        )
    cleaned: list[int] = []
    for asset_id in ids:
        asset = get_asset(db, workspace_id, asset_id)
        if asset.kind != "image":
            raise AppError("附图只能选图片素材", code="invalid_image", fields={"image_ids": "只能选图片"})
        cleaned.append(asset.id)
    return cleaned


def inbox_reply_payload(action: OutreachAction, target: dict[str, Any], *, images: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """回复别人在我作品下的评论：作品和评论都取自起草时记在动作 target 里的通知内容。"""
    if not target.get("url") or not target.get("comment_id"):
        raise AppError("不知道回复哪条评论，无法下发发送任务", code="payload_missing")
    item = {
        "platform_item_id": str(target.get("item_id") or ""),
        "url": target["url"],
        "title": target.get("title") or "",
        "content": "",
        "author_uid": "",
        "author_name": "",
        "like_count": 0,
        "comment_count": 0,
        "published_at": None,
        "extra": {},
    }
    comment = {
        "platform_comment_id": str(target["comment_id"]),
        "parent_comment_id": None,
        "user": {"platform_uid": action.target_uid, "nickname": action.target_name, "avatar_url": None, "extra": {}},
        "content": target.get("comment") or "",
        "created_at": None,
        "like_count": 0,
        "ip_location": None,
        "extra": {},
    }
    out = {"action_id": action.id, "item": item, "comment": comment, "text": action.text}
    if images:
        out["images"] = images
    return out


def write_job_payload(db: Session, action: OutreachAction) -> dict[str, Any]:
    """一条触达动作对应的写任务载荷。

    `reply` → `{action_id, item, comment, text, images?}`；`comment` → `{action_id, item, text, images?}`；
    `dm` → `{action_id, user, text, item}`（`item` 可为 None）。
    缺少必要的数据（线索或内容已被清理）时抛 AppError，调用方把这条动作记为失败，不下发。
    """
    lead = db.get(Lead, action.lead_id) if action.lead_id else None
    target = action.target if isinstance(action.target, dict) else None
    images = action_image_refs(db, action)
    if action.conversation_id and action.kind == "reply":
        return inbox_reply_payload(action, target or {}, images=images or None)
    if lead is None and target and action.kind == "comment":
        if not target.get("url"):
            raise AppError("不知道评论哪条内容，无法下发发送任务", code="payload_missing")
        item = {
            "platform_item_id": "",
            "url": target["url"],
            "title": target.get("title") or "",
            "content": "",
            "author_uid": "",
            "author_name": target.get("author") or "",
            "like_count": 0,
            "comment_count": 0,
            "published_at": None,
            "extra": {},
        }
        out = {"action_id": action.id, "item": item, "text": action.text}
        if images:
            out["images"] = images
        return out
    if lead is None:
        raise AppError("线索不存在，无法下发发送任务", code="payload_missing")
    item = db.get(Item, lead.item_id) if lead.item_id else None
    if action.kind in ("reply", "comment") and item is None:
        raise AppError("内容不存在，无法下发发送任务", code="payload_missing")
    if action.kind == "reply":
        if lead.source != "comment":
            raise AppError("回复评论缺少评论数据", code="payload_missing")
        out = {"action_id": action.id, "item": item_payload(item), "comment": comment_payload(lead), "text": action.text}
        if images:
            out["images"] = images
        return out
    if action.kind == "comment":
        out = {"action_id": action.id, "item": item_payload(item), "text": action.text}
        if images:
            out["images"] = images
        return out
    if action.kind == "dm":
        return {"action_id": action.id, "user": user_payload(lead), "text": action.text, "item": item_payload(item) if item else None}
    raise AppError("不支持的触达类型", code="payload_unsupported")
