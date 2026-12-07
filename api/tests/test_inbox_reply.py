from __future__ import annotations

from random import Random

import pytest
from sqlalchemy import select

from api.mk import consts
from api.mk.inbox import job_mk_inbox, job_mk_inbox_reply
from api.mk.jobs import job_mk_dispatch
from api.mk.models import Conversation, ConversationMessage, OutreachAction, PlatformAccount, Product

from .mk_helpers import make_logged_in_account, register_merchant


@pytest.fixture(autouse=True)
def _fake_llm(monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")


def _thread(comment_id: str, uid: str, text: str) -> dict:
    return {
        "kind": "comment",
        "platform_thread_id": comment_id,
        "peer": {"platform_uid": uid, "nickname": "路过的玩家", "avatar_url": None, "extra": {}},
        "item": {"platform_item_id": "note1", "url": "https://fake/explore/note1?xsec_token=t", "title": "硅矿怎么分配"},
        "messages": [{"platform_msg_id": comment_id, "direction": "in", "text": text, "sent_at": "2026-12-05T02:00:00Z"}],
    }


def test_publish_account_auto_replies_comments_on_own_posts(client, db):
    user = register_merchant(client, db, "13996000001")
    runner, account = make_logged_in_account(client, db, user)
    account_id = account["id"]
    own_uid = f"fake-uid-{account_id}"
    assert client.put(f"/api/v1/accounts/{account_id}", headers=user["h"], json={"purpose": "publish"}).json()["surfaces"] == ["creator"]
    row = db.get(PlatformAccount, account_id)
    db.add(Product(workspace_id=row.workspace_id, name="云托管", summary="游戏云托管", tone="平实"))
    db.commit()

    r = client.put(
        f"/api/v1/accounts/{account_id}/grants",
        headers=user["h"],
        json={"grants": {"reply": {"inbox": True, "mode": "auto"}}},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["grants"]["reply"]["inbox"] is True and data["surfaces"] == ["creator", "web"]

    # 打开后运营号要用网页版：马上查一次，网页版没登就提示重新登录
    check = runner.lease()[0]
    assert check["kind"] == consts.KIND_CHECK_SESSION and check["payload"]["surfaces"] == ["creator", "web"]
    profile = {"platform_uid": own_uid, "nickname": "假账号", "extra": {"surfaces": {"creator": True, "web": False}}}
    assert runner.report(check, result={"logged_in": True, "profile": profile}).status_code == 200
    db.expire_all()
    assert db.get(PlatformAccount, account_id).state == consts.ACCOUNT_NEED_LOGIN
    row = db.get(PlatformAccount, account_id)
    row.state = consts.ACCOUNT_ACTIVE
    # 每日上限是 0 也照样回：回复作品下的评论不设上限
    row.limits = {**(row.limits or {}), "daily_reply": 0}
    db.commit()

    assert job_mk_inbox(db) == 1
    assert job_mk_inbox(db) == 0
    sync = runner.lease()[0]
    assert sync["kind"] == consts.KIND_SYNC_INBOX and sync["payload"]["kinds"] == ["comment"] and sync["payload"]["since"]
    threads = [_thread("c1", "peer-1", "硅矿先给哪个建筑？"), _thread("c2", own_uid, "自己的评论")]
    assert runner.report(sync, result={"threads": threads}).status_code == 200
    db.expire_all()
    convs = db.scalars(select(Conversation).where(Conversation.account_id == account_id)).all()
    assert [(c.platform_thread_id, c.unread) for c in convs] == [("c1", 1)]

    assert job_mk_inbox_reply(db) == 1
    action = db.scalar(select(OutreachAction).where(OutreachAction.conversation_id == convs[0].id))
    assert action.origin == consts.ORIGIN_FOLLOWUP and action.kind == consts.ACTION_KIND_REPLY
    assert action.state == consts.ACTION_APPROVED and action.target["comment_id"] == "c1"
    assert job_mk_inbox_reply(db) == 0

    assert job_mk_dispatch(db, rng=Random(1)) == 1
    reply = runner.lease()[0]
    assert reply["kind"] == consts.KIND_REPLY_COMMENT
    assert reply["payload"]["item"]["url"] == "https://fake/explore/note1?xsec_token=t"
    assert reply["payload"]["comment"]["platform_comment_id"] == "c1" and reply["payload"]["text"] == action.text
    assert runner.report(reply, result={"state": "sent", "platform_ref": "r1"}).status_code == 200
    db.expire_all()
    assert db.get(OutreachAction, action.id).state == consts.ACTION_SENT
    directions = db.scalars(select(ConversationMessage.direction).where(ConversationMessage.conversation_id == convs[0].id).order_by(ConversationMessage.id)).all()
    assert directions == ["in", "out"]


def test_inbox_toggle_only_where_platform_has_it(client, db):
    user = register_merchant(client, db, "13996000002")
    _, account = make_logged_in_account(client, db, user)
    url = f"/api/v1/accounts/{account['id']}/grants"
    assert client.put(url, headers=user["h"], json={"grants": {"like": {"inbox": True}}, "risk_ack": True}).status_code == 400
    assert job_mk_inbox(db) == 0
    assert client.put(url, headers=user["h"], json={"grants": {"reply": {"inbox": True}}}).json()["grants"]["reply"]["inbox"] is True
    assert job_mk_inbox(db) == 1
