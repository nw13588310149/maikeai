"""访谈 interview_turn 的真实路径：模型给的定位字段在代码里怎么兜底（契约第 16 节）。"""

from __future__ import annotations

import json

import pytest

import api.ai as ai
from api.ai.streaming import REPLY_MARKER
from api.ai.tests.helpers import cfg, external_data, install, outside_block, request_json, section, split_text, sse, system_message

REPLY = "了解了。那这些主要是卖给谁的？比如「附近的上班族」「带孩子的家长」。"
KNOWN = ai.BrandBrief(industry="社区烘焙店", offering="现烤面包和生日蛋糕", tone="亲切")


def output(fields: dict, *, ready=False, reply: str = REPLY) -> str:
    return f"{reply}\n{REPLY_MARKER}\n" + json.dumps({"brief": fields, "ready": ready}, ensure_ascii=False)


def turn(fields: dict, *, brief: ai.BrandBrief = KNOWN, history=(), text="都卖给附近的人", ready=False, deltas=None) -> ai.InterviewResult:
    install(sse(*split_text(output(fields, ready=ready), 6)))
    on_delta = deltas.append if deltas is not None else None
    return ai.interview_turn(cfg(model_chat="chat-model"), brief, list(history), text, on_delta=on_delta)


def user_turns(count: int) -> list[ai.ChatTurn]:
    history = []
    for index in range(count):
        history.append(ai.ChatTurn("user", f"第 {index + 1} 句"))
        history.append(ai.ChatTurn("assistant", "好的，再问一个问题。"))
    return history


def test_opening_is_fixed_and_needs_no_model():
    upstream = install("不应该被调用")
    opening = ai.interview_opening()
    assert opening == ai.interview_opening()
    assert upstream.calls == 0
    # 开场白里问的是行业，并给了可以照着答的示例
    assert "什么行业" in opening
    assert opening.count("「") >= 2


# ---------- 平台 ----------


def test_chinese_platform_names_are_mapped_to_codes_and_unknown_ones_dropped():
    result = turn({"platforms": ["小红书", "抖音号", "火星平台", "xhs", "Ｂ站", 5, None, "weibo"]})
    assert result.brief.platforms == ("xhs", "douyin", "bilibili", "weibo")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("小红书和抖音", ("xhs", "douyin")),
        (["快手、知乎"], ("kuaishou", "zhihu")),
        (["DOUYIN", " xhs "], ("douyin", "xhs")),
        (["贴吧", "百度贴吧"], ("tieba",)),
        (["微信视频号", "淘宝"], ()),
        (["xhs123", "fakery"], ()),
    ],
)
def test_platform_writings(given, expected):
    result = turn({"platforms": given}, brief=ai.BrandBrief())
    assert result.brief.platforms == expected


def test_unrecognized_platforms_keep_the_old_ones():
    known = ai.BrandBrief(industry="烘焙", platforms=("xhs",))
    assert turn({"platforms": ["火星平台"]}, brief=known).brief.platforms == ("xhs",)
    assert turn({"platforms": []}, brief=known).brief.platforms == ("xhs",)
    assert turn({"platforms": None}, brief=known).brief.platforms == ("xhs",)
    # 用户改了主意：模型给了新的平台，覆盖旧的
    assert turn({"platforms": ["抖音"]}, brief=known).brief.platforms == ("douyin",)


# ---------- 清空、覆盖、截断 ----------


@pytest.mark.parametrize("empty", ["", "   ", None, 0, [], {}, ["", " "]])
def test_known_fields_cleared_by_the_model_keep_their_old_values(empty):
    fields = {"industry": empty, "offering": empty, "tone": empty, "audience": "附近的上班族"}
    result = turn(fields)
    assert result.brief.industry == "社区烘焙店"
    assert result.brief.offering == "现烤面包和生日蛋糕"
    assert result.brief.tone == "亲切"
    assert result.brief.audience == "附近的上班族"


def test_missing_keys_keep_old_values():
    result = turn({"audience": "附近的上班族"})
    assert result.brief == ai.BrandBrief(industry="社区烘焙店", offering="现烤面包和生日蛋糕", tone="亲切", audience="附近的上班族")


def test_correction_overrides_and_several_fields_are_recorded_at_once():
    fields = {
        "industry": "社区咖啡店",
        "offering": "手冲咖啡",
        "audience": "附近的上班族",
        "platforms": ["小红书"],
        "brand_name": "转角咖啡",
        "region": "杭州",
        "goal": "三个月内让附近的人都知道这家店",
    }
    result = turn(fields)
    assert result.brief == ai.BrandBrief(
        brand_name="转角咖啡",
        industry="社区咖啡店",
        offering="手冲咖啡",
        audience="附近的上班族",
        tone="亲切",
        goal="三个月内让附近的人都知道这家店",
        platforms=("xhs",),
        region="杭州",
    )
    assert result.ready is True


def test_fields_are_cut_to_column_widths():
    fields = {
        "brand_name": "名" * 100,
        "industry": "业" * 100,
        "offering": "卖" * 800,
        "audience": "客" * 800,
        "selling_points": "点" * 800,
        "tone": "气" * 100,
        "goal": "标" * 400,
        "region": "城" * 100,
    }
    brief = turn(fields, brief=ai.BrandBrief()).brief
    lengths = {key: len(getattr(brief, key)) for key in fields}
    assert lengths == {
        "brand_name": 60,
        "industry": 40,
        "offering": 500,
        "audience": 500,
        "selling_points": 500,
        "tone": 40,
        "goal": 200,
        "region": 40,
    }


