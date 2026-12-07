"""check_post（契约第 16 节）：发布前检查标题、正文、话题，纯本地规则。

禁用词、敏感词、联系方式记 block；导流词、广告法绝对化用语、标题超过 20 字、正文超过 1000 字记 warn。
"""

from __future__ import annotations

import pytest

import api.ai as ai
from api.ai.tests.helpers import install

TITLE = "换季怎么挑一款合适的面霜"
BODY = "上周有位客人来店里问我换季护肤的事，我把自己的做法整理了一下。\n\n先看肤质，再看成分，别急着下单。"
TAGS = ["护肤", "换季", "面霜"]


def default_risk(platform: str = "xhs") -> ai.RiskWords:
    return ai.risk_words_for({}, platform, "post")


def hits(title=TITLE, body=BODY, tags=TAGS, banned=(), risk=None) -> list[tuple[str, str, str]]:
    result = ai.check_post(title, body, tags, platform="xhs", banned_words=banned, risk=risk or default_risk())
    return [(hit.word, hit.kind, hit.level) for hit in result.hits]


def test_clean_post_has_no_hits():
    result = ai.check_post(TITLE, BODY, TAGS, platform="xhs", risk=default_risk())
    assert result == ai.CheckResult(ok=True, hits=())


def test_check_post_never_calls_the_model():
    upstream = install("不应该被调用")
    ai.check_post(TITLE, BODY + "加我微信 abc12345，全网第一", TAGS, platform="xhs", banned_words=("面霜",), risk=default_risk())
    assert upstream.calls == 0


# ---------- block：禁用词、敏感词、联系方式 ----------


@pytest.mark.parametrize(
    ("title", "body", "tags"),
    [
        ("这款面霜含违禁成分吗", BODY, TAGS),
        (TITLE, BODY + "\n\n有人问是不是有违禁成分，没有的。", TAGS),
        (TITLE, BODY, ["护肤", "违禁成分"]),
    ],
)
def test_banned_word_in_title_body_or_hashtag_blocks(title, body, tags):
    result = ai.check_post(title, body, tags, platform="xhs", banned_words=("违禁成分",), risk=default_risk())
    assert result.ok is False
    assert [(hit.word, hit.kind, hit.level) for hit in result.hits] == [("违禁成分", "banned", "block")]


def test_banned_word_evasive_writing_and_original_fragment():
    assert hits(body="这款含 违*禁*成*分 吗", banned=("违禁成分",)) == [("违*禁*成*分", "banned", "block")]
    assert hits(body="这是ＶＩＰ专享", banned=("vip",)) == [("ＶＩＰ", "banned", "block")]


def test_sensitive_word_blocks():
    assert hits(body="用了保证有效，稳赚不赔") == [("保证有效", "sensitive", "block"), ("稳赚", "sensitive", "block"), ("稳赚不赔", "sensitive", "block")]
    assert ai.check_post(TITLE, "用了保证有效", TAGS, platform="xhs", risk=default_risk()).ok is False


@pytest.mark.parametrize(
    ("title", "body", "tags", "word"),
    [
        (TITLE, "想了解的打 13812345678", TAGS, "13812345678"),
        (TITLE, "想了解的加微信 abc12345 聊", TAGS, "微信 abc12345"),
        (TITLE, "详情看 https://example.com/a", TAGS, "https://example.com/a"),
        (TITLE, "官网 shop.example.cn 有介绍", TAGS, "shop.example.cn"),
        ("加 QQ 12345678 领资料", BODY, TAGS, "QQ 12345678"),
        (TITLE, BODY, ["护肤", "vx abc12345"], "vx abc12345"),
        (TITLE, "发邮件到 hello@example.com", TAGS, "hello@example.com"),
    ],
)
def test_contact_anywhere_blocks(title, body, tags, word):
    result = ai.check_post(title, body, tags, platform="xhs", risk=default_risk())
    assert result.ok is False
    assert (word, "contact", "block") in [(hit.word, hit.kind, hit.level) for hit in result.hits]


