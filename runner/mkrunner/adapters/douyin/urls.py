"""抖音的入口地址（契约第 23.2 节）：创作面是创作者中心，浏览面是网页版。代码其他地方不出现写死的地址。

页面路径参考 social-auto-upload（uploader/douyin_uploader/main.py）和 dsh_douyin_tools（vendor/douyin-mcp/mcp_server.py）
里打开的页面，都是未校准的初稿。CREATOR_BASE、WEB_BASE 是模块变量，测试把它们换成本机假设页面的地址。
"""

from __future__ import annotations

from urllib.parse import quote, urlencode, urlsplit

CREATOR_BASE = "https://creator.douyin.com"
WEB_BASE = "https://www.douyin.com"

# 创作者中心：根路径就是登录页，登录后会被带到 /creator-micro/ 下面。
CREATOR_LOGIN_PATHS = ("", "/", "/login")
CREATOR_PREFIX = "/creator-micro/"


def _base(value: str) -> str:
    return value.rstrip("/")


def creator(path: str = "/") -> str:
    return _base(CREATOR_BASE) + (path if path.startswith("/") else "/" + path)


def web(path: str = "/") -> str:
    return _base(WEB_BASE) + (path if path.startswith("/") else "/" + path)


def creator_login() -> str:
    return creator("/")


def creator_home() -> str:
    return creator("/creator-micro/home")


def upload_page() -> str:
    return creator("/creator-micro/content/upload")


def manage_page() -> str:
    return creator("/creator-micro/content/manage")


def web_home() -> str:
    return web("/")


def recommend_page() -> str:
    """推荐流。网页版首页默认就是推荐。"""
    return web("/?recommend=1")


def self_page() -> str:
    return web("/user/self")


def user_page(sec_uid: str) -> str:
    return web("/user/" + quote(sec_uid, safe=""))


def item_page(aweme_id: str, kind: str = "video") -> str:
    """作品页。图文作品走 /note/，视频走 /video/。"""
    head = "/note/" if kind == "note" else "/video/"
    return web(head + quote(aweme_id, safe=""))


def search_page(keyword: str, sort: str = "general", kind: str = "general") -> str:
    """搜索结果页。sort=latest 时带「最新发布」的排序参数（页面自己的地址参数，未校准）。"""
    query = {"type": kind}
    if sort == "latest":
        query["sort_type"] = "1"
    return web("/search/" + quote(keyword or "", safe="") + "?" + urlencode(query))


def on_creator(url: str) -> bool:
    return str(url or "").startswith(_base(CREATOR_BASE) + "/") or str(url or "") == _base(CREATOR_BASE)


def on_web(url: str) -> bool:
    return str(url or "").startswith(_base(WEB_BASE) + "/") or str(url or "") == _base(WEB_BASE)


def path_of(url: str, base: str) -> str:
    """地址去掉某个入口前缀之后的路径（不带查询串）。"""
    text = str(url or "")
    root = _base(base)
    if not text.startswith(root):
        return urlsplit(text).path
    rest = text[len(root):]
    return urlsplit(rest if rest.startswith("/") else "/" + rest).path


def is_creator_login(url: str) -> bool:
    """是不是创作者中心的登录页：在创作者中心，但不在 /creator-micro/ 下面。"""
    if not on_creator(url):
        return False
    path = path_of(url, CREATOR_BASE)
    return path.rstrip("/") in CREATOR_LOGIN_PATHS or not path.startswith(CREATOR_PREFIX)


def is_manage(url: str) -> bool:
    return on_creator(url) and path_of(url, CREATOR_BASE).startswith("/creator-micro/content/manage")


def sec_uid_from(url: str) -> str:
    """从主页地址 /user/<sec_uid> 里取 sec_uid；/user/self 不算。"""
    path = urlsplit(str(url or "")).path
    marker = "/user/"
    if marker not in path:
        return ""
    value = path.split(marker, 1)[1].split("/", 1)[0]
    return "" if value in ("", "self") else value
