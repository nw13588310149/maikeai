"""平台当前真正开放的能力（契约第 23.5 节的平台开关）。

代码里声明的能力（`consts.PLATFORM_CAPABILITIES`）只说明「适配器写了」，真实平台还要管理员在站点设置
`platform_switch` 里打开才算开放。下发任务、挑账号、给界面返回能力的地方都问这里，不直接读常量。
"""

from __future__ import annotations

import os

from sqlalchemy.orm import Session

from ..core import site
from ..core.config import get_settings
from . import consts

GROUP_PUBLISH = "publish"
GROUP_ENGAGE = "engage"
# 开关按两组控制：发布一组，搜索、评论、回复、私信、收件箱一组
ENGAGE_CAPABILITIES = ("search", "user_posts", "comments", "reply", "comment", "dm", "inbox", "browse", "like", "favorite", "follow")
# 不受开关影响的平台（只在联调和测试里出现）
ALWAYS_ON = ("fake",)


def fake_enabled() -> bool:
    """假平台只在非正式环境出现；测试机上给真实商家试用时用 MK_FAKE_PLATFORM=0 关掉。"""
    return get_settings().env != "prod" and os.environ.get("MK_FAKE_PLATFORM", "1").strip() != "0"


def _group(capability: str) -> str:
    return GROUP_PUBLISH if capability == consts.CAPABILITY_PUBLISH else GROUP_ENGAGE


def switches(db: Session) -> dict[str, dict[str, bool]]:
    """读出平台开关，缺的平台和缺的键一律按关闭。"""
    raw = site.get(db, "platform_switch")
    out: dict[str, dict[str, bool]] = {}
    for platform, value in (raw if isinstance(raw, dict) else {}).items():
        value = value if isinstance(value, dict) else {}
        out[str(platform)] = {GROUP_PUBLISH: value.get(GROUP_PUBLISH) is True, GROUP_ENGAGE: value.get(GROUP_ENGAGE) is True}
    return out


def capabilities(db: Session, platform: str, *, switch: dict[str, dict[str, bool]] | None = None) -> tuple[str, ...]:
    """这个平台现在开放的能力 = 代码声明的能力 ∩ 开关打开的那几组。"""
    declared = consts.PLATFORM_CAPABILITIES.get(platform, ())
    if platform in ALWAYS_ON:
        return tuple(declared) if fake_enabled() else ()
    opened = (switch if switch is not None else switches(db)).get(platform, {})
    return tuple(item for item in declared if opened.get(_group(item)))


def has_capability(db: Session, platform: str, capability: str) -> bool:
    return capability in capabilities(db, platform)


def platforms_with(db: Session, capability: str) -> list[str]:
    """开放了某项能力的平台代码。"""
    switch = switches(db)
    return [platform for platform in consts.PLATFORM_CAPABILITIES if capability in capabilities(db, platform, switch=switch)]


def is_open(db: Session, platform: str) -> bool:
    """平台至少开放了一项能力（两组开关都关着时不让添加账号）。"""
    return bool(capabilities(db, platform))
