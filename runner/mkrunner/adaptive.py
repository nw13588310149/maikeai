"""基于页面语义的本地元素发现。

选择器配置是命中页面的快速路径。页面改版导致候选全部失效时，
这里用可访问名称、角色、占位文字和稳定的元素类型做第二次查找。
它不访问远程配置，也不向平台发请求。
"""

from __future__ import annotations

import re
from typing import Any


_TEXT = {
    "login.scanned": ("扫码成功", "已扫码", "请在手机上确认", "scan successful"),
    "login.refresh": ("点击刷新", "二维码已失效", "二维码失效", "刷新二维码", "refresh"),
    "login.to_qr": ("扫码登录", "scan to log in", "qr login"),
    "login.panel": ("登录", "扫码登录", "log in", "sign in"),
    "login.wall": ("登录后即可搜索", "请先登录", "登录后查看", "log in to"),
    "login.verify": ("身份验证", "为保障账号安全", "短信验证", "security verification"),
    "captcha.mask": ("请完成下列验证后继续", "接收短信验证码", "为确保是本人操作"),
    "toast.rate": ("频繁", "太快", "操作过于频繁", "too many"),
    "toast.restricted": ("限制", "封禁", "禁言", "restricted", "banned"),
    "toast.error": ("失败", "错误", "出错", "failed", "error"),
    "nav.login": ("登录", "log in", "sign in"),
    "nav.creator": ("发布视频", "发布作品", "上传视频", "publish", "upload"),
    "nav.creator_name": ("昵称", "名称", "name"),
    "nav.creator_uid": ("抖音号", "账号", "douyin id"),
    "user.follow": ("关注", "follow"),
    "user.following": ("已关注", "互相关注", "following"),
    "user.missing": ("用户不存在", "该账号已注销", "user not found"),
    "search.empty": ("暂时没有找到相关结果", "没有找到相关", "没有结果", "no results"),
    "post.missing": ("你要观看的视频不存在", "作品不存在", "视频不存在", "该内容已被删除", "content unavailable"),
    "post.follow": ("关注", "follow"),
    "post.following": ("已关注", "互相关注", "following"),
    "post.comment_tab": ("评论", "comments"),
    "post.comment_open": ("评论", "comments"),
    # 不要用裸「加载更多」：相关推荐区常有「点击加载更多」，会误点导致跳走
    "comments.more": ("更多评论", "加载更多评论", "查看更多评论", "expand more comments"),
    "comments.empty": ("暂无评论", "还没有评论", "抢首评", "no comments"),
    "comment.box": ("留下你的精彩评论", "发表评论", "comment"),
    "comment.submit": ("发送", "发布", "评论", "send", "submit"),
    "comment.reply": ("回复", "reply"),
    "comment.image": ("图片", "照片", "image", "photo"),
    "reply.submit": ("发送", "回复", "send", "reply"),
    "reply.image": ("图片", "照片", "image", "photo"),
    "publish.tab_image": ("发布图文", "图文", "photo post", "image post"),
    "publish.cover_entry": ("选择封面", "设置封面", "编辑封面", "cover"),
    "publish.cover_done": ("完成", "保存", "done", "save"),
    "publish.declare_entry": ("请选择自主声明", "添加自主声明", "自主声明", "disclosure"),
    "publish.declare_ai": ("内容由AI生成", "内容由 AI 生成", "AI generated"),
    "publish.declare_confirm": ("确定", "确认", "confirm"),
    "publish.success": ("发布成功", "published successfully"),
    "publish.need_cover": ("请设置封面后再发布", "set a cover"),
}

_ROLE_HINTS = {
    "login.refresh": ("button", "link"),
    "login.to_qr": ("tab", "button", "link"),
    "nav.login": ("button", "link"),
    "nav.creator": ("button", "link"),
    "user.follow": ("button",),
    "user.following": ("button",),
    "post.like": ("button",),
    "post.liked": ("button",),
    "post.favorite": ("button",),
    "post.favorited": ("button",),
    "post.follow": ("button",),
    "post.following": ("button",),
    "post.comment_tab": ("tab", "button"),
    "post.comment_open": ("button",),
    "comments.more": ("button", "link"),
    "comment.submit": ("button",),
    "comment.reply": ("button",),
    "comment.image": ("button",),
    "reply.submit": ("button",),
    "reply.image": ("button",),
    "publish.tab_image": ("tab", "button"),
    "publish.cover_entry": ("button", "link"),
    "publish.cover_done": ("button",),
    "publish.declare_entry": ("button", "link"),
    "publish.declare_ai": ("radio", "checkbox", "button"),
    "publish.declare_confirm": ("button",),
    "publish.submit": ("button",),
}

