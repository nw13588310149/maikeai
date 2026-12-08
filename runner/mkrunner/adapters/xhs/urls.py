"""小红书的入口地址和页面自己会请求的接口路径（契约第 23.2 节：地址只写在这里）。

两个操作面：创作服务平台（发布）和网页版主站（浏览、搜索、评论、互动）。
接口路径只用来认出「页面自己发出的请求」的响应（ResponseHub），执行端从不自己请求这些地址。
入口地址取自参考仓库 xiaohongshu-mcp（Apache-2.0）和 social-auto-upload（MIT）的写法，都没有用真实账号校准过。
"""

from __future__ import annotations

import os
from urllib.parse import quote, urlencode, urlsplit

DEFAULT_WEB = "https://www.xiaohongshu.com"
DEFAULT_CREATOR = "https://creator.xiaohongshu.com"

# 页面自己发出的请求，按路径片段认。
API_ME = "/api/sns/web/v2/user/me"
API_CREATOR_ME = "/api/galaxy/user/info"
API_HOMEFEED = "/api/sns/web/v1/homefeed"
API_SEARCH = "/api/sns/web/v1/search/notes"
API_USER_POSTED = "/api/sns/web/v1/user_posted"
API_COMMENTS = "/api/sns/web/v2/comment/page"
API_COMMENT_POST = "/api/sns/web/v1/comment/post"
API_LIKE = "/api/sns/web/v1/note/like"
API_COLLECT = "/api/sns/web/v1/note/collect"
API_FOLLOW = "/api/sns/web/v1/user/follow"
API_MENTIONS = "/api/sns/web/v1/you/mentions"
API_PUBLISH = "/web_api/sns/v2/note"

# 小红书把可疑会话带到这两个路径（参考 xiaohongshu-mcp page_check.go）。
CAPTCHA_PATH = "/website-login/captcha"
WEB_LOGIN_PATH = "/website-login"
CREATOR_LOGIN_PATH = "/login"
PUBLISH_PATH = "/publish/publish"
PUBLISH_SUCCESS_PATH = "/publish/success"


def _base(name: str, default: str) -> str:
    """入口根地址。环境变量只给自动化测试指向本机假设页面用，正式运行不设置。"""
    raw = os.environ.get(name, "").strip()
    return (raw or default).rstrip("/")


def web_base() -> str:
    return _base("MK_XHS_WEB_URL", DEFAULT_WEB)


def creator_base() -> str:
    return _base("MK_XHS_CREATOR_URL", DEFAULT_CREATOR)


def web(path: str) -> str:
    return web_base() + path


def creator(path: str) -> str:
    return creator_base() + path


def home() -> str:
    """网页版首页（推荐流）。没登录时页面会弹出扫码登录框。"""
    return web("/explore")


def search(keyword: str) -> str:
    return web("/search_result?" + urlencode({"keyword": keyword or "", "source": "web_explore_feed", "type": "51"}))


def note(note_id: str, xsec_token: str = "", source: str = "pc_feed") -> str:
    """笔记详情页。网页版打开笔记要带上列表里给的 xsec_token，没有时只能裸开（可能打不开）。"""
    path = "/explore/" + quote(str(note_id or ""), safe="")
    if not xsec_token:
        return web(path)
    return web(path + "?" + urlencode({"xsec_token": xsec_token, "xsec_source": source}))


def profile(uid: str, xsec_token: str = "") -> str:
    path = "/user/profile/" + quote(str(uid or ""), safe="")
    if not xsec_token:
        return web(path)
    return web(path + "?" + urlencode({"xsec_token": xsec_token, "xsec_source": "pc_note"}))


def notifications() -> str:
    return web("/notification")


def publish() -> str:
    return creator(PUBLISH_PATH + "?source=official")


def _path(url: str) -> str:
    try:
        return urlsplit(url).path.rstrip("/") or "/"
    except ValueError:
        return ""


def _host(url: str) -> str:
    try:
        return urlsplit(url).netloc.lower()
    except ValueError:
        return ""


def on_creator(url: str) -> bool:
    return _host(url) == _host(creator_base())


def is_captcha_url(url: str) -> bool:
    path = _path(url)
    return path == CAPTCHA_PATH or path.startswith(CAPTCHA_PATH + "/")


def is_login_url(url: str) -> bool:
    """被带到了登录页。安全验证页不算（单独按验证码处理）；只认路径，不看查询串。"""
    if is_captcha_url(url):
        return False
    path = _path(url)
    if path == WEB_LOGIN_PATH or path.startswith(WEB_LOGIN_PATH + "/"):
        return True
    return on_creator(url) and path == CREATOR_LOGIN_PATH


def is_publish_success_url(url: str) -> bool:
    return on_creator(url) and _path(url).startswith(PUBLISH_SUCCESS_PATH)


def path_has(url: str, fragment: str) -> bool:
    return fragment in _path(url)


def note_id_from(url: str) -> str:
    """从笔记地址（/explore/<id> 或 /search_result/<id>）里取出笔记编号。"""
    path = _path(url)
    for prefix in ("/explore/", "/search_result/", "/discovery/item/"):
        if prefix in path:
            return path.split(prefix, 1)[1].split("/", 1)[0]
    return ""


def uid_from(url: str) -> str:
    path = _path(url)
    if "/user/profile/" not in path:
        return ""
    return path.split("/user/profile/", 1)[1].split("/", 1)[0]
