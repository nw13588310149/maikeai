"""面向普通商家的报错与通知文案翻译。

管理后台和执行端日志保留原始技术原因（如选择器键名、异常堆栈），
但写进商家站内信、账号提示、发布失败原因、活动记录和商家端实时日志的文字，
统一在这里转成大白话：说清发生了什么、该怎么办，不出现代码、选择器键名和「执行端」等内部术语。
"""

from __future__ import annotations

import re

# 暴露给普通用户绝对看不懂的技术模式：选择器键名（publish.video_input / comments.list）、英文异常、堆栈、HTTP 码、定位语法等
_TECH_PATTERNS = (
    re.compile(r"\b(?:publish|login|nav|user|search|post|comments?|reply|captcha|toast|inbox|dm)\.[a-z0-9_]+\b", re.IGNORECASE),
    re.compile(r"\b(?:selector_broken|need_login|rate_limited|account_restricted|browser_crashed|target_gone|not_allowed)\b", re.IGNORECASE),
    re.compile(r"\b(?:Error|Exception|Traceback|TimeoutError|TargetClosedError|Locator|ElementHandle|Playwright|Patchright|NoneType|ECONNREFUSED|ETIMEDOUT|AttributeError|KeyError|ValueError|RuntimeError)\b"),
    re.compile(r"(?:^|\s)(?:input|div|button|span|iframe|svg)\[[^\]]+\]", re.IGNORECASE),
    re.compile(r"\[data-e2e=|>>\s*visible=|role=\w+\[", re.IGNORECASE),
)

_CODE_MESSAGES: dict[str, str] = {
    "selector_broken": "平台页面刚有调整，暂时没法完成这一步，技术已收到提醒，请稍后再试",
    "need_login": "账号登录已过期，请到「账号」页重新扫码登录",
    "captcha": "平台要求做一次安全验证，账号已先暂停，请到「账号」页处理",
    "rate_limited": "操作太频繁被平台限流，账号已先暂停，建议歇几个小时再恢复",
    "account_restricted": "平台限制了这个账号的部分权限，账号已先暂停，请到平台查看通知",
    "target_gone": "这条内容或评论已被删除，没法继续操作",
    "not_allowed": "对方关闭了评论或私信权限，没法发送",
    "timeout": "操作超时了，可能是网络偏慢或页面没加载出来，请稍后再试",
    "network": "网络连接不稳定，请检查电脑网络后再试",
    "browser_crashed": "脉客助手里的浏览器意外关掉了，请重新打开脉客助手再试",
    "unsupported": "当前平台暂不支持这项操作",
    "cancelled": "任务已取消",
    "not_published": "核对后确认没有发出去",
    "internal": "执行时出了点小状况，请稍后再试",
}

_PUBLISH_CODE_MESSAGES: dict[str, str] = {
    "selector_broken": "平台发布页刚有调整，暂时没发出去，技术已收到提醒，请稍后再试",
    "need_login": "账号登录已过期，请到「账号」页重新扫码登录后再发",
    "captcha": "发布时平台要求安全验证，账号已先暂停，请到「账号」页处理",
    "rate_limited": "发得太频繁被平台限制了，建议歇几个小时再发",
    "account_restricted": "平台限制了这个账号的发布权限，请到平台查看通知",
    "timeout": "发布超时了，可能是视频较大或网络偏慢，请稍后再试",
    "network": "网络连接中断，没能发出去，请检查电脑网络后再试",
    "browser_crashed": "脉客助手里的浏览器意外关掉了，请重新打开脉客助手再试",
    "internal": "发布时出了点小状况，请稍后再试",
}


def has_tech_jargon(text: str | None) -> bool:
    """文字里是否混进了选择器键名、英文异常等普通用户看不懂的技术内容。"""
    if not text:
        return False
    return any(p.search(text) for p in _TECH_PATTERNS)


def merchant_terms(text: str | None) -> str:
    """统一对外称呼：执行端一律叫「脉客助手」。"""
    if not text:
        return ""
    return text.replace("本地执行端", "脉客助手").replace("执行端", "脉客助手").strip()


def human_error(
    error_code: str | None,
    raw_error: str | None = None,
    *,
    context: str = "general",
    fallback: str = "操作没能完成，请稍后再试",
) -> str:
    """把底层错误码和报错文案转成给普通商家看的一句大白话。"""
    code = (error_code or "").strip()
    table = _PUBLISH_CODE_MESSAGES if context == "publish" else _CODE_MESSAGES
    # 这些错误码一律用固定人话，避免把技术细节（如「页面上没有 publish.video_input」）暴露给商家
    if code in ("selector_broken", "internal", "browser_crashed", "timeout", "network", "need_login", "captcha", "rate_limited", "account_restricted"):
        return table.get(code) or _CODE_MESSAGES.get(code) or fallback
    cleaned = merchant_terms(raw_error)
    if cleaned and not has_tech_jargon(cleaned):
        return cleaned
    if code and (code in table or code in _CODE_MESSAGES):
        return table.get(code) or _CODE_MESSAGES[code]
    return fallback
