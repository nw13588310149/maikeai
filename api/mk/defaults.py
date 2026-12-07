"""营销域的站点设置默认值（契约第 5 节）。

`core/site.py` 把 `SETTING_DEFAULTS` 合并进自己的 `DEFAULTS`。
`PRIVATE_KEYS` 里的键不出现在通用的站点设置读写接口里，只走专门的管理接口。
本文件只放数据；除了纯函数库 `api.ai` 之外不导入 `api` 的其他模块。
"""

from __future__ import annotations

from typing import Any

from ..ai import default_risk_words

SETTING_DEFAULTS: dict[str, Any] = {
    # 各平台每个账号的默认发送节奏；用户可在 max 的范围内调整自己的账号
    "limits": {
        "platforms": {
            "xhs": {
                "daily_reply": 30,
                "daily_comment": 10,
                "daily_dm": 0,
                "min_gap_s": 180,
                "max_gap_s": 600,
                "read_per_hour": 30,
            },
            "douyin": {
                "daily_reply": 30,
                "daily_comment": 10,
                "daily_dm": 10,
                "min_gap_s": 180,
                "max_gap_s": 600,
                "read_per_hour": 30,
            },
            "*": {
                "daily_reply": 30,
                "daily_comment": 10,
                "daily_dm": 10,
                "min_gap_s": 180,
                "max_gap_s": 600,
                "read_per_hour": 30,
            },
        },
        "max": {"daily_reply": 80, "daily_comment": 30, "daily_dm": 30, "min_gap_s": 60},
        # 新号放量：从 warmup_from 起第 1–2 天上限 ×0.3，3–4 天 ×0.5，5–7 天 ×0.75，之后 ×1
        "warmup": [[2, 0.3], [4, 0.5], [7, 0.75]],
        "warmup_floor": 3,
    },
    # 真实平台的开关（契约第 23.5 节）：管理员用真实账号验证通过之后再打开；没列出的平台一律按关闭
    "platform_switch": {
        "xhs": {"publish": False, "engage": False},
        "douyin": {"publish": False, "engage": False},
    },
    # 执行端下载地址与版本要求
    "runner": {"windows_url": "", "version": "", "min_version": "", "notes": ""},
    # 大模型接入；api_key_enc 是 crypto.encrypt_json 的密文
    "llm": {
        "base_url": "",
        "api_key_enc": "",
        "model_score": "",
        "model_draft": "",
        # 对话模型为空时用起草模型；看图模型为空时素材分析按文件名给标签（契约第 16 节）
        "model_chat": "",
        "model_vision": "",
        "timeout": 30,
        "enabled": True,
    },
    # 敏感词、导流词与长度上限（契约第 12.7 节）：{"sensitive": [...], "diversion": {...}, "max_len": {...}}
    "risk_words": default_risk_words(),
}

PRIVATE_KEYS: frozenset[str] = frozenset({"llm"})
