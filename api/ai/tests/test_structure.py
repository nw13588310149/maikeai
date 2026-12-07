"""模型输出是合法 JSON 但结构不对：按「无法解析」处理（契约 12.7）。

重试一次，仍不对抛 AiBadOutput；调用方拿不到结果，也就不会改线索状态、不会计费。
"""

from __future__ import annotations

import json

import pytest

import api.ai as ai
from api.ai.tests.helpers import cfg, chat_response, external_data, install, install_transport, product

PROFILE_KEYS = ("selling_points", "audience", "intent_signals", "exclude_signals", "cta")


def comments(*refs: str) -> list[ai.CommentInput]:
    return [ai.CommentInput(ref, "想要") for ref in refs]


def scores(*pairs) -> str:
    """拼一段结构正确的打分输出，pairs 是 (ref, score)。"""
    results = [{"ref": ref, "score": score, "reason": "有需求", "tags": []} for ref, score in pairs]
    return json.dumps({"results": results}, ensure_ascii=False)


# ---------- score_comments ----------


@pytest.mark.parametrize(
    "content",
    [
        "{}",
        '{"result": [{"ref": "a", "score": 80}]}',
        '{"results": {"a": 80}}',
        '{"results": "a:80"}',
        '{"results": null}',
        '{"results": []}',
        '{"results": [1, 2, 3]}',
        '{"results": [{"ref": "zzz", "score": 80}]}',
        '{"results": [{"ref": "a", "score": "很高"}]}',
        '{"results": [{"ref": "a", "score": true}]}',
        '{"results": [{"ref": "a"}]}',
        "[]",
        "[1]",
    ],
)
def test_score_wrong_structure_is_bad_output(content):
    # 缺少结果列表、结果不是列表、输入非空而结果为空、给出的结果一条也对不上或用不了
    upstream = install(content)
    with pytest.raises(ai.AiBadOutput):
        ai.score_comments(cfg(), product(), comments("a"), platform="xhs")
    # 重试一次，仍不对才抛
    assert upstream.calls == 2


def test_score_wrong_structure_then_good_succeeds():
    upstream = install("{}", scores(("a", 80)))
    results, usage = ai.score_comments(cfg(), product(), comments("a"), platform="xhs")
    assert upstream.calls == 2
    assert results == [ai.ScoreResult("a", 80, "high", "有需求", ())]
    assert usage.units == 1
    assert usage.calls == 2


def test_score_bare_result_list_is_accepted():
    # 模型没包外层对象、直接给了结果列表：列表还在，照常解析
    install('[{"ref": "a", "score": 65, "reason": "有点需求", "tags": ["求推荐"]}]')
    results, _ = ai.score_comments(cfg(), product(), comments("a"), platform="xhs")
    assert results == [ai.ScoreResult("a", 65, "medium", "有点需求", ("求推荐",))]


def test_score_coverage_below_half_is_bad_output():
    # 4 条里只给了 1 条：覆盖不到一半，不能把另外 3 条都记成 0 分
    upstream = install(scores(("a", 80)))
    with pytest.raises(ai.AiBadOutput):
        ai.score_comments(cfg(), product(), comments("a", "b", "c", "d"), platform="xhs")
    assert upstream.calls == 2


def test_score_missing_few_items_are_filled_with_zero():
    # 只缺个别条目：缺的条目按第 8 节给 score=0, intent="none"，顺序与输入一致
    upstream = install(scores(("c", 40), ("a", 80)))
    results, usage = ai.score_comments(cfg(), product(), comments("a", "b", "c", "d"), platform="xhs")
    assert upstream.calls == 1
    assert [(r.ref, r.score, r.intent) for r in results] == [("a", 80, "high"), ("b", 0, "none"), ("c", 40, "low"), ("d", 0, "none")]
    assert usage.units == 4


@pytest.mark.parametrize(
    ("total", "given", "accepted"),
    [(1, 1, True), (2, 1, True), (3, 1, False), (3, 2, True), (5, 2, False), (5, 3, True), (20, 9, False), (20, 10, True)],
)
def test_score_coverage_threshold_is_half_of_the_batch(total, given, accepted):
    refs = [f"c{index}" for index in range(total)]
    upstream = install(scores(*[(ref, 70) for ref in refs[:given]]))
    if accepted:
        results, _ = ai.score_comments(cfg(), product(), comments(*refs), platform="xhs")
        assert [r.score for r in results] == [70] * given + [0] * (total - given)
        assert upstream.calls == 1
    else:
        with pytest.raises(ai.AiBadOutput):
            ai.score_comments(cfg(), product(), comments(*refs), platform="xhs")
        assert upstream.calls == 2


