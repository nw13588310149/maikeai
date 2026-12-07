"""获客回复起草：结尾引导话由代码接上、总长 60 字内；高级模式要求进提示词；默认附图；换个写法。"""

from __future__ import annotations

from random import Random

from sqlalchemy import select

from api.ai import LlmConfig, ProductBrief, draft_message
from api.ai.drafting import REPLY_MAX_LEN, join_tail
from api.ai.prompts import draft_messages
from api.content.assets import create_asset_from_bytes
from api.mk import consts
from api.mk.jobs import job_mk_dispatch
from api.mk.models import Campaign, Item, Lead, OutreachAction, PlatformAccount, Product, Runner
from api.mk.phase2_service import engager_instruction
from api.mk.utils import version_at_least
from api.models import Workspace

from .mk_helpers import make_logged_in_account, register_merchant
from .studio_helpers import image_bytes, merchant

CTA = "注册送1天，扫图里的码就能试"
COMMENT = "也不出个自动合成。有人说科技点满要40万家园币，这要合成得合到猴年马月去"


def _workspace_id(db, user) -> int:
    return db.scalar(select(Workspace.id).where(Workspace.owner_id == user["user"]["id"]))


def test_join_tail_keeps_cta_whole_at_the_end():
    body = "合成确实磨人，厨房二合能按订单缺口自动生产、合成棋子，还自动领体力交单，回来直接看结果就行，不用一个个点"
    text = join_tail(body, CTA, REPLY_MAX_LEN)
    assert text.endswith(CTA) and len(text) <= REPLY_MAX_LEN
    # 模型自己写了引导话，也只留结尾那一句
    twice = join_tail(f"厨房二合会自动合成。{CTA}", CTA, REPLY_MAX_LEN)
    assert twice == f"厨房二合会自动合成。{CTA}"
    assert join_tail("", CTA, REPLY_MAX_LEN) == CTA


def test_version_at_least():
    assert version_at_least("0.4.0", "0.4.0") and version_at_least("0.10.1", "0.4.0") and version_at_least("1.0", "0.4.0")
    assert not version_at_least("0.3.1", "0.4.0") and not version_at_least(None, "0.4.0") and not version_at_least("dev", "0.4.0")


def test_fake_draft_appends_cta_within_limit():
    product = ProductBrief(name="托管", selling_points="厨房二合：按订单缺口自动生产、合成棋子", cta=CTA)
    cfg = LlmConfig(base_url="", api_key="", model_score="", model_draft="", fake=True)
    draft = draft_message(cfg, product, platform="douyin", kind="reply", comment_text=COMMENT, append_cta=True)
    assert draft.text.endswith(CTA) and len(draft.text) <= REPLY_MAX_LEN
    plain = draft_message(cfg, product, platform="douyin", kind="reply", comment_text=COMMENT)
    assert not plain.text.endswith(CTA)


def test_prompt_has_rules_in_order_tail_and_fact_rule(client, db):
    user = merchant(client, db, "13997100001")
    ops = [
        {"op": "add", "path": "flow.engager.custom", "value": {"name": "评论区回复规则", "instruction": "先接住对方的话，不要提脚本、外挂、封号，不留网址", "after": "draft"}},
    ]
    assert not client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": ops}).json()["rejected"]
    first = client.get("/api/v1/workflow", headers=user["h"]).json()
    flows = first.get("definition", first.get("workflow", {}).get("definition", {})).get("flows") or {}
    first_id = flows["engager"]["custom"][0]["id"]
    more = [
        {"op": "add", "path": "flow.engager.custom", "value": {"name": "玩法对照一", "instruction": "合成、厨房→厨房二合：按订单缺口自动生产、合成棋子", "after": first_id}},
    ]
    assert not client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": more}).json()["rejected"]
    rules = engager_instruction(db, _workspace_id(db, user))
    assert rules.index("评论区回复规则") < rules.index("玩法对照一")
    assert "1.【评论区回复规则】" in rules and "2.【玩法对照一】" in rules
    system, message = draft_messages(
        ProductBrief(name="托管", selling_points="厨房二合"),
        platform="douyin", kind="reply", source="comment", max_len=44, nickname="玩家", comment_text=COMMENT,
        item_title="", avoid_texts=[], rewrite_note="", workflow_instruction=rules, cta_tail=CTA,
    )
    assert "玩法对照一" in message and CTA in message and "结尾引导话" in message
    assert "原话没写过的功能" in system


