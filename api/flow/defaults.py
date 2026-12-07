"""对话与工作流的站点设置默认值（契约第 20 节）。

`core/site.py` 把 `SETTING_DEFAULTS` 合并进自己的 `DEFAULTS`。
本文件只放数据，不导入 `api` 的其他模块。
"""

from __future__ import annotations

from typing import Any

SETTING_DEFAULTS: dict[str, Any] = {
    "assistant": {
        # 未注册访谈：总开关与限流
        "guest_enabled": True,
        "guest_sessions_per_ip_hour": 5,
        "guest_sessions_per_day": 500,
        "guest_messages_per_session": 20,
        # 战报里「省下多少时间」的折算口径：每做一件事按多少分钟算。界面上原样展示
        "time_basis": {"image_text": 40, "video": 90, "publish": 5, "reply": 2, "screen": 0.5},
    },
}

PRIVATE_KEYS: frozenset[str] = frozenset()
