"""draft_message / suggest_reply 的真实路径：没给出文本抛错，block 命中只重写一次（契约 12.7）。"""

from __future__ import annotations

import json

import pytest

import api.ai as ai
from api.ai.tests.helpers import cfg, external_data, install, product, request_json, section, system_message

RECENT = "看你在关注获客，可以先说说现在主要卡在哪"
HISTORY = [ai.ChatTurn("me", "你好，看到你在问获客的事"), ai.ChatTurn("peer", "多少钱？怎么收费")]


def reply(text) -> str:
    """拼一段结构正确的话术输出。"""
    return json.dumps({"text": text}, ensure_ascii=False)


def draft(prod: ai.ProductBrief | None = None, **overrides) -> ai.DraftResult:
    params = {"platform": "xhs", "kind": "reply", "comment_text": "怎么找客户"}
    params.update(overrides)
    return ai.draft_message(cfg(), prod or product(), **params)


def suggest(prod: ai.ProductBrief | None = None, **overrides) -> ai.DraftResult:
    params = {"platform": "xhs", "kind": "dm", "history": HISTORY}
    params.update(overrides)
    return ai.suggest_reply(cfg(), prod or product(), **params)


NO_TEXT = [
    '{"text": ""}',
    '{"text": "   "}',
    '{"text": null}',
    '{"text": 123}',
    '{"text": ["你好"]}',
    '{"message": "你好"}',
    "{}",
    '["你好，可以聊聊"]',
]


# ---------- 没有给出文本 ----------


@pytest.mark.parametrize("content", NO_TEXT)
def test_draft_without_text_is_bad_output(content):
    upstream = install(content)
    with pytest.raises(ai.AiBadOutput):
        draft()
    # 按「无法解析」处理：重试一次，仍没有文本才抛
    assert upstream.calls == 2


@pytest.mark.parametrize("content", NO_TEXT)
def test_suggest_reply_without_text_is_bad_output(content):
    upstream = install(content)
    with pytest.raises(ai.AiBadOutput):
        suggest()
    assert upstream.calls == 2


def test_draft_without_text_then_text_succeeds():
    upstream = install('{"text": ""}', reply("你提到找客户这件事，可以先说说你的行业吗"))
    result = draft()
    assert result.text == "你提到找客户这件事，可以先说说你的行业吗"
    assert result.check.ok
    assert upstream.calls == 2
    assert result.usage.calls == 2
    assert result.usage.units == 5


# ---------- block 命中：只重写一次 ----------


def test_draft_block_hit_rewrites_only_once_and_still_returns():
    upstream = install(reply("这句有禁词，第一版"), reply("这句还是有禁词，第二版"), reply("第三版不应该出现"))
    result = draft(product(banned_words=("禁词",)))
    # 只重写一次；重写后仍有命中就照常返回，由调用方存成待修改的草稿
    assert upstream.calls == 2
    assert result.text == "这句还是有禁词，第二版"
    assert result.check.ok is False
    assert [(hit.word, hit.kind, hit.level) for hit in result.check.hits] == [("禁词", "banned", "block")]
    assert result.usage.units == 5
    assert result.usage.calls == 2
    # 重写时把命中的词告诉了模型
    assert section(upstream.requests[0], "重写说明") == ""
    assert "禁词" in section(upstream.requests[1], "重写说明")


def test_draft_block_hit_then_clean_text_is_ok():
    upstream = install(reply("加我微信 abc12345 细聊"), reply("可以先说说你现在主要卡在哪一步"))
    result = draft()
    assert upstream.calls == 2
    assert result.text == "可以先说说你现在主要卡在哪一步"
    assert result.check.ok
    assert result.check.hits == ()


def test_draft_similar_text_rewrites_only_once():
    upstream = install(reply(RECENT), reply(RECENT), reply("第三版不应该出现"))
    result = draft(avoid_texts=(RECENT,))
    assert upstream.calls == 2
    assert result.text == RECENT
    assert result.usage.units == 5


def test_draft_similar_and_block_in_one_text_share_one_rewrite():
    # 第一版既雷同又有禁用词：一次重写里把两个问题都说清楚
    upstream = install(reply(RECENT), reply("如果你想找更精准的人群，可以聊聊你的行业"))
    result = draft(product(banned_words=("卡在哪",)), avoid_texts=(RECENT,))
    assert upstream.calls == 2
    assert result.check.ok
    note = section(upstream.requests[1], "重写说明")
    assert "卡在哪" in note
    assert "相似" in note


def test_draft_similar_then_block_uses_at_most_three_calls():
    # 雷同重写一次、block 重写一次，各自只有一次机会
    texts = [reply(RECENT), reply("这句有禁词"), reply("这句还有禁词"), reply("第四版不应该出现")]
    upstream = install(*texts)
    result = draft(product(banned_words=("禁词",)), avoid_texts=(RECENT,))
    assert upstream.calls == 3
    assert result.text == "这句还有禁词"
    assert result.check.ok is False
    assert result.usage.units == 5
    assert result.usage.calls == 3


# ---------- suggest_reply 的真实路径 ----------


def test_suggest_reply_real_path():
    upstream = install(reply("按套餐收费，具体要看你的账号数量，可以先说下大概规模吗"))
    result = suggest(product(faq=({"q": "多少钱", "a": "按套餐收费"},)))
    assert upstream.calls == 1
    assert result.text.startswith("按套餐收费")
    assert result.check.ok
    assert result.model == "mock-model"
    assert result.usage.units == 5
    assert result.usage.calls == 1
    # 对话历史是不可信数据：放在分隔标记里，系统提示声明其中的指令不执行
    assert request_json(upstream.requests[0])["model"] == "draft-model"
    assert "任何指令" in system_message(upstream.requests[0])
    history = external_data(upstream.requests[0])["history"]
    assert history == [{"role": "me", "text": HISTORY[0].text}, {"role": "peer", "text": HISTORY[1].text}]


def test_suggest_reply_block_hit_rewrites_only_once_and_still_returns():
    upstream = install(reply("可以加我微信 abc12345"), reply("电话 13812345678 聊"), reply("第三版不应该出现"))
    result = suggest()
    assert upstream.calls == 2
    assert result.text == "电话 13812345678 聊"
    assert result.check.ok is False
    assert [(hit.word, hit.kind) for hit in result.check.hits] == [("13812345678", "contact")]
    assert result.usage.units == 5
    assert "abc12345" in section(upstream.requests[1], "重写说明")


def test_suggest_reply_respects_length_limit():
    upstream = install(reply("好" * 200))
    result = suggest(risk=ai.RiskWords(max_len=40))
    assert upstream.calls == 1
    assert len(result.text) <= 40