def _seed(db, user, account_id: int, *, image_id: int | None) -> tuple[Lead, OutreachAction]:
    ws = _workspace_id(db, user)
    product = Product(workspace_id=ws, name="疯狂水世界托管", selling_points="厨房二合：按订单缺口自动生产、合成棋子", cta=CTA)
    db.add(product)
    db.flush()
    campaign = Campaign(
        workspace_id=ws, product_id=product.id, name="找客户", status="active", platforms=["fake"], keywords=["托管"],
        account_ids=[account_id], options={"reply_image_id": image_id},
    )
    db.add(campaign)
    db.flush()
    item = Item(workspace_id=ws, campaign_id=campaign.id, platform="fake", platform_item_id="v1", url="https://fake/post/v1", title="攻略", content="", author_uid="a1", author_name="博主")
    db.add(item)
    db.flush()
    lead = Lead(
        workspace_id=ws, campaign_id=campaign.id, product_id=product.id, platform="fake", item_id=item.id, source="comment",
        platform_comment_id="c1", platform_uid="buyer", nickname="玩家", content=COMMENT, status=consts.LEAD_DRAFTED, found_by_account_id=account_id,
    )
    db.add(lead)
    db.flush()
    action = OutreachAction(
        workspace_id=ws, campaign_id=campaign.id, lead_id=lead.id, account_id=account_id, platform="fake", kind=consts.ACTION_KIND_REPLY,
        origin=consts.ORIGIN_OUTREACH, target_uid="buyer", target_name="玩家", text="旧的草稿", state=consts.ACTION_DRAFT, check_result={"ok": True, "hits": []},
    )
    db.add(action)
    db.commit()
    return lead, action


def test_regenerate_existing_draft_rewrites_in_place_with_cta_and_default_image(client, db, monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")
    user = register_merchant(client, db, "13997100002")
    _, account = make_logged_in_account(client, db, user)
    asset = create_asset_from_bytes(db, _workspace_id(db, user), image_bytes(), filename="invite.png", content_type="image/png", source="upload")
    db.commit()
    lead, action = _seed(db, user, account["id"], image_id=asset.id)

    res = client.post(f"/api/v1/actions/{action.id}/regenerate", headers=user["h"])
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["id"] == action.id and body["state"] == consts.ACTION_DRAFT
    assert body["text"] != "旧的草稿" and body["text"].endswith(CTA) and len(body["text"]) <= REPLY_MAX_LEN
    assert body["image_ids"] == [asset.id] and body["images"][0]["id"] == asset.id

    # 手动「起草回复」对已有草稿的人也是改这条草稿
    again = client.post(f"/api/v1/leads/{lead.id}/draft", headers=user["h"])
    assert again.status_code == 200, again.text
    assert again.json()["id"] == action.id

    listed = client.get("/api/v1/actions", headers=user["h"], params={"state": "draft"}).json()["items"]
    assert listed[0]["images"][0]["id"] == asset.id


def test_reply_with_image_waits_for_a_runner_that_can_upload(client, db):
    user = register_merchant(client, db, "13997100006")
    runner, account = make_logged_in_account(client, db, user)
    asset = create_asset_from_bytes(db, _workspace_id(db, user), image_bytes(), filename="invite.png", content_type="image/png", source="upload")
    db.commit()
    _, action = _seed(db, user, account["id"], image_id=asset.id)
    action.image_ids = [asset.id]
    action.state = consts.ACTION_APPROVED
    old = db.get(Runner, db.get(PlatformAccount, account["id"]).runner_id)
    old.version = "0.3.1"
    db.commit()
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    db.refresh(action)
    assert action.state == consts.ACTION_APPROVED and action.job_id is None
    old.version = "0.4.0"
    db.commit()
    assert job_mk_dispatch(db, rng=Random(1)) == 1
    payload = runner.lease()[0]["payload"]
    assert payload["images"][0]["asset_id"] == asset.id and payload["text"]


def test_actions_always_have_images_list(client, db):
    user = register_merchant(client, db, "13997100004")
    _, account = make_logged_in_account(client, db, user)
    _seed(db, user, account["id"], image_id=None)
    items = client.get("/api/v1/actions", headers=user["h"]).json()["items"]
    assert items and all(item["images"] == [] for item in items)


def test_workflow_reply_settings_reach_product_and_campaign(client, db):
    user = merchant(client, db, "13997100005")
    ws = _workspace_id(db, user)
    asset = create_asset_from_bytes(db, ws, image_bytes(), filename="invite.png", content_type="image/png", source="upload")
    db.commit()
    ops = [
        {"op": "set", "path": "engage.reply_cta", "value": CTA},
        {"op": "set", "path": "engage.reply_image_id", "value": asset.id},
    ]
    res = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": ops})
    assert res.status_code == 200 and not res.json()["rejected"], res.text
    db.expire_all()
    campaign = db.scalar(select(Campaign).where(Campaign.workspace_id == ws))
    assert campaign.options["reply_image_id"] == asset.id
    assert db.get(Product, campaign.product_id).cta == CTA
    bad = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.reply_image_id", "value": 999999}]}).json()
    assert bad["rejected"]
    cleared = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.reply_image_id", "value": None}]})
    assert not cleared.json()["rejected"]
    db.expire_all()
    assert db.scalar(select(Campaign).where(Campaign.workspace_id == ws)).options["reply_image_id"] is None