_SEMANTIC_KEYS = frozenset(_TEXT) | frozenset(_ROLE_HINTS) | frozenset({
    "login.qr",
    "nav.avatar",
    "comments.list",
    "comments.item",
    "comment.mine",
    "search.item",
    "search.link",
    "user.post_item",
    "user.post_link",
    "comment.input",
    "reply.input",
    "publish.body",
    "publish.title",
    "comment.image_input",
    "reply.image_input",
    "publish.image_input",
    "publish.video_input",
    "publish.cover_input",
    "comment.image_preview",
    "reply.image_preview",
    "publish.image_item",
})


def semantic_supported(key: str) -> bool:
    return key in _SEMANTIC_KEYS and key not in _NO_SEMANTIC_KEYS


# AI 回退只给「要去点、要去填、要去读」的元素用。验证码、登录墙、提示条、已关注/已点赞这类
# 「看页面上有没有」的判断不能交给 AI：页面上本来就没有时，AI 会硬找一个出来，变成误报。
_AI_KEYS = frozenset({
    "comments.list",
    "comments.item",
    "comments.more",
    "comment.box",
    "comment.input",
    "comment.submit",
    "comment.reply",
    "comment.image",
    "comment.image_input",
    "comment.image_preview",
    "reply.input",
    "reply.submit",
    "reply.image",
    "reply.image_input",
    "reply.image_preview",
    "post.comment_tab",
    "post.comment_open",
    "post.like",
    "post.favorite",
    "post.follow",
    "user.follow",
    "search.item",
    "search.link",
    "user.post_item",
    "user.post_link",
    "publish.tab_image",
    "publish.title",
    "publish.body",
    "publish.image_input",
    "publish.video_input",
    "publish.cover_input",
    "publish.cover_entry",
    "publish.cover_done",
    "publish.declare_entry",
    "publish.declare_ai",
    "publish.declare_confirm",
    "publish.submit",
    "publish.image_item",
})

# 这些键只认配置好的选择器：提示条的字眼（失败、限制、频繁）在正常内容里也常见；
# 「已点赞 / 已关注」和「点赞 / 关注」按钮语义上分不开；「登录」字样和页头图片在登没登录时都有。
# 语义一旦误判，会把没做的事算成做过、把登着的号算成掉线。
_NO_SEMANTIC_KEYS = frozenset({
    "toast.rate",
    "toast.restricted",
    "toast.error",
    "post.liked",
    "post.favorited",
    "post.following",
    "user.following",
    "nav.login",
    "nav.avatar",
    "login.panel",
    "login.wall",
    "login.verify",
    "captcha.mask",
})


def ai_supported(key: str) -> bool:
    return key in _AI_KEYS


_ROLE_TEXT_KEYS = frozenset(_ROLE_HINTS) - frozenset({
    "post.like",
    "post.liked",
    "post.favorite",
    "post.favorited",
    "post.follow",
    "post.following",
    "post.comment_tab",
    "post.comment_open",
})


def _pattern(key: str) -> re.Pattern[str] | None:
    words = _TEXT.get(key)
    if not words:
        return None
    terms = [re.escape(word) for word in words if word]
    return re.compile("|".join(terms), re.IGNORECASE) if terms else None


