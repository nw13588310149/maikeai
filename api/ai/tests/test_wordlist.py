"""词表匹配（禁用词、敏感词、导流词）分两步（契约 12.7）。

先在归一化后的文本里连续匹配；再识别规避写法：字与字之间夹了空格、标点或符号（每处不超过 2 个字符），
且这样的间隔在命中片段里至少有 2 处。只隔了一处的不算，所以两个字的词不做规避写法匹配。
"""

from __future__ import annotations

import pytest

import api.ai as ai

RISK = ai.RiskWords(sensitive=("保证成功", "第一名"), diversion=("私信我", "加我"))


def word_hits(text: str, banned: tuple = ()) -> list[tuple[str, str, str]]:
    result = ai.check_text(text, platform="xhs", kind="dm", banned_words=banned, risk=RISK)
    return [(hit.word, hit.kind, hit.level) for hit in result.hits]


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("保证成功", "保证成功"),
        ("我们保证成功率很高", "保证成功"),
        ("保*证*成*功", "保*证*成*功"),
        ("保 证 成 功", "保 证 成 功"),
        ("可以保，证，成，功的", "保，证，成，功"),
        ("保证*成*功", "保证*成*功"),
        ("保..证--成功", "保..证--成功"),
        ("保😀证😀成😀功", "保😀证😀成😀功"),
        ("保\u200b证\u200b成\u200b功", "保\u200b证\u200b成\u200b功"),
        ("保＊证＊成＊功", "保＊证＊成＊功"),
    ],
)
def test_sensitive_word_and_evasive_writings_hit(text, word):
    assert word_hits(text) == [(word, "sensitive", "block")]


def test_three_char_word_with_two_gaps_hits():
    assert word_hits("第，一，名") == [("第，一，名", "sensitive", "block")]
    assert word_hits("第 一 名") == [("第 一 名", "sensitive", "block")]
    assert word_hits("私 信 我") == [("私 信 我", "diversion", "warn")]
    assert word_hits("私/信/我") == [("私/信/我", "diversion", "warn")]


@pytest.mark.parametrize(
    "text",
    [
        "质量有保证，成功案例很多",
        "排第一，名气也大",
        "保证 成功",
        "保证*成功",
        "保 证成功",
        "质量有保证 成功案例很多",
        "保***证***成***功",
        "保1证2成3功",
        "保a证b成c功",
        "先私信，我再回你",
        "私信 我",
        "可以再加，我帮你看看",
        "加 我",
        "加*我",
    ],
)
def test_single_gap_and_normal_sentences_do_not_hit(text):
    # 只隔了一处、每处超过 2 个字符、夹的是字母数字，都不算规避写法；两个字的词只认连续写法
    assert word_hits(text) == []


def test_two_char_word_only_matches_when_written_together():
    assert word_hits("加我") == [("加我", "diversion", "warn")]
    assert word_hits("有需要加我哦") == [("加我", "diversion", "warn")]


def test_matching_ignores_case_width_and_zero_width_chars():
    assert word_hits("这是ＶＩＰ专享", banned=("vip",)) == [("ＶＩＰ", "banned", "block")]
    assert word_hits("这是 Vip 专享", banned=("VIP",)) == [("Vip", "banned", "block")]
    assert word_hits("v.i.p 专享", banned=("vip",)) == [("v.i.p", "banned", "block")]
    assert word_hits("v.ip 专享", banned=("vip",)) == []
    assert word_hits("禁\u200b用\u200b词", banned=("禁用词",)) == [("禁\u200b用\u200b词", "banned", "block")]


def test_listed_word_with_spaces_matches_with_or_without_them():
    assert word_hits("Free Trial 七天", banned=("free trial",)) == [("Free Trial", "banned", "block")]
    assert word_hits("freetrial 七天", banned=("free trial",)) == [("freetrial", "banned", "block")]


def test_each_word_is_reported_once_and_prefers_the_plain_writing():
    # 同一个词只报一次；连续写法和规避写法都有时报连续的那一处
    assert word_hits("保*证*成*功，保证成功") == [("保证成功", "sensitive", "block")]
    assert word_hits("保证 成功，再说一遍保*证*成*功") == [("保*证*成*功", "sensitive", "block")]


def test_empty_and_blank_words_are_ignored():
    result = ai.check_text("随便一句话", platform="xhs", kind="dm", banned_words=("", "  ", "\u200b"), risk=ai.RiskWords(sensitive=("",)))
    assert result.hits == ()
