"""日常对话 assistant_turn 的真实路径（契约第 16 节）：提示词里给了什么，返回的 ops、actions 怎么收敛。"""

from __future__ import annotations

import json

import pytest

import api.ai as ai
from api.ai.streaming import REPLY_MARKER
from api.ai.tests.helpers import cfg, external_data, install, outside_block, request_json, split_text, sse, system_message

BRIEF = ai.BrandBrief(industry="社区烘焙店", offering="现烤面包", audience="附近的上班族", platforms=("xhs",), tone="亲切")
DEFINITION = {
    "version": 1,
    "stages": [
        {"type": "plan", "topics_per_week": 5, "pillars": ["产品种草", "客户案例"]},
        {"type": "create", "formats": ["image_text"], "use_assets": "prefer_upload", "images_per_post": 3},
        {"type": "review", "mode": "manual"},
        {"type": "publish", "account_ids": [7], "slots": ["12:00", "20:00"], "per_day": 1},
        {"type": "engage", "enabled": False, "keywords": [], "actions": ["reply"], "min_score": 60},
    ],
}
CONTEXT = {"today": {"produced": 2, "published": 1}, "pending_review": 3, "accounts": [{"id": 7, "nickname": "转角烘焙", "connected": True}]}
REPLY = "好的，已改成每天发 2 条。"


def output(structure, reply: str = REPLY) -> str:
    return f"{reply}\n{REPLY_MARKER}\n" + (structure if isinstance(structure, str) else json.dumps(structure, ensure_ascii=False))


def turn(structure, *, text="每天发两条吧", history=(), deltas=None, reply: str = REPLY) -> ai.AssistantResult:
    install(sse(*split_text(output(structure, reply), 7)))
    on_delta = deltas.append if deltas is not None else None
    return ai.assistant_turn(
        cfg(model_chat="chat-model"),
        BRIEF,
        definition=DEFINITION,
        context=CONTEXT,
        history=list(history),
        text=text,
        on_delta=on_delta,
    )


def test_ops_and_actions_are_returned_as_tuples_of_dicts():
    structure = {
        "ops": [{"op": "set", "path": "publish.per_day", "value": 2}, {"op": "add", "path": "publish.slots", "value": "18:30"}],
        "actions": [{"action": "create_content", "topic": "秋季新品", "format": "image_text"}],
    }
    deltas: list[str] = []
    result = turn(structure, deltas=deltas)
    assert result.reply == REPLY == "".join(deltas)
    assert result.ops == tuple(structure["ops"])
    assert result.actions == tuple(structure["actions"])
    assert isinstance(result.ops, tuple)
    assert isinstance(result.actions, tuple)
    assert result.usage.units == 1
    assert result.model == "mock-model"


def test_non_dict_elements_are_dropped():
    structure = {
        "ops": [{"op": "set", "path": "publish.per_day", "value": 2}, "set publish.per_day 3", None, 5, ["op"], {"op": "remove"}],
        "actions": ["pause", {"action": "pause"}, [{"action": "resume"}], True],
    }
    result = turn(structure)
    assert result.ops == ({"op": "set", "path": "publish.per_day", "value": 2}, {"op": "remove"})
    assert result.actions == ({"action": "pause"},)


def test_ops_are_not_validated_against_the_whitelist():
    # 白名单校验由调用方做：这里原样返回，哪怕 path 和取值都不合法
    structure = {"ops": [{"op": "set", "path": "billing.price", "value": -1}, {"foo": "bar"}], "actions": [{"action": "delete_everything"}]}
    result = turn(structure)
    assert result.ops == ({"op": "set", "path": "billing.price", "value": -1}, {"foo": "bar"})
    assert result.actions == ({"action": "delete_everything"},)


@pytest.mark.parametrize(
    "structure",
    [
        {"ops": [], "actions": []},
        {},
        {"ops": None, "actions": None},
        {"ops": "none", "actions": 0},
        {"ops": {"op": "set"}, "actions": {"action": "pause"}},
    ],
)
def test_question_only_turn_has_empty_ops_and_actions(structure):
    upstream_reply = "今天做好了 2 条，发出去 1 条，还有 3 条等你确认。"
    result = turn(structure, text="今天怎么样", reply=upstream_reply)
    assert result.reply == upstream_reply
    assert result.ops == ()
    assert result.actions == ()


def test_too_many_ops_are_bounded():
    structure = {
        "ops": [{"op": "set", "path": "publish.per_day", "value": index} for index in range(100)],
        "actions": [{"action": "pause"}] * 50,
    }
    result = turn(structure)
    assert len(result.ops) == 20
    assert len(result.actions) == 10


