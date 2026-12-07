"""日常对话的新输出和上下文（契约第 25.2 节）：建议的下一句话、新动作、按字数预算截的历史、事实摘要和产品说明、带图。"""

from __future__ import annotations

import json

import api.ai as ai
from api.ai.fake_assistant import fake_assistant_turn, parse_times
from api.ai.prompts_studio import HISTORY_BUDGET_CHARS
from api.ai.streaming import REPLY_MARKER
from api.ai.tests.helpers import cfg, external_data, install, request_json, sse, system_message, user_message

BRIEF = ai.BrandBrief(industry="社区烘焙店", offering="现烤面包", audience="附近的上班族", platforms=("xhs",))
DEFINITION = {
    "version": 1,
    "stages": [
        {"type": "plan", "topics_per_week": 5, "pillars": ["产品种草"]},
        {"type": "create", "formats": ["image_text"], "images_per_post": 3},
        {"type": "review", "mode": "manual"},
        {"type": "publish", "account_ids": [], "slots": ["12:00", "20:00"], "per_day": 2},
        {"type": "engage", "enabled": False, "keywords": [], "actions": ["reply"], "min_score": 60},
    ],
}
FACTS = {
    "team": {"status": "active", "revision": 3, "roles": [{"key": "planner", "name": "策划", "state": "idle", "status_line": "本周排了 5 个选题"}]},
    "today": {"day": "2026-12-04", "produced": 2, "published": 1, "replies": 0, "leads": 0},
    "last_7_days": {"produced": 9, "published": 6, "replies": 3, "leads": 2},
    "pending": {"review": 2, "reply_drafts": 1, "problems": 0},
    "accounts": [{"id": 7, "platform": "xhs", "nickname": "转角烘焙", "state": "active", "runner_online": True}],
    "runners": [{"name": "店里电脑", "online": True}],
    "ai_units": {"left": 873, "total": 1000, "used": 127},
    "subscription": {"active": True, "plan": "入门版", "expire_at": "2026-12-31"},
    "last_change": {"revision": 3, "summary": "每天发布改成 2 条", "ops": [{"op": "set", "path": "publish.per_day", "value": 2}]},
}


def output(structure, reply: str = "好的。") -> str:
    return f"{reply}\n{REPLY_MARKER}\n" + json.dumps(structure, ensure_ascii=False)


def run(structure, **kwargs):
    upstream = install(sse(output(structure)))
    params = {"definition": DEFINITION, "context": FACTS, "history": [], "text": "每天发两条吧"}
    params.update(kwargs.pop("params", {}))
    result = ai.assistant_turn(kwargs.pop("config", cfg(model_chat="chat-model")), BRIEF, **params)
    return result, upstream


# ---------- 解析 ----------


def test_suggestions_are_trimmed_deduplicated_and_capped():
    structure = {"ops": [], "actions": [], "suggestions": ["再多一条", " 再多一条 ", None, 3, "今天的\n战报", "这是一句特别特别特别特别特别特别特别长的建议，超出了上限", "第五句"]}
    result, _ = run(structure)
    assert result.suggestions[:2] == ("再多一条", "今天的 战报")
    assert len(result.suggestions) == 3 and result.suggestions[2].startswith("这是一句特别")
    assert all(len(item) <= 24 for item in result.suggestions)


def test_missing_or_bad_suggestions_are_empty():
    for value in (None, "再多一条", {"a": 1}):
        result, _ = run({"ops": [], "actions": [], "suggestions": value})
        assert result.suggestions == ()


def test_generate_and_undo_actions_pass_through():
    actions = [{"action": "generate", "kind": "image", "prompt": "刚出炉的面包"}, {"action": "undo"}]
    result, _ = run({"ops": [], "actions": actions, "suggestions": []})
    assert result.actions == tuple(actions)


# ---------- 上下文 ----------


def test_history_is_cut_by_a_character_budget_not_a_count():
    short = [ai.ChatTurn("user" if index % 2 == 0 else "assistant", f"第{index}句") for index in range(60)]
    kept = ai.fit_history(short)
    # 都是很短的话：60 条全都放得下，不会因为条数被砍
    assert len(kept) == 60 and kept[-1]["text"] == "第59句"

    long = [ai.ChatTurn("assistant", "长" * 2000) for _ in range(30)] + [ai.ChatTurn("user", "改回去")]
    kept = ai.fit_history(long)
    assert kept[-1] == {"role": "user", "text": "改回去"}
    assert all(len(item["text"]) <= 500 for item in kept)
    assert sum(len(item["text"]) for item in kept) <= HISTORY_BUDGET_CHARS
    assert len(kept) < len(long)

    # 最近的一条再长也留着（截到单条上限）
    assert len(ai.fit_history([ai.ChatTurn("user", "x" * 9000)], budget=10)) == 1


def test_prompt_has_facts_as_data_and_the_product_guide_as_rules():
    history = [ai.ChatTurn("assistant", "长" * 2000) for _ in range(30)] + [ai.ChatTurn("user", "每天发 2 条")]
    _, upstream = run({"ops": [], "actions": [], "suggestions": []}, params={"history": history, "text": "再多一条"})
    request = upstream.requests[0]
    data = external_data(request)
    assert data["context"] == FACTS
    assert sum(len(item["text"]) for item in data["history"]) <= HISTORY_BUDGET_CHARS
    assert data["history"][-1]["text"] == "每天发 2 条"
    system = system_message(request)
    assert ai.PRODUCT_GUIDE.strip()[:40] in system
    assert "Markdown" in system and "suggestions" in system
    assert "不报任何价格数字" in system and "不说「保证」" in system
    assert "last_change" in system and "undo" in system and "generate" in system
    assert request_json(request)["model"] == "chat-model"


