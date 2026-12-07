from __future__ import annotations

import os
from random import Random

from sqlalchemy import select

from api.mk import consts
from api.mk.jobs import job_mk_dispatch, job_mk_draft, job_mk_scan, job_mk_score
from api.mk.models import Lead, OutreachAction, UsageCounter

from .mk_helpers import make_logged_in_account, register_merchant


def test_phase2_full_outreach_flow(client, db, monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")
    user = register_merchant(client, db, "13993000001")
    runner, account = make_logged_in_account(client, db, user)
    product = client.post(
        "/api/v1/products",
        headers=user["h"],
        json={
            "name": "测试产品",
            "summary": "适合想买的人",
            "selling_points": "好用",
            "audience": "买家",
            "intent_signals": "多少钱",
            "exclude_signals": "",
            "faq": [],
            "banned_words": [],
            "tone": "真诚自然",
            "cta": "了解一下",
        },
    )
    assert product.status_code == 200, product.text
    campaign = client.post(
        "/api/v1/campaigns",
        headers=user["h"],
        json={
            "product_id": product.json()["id"],
            "name": "测试任务",
            "platforms": ["fake"],
            "keywords": ["护肤"],
            "account_ids": [account["id"]],
            "targets": ["comment"],
            "actions": ["reply"],
            "min_score": 60,
            "auto_draft": True,
            "scan_interval_min": 30,
            "max_items": 10,
            "max_comments": 50,
            "comment_max_age_days": 30,
            "daily_lead_cap": 200,
        },
    )
    assert campaign.status_code == 200, campaign.text
    started = client.post(f"/api/v1/campaigns/{campaign.json()['id']}/start", headers=user["h"])
    assert started.status_code == 200, started.text
    assert job_mk_scan(db, rng=Random(1)) == 1
    search = runner.lease()[0]
    assert search["kind"] == consts.KIND_SEARCH
    search_result = {
        "items": [
            {
                "platform_item_id": "post-1",
                "url": "https://fake/post/1",
                "title": "帖子",
                "content": "内容",
                "author_uid": "author",
                "author_name": "作者",
                "like_count": 1,
                "comment_count": 1,
                "published_at": None,
                "extra": {},
            }
        ]
    }
    assert runner.report(search, result=search_result).status_code == 200
    comments_job = runner.lease()[0]
    assert comments_job["kind"] == consts.KIND_FETCH_COMMENTS
    comment_result = {
        "comments": [
            {
                "platform_comment_id": "comment-1",
                "parent_comment_id": None,
                "user": {"platform_uid": "buyer-1", "nickname": "买家", "avatar_url": "", "extra": {}},
                "content": "这个多少钱，怎么买",
                "created_at": None,
                "like_count": 3,
                "ip_location": "北京",
                "extra": {},
            }
        ]
    }
    assert runner.report(comments_job, result=comment_result).status_code == 200
    assert job_mk_score(db) == 1
    lead = db.scalar(select(Lead))
    assert lead.status == consts.LEAD_QUALIFIED
    assert job_mk_draft(db) == 1
    action = db.scalar(select(OutreachAction))
    assert action.state == consts.ACTION_DRAFT
    approve = client.post("/api/v1/actions/batch", headers=user["h"], json={"ids": [action.id], "op": "approve"})
    assert approve.status_code == 200, approve.text
    assert job_mk_dispatch(db, rng=Random(1)) == 1
    send = runner.lease()[0]
    assert send["kind"] == consts.KIND_REPLY_COMMENT
    shot = runner.upload_jpeg(send)
    assert shot.status_code == 200, shot.text
    sent = runner.report(send, result={"state": "sent", "platform_ref": "reply-1"})
    assert sent.status_code == 200, sent.text
    db.refresh(action)
    db.refresh(lead)
    assert action.state == consts.ACTION_SENT
    assert lead.status == consts.LEAD_CONTACTED
    assert db.scalar(select(UsageCounter).where(UsageCounter.metric == "sent")).value == 1


def test_write_task_never_retries_after_uncertain(client, db):
    user = register_merchant(client, db, "13993000002")
    runner, account = make_logged_in_account(client, db, user)
    granted = client.put(f"/api/v1/accounts/{account['id']}/grants", headers=user["h"], json={"grants": {"comment": {"enabled": True}}, "risk_ack": True})
    assert granted.status_code == 200, granted.text
    action = OutreachAction(
        workspace_id=account["id"],
        account_id=account["id"],
        platform="fake",
        kind=consts.ACTION_KIND_COMMENT,
        origin=consts.ORIGIN_OUTREACH,
        target_uid="u",
        target={"title": "帖子", "author": "作者", "url": "https://fake/post/1", "reason": ""},
        text="你好",
        state=consts.ACTION_APPROVED,
    )
    db.add(action)
    db.flush()
    action.workspace_id = db.get(__import__("api.mk.models", fromlist=["PlatformAccount"]).PlatformAccount, account["id"]).workspace_id
    db.commit()
    assert job_mk_dispatch(db, rng=Random(2)) == 1
    first = runner.lease()[0]
    assert runner.report(first, status="uncertain", result={"state": "uncertain"}).status_code == 200
    db.refresh(action)
    assert action.state == consts.ACTION_UNCERTAIN
    action.state = consts.ACTION_APPROVED
    db.commit()
    assert job_mk_dispatch(db, rng=Random(2)) == 0
