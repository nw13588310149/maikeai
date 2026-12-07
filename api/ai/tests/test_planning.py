"""品牌定位卡、工作流建议、选题的真实路径（契约第 16 节）：结构校验和取值收敛。"""

from __future__ import annotations

import json

import pytest

import api.ai as ai
from api.ai.tests.helpers import cfg, external_data, install, outside_block, request_json, section, system_message

BRIEF = ai.BrandBrief(industry="社区烘焙店", offering="现烤面包和生日蛋糕", audience="附近的上班族", platforms=("xhs",), region="杭州")
PILLARS = ["产品种草", "客户案例", "行业知识"]
CARD = {
    "tagline": "给上班族的现烤面包",
    "positioning": "一家开在小区门口的烘焙店，每天现烤，给附近上班的人当早餐。",
    "audience_portrait": ["赶早班的上班族", "给孩子买早餐的家长", "周末想吃点甜的年轻人"],
    "pillars": [
        {"name": "产品种草", "why": "让人看到面包出炉的样子", "examples": ["今天出炉的三款面包", "吐司怎么保存"]},
        {"name": "客户案例", "why": "真实的回头客有说服力", "examples": ["一位老客人的早餐", "订蛋糕的故事"]},
        {"name": "行业知识", "why": "帮客人看懂配料表", "examples": ["动物奶油和植物奶油", "全麦面包怎么挑"]},
    ],
    "tone_words": ["亲切", "实在"],
    "hooks": ["早上七点的面包店是什么样", "买吐司之前先看这一点", "为什么有的蛋糕隔天就不好吃"],
}


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def topic(index: int, **overrides) -> dict:
    item = {"pillar": PILLARS[index % 3], "title": f"选题标题第 {index} 个", "angle": "从一个真实的场景切入", "format": "image_text"}
    item.update(overrides)
    return item


# ---------- build_brand_card ----------


def test_card_real_path_returns_brand_card_and_units():
    upstream = install(dumps(CARD))
    card, usage = ai.build_brand_card(cfg(), BRIEF)
    assert card == CARD
    assert tuple(card) == ("tagline", "positioning", "audience_portrait", "pillars", "tone_words", "hooks")
    assert usage.units == 10
    assert usage.calls == 1
    request = upstream.requests[0]
    assert request_json(request)["model"] == "draft-model"
    assert request_json(request)["response_format"] == {"type": "json_object"}
    # 定位信息来自用户输入，放在数据块里
    assert external_data(request)["brief"]["industry"] == "社区烘焙店"
    assert "社区烘焙店" not in outside_block(request)
    assert "社区烘焙店" not in system_message(request)


def test_card_values_are_trimmed_to_the_contract_limits():
    raw = {
        "tagline": "这是一句远远超过二十个字的一句话定位用来测试截断是否生效，",
        "positioning": "定" * 500,
        "audience_portrait": ["画像一", "画像二", "画像三", "画像四", "画像一", "", 5, "像" * 100],
        "pillars": [
            {"name": "方向一", "why": "因" * 300, "examples": ["例一", "例二", "例三", "例四"]},
            "只给了名称",
            {"name": "方向一", "why": "重复的不要"},
            {"name": "", "why": "没有名称的不要"},
            {"name": "名" * 30},
            {"name": "第五个不要"},
        ],
        "tone_words": ["亲切", "亲切", "实在", "口" * 20, 3],
        "hooks": ["钩子一", "钩子二", "钩子三", "钩子四"],
    }
    install(dumps(raw))
    card, _ = ai.build_brand_card(cfg(), BRIEF)
    assert len(card["tagline"]) <= 20
    assert not card["tagline"].endswith("，")
    assert len(card["positioning"]) == 300
    assert card["audience_portrait"] == ["画像一", "画像二", "画像三"]
    assert [pillar["name"] for pillar in card["pillars"]] == ["方向一", "只给了名称", "名" * 20, "第五个不要"]
    assert len(card["pillars"][0]["why"]) == 100
    assert card["pillars"][0]["examples"] == ["例一", "例二", "例三"]
    assert card["pillars"][1] == {"name": "只给了名称", "why": "", "examples": []}
    assert card["tone_words"] == ["亲切", "实在", "口" * 8]
    assert card["hooks"] == ["钩子一", "钩子二", "钩子三"]


def test_card_with_two_of_three_is_accepted():
    raw = dict(CARD, audience_portrait=CARD["audience_portrait"][:2], hooks=CARD["hooks"][:2], pillars=CARD["pillars"][:2], tone_words=[])
    upstream = install(dumps(raw))
    card, _ = ai.build_brand_card(cfg(), BRIEF)
    assert upstream.calls == 1
    assert len(card["audience_portrait"]) == 2
    assert len(card["pillars"]) == 2
    assert card["tone_words"] == []