def test_product_guide_does_not_promise_or_quote_prices():
    guide = ai.PRODUCT_GUIDE
    assert "/plan" in guide and "/accounts?connect=1" in guide and "/accounts?tab=runners" in guide
    for word in ("元", "¥", "包月", "保证不", "不会被封"):
        assert word not in guide


# ---------- 带图 ----------


def test_images_without_a_vision_model_go_as_text():
    image = ai.ChatImage(name="店面.png", description="门口的招牌", tags=("门店", "招牌"), data=b"\x89PNG\r\n\x1a\nxxxx")
    result, upstream = run({"ops": [], "actions": [], "suggestions": []}, params={"images": [image], "text": "这张图怎么样"})
    request = upstream.requests[0]
    assert request_json(request)["model"] == "chat-model"
    assert isinstance(user_message(request), str)
    assert external_data(request)["attachments"] == [{"kind": "image", "name": "店面.png", "tags": ["门店", "招牌"], "description": "门口的招牌"}]
    assert "看不到画面本身" in system_message(request)
    assert result.saw_images is False


def test_images_with_a_vision_model_are_sent_to_it():
    image = ai.ChatImage(name="店面.png", description="", tags=(), data=b"\x89PNG\r\n\x1a\nxxxx")
    result, upstream = run({"ops": [], "actions": [], "suggestions": []}, params={"images": [image], "text": "这张图怎么样"}, config=cfg(model_chat="chat-model", model_vision="vision-model"))
    body = request_json(upstream.requests[0])
    assert body["model"] == "vision-model"
    content = body["messages"][1]["content"]
    assert content[0]["type"] == "text" and content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert result.saw_images is True
    # 没有图片内容（读不到文件）时不当成看过
    empty = ai.ChatImage(name="丢了.png")
    result, upstream = run({"ops": [], "actions": [], "suggestions": []}, params={"images": [empty], "text": "这张图"}, config=cfg(model_chat="chat-model", model_vision="vision-model"))
    assert request_json(upstream.requests[0])["model"] == "chat-model" and result.saw_images is False


# ---------- 模拟实现 ----------


def test_fake_follows_up_on_the_last_change():
    reply, value = fake_assistant_turn(DEFINITION, FACTS, "再多一条")
    assert value["ops"] == [{"op": "set", "path": "publish.per_day", "value": 3}]
    _, value = fake_assistant_turn(DEFINITION, {**FACTS, "last_change": None}, "再多一条")
    assert value["ops"] == [] and "每天发几条" in _
    _, value = fake_assistant_turn(DEFINITION, {**FACTS, "last_change": {"ops": [{"op": "set", "path": "publish.slots", "value": ["12:00"]}]}}, "不对，是晚上 8 点半")
    assert value["ops"] == [{"op": "set", "path": "publish.slots", "value": ["20:30"]}]
    _, value = fake_assistant_turn(DEFINITION, FACTS, "改回去")
    assert value["actions"] == [{"action": "undo"}]


def test_fake_answers_from_the_facts_only():
    reply, value = fake_assistant_turn(DEFINITION, FACTS, "AI 额度还剩多少")
    assert "**873**" in reply and "1000" in reply and value["ops"] == [] and value["actions"] == []
    reply, _ = fake_assistant_turn(DEFINITION, FACTS, "今天怎么样")
    assert "**2**" in reply and "**1**" in reply
    reply, _ = fake_assistant_turn(DEFINITION, FACTS, "有什么等我处理")
    assert "2 条内容" in reply and "1 条回复" in reply
    reply, _ = fake_assistant_turn(DEFINITION, {}, "今天怎么样")
    assert "看不到" in reply
    reply, _ = fake_assistant_turn(DEFINITION, FACTS, "会不会封号？")
    assert "限流" in reply and "不会封号" not in reply
    reply, _ = fake_assistant_turn(DEFINITION, FACTS, "帮我订一张去上海的机票")
    assert reply.startswith("这个我现在答不了")


def test_fake_generate_and_images():
    _, value = fake_assistant_turn(DEFINITION, FACTS, "生成一张图：刚出炉的肉桂卷")
    assert value["actions"] == [{"action": "generate", "kind": "image", "prompt": "刚出炉的肉桂卷"}]
    _, value = fake_assistant_turn(DEFINITION, FACTS, "帮我做个视频：早上开门")
    assert value["actions"] == [{"action": "generate", "kind": "video", "prompt": "早上开门"}]
    image = ai.ChatImage(name="店面.png", description="门口的招牌")
    reply, _ = fake_assistant_turn(DEFINITION, FACTS, "你看看", images=[image], vision=False)
    assert "看不到图片本身" in reply and "门口的招牌" in reply
    reply, _ = fake_assistant_turn(DEFINITION, FACTS, "你看看", images=[image], vision=True)
    assert "看不到" not in reply


def test_fake_suggestions_are_at_most_three():
    for text in ("每天发 3 条", "今天怎么样", "改回去", "随便说点什么", "你好"):
        _, value = fake_assistant_turn(DEFINITION, FACTS, text)
        assert len(value["suggestions"]) <= 3


def test_parse_times():
    assert parse_times("发布时间改到晚上 8 点半和中午12点") == ["12:00", "20:30"]
    assert parse_times("改到 18:30") == ["18:30"]
    assert parse_times("语气活泼一点") == []
    assert parse_times("改到晚上") == ["20:00"]
