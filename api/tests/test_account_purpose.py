from __future__ import annotations

from datetime import timedelta
from random import Random

from sqlalchemy import select

from api.content.prefs import publish_accounts
from api.core import site
from api.core.db import utcnow
from api.flow.engage import benchmarks, engage_accounts, platform_of
from api.flow.workflow import normalize
from api.mk import consts
from api.mk.jobs import job_mk_scan
from api.mk.models import Campaign, Item, PlatformAccount, Product

from .mk_helpers import make_logged_in_account, register_merchant

OPEN = {"xhs": {"publish": True, "engage": True}, "douyin": {"publish": True, "engage": True}}


def test_publish_and_acquire_accounts_are_split_by_purpose(client, db):
    site.put(db, "platform_switch", OPEN)
    db.commit()
    user = register_merchant(client, db, "13996100001")
    _, poster = make_logged_in_account(client, db, user, platform="xhs")
    _, hunter = make_logged_in_account(client, db, user, platform="xhs")
    _, both = make_logged_in_account(client, db, user, platform="douyin")
    assert client.put(f"/api/v1/accounts/{poster['id']}", headers=user["h"], json={"purpose": "publish"}).status_code == 200
    assert client.put(f"/api/v1/accounts/{hunter['id']}", headers=user["h"], json={"purpose": "acquire"}).status_code == 200
    db.expire_all()
    ws_id = db.get(PlatformAccount, poster["id"]).workspace_id
    assert [row.id for row in publish_accounts(db, ws_id)] == [poster["id"], both["id"]]
    assert [row.id for row in engage_accounts(db, ws_id)] == [hunter["id"], both["id"]]


def test_benchmark_accounts_feed_comment_scan(client, db):
    site.put(db, "platform_switch", OPEN)
    db.commit()
    user = register_merchant(client, db, "13996100002")
    runner, account = make_logged_in_account(client, db, user, platform="xhs")
    row = db.get(PlatformAccount, account["id"])
    product = Product(workspace_id=row.workspace_id, name="面包店")
    db.add(product)
    db.flush()
    url = "https://www.xiaohongshu.com/user/profile/abc123"
    campaign = Campaign(
        workspace_id=row.workspace_id, product_id=product.id, name="找客户", status="active",
        keywords=[], account_ids=[row.id], benchmarks=[{"platform": "xhs", "url": url, "name": "同行A"},
                                                       {"platform": "douyin", "url": "https://www.douyin.com/user/x", "name": "没有抖音号"}],
        next_scan_at=utcnow() - timedelta(minutes=1),
    )
    db.add(campaign)
    db.commit()

    assert job_mk_scan(db, rng=Random(1)) == 1
    job = runner.lease()[0]
    assert job["kind"] == consts.KIND_USER_POSTS
    assert job["payload"]["url"] == url and job["payload"]["campaign_id"] == campaign.id
    item = {"platform_item_id": "note-1", "url": "https://www.xiaohongshu.com/explore/note-1", "title": "新店开业", "content": "",
            "author_uid": "abc123", "author_name": "同行A", "like_count": 3, "comment_count": 9, "published_at": None, "extra": {}}
    assert runner.report(job, result={"items": [item]}).status_code == 200
    db.expire_all()
    saved = db.scalar(select(Item).where(Item.campaign_id == campaign.id))
    assert saved.keyword == "对标：同行A"
    follow = runner.lease()[0]
    assert follow["kind"] == consts.KIND_FETCH_COMMENTS and follow["payload"]["item"]["platform_item_id"] == "note-1"


def test_benchmark_links_are_cleaned():
    assert platform_of("https://xhslink.com/a/AbC") == "xhs"
    assert platform_of("https://v.douyin.com/iAbCdE/") == "douyin"
    assert platform_of("https://evil.com/xiaohongshu.com") == ""
    assert platform_of("javascript:alert(1)") == ""
    cleaned = benchmarks([
        {"url": "https://www.xiaohongshu.com/user/profile/1", "name": "同行一"},
        {"url": "https://www.xiaohongshu.com/user/profile/1", "name": "重复"},
        {"url": "https://example.com/u/2", "name": "认不出"},
        "乱写的",
    ])
    assert cleaned == [{"platform": "xhs", "url": "https://www.xiaohongshu.com/user/profile/1", "name": "同行一"}]
    definition = normalize({"stages": [{"type": "engage", "benchmarks": [{"url": "https://www.douyin.com/user/MS4w", "name": ""}]}]})
    engage = next(stage for stage in definition["stages"] if stage["type"] == "engage")
    assert engage["benchmarks"] == [{"platform": "douyin", "url": "https://www.douyin.com/user/MS4w", "name": ""}]