@pytest.mark.parametrize(
    "raw",
    [
        {},
        [CARD],
        dict(CARD, tagline=""),
        dict(CARD, tagline=None),
        dict(CARD, positioning="  "),
        dict(CARD, audience_portrait=["只有一条"]),
        dict(CARD, audience_portrait="三条画像"),
        dict(CARD, hooks=[]),
        dict(CARD, pillars=[{"name": "只有一个方向"}]),
        dict(CARD, pillars=None),
        {"card": CARD},
    ],
)
def test_card_wrong_structure_is_bad_output_after_one_retry(raw):
    upstream = install(dumps(raw))
    with pytest.raises(ai.AiBadOutput):
        ai.build_brand_card(cfg(), BRIEF)
    assert upstream.calls == 2


def test_card_wrong_structure_then_good_succeeds():
    upstream = install("{}", dumps(CARD))
    card, usage = ai.build_brand_card(cfg(), BRIEF)
    assert card["tagline"] == CARD["tagline"]
    assert upstream.calls == 2
    assert usage.calls == 2
    assert usage.units == 10


# ---------- plan_workflow ----------


def test_workflow_real_path():
    raw = {"pillars": PILLARS, "topics_per_week": 4, "formats": ["image_text"], "slots": ["08:00", "12:00"], "keywords": ["面包推荐", "早餐吃什么"]}
    upstream = install(dumps(raw))
    plan, usage = ai.plan_workflow(cfg(), BRIEF, CARD)
    assert plan == raw
    assert tuple(plan) == ("pillars", "topics_per_week", "formats", "slots", "keywords")
    assert usage.calls == 1
    data = external_data(upstream.requests[0])
    assert data["card"] == CARD
    assert data["brief"]["region"] == "杭州"
    assert request_json(upstream.requests[0])["model"] == "draft-model"


def test_workflow_values_are_converged_into_the_allowed_ranges():
    raw = {
        "pillars": ["方向" + str(index) for index in range(9)] + ["长" * 30, "方向0", ""],
        "topics_per_week": 99,
        "formats": ["image_text", "mix_cut", "live_stream", "image_text", 5],
        "slots": ["20:00", "9:30", "12：00", "25:00", "中午", "12:00", "08:60", "07:05", "21:30", "22:00", "23:59", 1200],
        "keywords": ["词" + str(index) for index in range(40)] + ["长" * 50],
    }
    install(dumps(raw))
    plan, _ = ai.plan_workflow(cfg(), BRIEF, CARD)
    assert plan["pillars"] == ["方向" + str(index) for index in range(6)]
    assert plan["topics_per_week"] == 14
    assert plan["formats"] == ["image_text", "mix_cut"]
    # 只留 HH:MM，去重后升序，最多 6 个
    assert plan["slots"] == ["07:05", "09:30", "12:00", "20:00", "21:30", "22:00"]
    assert len(plan["keywords"]) == 20
    assert all(len(word) <= 30 for word in plan["keywords"])


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, 5), (-3, 5), ("abc", 5), (None, 5), (True, 5), ("7", 7), (3.9, 3), (1, 1), (14, 14), (15, 14), (1e400, 5)],
)
def test_workflow_topics_per_week_range(value, expected):
    install(json.dumps({"pillars": PILLARS, "topics_per_week": value}))
    plan, _ = ai.plan_workflow(cfg(), BRIEF, CARD)
    assert plan["topics_per_week"] == expected


def test_workflow_missing_parts_fall_back_to_card_and_defaults():
    install(dumps({"keywords": ["面包推荐"]}))
    plan, _ = ai.plan_workflow(cfg(), BRIEF, CARD)
    # 方向沿用定位卡里的，形式默认图文，时间默认 12:00 和 20:00
    assert plan == {
        "pillars": PILLARS,
        "topics_per_week": 5,
        "formats": ["image_text"],
        "slots": ["12:00", "20:00"],
        "keywords": ["面包推荐"],
    }
    install(dumps({"pillars": [], "formats": ["none"], "slots": ["不是时间"], "topics_per_week": "很多"}))
    plan, _ = ai.plan_workflow(cfg(), BRIEF, CARD)
    assert plan["pillars"] == PILLARS
    assert plan["formats"] == ["image_text"]
    assert plan["slots"] == ["12:00", "20:00"]
    assert plan["keywords"] == []


@pytest.mark.parametrize("raw", [{}, [], {"plan": {"pillars": PILLARS}}, "只是一句话"])
def test_workflow_wrong_structure_is_bad_output(raw):
    upstream = install(dumps(raw))
    with pytest.raises(ai.AiBadOutput):
        ai.plan_workflow(cfg(), BRIEF, CARD)
    assert upstream.calls == 2


def test_workflow_without_any_pillars_is_bad_output():
    upstream = install(dumps({"topics_per_week": 5}))
    with pytest.raises(ai.AiBadOutput):
        ai.plan_workflow(cfg(), BRIEF, {})
    assert upstream.calls == 2


# ---------- plan_topics ----------


def plan(raw, n=4, pillars=PILLARS, formats=("image_text", "mix_cut"), avoid=()):
    upstream = install(raw if isinstance(raw, str) else dumps(raw))
    topics, usage = ai.plan_topics(cfg(), BRIEF, CARD, pillars=pillars, formats=formats, n=n, avoid_titles=avoid)
    return topics, usage, upstream