def test_prices_dates_and_order_numbers_are_not_contacts():
    body = "这款 19.90 元，活动到 2026.12.01，订单号 13812345678 发你了，版本 v2.10，文件叫 main.py。"
    assert hits(body=body) == []


# ---------- warn：导流词、绝对化用语、超长 ----------


def test_diversion_word_warns_but_stays_ok():
    result = ai.check_post(TITLE, "想了解的可以私信我，或者进粉丝群。", TAGS, platform="xhs", risk=default_risk())
    assert result.ok is True
    assert [(hit.word, hit.kind, hit.level) for hit in result.hits] == [("私信我", "diversion", "warn"), ("粉丝群", "diversion", "warn")]


def test_platform_specific_diversion_words_come_from_risk_words_for():
    assert hits(body="想要的小窗我", risk=default_risk("xhs")) == [("小窗我", "diversion", "warn")]
    assert hits(body="想要的小窗我", risk=default_risk("douyin")) == []


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("这是全城最正宗的火锅", "最"),
        ("我们家是本地第一", "第一"),
        ("拿过国家级的奖", "国家级"),
        ("面料 100% 纯棉", "100%"),
        ("面料１００％纯棉", "１００％"),
        ("百分百好评", "百分百"),
        ("本店唯一指定", "唯一"),
        ("绝对值得入手", "绝对"),
        ("终身永久保修", "永久"),
        ("年轻人的首选", "首选"),
        ("NO.1 的口碑", "NO.1"),
    ],
)
def test_absolute_words_warn_but_stay_ok(text, word):
    # 国家级也在默认的敏感词表里，这里只看绝对化用语，所以敏感词表给空
    risk = ai.RiskWords(absolute=default_risk().absolute)
    for title, body, tags in ((text, BODY, TAGS), (TITLE, text, TAGS), (TITLE, BODY, [text])):
        result = ai.check_post(title, body, tags, platform="xhs", risk=risk)
        assert result.ok is True
        assert [(hit.word, hit.kind, hit.level) for hit in result.hits] == [(word, "absolute", "warn")]


@pytest.mark.parametrize(
    "text",
    [
        "最近天气转凉，最后再说一句",
        "最开始我也不懂，最终还是弄明白了",
        "第一次来的朋友，第一步先看肤质",
        "这是我最喜欢的一款，也是很多人最关心的问题",
        "每天最多用两次，最少隔六个小时",
        "第一眼看上去很普通，第一印象不深",
        "收到之后第一时间检查包装",
    ],
)
def test_everyday_phrases_are_not_absolute_words(text):
    assert hits(body=text) == []


def test_absolute_word_is_still_found_next_to_an_everyday_phrase():
    # 前面的「最近」不算，后面的「最好用」算
    assert hits(body="最近试下来，这款是最好用的") == [("最", "absolute", "warn")]
    assert hits(body="第一次用就觉得它是同类里的第一") == [("第一", "absolute", "warn")]


def test_absolute_word_inside_a_blocked_word_is_not_reported_twice():
    # 「全网第一」已经按敏感词拦了，不再为里面的「全网」「第一」各多报一条；别处单独出现的「第一」照报
    assert hits(body="我们是全网第一的品牌") == [("全网第一", "sensitive", "block")]
    assert hits(body="我们是全网第一的品牌，口碑也是第一") == [("全网第一", "sensitive", "block"), ("第一", "absolute", "warn")]
    assert hits(body="国家级认证") == [("国家级", "sensitive", "block")]


def test_absolute_words_follow_the_given_risk_words():
    # 默认的 RiskWords 不带任何词表：只查联系方式和长度
    assert ai.check_post("全城最好吃", "保证有效，私信我", ["第一"], platform="xhs").hits == ()
    # 后台把 absolute 清空：不再提示绝对化用语
    cleared = ai.risk_words_for({"absolute": []}, "xhs", "post")
    assert cleared.absolute == ()
    assert hits(body="这是全城最正宗的火锅", risk=cleared) == []
    # 后台自己填的词
    custom = ai.risk_words_for({"absolute": ["天花板"]}, "xhs", "post")
    assert hits(body="同类里的天花板，也是最好的", risk=custom) == [("天花板", "absolute", "warn")]


