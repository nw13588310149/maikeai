"""debug 命令行参数到任务载荷的转换：不开浏览器。"""

from __future__ import annotations

from mkrunner.__main__ import build_parser
from mkrunner.debug import _payload


def _comment(*argv: str) -> dict:
    return _payload(build_parser().parse_args(["debug", *argv]))["comment"]


def test_reply_payload_carries_comment_text_and_nick():
    comment = _comment("douyin", "reply_comment", "--comment-text", "多少钱一份", "--comment-nick", "小王", "--text", "谢谢")
    assert comment["content"] == "多少钱一份"
    assert comment["user"]["nickname"] == "小王"
    # 只给原评论文字、不给昵称：昵称留空，只按文字找，不拿用户编号冒充昵称。
    comment = _comment("douyin", "reply_comment", "--comment-text", " 多少钱一份 ")
    assert comment["content"] == "多少钱一份" and comment["user"]["nickname"] == ""
    # 按编号回复的平台（小红书、演示站）照旧。
    comment = _comment("xhs", "reply_comment", "--comment-id", "c1")
    assert comment["platform_comment_id"] == "c1"
    assert comment["content"] == "" and comment["user"]["nickname"] == "u-1001"
