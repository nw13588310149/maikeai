"""获客回复先回哪些（engage_order），以及发送时也认「只互动某个时间段」：设置怎么清洗、怎么传到获客任务、派发时怎么挑。"""

from __future__ import annotations

from datetime import timedelta, timezone
from random import Random

from sqlalchemy import select

from api.core.db import utcnow
from api.flow.workflow import normalize
from api.mk import consts
from api.mk.engage_order import clean_engage_order, order_leads
from api.mk.jobs import job_mk_dispatch
from api.mk.models import Campaign, Item, Lead, OutreachAction, Product
from api.mk.time_filter import CN_TZ
from api.models import Workspace

from .mk_helpers import make_logged_in_account, register_merchant


def _seed(db, user, account_id: int, options: dict) -> dict[str, OutreachAction]:
    """一个获客任务，两条已批准的回复：先找到的那条评论是 10 天前的、意向分 95；后找到的是 1 小时前的、意向分 70。"""
    ws = db.scalar(select(Workspace.id).where(Workspace.owner_id == user["user"]["id"]))
    product = Product(workspace_id=ws, name="面包店")
    db.add(product)
    db.flush()
    campaign = Campaign(
        workspace_id=ws, product_id=product.id, name="找客户", status="active",
        platforms=["fake"], keywords=["面包"], account_ids=[account_id], options=options,
    )
    db.add(campaign)
    db.flush()
    item = Item(
        workspace_id=ws, campaign_id=campaign.id, platform="fake", platform_item_id="v1",
        url="https://fake/post/v1", title="周末面包", content="", author_uid="a1", author_name="路人",
    )
    db.add(item)
    db.flush()
    now = utcnow()
    made: dict[str, OutreachAction] = {}
    for name, age, score in (("old", timedelta(days=10), 95), ("new", timedelta(hours=1), 70)):
        lead = Lead(
            workspace_id=ws, campaign_id=campaign.id, product_id=product.id, platform="fake", item_id=item.id,
            source="comment", platform_comment_id=f"c-{name}", platform_uid=f"u-{name}", nickname=name,
            content="多少钱", content_at=now - age, score=score, status=consts.LEAD_DRAFTED, found_by_account_id=account_id,
        )
        db.add(lead)
        db.flush()
        action = OutreachAction(
            workspace_id=ws, campaign_id=campaign.id, lead_id=lead.id, account_id=account_id, platform="fake",
            kind=consts.ACTION_KIND_REPLY, origin=consts.ORIGIN_OUTREACH, target_uid=f"u-{name}", target_name=name,
            text="可以看看菜单", state=consts.ACTION_APPROVED, check_result={"ok": True, "hits": []},
        )
        db.add(action)
        db.flush()
        made[name] = action
    db.commit()
    return made


def _states_after_one_round(client, db, phone: str, options: dict) -> dict[str, str]:
    """派发一轮（一个账号一轮只会发出一条），返回两条回复各自的状态。"""
    user = register_merchant(client, db, phone)
    _, account = make_logged_in_account(client, db, user)
    made = _seed(db, user, account["id"], options)
    assert job_mk_dispatch(db, rng=Random(1)) == 1
    db.expire_all()
    return {name: db.get(OutreachAction, action.id).state for name, action in made.items()}


def test_default_sends_the_latest_comment_first(client, db):
    """没设过顺序的任务（包括老任务）按「评论越新越先回」。"""
    states = _states_after_one_round(client, db, "13995100001", {})
    assert states == {"old": consts.ACTION_APPROVED, "new": consts.ACTION_QUEUED}


def test_oldest_sends_the_one_found_first(client, db):
    states = _states_after_one_round(client, db, "13995100002", {"engage_order": "oldest"})
    assert states == {"old": consts.ACTION_QUEUED, "new": consts.ACTION_APPROVED}


def test_score_sends_the_highest_score_first(client, db):
    states = _states_after_one_round(client, db, "13995100003", {"engage_order": "score"})
    assert states == {"old": consts.ACTION_QUEUED, "new": consts.ACTION_APPROVED}


def test_time_range_holds_approved_replies_outside_it(client, db):
    """时间段是在起草之后设的也算数：时间段外的那条留着不发，也不记失败。"""
    today = utcnow().replace(tzinfo=timezone.utc).astimezone(CN_TZ).date()
    options = {
        "engage_order": "oldest",
        "engage_time_range": "custom",
        "engage_date_from": (today - timedelta(days=3)).isoformat(),
        "engage_date_to": (today + timedelta(days=1)).isoformat(),
    }
    user = register_merchant(client, db, "13995100004")
    runner, account = make_logged_in_account(client, db, user)
    made = _seed(db, user, account["id"], options)
    # 按「先找到的先回」本来该先发 old；它在时间段外面，所以发的是 new
    assert job_mk_dispatch(db, rng=Random(1)) == 1
    db.expire_all()
    old, new = db.get(OutreachAction, made["old"].id), db.get(OutreachAction, made["new"].id)
    assert new.state == consts.ACTION_QUEUED
    assert old.state == consts.ACTION_APPROVED and old.error_code is None and old.job_id is None
    assert [job["kind"] for job in runner.lease()] == [consts.ACTION_JOB_KIND[consts.ACTION_KIND_REPLY]]


def test_order_leads_for_drafting(client, db):
    user = register_merchant(client, db, "13995100005")
    _, account = make_logged_in_account(client, db, user)
    _seed(db, user, account["id"], {})
    names = lambda order: [lead.nickname for lead in db.scalars(order_leads(select(Lead), order)).all()]  # noqa: E731
    assert names("oldest") == ["old", "new"]
    assert names("newest") == ["new", "old"]
    assert names("score") == ["old", "new"]


def test_setting_is_cleaned_and_reaches_the_campaign(client, db, studio):
    engage = next(stage for stage in normalize({"stages": [{"type": "engage", "engage_order": "乱写"}]})["stages"] if stage["type"] == "engage")
    assert engage["engage_order"] == "newest"
    assert clean_engage_order("score") == "score" and clean_engage_order(None) == "newest" and clean_engage_order(1) == "newest"

    from .studio_helpers import merchant

    user = merchant(client, db, "13995100006")
    ok = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.engage_order", "value": "score"}]})
    assert ok.status_code == 200, ok.text
    assert db.scalar(select(Campaign)).options["engage_order"] == "score"
    # 不认识的值不生效，原来的设置不动
    client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.engage_order", "value": "random"}]})
    db.expire_all()
    assert db.scalar(select(Campaign)).options["engage_order"] == "score"
