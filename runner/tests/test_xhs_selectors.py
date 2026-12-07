"""小红书适配器的静态检查：选择器文件、能力声明、probe 清单、来源声明，以及「不碰签名、不自己发请求」的底线。

不开浏览器，不连任何网络。选择器本身是不是对真实页面有效，要等校准（docs/适配器验证记录.md）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from mkrunner.adapters import get_registry
from mkrunner.adapters.base import CAPABILITIES
from mkrunner.selectors import SelectorMap

PACKAGE = Path(__file__).resolve().parents[1] / "mkrunner" / "adapters" / "xhs"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "xhs"
GROUPS = {
    # 契约第 23.3 节固定的分组，加上第 28.6 节补充的 feed、user，和小红书通知页用的 inbox。
    "login", "captcha", "toast", "nav", "publish", "search", "post", "comments", "reply", "comment", "feed", "user", "inbox",
}
# 契约第 23.3、28.6 节和基类流程点名要的键。
REQUIRED = {
    "login.qr", "login.scanned", "login.refresh", "login.to_qr", "login.wall",
    "captcha.mask", "toast.rate", "toast.restricted", "toast.error",
    "nav.creator", "nav.profile",
    "feed.item", "search.item", "search.link",
    "post.like", "post.liked", "post.favorite", "post.favorited", "post.follow", "post.following", "post.missing",
    "user.follow", "user.following",
    "comments.list", "comments.item", "comment.input", "comment.submit", "comment.reply",
    "comment.image", "comment.image_input", "comment.image_preview",
    "reply.input", "reply.submit", "reply.image", "reply.image_input", "reply.image_preview",
    "publish.title", "publish.body", "publish.submit", "publish.files_image", "publish.files_video",
    "publish.upload_done", "publish.upload_error", "publish.declare_ai",
}
KEY_IN_CODE = re.compile(r"[\"']((?:%s)\.[a-z_]+)[\"']" % "|".join(sorted(GROUPS)))


def _selectors() -> dict:
    return json.loads((PACKAGE / "selectors.json").read_text(encoding="utf-8"))


def _sources() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(PACKAGE.glob("*.py"))}


def test_selector_file_loads_and_has_required_keys():
    data = _selectors()
    assert isinstance(data, dict) and data
    for key, value in data.items():
        assert key.split(".", 1)[0] in GROUPS, key
        candidates = value if isinstance(value, list) else [value]
        assert candidates and all(isinstance(item, str) and item.strip() for item in candidates), key
        assert len(set(candidates)) == len(candidates), f"{key} 的候选有重复"
    assert REQUIRED <= set(data), sorted(REQUIRED - set(data))
    mapping = SelectorMap(data)
    assert mapping.candidates("post.like") == data["post.like"]
    # 带占位的模板键只有按编号找评论这一个。
    templated = sorted(key for key, value in data.items() if "{id}" in json.dumps(value))
    assert templated == ["comments.by_id"]


def test_every_key_used_in_code_is_configured():
    data = _selectors()
    used: set[str] = set()
    for text in _sources().values():
        used.update(KEY_IN_CODE.findall(text))
    # f"{prefix}.input" 这种拼出来的键单独列出。
    used.update({"comment.input", "comment.submit", "reply.input", "reply.submit"})
    missing = sorted(key for key in used if key not in data)
    assert missing == [], missing


def test_capabilities_and_probe_pages(monkeypatch):
    monkeypatch.setenv("MK_XHS_WEB_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("MK_XHS_CREATOR_URL", "http://127.0.0.2:9")
    adapter = get_registry(reload=True)["xhs"]
    assert adapter.platform == "xhs"
    assert adapter.capabilities <= CAPABILITIES
    assert "dm" not in adapter.capabilities
    assert adapter.capabilities == {"search", "user_posts", "comments", "reply", "comment", "inbox", "publish", "browse", "like", "favorite", "follow"}
    assert adapter.selectors_file == PACKAGE / "selectors.json"
    data = _selectors()
    mapping = SelectorMap(data)
    pages = adapter.probe_pages()
    assert [page.name for page in pages] == ["creator-login", "creator-publish", "web-home", "search", "note", "user", "notification"]
    covered: set[str] = set()
    for page in pages:
        assert page.surface in ("creator", "web")
        assert page.url.startswith("http://127.0.0.2:9" if page.surface == "creator" else "http://127.0.0.1:9"), page.url
        keys = [key for key in mapping.keys() if any(key == g or key.startswith(g + ".") for g in page.groups)]
        required = [key for key in keys if key not in page.optional]
        assert required or page.name == "creator-login", page.name
        assert set(page.optional) <= set(data), sorted(set(page.optional) - set(data))
        covered.update(keys)
    # 除了只在流程里用到的几个状态键，每个键都至少在一个页面上被核对。
    assert sorted(set(data) - covered) == [], sorted(set(data) - covered)


def test_no_signing_no_self_made_requests_no_fingerprint():
    """底线（契约第 23.1 节）：适配器里没有签名、没有自己发的请求、没有改指纹、没有绕验证码。"""
    banned = [
        r"\bfetch\s*\(",
        r"XMLHttpRequest",
        r"\.evaluate\s*\(",
        r"add_init_script",
        r"\.request\.(get|post)",
        r"\bhttpx\b",
        r"\brequests\b",
        r"x-s\b",
        r"x-t\b",
        r"X-s",
        r"\bsign\(",
        r"x_s_common",
        r"\ba1\b",
        r"webId",
        r"navigator\.",
        r"user_agent",
        r"set_extra_http_headers",
        r"__INITIAL_STATE__\s*[\.\[]",
    ]
    for name, text in _sources().items():
        code = "\n".join(line for line in text.splitlines() if not line.strip().startswith("#"))
        for pattern in banned:
            assert not re.search(pattern, code), f"{name} 里出现了不允许的写法：{pattern}"


def test_headers_declare_sources_and_status():
    sources = _sources()
    for name in ("engage.py", "publish.py", "__init__.py"):
        head = sources[name].split('"""', 2)[1]
        assert "本文件有修改" in head, name
        assert "Apache-2.0" in head, name
        assert "795641f9ef051d8514b0ded54caf5a1658ce01b2" in head, name
    assert "ea113097bd14956975129f0008ecccd221d02218" in sources["publish.py"]
    assert "MIT" in sources["publish.py"]
    everything = "\n".join(sources.values()) + (PACKAGE / "selectors.json").read_text(encoding="utf-8")
    assert "真实平台已支持" not in everything
    assert "xhs_uploader" not in everything.replace("uploader/xhs_uploader/ 走签名接口，没有看也没有搬", "")
    # 每个假设页面开头都写明「按假设写的，不是真实页面，校准后替换」。
    files = [path for path in FIXTURES.iterdir() if path.suffix in (".html", ".js", ".py", ".svg")]
    assert len(files) >= 10
    for path in files:
        assert "按假设写的，不是真实页面，校准后替换" in path.read_text(encoding="utf-8")[:600], path.name
