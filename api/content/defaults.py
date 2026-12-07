"""内容与媒体的站点设置默认值（契约第 20 节）。

`core/site.py` 把 `SETTING_DEFAULTS` 合并进自己的 `DEFAULTS`。
`PRIVATE_KEYS` 里的键不出现在通用的站点设置读写接口里，只走专门的管理接口。
本文件只放数据，不导入 `api` 的其他模块。
"""

from __future__ import annotations

from typing import Any

SETTING_DEFAULTS: dict[str, Any] = {
    # 配图、配音、视频生成的接入（阿里云百炼）；api_key_enc 是 crypto.encrypt_json 的密文，为空时用大模型的密钥
    "media": {
        "base_url": "",
        "api_key_enc": "",
        "image_model": "",
        "image_size": "1104*1472",
        "tts_model": "",
        "tts_voice": "",
        "video_model": "",
        "video_i2v_model": "",
        "video_resolution": "720P",
        "video_seconds": 5,
        "enabled": True,
        # 每个工作区的素材库容量（MB）
        "storage_mb": 2048,
        # 每个工作区每天最多生成几段 AI 视频。0 表示不限制。
        "video_clips_per_day": 3,
        # 生成工作台的模型清单（契约第 27 节 GenModel）。vendor_model 是服务商侧的型号名、api 是调用方式，
        # 这两项只在后台看得到，不出现在给商家的返回里。None 表示后台还没改过，用下面的 DEFAULT_GEN_MODELS
        "models": None,
    },
}

# 生成工作台的初始模型清单（阿里云百炼）。能力逐项按官方文档写，核对于 2026-12-04：
# - wan2.6-t2i 文生图：只有文生图；1–4 张；尺寸取各比例的推荐值（总像素约 1280*1280，没有 2K 档）
#   https://help.aliyun.com/zh/model-studio/text-to-image-v2-api-reference
# - wan2.6-image 图像编辑：1–4 张参考图，1–4 张结果，尺寸可写宽*高（总像素 768*768 到 2048*2048），所以有 1K、2K
#   https://help.aliyun.com/zh/model-studio/wan-image-generation-api-reference
# - wan2.7-t2v 文生视频：比例 16:9 / 9:16 / 1:1 / 4:3 / 3:4，清晰度 720P / 1080P，时长 2–15 秒
#   https://help.aliyun.com/zh/model-studio/text-to-video-api-reference
# - wan2.7-i2v-2026-04-25 图生视频（文档里只给了这个带日期的型号名）：首帧、首帧加尾帧；清晰度 720P / 1080P，时长 2–15 秒；比例跟着首帧走（这边先把图裁成所选比例）
#   https://help.aliyun.com/zh/model-studio/image-to-video-general-api-reference
# 火山方舟（型号以 doubao- 开头，走 api/media/ark.py），核对于 2026-12-04：
# - doubao-seedream-5-5 生图：文生图、参考图生图（最多 10 张，这边开 4 张）；一次一张，要几张发几次；档位 1K / 1.5K / 2K
#   https://ark.volcengine.com/region:cn-beijing/docs/image-generation-api
# - doubao-seedance-2-5 生视频：文生、首帧、首尾帧；480p–4k，4–30 秒，自带音频。1080p 是 10bit H.265，部分浏览器放不了，默认 720P
#   https://ark.volcengine.com/region:cn-beijing/docs/create-video-generation-task-api
# 方舟的单价比万相高（Seedream 每张约 0.13–0.52 元，Seedance 1080p 每 10 秒约 20–25 元），额度按这个比例定。
# 时长只开放 5、10、15 秒，额度按每 5 秒一段算。
_RATIOS = ["9:16", "3:4", "1:1", "4:3", "16:9"]
DEFAULT_GEN_MODELS: list[dict[str, Any]] = [
    {
        "id": "seedream-5.5", "name": "Seedream 5.5", "vendor": "火山方舟", "kind": "image", "modes": ["t2i", "i2i"],
        "ratios": _RATIOS, "resolutions": ["2K", "1.5K", "1K"], "seconds": [], "max_count": 4, "max_refs": 4,
        "units_each": 40, "note": "", "enabled": True, "vendor_model": "doubao-seedream-5-5-261028", "api": "image",
    },
    {
        "id": "seedance-2.5", "name": "Seedance 2.5", "vendor": "火山方舟", "kind": "video", "modes": ["t2v", "i2v", "frames"],
        "ratios": _RATIOS, "resolutions": ["720P", "1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 1,
        "units_each": 1000, "note": "", "enabled": True, "vendor_model": "doubao-seedance-2-5-260628", "api": "video",
    },
    {
        "id": "wan-t2i", "name": "万相 文生图", "vendor": "阿里云百炼", "kind": "image", "modes": ["t2i"],
        "ratios": _RATIOS, "resolutions": ["1K"], "seconds": [], "max_count": 4, "max_refs": 0,
        "units_each": 20, "note": "", "enabled": True, "vendor_model": "wan2.6-t2i", "api": "image",
    },
    {
        "id": "wan-image-edit", "name": "万相 参考图生图", "vendor": "阿里云百炼", "kind": "image", "modes": ["i2i"],
        "ratios": _RATIOS, "resolutions": ["1K", "2K"], "seconds": [], "max_count": 4, "max_refs": 4,
        "units_each": 20, "note": "", "enabled": True, "vendor_model": "wan2.6-image", "api": "image",
    },
    {
        "id": "wan-t2v", "name": "万相 文生视频", "vendor": "阿里云百炼", "kind": "video", "modes": ["t2v"],
        "ratios": _RATIOS, "resolutions": ["720P", "1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 0,
        "units_each": 300, "note": "", "enabled": True, "vendor_model": "wan2.7-t2v", "api": "video",
    },
    {
        "id": "wan-i2v", "name": "万相 图生视频", "vendor": "阿里云百炼", "kind": "video", "modes": ["i2v", "frames"],
        "ratios": _RATIOS, "resolutions": ["720P", "1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 1,
        "units_each": 300, "note": "", "enabled": True, "vendor_model": "wan2.7-i2v-2026-04-25", "api": "video",
    },
]

PRIVATE_KEYS: frozenset[str] = frozenset({"media"})

# 发布节奏的默认值（并入站点设置 limits；库里旧的 limits 没有这些键时用这里的值）
PUBLISH_LIMIT_DEFAULTS: dict[str, Any] = {
    "daily_publish": {"xhs": 3, "douyin": 3, "*": 3},
    "daily_publish_max": 10,
    "publish_gap_s": 1800,
}
