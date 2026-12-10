"""内容与媒体的站点设置默认值（契约第 20 节）。

`core/site.py` 把 `SETTING_DEFAULTS` 合并进自己的 `DEFAULTS`。
`PRIVATE_KEYS` 里的键不出现在通用的站点设置读写接口里，只走专门的管理接口。
本文件只放数据，不导入 `api` 的其他模块。
"""

from __future__ import annotations

from typing import Any

SETTING_DEFAULTS: dict[str, Any] = {
    # 配图、配音、视频生成的接入。型号名带斜杠的走聚合站 kdaiapi（kdai_base_url、kdai_api_key_enc），doubao- 开头的走火山方舟，
    # 其余走阿里云百炼；api_key_enc 是 crypto.encrypt_json 的密文，为空时用大模型的密钥。
    # 配图和视频默认用百炼的万相（和大模型同一个百炼账号，密钥现成）；聚合站的型号留在清单里，填了聚合站密钥才能用。
    # 聚合站没有语音合成，配音走百炼（tts_model 留空时配音不可用）
    "media": {
        "base_url": "",
        "api_key_enc": "",
        "image_model": "wan2.6-t2i",
        "image_size": "1104*1472",
        "tts_model": "",
        "tts_voice": "",
        "video_model": "wan2.7-t2v",
        "video_i2v_model": "wan2.7-i2v-2026-04-25",
        # 火山方舟（doubao- 开头的型号）能不能用。2026-12-10 起账户欠费，默认关：关着时这些型号在工作台上显示「暂停使用」、选不了，
        # 上面三个默认型号要是填成了 doubao- 的，也自动换回万相（api/content/mediacfg.py）。充值以后在后台打开
        "ark_enabled": False,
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

# 生成工作台的初始模型清单。排在最前的 4 个是百炼的万相（型号名不带斜杠，走 api/media/image.py、video.py），
# 带 "default": True 的是工作台和助手默认选的那个（同类里优先选它，用不了时才往下找）。能力按百炼官方文档写，核对于 2026-12-04：
# - wan2.6-t2i 文生图：只有文生图；1–4 张；尺寸取各比例的推荐值（总像素约 1280*1280，没有 2K 档）
# - wan2.6-image 图像编辑：1–4 张参考图，1–4 张结果，尺寸可写宽*高（总像素 768*768 到 2048*2048），所以有 1K、2K
# - wan2.7-t2v 文生视频：比例 16:9 / 9:16 / 1:1 / 4:3 / 3:4，清晰度 720P / 1080P，时长 2–15 秒
# - wan2.7-i2v-2026-04-25 图生视频：首帧、首帧加尾帧；清晰度 720P / 1080P，时长 2–15 秒；比例跟着首帧走（这边先把图裁成所选比例）
# 后面的走聚合站 kdaiapi（型号名带斜杠，走 api/media/kdai.py），没填聚合站密钥时显示「还没开通」。
# 能力按聚合站的型号说明写（https://kdaiapi.com/api/models/<型号>），核对于 2026-12-10；比例、清晰度、时长在发出去之前
# 还会按型号说明落到它收的值上，所以这里列的是商家能选的，不必和服务商的每一档一一对应。
# - Seedream 5.5：文生图用 /text-to-image，带参考图自动换成 /edit（1–10 张，这边开 4 张）；固定几档尺寸，1K / 1.5K / 2K 都有
# - Nano Banana 2：比例加 1k / 2k / 4k 档位；带参考图换成 /edit
# - GPT Image 2：尺寸随便写（16 的倍数）；带参考图换成 /edit（1–10 张）
# - 万相 3.0：一个型号同时管文生、首帧、首尾帧；480p–1080p，2–30 秒
# - Seedance 2.5：只有图生（首帧、首尾帧），没有文生；比例跟着首帧走；4–30 秒，自带音频
# - 可灵 3.0 Pro：可灵在聚合站上最高的一档（另有 std、turbo）；只有图生（首帧、首尾帧）；只有 1080P；3–15 秒
# - 海螺 H3 Max（minimax/h3-max/image-to-video）：MiniMax 在聚合站上最高的一档；只有图生（首帧、首尾帧）；比例跟着首帧走；
#   原生清晰度只有 480P、768P（另两档 1440p-sr、4k-sr 是放大出来的），这边只开 768P；5–15 秒
# 聚合站没有公开价目，额度沿用同一家模型原来的定法（图 40；万相 300、Seedance、可灵和海螺 1000，都按每 5 秒一段）。
# 时长只开放 5、10、15 秒。
_RATIOS = ["9:16", "3:4", "1:1", "4:3", "16:9"]
DEFAULT_GEN_MODELS: list[dict[str, Any]] = [
    {
        "id": "wan-t2i", "name": "万相 文生图", "vendor": "阿里云百炼", "kind": "image", "modes": ["t2i"],
        "ratios": _RATIOS, "resolutions": ["1K"], "seconds": [], "max_count": 4, "max_refs": 0,
        "units_each": 20, "note": "", "enabled": True, "vendor_model": "wan2.6-t2i", "api": "image", "default": True,
    },
    {
        "id": "wan-image-edit", "name": "万相 参考图生图", "vendor": "阿里云百炼", "kind": "image", "modes": ["i2i"],
        "ratios": _RATIOS, "resolutions": ["1K", "2K"], "seconds": [], "max_count": 4, "max_refs": 4,
        "units_each": 20, "note": "", "enabled": True, "vendor_model": "wan2.6-image", "api": "image", "default": True,
    },
    {
        "id": "wan-t2v", "name": "万相 文生视频", "vendor": "阿里云百炼", "kind": "video", "modes": ["t2v"],
        "ratios": _RATIOS, "resolutions": ["720P", "1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 0,
        "units_each": 300, "note": "", "enabled": True, "vendor_model": "wan2.7-t2v", "api": "video", "default": True,
    },
    {
        "id": "wan-i2v", "name": "万相 图生视频", "vendor": "阿里云百炼", "kind": "video", "modes": ["i2v", "frames"],
        "ratios": _RATIOS, "resolutions": ["720P", "1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 1,
        "units_each": 300, "note": "", "enabled": True, "vendor_model": "wan2.7-i2v-2026-04-25", "api": "video", "default": True,
    },
    {
        "id": "seedream-5.5", "name": "Seedream 5.5", "vendor": "字节跳动", "kind": "image", "modes": ["t2i", "i2i"],
        "ratios": _RATIOS, "resolutions": ["2K", "1.5K", "1K"], "seconds": [], "max_count": 4, "max_refs": 4,
        "units_each": 40, "note": "", "enabled": True, "vendor_model": "bytedance/seedream-v5.5/text-to-image", "api": "image",
    },
    {
        "id": "nano-banana-2", "name": "Nano Banana 2", "vendor": "Google", "kind": "image", "modes": ["t2i", "i2i"],
        "ratios": _RATIOS, "resolutions": ["2K", "1K"], "seconds": [], "max_count": 4, "max_refs": 4,
        "units_each": 40, "note": "", "enabled": True, "vendor_model": "google/nano-banana-2/text-to-image", "api": "image",
    },
    {
        "id": "gpt-image-2", "name": "GPT Image 2", "vendor": "OpenAI", "kind": "image", "modes": ["t2i", "i2i"],
        "ratios": _RATIOS, "resolutions": ["2K", "1K"], "seconds": [], "max_count": 4, "max_refs": 4,
        "units_each": 40, "note": "", "enabled": True, "vendor_model": "openai/gpt-image-2/text-to-image", "api": "image",
    },
    {
        "id": "wan-3.0", "name": "万相 3.0", "vendor": "阿里巴巴", "kind": "video", "modes": ["t2v", "i2v", "frames"],
        "ratios": _RATIOS, "resolutions": ["720P", "1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 1,
        "units_each": 300, "note": "", "enabled": True, "vendor_model": "alibaba/wan-3.0-video", "api": "video",
    },
    {
        "id": "seedance-2.5", "name": "Seedance 2.5", "vendor": "字节跳动", "kind": "video", "modes": ["i2v", "frames"],
        "ratios": _RATIOS, "resolutions": ["720P", "1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 1,
        "units_each": 1000, "note": "", "enabled": True, "vendor_model": "bytedance/seedance-2.5/image-to-video", "api": "video",
    },
    {
        "id": "kling-3.0", "name": "可灵 3.0 Pro", "vendor": "快手", "kind": "video", "modes": ["i2v", "frames"],
        "ratios": _RATIOS, "resolutions": ["1080P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 1,
        "units_each": 1000, "note": "", "enabled": True, "vendor_model": "kwaivgi/kling-v3.0-pro/image-to-video", "api": "video",
    },
    {
        "id": "minimax-h3-max", "name": "海螺 H3 Max", "vendor": "MiniMax", "kind": "video", "modes": ["i2v", "frames"],
        "ratios": _RATIOS, "resolutions": ["768P"], "seconds": [5, 10, 15], "max_count": 1, "max_refs": 1,
        "units_each": 1000, "note": "", "enabled": True, "vendor_model": "minimax/h3-max/image-to-video", "api": "video",
    },
]

PRIVATE_KEYS: frozenset[str] = frozenset({"media"})

# 发布节奏的默认值（并入站点设置 limits；库里旧的 limits 没有这些键时用这里的值）
PUBLISH_LIMIT_DEFAULTS: dict[str, Any] = {
    "daily_publish": {"xhs": 3, "douyin": 3, "*": 3},
    "daily_publish_max": 10,
    "publish_gap_s": 1800,
}