def test_structure_that_is_not_an_object_uses_the_repair_request():
    upstream = install(sse(output("[1, 2]")), json.dumps({"ops": [{"op": "set", "path": "publish.per_day", "value": 2}], "actions": []}))
    result = ai.assistant_turn(cfg(), BRIEF, definition=DEFINITION, context=CONTEXT, history=[], text="每天发两条吧")
    assert upstream.calls == 2
    assert result.ops == ({"op": "set", "path": "publish.per_day", "value": 2},)


def test_reply_missing_gets_a_fallback_sentence():
    install(sse(f"{REPLY_MARKER}\n" + json.dumps({"ops": [{"op": "set", "path": "publish.per_day", "value": 2}], "actions": []})))
    deltas: list[str] = []
    result = ai.assistant_turn(cfg(), BRIEF, definition=DEFINITION, context=CONTEXT, history=[], text="每天发两条吧", on_delta=deltas.append)
    assert result.ops == ({"op": "set", "path": "publish.per_day", "value": 2},)
    assert result.reply == "好的，已经按你说的安排了。"
    assert deltas == [result.reply]
    install(sse(f"{REPLY_MARKER}\n" + '{"ops": [], "actions": []}'))
    result = ai.assistant_turn(cfg(), BRIEF, definition=DEFINITION, context=CONTEXT, history=[], text="……")
    assert result.ops == ()
    assert result.reply


# ---------- 提示词 ----------


def test_prompt_gives_brief_workflow_context_history_and_message_as_data():
    upstream = install(sse(output({"ops": [], "actions": []})))
    history = [ai.ChatTurn("user", "你好"), ai.ChatTurn("assistant", "你好，有什么要调整的？")]
    ai.assistant_turn(cfg(model_chat="chat-model"), BRIEF, definition=DEFINITION, context=CONTEXT, history=history, text="每天发两条吧")
    request = upstream.requests[0]
    data = external_data(request)
    assert set(data) == {"brief", "workflow", "context", "history", "message"}
    assert data["brief"]["industry"] == "社区烘焙店"
    assert data["brief"]["platforms"] == ["xhs"]
    # 工作流定义和现状原样作为 JSON 数据
    assert data["workflow"] == DEFINITION
    assert data["context"] == CONTEXT
    assert data["history"] == [{"role": "user", "text": "你好"}, {"role": "assistant", "text": "你好，有什么要调整的？"}]
    assert data["message"] == "每天发两条吧"
    outside = outside_block(request) + system_message(request)
    for value in ("社区烘焙店", "转角烘焙", "每天发两条吧", "产品种草"):
        assert value not in outside
    body = request_json(request)
    assert body["model"] == "chat-model"
    assert body["stream"] is True


def test_system_prompt_lists_the_op_whitelist_and_actions():
    upstream = install(sse(output({"ops": [], "actions": []})))
    ai.assistant_turn(cfg(), BRIEF, definition=DEFINITION, context=CONTEXT, history=[], text="每天发两条吧")
    system = system_message(upstream.requests[0])
    # 契约第 14.2 节的白名单
    paths = [
        "plan.topics_per_week",
        "plan.pillars",
        "create.formats",
        "create.use_assets",
        "create.images_per_post",
        "create.video_seconds",
        "create.voice",
        "create.ai_video_per_week",
        "review.mode",
        "publish.account_ids",
        "publish.slots",
        "publish.per_day",
        "engage.enabled",
        "engage.keywords",
        "engage.actions",
        "engage.min_score",
        "profile.brand_name",
        "profile.industry",
        "profile.offering",
        "profile.audience",
        "profile.selling_points",
        "profile.tone",
        "profile.goal",
        "profile.region",
        "profile.platforms",
    ]
    for path in paths:
        assert path in system, path
    # campaign_id 由后端回填，不在可改的范围里
    assert "campaign_id" not in system
    # 第 15.3 节的动作
    for action in ("create_content", "plan_topics", "pause", "resume"):
        assert action in system
    # 只回答问题时不出指令；数字只能取自现状；超出范围如实说做不到
    assert "只回答" in system
    assert "只能取自 context" in system
    assert "如实说做不到" in system
    assert REPLY_MARKER in system


def test_context_with_values_json_cannot_serialize_does_not_crash():
    import datetime

    upstream = install(sse(output({"ops": [], "actions": []})))
    context = {"now": datetime.datetime(2026, 12, 3, 9, 30), "day": datetime.date(2026, 12, 3)}
    result = ai.assistant_turn(cfg(), BRIEF, definition=DEFINITION, context=context, history=[], text="今天怎么样")
    assert result.reply == REPLY
    assert external_data(upstream.requests[0])["context"] == {"now": "2026-12-03 09:30:00", "day": "2026-12-03"}


def test_non_dict_definition_and_context_are_tolerated():
    upstream = install(sse(output({"ops": [], "actions": []})))
    ai.assistant_turn(cfg(), BRIEF, definition=None, context=None, history=[], text="今天怎么样")
    data = external_data(upstream.requests[0])
    assert data["workflow"] == {}
    assert data["context"] == {}
