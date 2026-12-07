"""岗位节点、工作流兼容和提示词接入测试。"""

from pathlib import Path

from api.ai.prompts_studio import post_messages, topics_messages
from api.ai.types import BrandBrief
from api.flow.nodes import SYSTEM_NODES
from api.flow.workflow import default_definition, normalize

from .studio_helpers import merchant


def _ops(client, user, *ops):
    response = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": list(ops)})
    assert response.status_code == 200, response.text
    return response.json()


def _custom(workflow, role="creator"):
    return workflow["definition"]["flows"][role]["custom"]


def test_system_node_names_match_frontend_table():
    source = (Path(__file__).parents[2] / "web" / "src" / "lib" / "flowNodes.ts").read_text(encoding="utf-8")
    for nodes in SYSTEM_NODES.values():
        for node in nodes:
            assert f"id: '{node['id']}'" in source
            assert f"name: '{node['name']}'" in source


    old = default_definition()
    old["employees"] = [{"key": "legacy", "nodes": [{"id": "bad"}]}]
    old["flows"] = {"creator": {"custom": [{"id": "c_old", "name": "补充", "instruction": "写清楚来源", "enabled": True, "after": "missing"}]}}
    cleaned = normalize(old)
    assert "employees" not in cleaned
    assert cleaned["flows"]["creator"]["custom"][0]["after"] == "quality"


def test_custom_node_ops_validate_order_and_undo(client, db, studio):
    user = merchant(client, db, "13993000101")
    added = _ops(client, user, {"op": "add", "path": "flow.creator.custom", "value": {"name": "补充来源", "instruction": "正文写清楚信息来源", "after": "copy"}})
    node = _custom(added["workflow"])[0]
    assert node["id"].startswith("c_") and added["team"]["flows"]["creator"]["nodes"][2]["id"] == node["id"]
    updated = _ops(
        client,
        user,
        {"op": "set", "path": f"flow.creator.node.{node['id']}.name", "value": "补充真实来源"},
        {"op": "set", "path": f"flow.creator.node.{node['id']}.instruction", "value": "正文写清楚公开来源"},
        {"op": "set", "path": f"flow.creator.node.{node['id']}.enabled", "value": False},
        {"op": "set", "path": f"flow.creator.node.{node['id']}.after", "value": "media"},
    )
    assert _custom(updated["workflow"])[0]["after"] == "media"
    assert not _custom(updated["workflow"])[0]["enabled"]
    removed = _ops(client, user, {"op": "remove", "path": "flow.creator.custom", "value": node["id"]})
    assert _custom(removed["workflow"]) == []
    assert client.post("/api/v1/workflow/undo", headers=user["h"]).status_code == 200


def test_custom_node_rejections_and_limit(client, db, studio):
    user = merchant(client, db, "13993000102")
    invalid = _ops(client, user, {"op": "add", "path": "flow.creator.custom", "value": {"name": "坏", "instruction": "要求", "after": "missing"}})
    assert invalid["revision"] is None and invalid["rejected"]
    assert _ops(client, user, {"op": "set", "path": "flow.creator.node.copy.name", "value": "不能改系统节点"})["rejected"]
    ids = []
    for index in range(8):
        out = _ops(client, user, {"op": "add", "path": "flow.creator.custom", "value": {"name": f"节点{index}", "instruction": "补充一条要求", "after": "copy"}})
        ids.append(_custom(out["workflow"])[-1]["id"])
    full = _ops(client, user, {"op": "add", "path": "flow.creator.custom", "value": {"name": "第九个", "instruction": "补充一条要求", "after": "copy"}})
    assert full["revision"] is None and "8" in full["rejected"][0]["reason"]
    first = _ops(client, user, {"op": "set", "path": f"flow.creator.node.{ids[1]}.after", "value": ids[0]})
    cycle = _ops(client, user, {"op": "set", "path": f"flow.creator.node.{ids[0]}.after", "value": ids[1]})
    assert first["rejected"] == [] and cycle["rejected"]


def test_team_returns_contract_flow_nodes(client, db, studio):
    user = merchant(client, db, "13993000103")
    team = client.get("/api/v1/team", headers=user["h"]).json()
    assert set(team["flows"]) == {"planner", "creator", "reviewer", "publisher", "engager"}
    assert len(team["flows"]["creator"]["nodes"]) == 4
    assert all(set(node) >= {"id", "name", "description", "type", "system", "enabled", "locked", "lock_reason", "toggle", "params", "instruction", "state", "state_line"} for node in team["flows"]["creator"]["nodes"])


def test_custom_instruction_is_in_prompt_and_not_word_filtered(client, db, studio):
    user = merchant(client, db, "13993000104")
    added = _ops(client, user, {"op": "add", "path": "flow.planner.custom", "value": {"name": "补充事实", "instruction": "每个选题写清楚公开来源", "after": "topics"}})
    brief = BrandBrief(brand_name="测试店", industry="培训")
    assert "每个选题写清楚公开来源" in topics_messages(brief, {}, ["方向"], ["image_text"], 1, [], "每个选题写清楚公开来源")[1]
    assert "按门店说明写" in post_messages(brief, topic="题目", angle="角度", pillar="方向", platform="xhs", n_images=1, assets=[], instruction="", workflow_instruction="按门店说明写", avoid_titles=[], banned_words=[], rewrite_note="")[1]
    # 「不要做什么」的规则里会写到违禁词，补充要求本身不拿词表拦；发出去的话术另有检查
    rule = _ops(client, user, {"op": "add", "path": "flow.engager.custom", "value": {"name": "回复规则", "instruction": "不要提脚本、外挂、封号，不留网址", "after": "draft"}})
    assert not rule["rejected"]
    too_long = _ops(client, user, {"op": "add", "path": "flow.engager.custom", "value": {"name": "太长", "instruction": "字" * 301, "after": "draft"}})
    assert too_long["rejected"]