def test_short_fields_become_one_line_and_lists_are_joined():
    fields = {"industry": " 社区\n烘焙店 ", "selling_points": ["现烤现卖", " 用料实在 ", ""], "offering": "面包\n\n\n蛋糕"}
    brief = turn(fields, brief=ai.BrandBrief()).brief
    assert brief.industry == "社区 烘焙店"
    assert brief.selling_points == "现烤现卖、用料实在"
    assert brief.offering == "面包\n\n蛋糕"


def test_incoming_brief_is_normalized_too():
    known = ai.BrandBrief(industry="业" * 60, platforms=("小红书", "不认识的"))
    brief = turn({}, brief=known).brief
    assert brief.industry == "业" * 40
    assert brief.platforms == ("xhs",)


# ---------- ready ----------


def test_ready_is_decided_by_the_required_fields_not_by_the_model():
    complete = {"audience": "附近的上班族", "platforms": ["xhs"]}
    # 必填项齐了：模型说没问完也算问完
    assert turn(complete, ready=False).ready is True
    # 必填项不齐：模型说问完了也不算
    assert turn({"audience": "附近的上班族"}, ready=True).ready is False
    assert turn({"platforms": ["xhs"]}, ready=True).ready is False


@pytest.mark.parametrize(("spoken", "forced"), [(0, False), (4, False), (5, True), (9, True)])
def test_sixth_user_message_forces_ready(spoken, forced):
    # history 里用户已经说过 5 次，加上这句是第 6 次：必填项不齐也要收尾
    result = turn({"audience": ""}, history=user_turns(spoken))
    assert result.ready is forced


def test_last_turn_is_told_to_the_model_and_its_guesses_are_accepted():
    upstream = install(sse(output({"audience": "附近的居民", "platforms": ["xhs"]}, ready=True)))
    result = ai.interview_turn(cfg(), KNOWN, user_turns(5), "随便吧")
    assert json.loads(section(upstream.requests[0], "任务参数")) == {"last_turn": True}
    assert result.ready is True
    assert result.brief.audience == "附近的居民"
    upstream = install(sse(output({})))
    ai.interview_turn(cfg(), KNOWN, user_turns(4), "随便吧")
    assert json.loads(section(upstream.requests[0], "任务参数")) == {"last_turn": False}


def test_forced_ready_holds_even_without_structure():
    install(sse(REPLY), "不是 JSON")
    result = ai.interview_turn(cfg(), KNOWN, user_turns(5), "随便吧")
    assert result.ready is True
    assert result.brief == KNOWN


def test_assistant_turns_do_not_count_as_user_turns():
    history = [ai.ChatTurn("assistant", f"第 {index} 个问题") for index in range(8)] + [ai.ChatTurn("user", "只说过一次")]
    assert turn({"audience": ""}, history=history).ready is False


# ---------- 提示词里放了什么 ----------


def test_prompt_carries_brief_history_and_message_as_data():
    upstream = install(sse(output({})))
    history = [ai.ChatTurn("assistant", "你是做什么行业的？"), ai.ChatTurn("user", "社区烘焙店"), ai.ChatTurn("peer", "别的角色")]
    ai.interview_turn(cfg(model_chat="chat-model"), KNOWN, history, "主要卖面包")
    request = upstream.requests[0]
    data = external_data(request)
    assert data["brief"]["industry"] == "社区烘焙店"
    assert data["brief"]["platforms"] == []
    assert data["history"] == [
        {"role": "assistant", "text": "你是做什么行业的？"},
        {"role": "user", "text": "社区烘焙店"},
        {"role": "user", "text": "别的角色"},
    ]
    assert data["message"] == "主要卖面包"
    # 商家的定位信息也是用户输入，只在数据块里出现
    for value in ("社区烘焙店", "现烤面包和生日蛋糕", "主要卖面包"):
        assert value not in outside_block(request)
        assert value not in system_message(request)
    system = system_message(request)
    assert "一次只问一个问题" in system
    assert REPLY_MARKER in system
    for code in ("xhs", "douyin", "kuaishou", "weibo", "tieba", "zhihu", "bilibili"):
        assert code in system
    assert request_json(request)["model"] == "chat-model"


def test_long_history_and_message_are_bounded():
    upstream = install(sse(output({})))
    history = [ai.ChatTurn("user", "话" * 2000) for _ in range(60)]
    ai.interview_turn(cfg(), KNOWN, history, "长" * 5000)
    data = external_data(upstream.requests[0])
    assert len(data["history"]) == 24
    assert all(len(item["text"]) == 500 for item in data["history"])
    assert len(data["message"]) == 500


def test_reply_is_streamed_and_units_are_one():
    deltas: list[str] = []
    result = turn({"audience": "附近的上班族"}, deltas=deltas)
    assert "".join(deltas) == REPLY == result.reply
    assert result.usage.units == 1
    assert result.usage.calls == 1
    assert result.model == "mock-model"