def _queries(scope: Any, key: str) -> list[Any]:
    """按最稳定的页面语义组装 Locator，不依赖具体 class 名。"""
    queries: list[Any] = []
    pattern = _pattern(key)

    if key == "login.qr":
        queries.extend(
            [
                scope.get_by_role("img", name=re.compile("二维码|QR|QR code", re.IGNORECASE)),
                scope.locator("img[aria-label*='二维码'], img[alt*='二维码'], img[src*='qrcode']"),
            ]
        )
    elif key == "nav.avatar":
        queries.extend(
            [
                scope.get_by_role("img", name=re.compile("头像|avatar|profile", re.IGNORECASE)),
                scope.locator("header img, [role='banner'] img"),
            ]
        )
    elif key in {"comments.list", "comments.item", "comment.mine", "search.item", "user.post_item", "publish.manage_item"}:
        if key == "comments.list":
            queries.extend([scope.get_by_role("list"), scope.get_by_role("region", name=re.compile("评论|comments", re.IGNORECASE))])
        elif key == "comments.item":
            queries.extend([scope.get_by_role("listitem"), scope.get_by_role("article")])
        elif key == "search.item":
            queries.extend([scope.get_by_role("listitem"), scope.get_by_role("article")])
        elif key == "user.post_item":
            queries.extend([scope.get_by_role("listitem"), scope.get_by_role("article")])
        else:
            queries.extend([scope.get_by_role("listitem"), scope.get_by_role("article")])
    elif key in {"search.link", "user.post_link"}:
        queries.append(scope.locator("a[href*='/video/'], a[href*='/note/']"))
    elif key in {"comment.input", "reply.input", "publish.body"}:
        if pattern is not None:
            queries.append(scope.get_by_role("textbox", name=pattern))
        queries.extend([scope.locator("[contenteditable='true']"), scope.locator("textarea")])
    elif key == "publish.title":
        queries.extend(
            [
                scope.get_by_role("textbox", name=re.compile("标题|title", re.IGNORECASE)),
                scope.locator("input[placeholder*='标题'], input[name*='title'], input[aria-label*='标题']"),
            ]
        )
    elif key in {"comment.image_input", "reply.image_input", "publish.image_input", "publish.video_input", "publish.cover_input"}:
        queries.append(scope.locator("input[type='file']"))
    elif key in {"comment.image_preview", "reply.image_preview", "publish.image_item"}:
        queries.extend([scope.locator("img[src^='blob:']"), scope.locator("[role='img']")])
    elif key == "comments.empty":
        if pattern is not None:
            queries.append(scope.get_by_text(pattern))
    elif key == "comments.more":
        # 优先落在评论区域；名称要尽量贴近「更多评论」，避免匹配相关推荐的「点击加载更多」
        comment_scope = scope.locator("[data-e2e='comment-list'], [data-e2e*='comment'], [class*='comment']").first
        targets = [comment_scope, scope]
        exact = re.compile(r"^(更多评论|加载更多评论|查看更多评论|加载更多|load more comments?)$", re.IGNORECASE)
        for target in targets:
            queries.extend(
                [
                    target.get_by_role("button", name=exact),
                    target.get_by_role("link", name=exact),
                    target.get_by_text(exact),
                ]
            )
        if pattern is not None:
            queries.extend([scope.get_by_role("button", name=pattern), scope.get_by_text(pattern)])
    elif key in {"comment.box", "comment.reply", "reply.image", "comment.image"}:
        if pattern is not None:
            queries.append(scope.get_by_text(pattern))
    elif key in {"post.like", "post.liked"}:
        queries.extend(
            [
                scope.get_by_role("button", name=re.compile("点赞|赞|like", re.IGNORECASE)),
                scope.locator("[aria-label*='点赞'], [aria-label*='like']"),
            ]
        )
    elif key in {"post.favorite", "post.favorited"}:
        queries.extend(
            [
                scope.get_by_role("button", name=re.compile("收藏|favorite", re.IGNORECASE)),
                scope.locator("[aria-label*='收藏'], [aria-label*='favorite']"),
            ]
        )
    elif key in {"post.follow", "post.following", "user.follow", "user.following"}:
        if pattern is not None:
            queries.extend([scope.get_by_role("button", name=pattern), scope.get_by_text(pattern)])
    elif key == "post.comment_tab":
        if pattern is not None:
            queries.extend([scope.get_by_role("tab", name=pattern), scope.get_by_role("button", name=pattern), scope.get_by_text(pattern)])
    elif key == "post.comment_open":
        queries.extend(
            [
                scope.get_by_role("button", name=re.compile("评论|comment", re.IGNORECASE)),
                scope.locator("[aria-label*='评论'], [aria-label*='comment']"),
            ]
        )
    elif key in _ROLE_TEXT_KEYS and pattern is not None:
        for role in _ROLE_HINTS[key]:
            queries.append(scope.get_by_role(role, name=pattern))
        queries.append(scope.get_by_text(pattern))
    elif pattern is not None:
        queries.append(scope.get_by_text(pattern))

    return queries


async def semantic_locator(scope: Any, key: str, *, visible: bool = True, first: bool = True) -> Any:
    """从页面语义中找一个元素或一组元素，找不到返回 None。"""
    if key in _NO_SEMANTIC_KEYS:
        return None
    try:
        queries = _queries(scope, key)
    except Exception:
        return None
    for locator in queries:
        try:
            if await locator.count() == 0:
                continue
            if not visible:
                return locator.first if first else locator
            for index in range(min(await locator.count(), 30)):
                item = locator.nth(index)
                if await item.is_visible():
                    return item if first else locator
        except Exception:
            continue
    return None