def test_score_unusable_entries_do_not_count_as_covered():
    # b 的分数不是数字：只算 a 一条有效，正好一半，b 按 0 分补上
    content = '{"results": [{"ref": "a", "score": 70, "reason": "r", "tags": []}, {"ref": "b", "score": "高", "reason": "r", "tags": []}]}'
    install(content)
    results, _ = ai.score_comments(cfg(), product(), comments("a", "b"), platform="xhs")
    assert [(r.ref, r.score, r.intent) for r in results] == [("a", 70, "medium"), ("b", 0, "none")]
    # 三条里只有一条有效：不到一半
    upstream = install(content)
    with pytest.raises(ai.AiBadOutput):
        ai.score_comments(cfg(), product(), comments("a", "b", "c"), platform="xhs")
    assert upstream.calls == 2


def test_score_tolerates_numeric_strings_and_integer_refs():
    install('{"results": [{"ref": 12, "score": "85", "reason": "r"}, {"ref": "13", "score": 79.9, "tags": "不是列表"}]}')
    results, _ = ai.score_comments(cfg(), product(), comments("12", "13"), platform="xhs")
    assert [(r.ref, r.score, r.intent, r.tags) for r in results] == [("12", 85, "high", ()), ("13", 79, "medium", ())]
    assert results[1].reason


def test_score_bad_batch_fails_the_whole_call():
    # 45 条分 3 批，第 2 批两次都给不出结构正确的结果：整次调用抛错，不返回前一批的部分结果
    calls = []

    def handler(request):
        refs = [item["ref"] for item in external_data(request)["comments"]]
        calls.append(refs[0])
        if refs[0] == "20":
            return chat_response("{}")
        return chat_response(scores(*[(ref, 61) for ref in refs]))

    install_transport(handler)
    with pytest.raises(ai.AiBadOutput):
        ai.score_comments(cfg(), product(), comments(*[str(index) for index in range(45)]), platform="xhs")
    assert calls == ["0", "20", "20"]


# ---------- suggest_keywords ----------


@pytest.mark.parametrize(
    "content",
    [
        "{}",
        '{"keywords": "怎么找客户,获客"}',
        '{"keywords": {"1": "怎么找客户"}}',
        '{"keywords": []}',
        '{"keywords": ["", "  ", null]}',
        '{"keywords": ["脉客"]}',
    ],
)
def test_keywords_wrong_structure_is_bad_output(content):
    upstream = install(content)
    with pytest.raises(ai.AiBadOutput):
        ai.suggest_keywords(cfg(), product(), "xhs", 5)
    assert upstream.calls == 2


def test_keywords_real_path_cleans_the_list():
    words = ["怎么找客户", "怎么找客户", " 获客工具推荐 ", "脉客", "超" * 40, "", "引流方法", "多出来的"]
    upstream = install(json.dumps({"keywords": words}, ensure_ascii=False))
    keywords, usage = ai.suggest_keywords(cfg(), product(), "xhs", 4)
    # 去重、去掉产品名本身、每个不超过 30 字、最多 n 个
    assert keywords == ["怎么找客户", "获客工具推荐", "超" * 30, "引流方法"]
    assert usage.units == 10
    assert usage.calls == 1
    assert upstream.calls == 1


def test_keywords_zero_requested_skips_the_model():
    upstream = install('{"keywords": ["怎么找客户"]}')
    keywords, usage = ai.suggest_keywords(cfg(), product(), "xhs", 0)
    assert keywords == []
    assert usage == ai.Usage()
    assert upstream.calls == 0


# ---------- draft_product_profile ----------


@pytest.mark.parametrize(
    "content",
    [
        "{}",
        '{"selling_points": "", "audience": null, "cta": []}',
        '{"profile": {"selling_points": "省时间"}}',
        '["省时间", "找得准"]',
    ],
)
def test_profile_wrong_structure_is_bad_output(content):
    upstream = install(content)
    with pytest.raises(ai.AiBadOutput):
        ai.draft_product_profile(cfg(), "脉客", "社媒获客")
    assert upstream.calls == 2


def test_profile_real_path_returns_five_string_fields():
    body = {"selling_points": ["省时间", " 找得准 ", ""], "audience": " 本地商家 ", "intent_signals": "问价格\n求推荐", "cta": 123}
    install(json.dumps(body, ensure_ascii=False))
    profile, usage = ai.draft_product_profile(cfg(), "脉客", "社媒获客")
    # 多条用换行分隔；缺的或不是文本的键给空字符串
    assert profile == {
        "selling_points": "省时间\n找得准",
        "audience": "本地商家",
        "intent_signals": "问价格\n求推荐",
        "exclude_signals": "",
        "cta": "",
    }
    assert tuple(profile) == PROFILE_KEYS
    assert usage.units == 10
    assert usage.calls == 1
