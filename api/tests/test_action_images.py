"""评论/回复附图：改草稿、下发载荷、执行端取素材。"""

from __future__ import annotations

from sqlalchemy import select

from api.content.assets import create_asset_from_bytes
from api.content.publishing import payload_asset_ids
from api.mk import consts
from api.mk.models import Campaign, Item, Lead, OutreachAction, PlatformAccount, Product
from api.mk.payloads import write_job_payload
from api.mk.queue import enqueue
from api.models import Workspace

from .mk_helpers import make_logged_in_account, register_merchant
from .studio_helpers import image_bytes


def _workspace_id(db, user) -> int:
    return db.scalar(select(Workspace.id).where(Workspace.owner_id == user["user"]["id"]))


def _seed_action(db, user, account_id: int) -> OutreachAction:
    ws = _workspace_id(db, user)
    product = Product(workspace_id=ws, name="面包店")
    db.add(product)
    db.flush()
    campaign = Campaign(
        workspace_id=ws,
        product_id=product.id,
        name="找客户",
        status="active",
        platforms=["fake"],
        keywords=["面包"],
        account_ids=[account_id],
    )
    db.add(campaign)
    db.flush()
    item = Item(
        workspace_id=ws,
        campaign_id=campaign.id,
        platform="fake",
        platform_item_id="v1",
        url="https://fake/post/v1",
        title="周末面包",
        content="",
        author_uid="a1",
        author_name="路人",
    )
    db.add(item)
    db.flush()
    lead = Lead(
        workspace_id=ws,
        campaign_id=campaign.id,
        product_id=product.id,
        platform="fake",
        item_id=item.id,
        source="comment",
        platform_comment_id="c1",
        platform_uid="buyer",
        nickname="想买的人",
        content="多少钱",
        status=consts.LEAD_DRAFTED,
        found_by_account_id=account_id,
    )
    db.add(lead)
    db.flush()
    action = OutreachAction(
        workspace_id=ws,
        campaign_id=campaign.id,
        lead_id=lead.id,
        account_id=account_id,
        platform="fake",
        kind=consts.ACTION_KIND_REPLY,
        origin=consts.ORIGIN_OUTREACH,
        target_uid="buyer",
        target_name="想买的人",
        text="可以私信我看菜单～",
        state=consts.ACTION_DRAFT,
        check_result={"ok": True, "hits": []},
    )
    db.add(action)
    db.commit()
    return action


def test_put_action_attaches_image_and_payload_includes_fileref(client, db):
    user = register_merchant(client, db, "13997000011")
    runner, account = make_logged_in_account(client, db, user)
    action = _seed_action(db, user, account["id"])
    asset = create_asset_from_bytes(
        db,
        _workspace_id(db, user),
        image_bytes(),
        filename="menu.png",
        content_type="image/png",
        source="upload",
    )
    db.commit()

    res = client.put(
        f"/api/v1/actions/{action.id}",
        headers=user["h"],
        json={"text": "看这张菜单", "image_ids": [asset.id]},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["image_ids"] == [asset.id]
    assert body["images"] and body["images"][0]["id"] == asset.id and body["images"][0]["kind"] == "image"

    db.refresh(action)
    payload = write_job_payload(db, action)
    assert payload["text"] == "看这张菜单"
    assert payload["images"] and payload["images"][0]["asset_id"] == asset.id
    assert payload_asset_ids(payload) == {asset.id}

    job = enqueue(
        db,
        kind=consts.KIND_REPLY_COMMENT,
        account=db.get(PlatformAccount, action.account_id),
        payload=payload,
        ref_type="action",
        ref_id=action.id,
    )
    db.commit()
    runner.heartbeat()
    leased = runner.lease()
    assert leased and leased[0]["id"] == job.id
    got = client.get(
        f"/api/v1/runner/assets/{asset.id}",
        headers=runner.h,
        params={"job_id": job.id, "lease_token": leased[0]["lease_token"]},
    )
    assert got.status_code == 200
    assert got.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_dm_rejects_images(client, db):
    user = register_merchant(client, db, "13997000012")
    _, account = make_logged_in_account(client, db, user)
    action = _seed_action(db, user, account["id"])
    asset = create_asset_from_bytes(
        db,
        _workspace_id(db, user),
        image_bytes((40, 120, 200)),
        filename="menu.png",
        content_type="image/png",
        source="upload",
    )
    action.kind = consts.ACTION_KIND_DM
    db.commit()
    res = client.put(
        f"/api/v1/actions/{action.id}",
        headers=user["h"],
        json={"text": "你好", "image_ids": [asset.id]},
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "images_not_allowed"