def test_check_text_does_not_use_absolute_words():
    # 绝对化用语只用于发布内容，评论和私信的检查不变
    result = ai.check_text("最近第一次来，百分百推荐", platform="xhs", kind="reply", risk=default_risk())
    assert result.hits == ()


def test_title_longer_than_20_warns():
    assert hits(title="一" * 20) == []
    assert hits(title="一" * 21) == [("标题超出 1 字", "length", "warn")]
    long_title = "换季护肤的时候到底应该怎么挑选一款适合自己肤质的面霜"
    assert len(long_title) == 26
    result = ai.check_post(long_title, BODY, TAGS, platform="xhs", risk=default_risk())
    assert result.ok is True
    assert [(hit.word, hit.kind, hit.level) for hit in result.hits] == [("标题超出 6 字", "length", "warn")]


def test_body_longer_than_1000_warns():
    assert hits(body="好" * 1000) == []
    assert hits(body="好" * 1012) == [("正文超出 12 字", "length", "warn")]


def test_length_limits_ignore_reply_max_len():
    # risk.max_len 是评论和私信的上限（比如 80），不能拿来限制正文
    risk = ai.risk_words_for({}, "xhs", "reply")
    assert risk.max_len == 80
    assert hits(body="好" * 500, risk=risk) == []


# ---------- 汇总 ----------


def test_same_word_in_several_places_is_reported_once_and_order_is_stable():
    body = "这款面霜保证有效。想了解的私信我，电话 13812345678。全城最好。"
    result = hits(title="面霜保证有效，全城最好", body=body, tags=["面霜"], banned=("面霜",))
    assert result == [
        ("面霜", "banned", "block"),
        ("保证有效", "sensitive", "block"),
        ("最", "absolute", "warn"),
        ("私信我", "diversion", "warn"),
        ("13812345678", "contact", "block"),
    ]


def test_words_are_not_matched_across_title_body_and_hashtags():
    # 各段分开查：标题结尾的「保证」和正文开头的「有效」不能拼成「保证有效」
    assert hits(title="质量有保证", body="有效期到年底。" + BODY, tags=["保证", "有效"]) == []


def test_empty_and_none_values_are_tolerated():
    assert ai.check_post("", "", [], platform="xhs", risk=default_risk()).hits == ()
    assert ai.check_post(None, None, (), platform="xhs", risk=default_risk()).hits == ()


# ---------- 词表 ----------


def test_default_risk_words_have_absolute_list():
    words = ai.default_risk_words()["absolute"]
    assert {"最", "第一", "国家级", "100%"} <= set(words)
    assert len(set(words)) == len(words)
    assert all(isinstance(word, str) and word.strip() for word in words)


@pytest.mark.parametrize("setting", [{}, None, {"sensitive": ["自定义词"], "diversion": {"*": []}, "max_len": {"reply": 50}}])
def test_old_settings_without_absolute_key_use_the_builtin_list(setting):
    # 库里旧的 risk_words 设置没有 absolute 键：用内置表
    risk = ai.risk_words_for(setting, "xhs", "reply")
    assert risk.absolute == tuple(ai.default_risk_words()["absolute"])


def test_absolute_key_present_wins_even_when_empty_or_null():
    assert ai.risk_words_for({"absolute": []}, "xhs", "reply").absolute == ()
    assert ai.risk_words_for({"absolute": ["史上"]}, "xhs", "reply").absolute == ("史上",)
    # 值为 null 或类型不对按缺少这个键处理
    assert ai.risk_words_for({"absolute": None}, "xhs", "reply").absolute == tuple(ai.default_risk_words()["absolute"])
    assert ai.risk_words_for({"absolute": "最"}, "xhs", "reply").absolute == tuple(ai.default_risk_words()["absolute"])