def test_topics_real_path():
    topics, usage, upstream = plan({"topics": [topic(index) for index in range(4)]})
    assert topics == [topic(index) for index in range(4)]
    assert usage.units == 10
    assert usage.calls == 1
    request = upstream.requests[0]
    # 多要两条备用；形式是系统给的参数，方向和已有的标题在数据块里
    assert json.loads(section(request, "任务参数")) == {"n": 6, "formats": ["image_text", "mix_cut"]}
    data = external_data(request)
    assert data["pillars"] == PILLARS
    assert data["avoid_titles"] == []
    assert "产品种草" not in outside_block(request)
    assert request_json(request)["model"] == "draft-model"


def test_topics_extra_items_are_cut_to_n():
    topics, _, _ = plan({"topics": [topic(index) for index in range(9)]}, n=4)
    assert [item["title"] for item in topics] == [f"选题标题第 {index} 个" for index in range(4)]


def test_topics_bare_list_is_accepted():
    topics, _, _ = plan([topic(index) for index in range(4)], n=4)
    assert len(topics) == 4


def test_topics_pillar_and_format_outside_the_allowed_sets_are_replaced():
    raw = {
        "topics": [
            topic(0, pillar="不存在的方向", format="live"),
            topic(1, pillar=" 客户案例 ", format="mix_cut"),
            topic(2, pillar=None, format=None),
            topic(3, pillar="行业知识", format="ai_video"),
        ]
    }
    topics, _, _ = plan(raw, n=4)
    assert all(item["pillar"] in PILLARS for item in topics)
    assert all(item["format"] in ("image_text", "mix_cut") for item in topics)
    # 不合法的按顺序轮流换成合法的；写法只差空格的对回传入的那个
    assert [item["pillar"] for item in topics] == ["产品种草", "客户案例", "行业知识", "行业知识"]
    assert [item["format"] for item in topics] == ["image_text", "mix_cut", "image_text", "mix_cut"]


def test_topics_duplicates_and_avoided_titles_are_removed():
    raw = {
        "topics": [
            topic(0, title="吐司怎么保存"),
            topic(1, title="吐司怎么保存！"),
            topic(2, title="全麦面包怎么挑"),
            topic(3, title=" 全麦面包 怎么挑 "),
            topic(4, title="早餐店的一天"),
            topic(5, title="蛋糕隔天还能吃吗"),
            topic(6, title=""),
            topic(7, title=None),
            "不是对象",
        ]
    }
    topics, _, _ = plan(raw, n=4, avoid=("早餐店的一天。", "别的标题"))
    assert [item["title"] for item in topics] == ["吐司怎么保存", "全麦面包怎么挑", "蛋糕隔天还能吃吗"]
    assert len({item["title"] for item in topics}) == len(topics)


def test_topics_long_values_are_cut():
    topics, _, _ = plan({"topics": [topic(0, title="题" * 200, angle="角" * 900), topic(1)]}, n=2)
    assert len(topics[0]["title"]) == 60
    assert len(topics[0]["angle"]) == 300


@pytest.mark.parametrize(("given", "accepted"), [(0, False), (1, False), (2, False), (3, True), (5, True), (6, True)])
def test_topics_fewer_than_half_is_bad_output(given, accepted):
    # 要 6 条：能用的不到 3 条按结构不对处理，够一半就有几条给几条
    raw = {"topics": [topic(index) for index in range(given)]}
    if accepted:
        topics, _, upstream = plan(raw, n=6)
        assert len(topics) == given
        assert upstream.calls == 1
        return
    upstream = install(dumps(raw))
    with pytest.raises(ai.AiBadOutput):
        ai.plan_topics(cfg(), BRIEF, CARD, pillars=PILLARS, formats=["image_text"], n=6)
    assert upstream.calls == 2


@pytest.mark.parametrize("raw", ["{}", '{"topics": "三个选题"}', '{"topics": null}', '{"items": []}', '"一句话"'])
def test_topics_wrong_structure_is_bad_output(raw):
    upstream = install(raw)
    with pytest.raises(ai.AiBadOutput):
        ai.plan_topics(cfg(), BRIEF, CARD, pillars=PILLARS, formats=["image_text"], n=3)
    assert upstream.calls == 2


@pytest.mark.parametrize("n", [0, -1])
def test_topics_zero_requested_skips_the_model(n):
    upstream = install(dumps({"topics": [topic(0)]}))
    topics, usage = ai.plan_topics(cfg(), BRIEF, CARD, pillars=PILLARS, formats=["image_text"], n=n)
    assert topics == []
    assert usage == ai.Usage()
    assert upstream.calls == 0


def test_topics_without_pillars_or_formats_use_card_pillars_and_image_text():
    topics, _, upstream = plan(
        {"topics": [topic(index, pillar="随便", format="随便") for index in range(3)]},
        n=3,
        pillars=(),
        formats=("live",),
    )
    assert [item["pillar"] for item in topics] == PILLARS
    assert [item["format"] for item in topics] == ["image_text"] * 3
    assert json.loads(section(upstream.requests[0], "任务参数"))["formats"] == ["image_text"]
