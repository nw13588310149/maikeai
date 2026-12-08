"""获客号找人 → 筛出初级潜在客户 → 养号去互动（契约第 30.2 节），登录面按用途（30.1），实时查看（30.3）。"""

from __future__ import annotations

from datetime import timedelta
from random import Random
from typing import Any

from sqlalchemy import select

from api.core import site
from api.core.db import utcnow
from api.flow.workflow import normalize
from api.mk import consts, live, nurture
from api.mk.jobs import cleanup, job_mk_dispatch, job_mk_draft, job_mk_scan, job_mk_score
from api.mk.models import Activity, Campaign, Job, Lead, LiveEvent, OutreachAction, PlatformAccount, Product
from api.mk.nurture import job_mk_nurture

from .mk_helpers import FakeRunner, register_merchant

OPEN = {"xhs": {"publish": True, "engage": True}, "douyin": {"publish": True, "engage": True}}
POST = {
    "platform_item_id": "7001", "url": "https://www.douyin.com/video/7001", "title": "周末做的肉桂卷", "content": "",
    "author_uid": "buyer-1", "author_name": "想吃面包的人", "like_count": 2, "comment_count": 0, "published_at": None, "extra": {"kind": "video"},
}


def _open(db) -> None:
    site.put(db, "platform_switch", OPEN)
    db.commit()


def _account(client, db, user, purpose: str, platform: str = "douyin", uid: str | None = None) -> tuple[FakeRunner, dict[str, Any], dict[str, Any]]:
    """接一个账号并登录好。返回（执行端，账号，登录任务下发时的内容）。"""
    runner = FakeRunner(client, user["h"], name=f"{purpose} 的电脑")
    runner.pair()
    runner.heartbeat()
    created = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": platform, "runtime": "local", "runner_id": runner.runner_id, "label": purpose, "purpose": purpose, "risk_ack": True},
    )
    assert created.status_code == 200, created.text
    account = created.json()
    assert client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120}).status_code == 200
    job = runner.lease()[0]
    profile = {"platform_uid": uid or f"{platform}-uid-{account['id']}", "nickname": f"{purpose}号", "avatar_url": ""}
    assert runner.report(job, result={"profile": profile}).status_code == 200
    db.expire_all()
    assert db.get(PlatformAccount, account["id"]).state == consts.ACCOUNT_ACTIVE
    return runner, account, job


def _campaign(db, scout_id: int, **options: Any) -> Campaign:
    row = db.get(PlatformAccount, scout_id)
    product = Product(workspace_id=row.workspace_id, name="街角面包店", summary="现烤面包", tone="真诚自然")
    db.add(product)
    db.flush()
    campaign = Campaign(
        workspace_id=row.workspace_id, product_id=product.id, name="找客户", status="active", platforms=["douyin"],
        keywords=["面包"], account_ids=[row.id], auto_draft=False, max_comments=120,
        options={"comment_keywords": ["多少钱", "怎么买"], "ai_filter": False, "nurture_enabled": True, "nurture_actions": ["like", "comment"], **options},
        next_scan_at=utcnow() - timedelta(minutes=1),
    )
    db.add(campaign)
    db.commit()
    return campaign


def _comment(comment_id: str, uid: str, text: str) -> dict[str, Any]:
    return {
        "platform_comment_id": comment_id, "parent_comment_id": None, "content": text, "created_at": None, "like_count": 0, "ip_location": "上海", "extra": {},
        "user": {"platform_uid": uid, "nickname": f"用户{uid}", "avatar_url": "", "extra": {}},
    }


def _scout(db, runner: FakeRunner, comments: list[dict[str, Any]]) -> dict[str, Any]:
    """获客号跑一轮：搜索 → 读评论。返回读评论任务下发时的内容。"""
    assert job_mk_scan(db, rng=Random(1)) == 1
    search = runner.lease()[0]
    assert search["kind"] == consts.KIND_SEARCH
    item = {**POST, "platform_item_id": "9001", "url": "https://www.douyin.com/video/9001", "title": "探店：街角面包", "author_uid": "blogger", "author_name": "探店博主"}
    assert runner.report(search, result={"items": [item]}).status_code == 200
    fetch = runner.lease()[0]
    assert fetch["kind"] == consts.KIND_FETCH_COMMENTS
    assert runner.report(fetch, result={"comments": comments}).status_code == 200
    db.expire_all()
    return fetch


def _due(db, kind: str) -> None:
    """养号的点赞、关注隔几秒才做；用例里直接把时间拨到现在。"""
    for job in db.scalars(select(Job).where(Job.kind == kind, Job.status == consts.JOB_QUEUED)).all():
        job.run_after = utcnow() - timedelta(seconds=1)
    db.commit()


def _grant(client, user, account_id: int, **grants: dict[str, Any]) -> None:
    response = client.put(f"/api/v1/accounts/{account_id}/grants", headers=user["h"], json={"grants": grants, "risk_ack": True})
    assert response.status_code == 200, response.text


def test_scout_finds_prospects_and_nurture_account_engages(client, db, monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")
    _open(db)
    user = register_merchant(client, db, "13996200001")
    scout_runner, scout, _ = _account(client, db, user, "acquire")
    nurse_runner, nurse, _ = _account(client, db, user, "nurture", uid="nurse-uid")
    _grant(client, user, nurse["id"], like={"enabled": True}, comment={"enabled": True})
    campaign = _campaign(db, scout["id"])

    fetch = _scout(db, scout_runner, [
        _comment("c1", "buyer-1", "这个多少钱呀，周末想去"),
        _comment("c2", "passer", "看着不错"),
        _comment("c3", "nurse-uid", "自己人问一句多少钱"),
    ])
    assert fetch["payload"]["limit"] == 120
    leads = db.scalars(select(Lead)).all()
    assert [lead.platform_comment_id for lead in leads] == ["c1"]
    lead = leads[0]
    # 关了 AI 筛选：带关键词的评论直接算初级潜在客户，不调模型
    assert lead.status == consts.LEAD_QUALIFIED and lead.matched == ["多少钱"] and "多少钱" in lead.reason
    assert job_mk_score(db) == 0
    # 获客号只找人：没开「回复评论」就不起草
    assert job_mk_draft(db) == 0 and db.scalar(select(OutreachAction)) is None

    assert job_mk_nurture(db, rng=Random(1)) == 1
    db.expire_all()
    lead = db.get(Lead, lead.id)
    assert lead.nurture_state == consts.NURTURE_VISITING and lead.nurture_account_id == nurse["id"]
    assert scout_runner.lease() == []
    visit = nurse_runner.lease()[0]
    assert visit["kind"] == consts.KIND_USER_POSTS
    assert visit["payload"]["url"] == "https://www.douyin.com/user/buyer-1" and visit["payload"]["nurture"] is True
    assert nurse_runner.report(visit, result={"items": [POST]}).status_code == 200
    db.expire_all()
    lead = db.get(Lead, lead.id)
    assert lead.nurture_state == consts.NURTURE_ENGAGING and "点赞" in lead.nurture_note
    # 养号读回来的作品不当成获客内容入库，也不再去读它的评论
    assert db.scalar(select(Job).where(Job.kind == consts.KIND_FETCH_COMMENTS, Job.status == consts.JOB_QUEUED)) is None

    _due(db, consts.KIND_LIKE)
    like = nurse_runner.lease()[0]
    assert like["kind"] == consts.KIND_LIKE and like["payload"]["item"]["url"] == POST["url"]
    assert like["payload"]["reason"].startswith("养号互动")
    assert nurse_runner.report(like, result={"state": "sent"}).status_code == 200
    db.expire_all()
    activity = db.scalar(select(Activity).where(Activity.action == "like", Activity.account_id == nurse["id"]))
    assert activity.state == consts.ACTIVITY_DONE
    assert db.get(Lead, lead.id).nurture_state == consts.NURTURE_ENGAGING  # 评论还等着确认

    action = db.scalar(select(OutreachAction))
    assert action.kind == consts.ACTION_KIND_COMMENT and action.state == consts.ACTION_DRAFT
    assert action.account_id == nurse["id"] and action.lead_id is None and action.target["lead_id"] == lead.id and action.text
    assert client.post("/api/v1/actions/batch", headers=user["h"], json={"ids": [action.id], "op": "approve", "force": True}).json()["ok"] == 1
    assert job_mk_dispatch(db, rng=Random(1)) == 1
    send = nurse_runner.lease()[0]
    assert send["kind"] == consts.KIND_COMMENT and send["payload"]["item"]["url"] == POST["url"]
    assert nurse_runner.report(send, result={"state": "sent", "platform_ref": "cm-1"}).status_code == 200
    db.expire_all()
    lead = db.get(Lead, lead.id)
    assert lead.nurture_state == consts.NURTURE_DONE and "点赞" in lead.nurture_note and "评论" in lead.nurture_note

    pipeline = client.get("/api/v1/leads/pipeline", headers=user["h"]).json()
    assert pipeline == {"found": 1, "prospects": 1, "waiting": 0, "visiting": 0, "engaging": 0, "done": 1, "skipped": 0}
    listed = client.get("/api/v1/leads", headers=user["h"], params={"nurture_state": "done"}).json()
    assert listed["total"] == 1 and listed["items"][0]["nurture"]["account"]["id"] == nurse["id"] and listed["items"][0]["matched"] == ["多少钱"]
    # 同一个人不会再被安排第二次
    assert job_mk_nurture(db, rng=Random(1)) == 0
    assert campaign.id == lead.campaign_id


def test_ai_filter_is_optional_and_can_be_switched_off_later(client, db, monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")
    _open(db)
    user = register_merchant(client, db, "13996200002")
    scout_runner, scout, _ = _account(client, db, user, "acquire")
    campaign = _campaign(db, scout["id"], ai_filter=True, nurture_enabled=False)
    _scout(db, scout_runner, [_comment("c1", "buyer-1", "这个多少钱，怎么买"), _comment("c2", "passer", "路过看看")])
    lead = db.scalar(select(Lead))
    assert db.scalars(select(Lead)).all() == [lead] and lead.status == consts.LEAD_NEW and lead.matched == ["多少钱", "怎么买"]
    assert job_mk_score(db) == 1
    db.expire_all()
    assert db.get(Lead, lead.id).status == consts.LEAD_QUALIFIED and db.get(Lead, lead.id).score is not None

    # 还没打分的线索，商家关掉 AI 筛选之后不再等模型
    waiting = Lead(
        workspace_id=lead.workspace_id, campaign_id=campaign.id, product_id=lead.product_id, platform="douyin", item_id=lead.item_id,
        platform_comment_id="c9", platform_uid="buyer-9", content="怎么买", status=consts.LEAD_NEW, matched=["怎么买"],
    )
    db.add(waiting)
    campaign = db.get(Campaign, campaign.id)
    campaign.options = {**campaign.options, "ai_filter": False}
    db.commit()
    assert job_mk_score(db) == 1
    db.expire_all()
    waiting = db.get(Lead, waiting.id)
    assert waiting.status == consts.LEAD_QUALIFIED and waiting.score is None and "怎么买" in waiting.reason
    # 没开养号互动：潜在客户留在名单里，不安排
    assert job_mk_nurture(db, rng=Random(1)) == 0 and waiting.nurture_state is None


def test_failed_visit_is_skipped_or_handed_to_another_account(client, db, monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")
    _open(db)
    user = register_merchant(client, db, "13996200003")
    scout_runner, scout, _ = _account(client, db, user, "acquire")
    nurse_runner, nurse, _ = _account(client, db, user, "nurture")
    _grant(client, user, nurse["id"], like={"enabled": True})
    _campaign(db, scout["id"], nurture_actions=["like"])
    _scout(db, scout_runner, [_comment("c1", "buyer-1", "多少钱"), _comment("c2", "buyer-2", "怎么买")])
    assert job_mk_nurture(db, rng=Random(1)) == 2
    first = nurse_runner.lease()[0]
    # 对方主页打不开：这个人记成没做成，可以手动重新安排
    assert nurse_runner.report(first, status="failed", error_code=consts.ERR_TARGET_GONE, error="用户不存在").status_code == 200
    db.expire_all()
    gone = db.get(Lead, first["payload"]["lead_id"])
    assert gone.nurture_state == consts.NURTURE_SKIPPED and gone.nurture_note == "用户不存在"
    again = client.post(f"/api/v1/leads/{gone.id}/nurture", headers=user["h"])
    assert again.status_code == 200 and again.json()["nurture"] is None

    # 养号自己掉了登录：账号转成需要登录，手上的人放回去等别的养号
    _due(db, consts.KIND_USER_POSTS)
    second = nurse_runner.lease()[0]
    assert nurse_runner.report(second, status="failed", error_code=consts.ERR_NEED_LOGIN, error="登录已失效").status_code == 200
    db.expire_all()
    assert db.get(PlatformAccount, nurse["id"]).state == consts.ACCOUNT_NEED_LOGIN
    assert db.get(Lead, second["payload"]["lead_id"]).nurture_state is None
    assert job_mk_nurture(db, rng=Random(1)) == 0

    # 没有作品的主页也算没做成
    spare_runner, spare, _ = _account(client, db, user, "both")
    _grant(client, user, spare["id"], like={"enabled": True})
    assert job_mk_nurture(db, rng=Random(1)) == 2
    visit = spare_runner.lease()[0]
    assert spare_runner.report(visit, result={"items": []}).status_code == 200
    db.expire_all()
    assert db.get(Lead, visit["payload"]["lead_id"]).nurture_note == "对方主页没有公开的作品"


def test_nurture_needs_grants_and_rejected_comment_closes_the_lead(client, db, monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")
    _open(db)
    user = register_merchant(client, db, "13996200004")
    scout_runner, scout, _ = _account(client, db, user, "acquire")
    nurse_runner, nurse, _ = _account(client, db, user, "nurture")
    _campaign(db, scout["id"], nurture_actions=["comment"])
    _scout(db, scout_runner, [_comment("c1", "buyer-1", "多少钱")])
    # 养号一个互动动作都没授权：不安排，人留在待安排里
    assert job_mk_nurture(db, rng=Random(1)) == 0
    _grant(client, user, nurse["id"], comment={"enabled": True})
    assert job_mk_nurture(db, rng=Random(1)) == 1
    visit = nurse_runner.lease()[0]
    assert nurse_runner.report(visit, result={"items": [POST]}).status_code == 200
    action = db.scalar(select(OutreachAction))
    assert action.state == consts.ACTION_DRAFT
    assert client.post("/api/v1/actions/batch", headers=user["h"], json={"ids": [action.id], "op": "reject"}).json()["ok"] == 1
    db.expire_all()
    lead = db.scalar(select(Lead))
    assert lead.nurture_state == consts.NURTURE_SKIPPED and lead.status == consts.LEAD_QUALIFIED


def test_workflow_settings_reach_the_campaign(client, db, studio):
    definition = normalize({"stages": [{"type": "engage", "comment_keywords": ["多少钱", " 多少钱 ", "", "怎么买"], "max_comments": 5000, "ai_filter": False, "nurture_actions": ["follow", "乱写"]}]})
    engage = next(stage for stage in definition["stages"] if stage["type"] == "engage")
    assert engage["comment_keywords"] == ["多少钱", "怎么买"] and engage["max_comments"] == 100
    assert engage["ai_filter"] is False and engage["scout_reply"] is False and engage["nurture_enabled"] is False
    assert engage["nurture_actions"] == ["follow"]
    unlimited = {"engage_time_range": "", "engage_date_from": "", "engage_date_to": "", "engage_order": "newest"}
    assert nurture.clean_options(None) == {"comment_keywords": [], "ai_filter": True, "nurture_enabled": False, "nurture_actions": ["like", "comment"], "reply_image_id": None, **unlimited}
    assert nurture.match_keywords("求链接，How Much", ["how much", "多少钱"]) == ["how much"]

    from .studio_helpers import merchant

    user = merchant(client, db, "13996200005")
    ops = [
        {"op": "set", "path": "engage.comment_keywords", "value": ["多少钱", "求链接"]},
        {"op": "set", "path": "engage.ai_filter", "value": False},
        {"op": "set", "path": "engage.max_comments", "value": 150},
        {"op": "set", "path": "engage.nurture_enabled", "value": True},
        {"op": "set", "path": "engage.nurture_actions", "value": ["like"]},
        {"op": "add", "path": "engage.nurture_actions", "value": "follow"},
    ]
    response = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": ops})
    assert response.status_code == 200, response.text
    campaign = db.scalar(select(Campaign))
    assert campaign.options == {"comment_keywords": ["多少钱", "求链接"], "ai_filter": False, "nurture_enabled": True, "nurture_actions": ["like", "follow"], "reply_image_id": None, **unlimited}
    assert campaign.max_comments == 150 and campaign.auto_draft is False
    flow = response.json()["team"]["flows"]["engager"]["nodes"]
    assert [node["id"] for node in flow] == ["scan", "filter", "score", "draft", "approval", "send", "nurture"]
    by_id = {node["id"]: node for node in flow}
    assert by_id["score"]["enabled"] is False and by_id["draft"]["enabled"] is False and by_id["nurture"]["enabled"] is True
    bad = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.nurture_actions", "value": []}]})
    assert bad.json()["workflow"]["definition"]["stages"][4]["nurture_actions"] == ["like", "follow"]
    replying = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.scout_reply", "value": True}]})
    assert replying.status_code == 200
    db.expire_all()
    assert db.scalar(select(Campaign)).auto_draft is True


def test_read_limits_can_go_wide_or_unlimited(client, db, studio):
    from .studio_helpers import merchant

    from api.flow.models import Workflow

    user = merchant(client, db, "13996200009")
    assert client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.min_score", "value": 65}]}).status_code == 200
    # 老的定义里没有每轮内容数（以前只能从获客任务接口改）：读出来、再保存都沿用任务上的值，不被默认值盖掉
    db.expire_all()
    workflow = db.scalar(select(Workflow))
    definition = {**workflow.definition, "stages": [{k: v for k, v in stage.items() if k not in ("max_items", "comment_max_age_days")} for stage in workflow.definition["stages"]]}
    workflow.definition = definition
    db.scalar(select(Campaign)).max_items = 12
    db.commit()
    shown = client.get("/api/v1/workflow", headers=user["h"]).json()
    engage = next(stage for stage in shown["definition"]["stages"] if stage["type"] == "engage")
    assert engage["max_items"] == 12 and engage["comment_max_age_days"] == 30
    kept = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.min_score", "value": 70}]})
    assert kept.status_code == 200
    db.expire_all()
    assert db.scalar(select(Campaign)).max_items == 12

    ops = [
        {"op": "set", "path": "engage.max_comments", "value": 0},
        {"op": "set", "path": "engage.max_items", "value": 1000},
        {"op": "set", "path": "engage.comment_max_age_days", "value": 0},
    ]
    response = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": ops})
    assert response.status_code == 200 and not response.json()["rejected"], response.text
    db.expire_all()
    campaign = db.scalar(select(Campaign))
    assert (campaign.max_comments, campaign.max_items, campaign.comment_max_age_days) == (0, 1000, 0)
    wide = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "engage.max_comments", "value": 1000}, {"op": "set", "path": "engage.comment_max_age_days", "value": 90}]})
    assert not wide.json()["rejected"]
    db.expire_all()
    campaign = db.scalar(select(Campaign))
    assert campaign.max_comments == 1000 and campaign.comment_max_age_days == 90
    bad = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [
        {"op": "set", "path": "engage.max_comments", "value": 10},
        {"op": "set", "path": "engage.max_comments", "value": 1001},
        {"op": "set", "path": "engage.max_items", "value": 0},
        {"op": "set", "path": "engage.max_items", "value": 1001},
        {"op": "set", "path": "engage.comment_max_age_days", "value": 366},
    ]})
    assert len(bad.json()["rejected"]) == 5


def test_read_all_comments_job_and_read_per_hour(client, db, monkeypatch):
    from api.mk.queue import _lease_seconds

    monkeypatch.setenv("LLM_FAKE", "1")
    _open(db)
    user = register_merchant(client, db, "13996200010")
    runner, scout, _ = _account(client, db, user, "acquire")
    campaign = _campaign(db, scout["id"])
    campaign.max_comments = 0
    campaign.comment_max_age_days = 0
    db.commit()
    fetch = _scout(db, runner, [_comment("c1", "buyer-1", "多少钱")])
    assert fetch["payload"]["limit"] == consts.COMMENTS_ALL_LIMIT and fetch["payload"]["max_age_days"] == 0
    assert fetch["lease_seconds"] == consts.READ_LEASE_MAX_SECONDS
    assert _lease_seconds(consts.KIND_FETCH_COMMENTS, {"limit": 200}) == consts.JOB_LEASE_SECONDS[consts.KIND_FETCH_COMMENTS]
    assert _lease_seconds(consts.KIND_SEARCH, {"limit": 1000}) > consts.JOB_LEASE_SECONDS[consts.KIND_SEARCH]

    # 读完全部的长任务按时长算次数：一个读了 2 小时额度的任务就把每小时 3 次用完了
    account = db.get(PlatformAccount, scout["id"])
    account.limits = {**(account.limits or {}), "read_per_hour": 3}
    done = db.get(Job, fetch["id"])
    done.leased_at = utcnow() - timedelta(minutes=20)
    done.finished_at = done.leased_at + timedelta(seconds=consts.READ_UNIT_SECONDS * 2 + 1)
    from api.mk.queue import enqueue

    waiting = enqueue(db, kind=consts.KIND_FETCH_COMMENTS, account=account, payload={"campaign_id": campaign.id, "item": POST, "limit": 50, "max_age_days": 30})
    db.commit()
    assert runner.lease() == []
    db.expire_all()
    assert db.get(Job, waiting.id).status == consts.JOB_QUEUED and db.get(Job, waiting.id).run_after > utcnow() + timedelta(minutes=30)

    # 碰到验证码：排着的读评论一起取消
    job = db.get(Job, waiting.id)
    job.run_after = utcnow() - timedelta(seconds=1)
    done.leased_at = utcnow() - timedelta(hours=2)
    db.commit()
    leased = runner.lease()[0]
    other = enqueue(db, kind=consts.KIND_FETCH_COMMENTS, account=db.get(PlatformAccount, scout["id"]), payload={"campaign_id": campaign.id, "item": POST, "limit": 50, "max_age_days": 30})
    db.commit()
    assert runner.report(leased, status="failed", error_code=consts.ERR_CAPTCHA, error="出现验证码").status_code == 200
    db.expire_all()
    assert db.get(Job, other.id).status == consts.JOB_CANCELLED


def test_login_surface_follows_account_purpose(client, db):
    _open(db)
    user = register_merchant(client, db, "13996200006")
    expected = {"publish": ["creator"], "acquire": ["web"], "nurture": ["web"], "both": ["creator", "web"]}
    made = {}
    for purpose, surfaces in expected.items():
        runner, account, login = _account(client, db, user, purpose)
        made[purpose] = (runner, account)
        assert login["kind"] == consts.KIND_LOGIN and login["payload"]["surfaces"] == surfaces
        assert login["account"]["purpose"] == purpose and login["account"]["surfaces"] == surfaces
        assert client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()["surfaces"] == surfaces
    runner, account = made["publish"]
    assert client.post(f"/api/v1/accounts/{account['id']}/check", headers=user["h"]).status_code == 200
    check = runner.lease()[0]
    assert check["kind"] == consts.KIND_CHECK_SESSION and check["payload"]["surfaces"] == ["creator"]
    assert runner.report(check, result={"logged_in": True, "profile": {}}).status_code == 200
    # 运营号改成获客号：要用的是普通用户页，马上查一次那一面登没登上
    changed = client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"purpose": "acquire"})
    assert changed.status_code == 200 and changed.json()["surfaces"] == ["web"]
    recheck = runner.lease()[0]
    assert recheck["kind"] == consts.KIND_CHECK_SESSION and recheck["payload"]["surfaces"] == ["web"]
    assert runner.report(recheck, result={"logged_in": False}).status_code == 200
    db.expire_all()
    assert db.get(PlatformAccount, account["id"]).state == consts.ACCOUNT_NEED_LOGIN
    # 获客号改成养号：登录面没变，不用再查
    runner, account = made["acquire"]
    assert client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"purpose": "nurture"}).status_code == 200
    assert runner.lease() == []
    assert client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"purpose": "乱写"}).status_code == 422


def test_live_view_events_frame_and_window(client, db, tmp_path, monkeypatch):
    monkeypatch.setattr(live, "frame_path", lambda account_id: tmp_path / "live" / f"{int(account_id)}.jpg")
    _open(db)
    user = register_merchant(client, db, "13996200007")
    other = register_merchant(client, db, "13996200008")
    runner, account, _ = _account(client, db, user, "acquire")
    stranger_runner, stranger, _ = _account(client, db, other, "acquire")
    aid = account["id"]
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9"

    def report(events, runner=runner):
        response = client.post("/api/v1/runner/live", headers=runner.h, json={"events": events, "accounts": [{"id": aid, "open": True, "job_id": None, "kind": None}]})
        assert response.status_code == 200, response.text
        return response.json()

    def frame(data=jpeg, runner=runner, account_id=aid):
        return client.post("/api/v1/runner/live/frame", headers=runner.h, data={"account_id": str(account_id)}, files={"file": ("frame.jpg", data, "image/jpeg")}).json()["ok"]

    first = report([
        {"account_id": aid, "job_id": 1, "kind": "search", "level": "info", "text": "开始：搜索关键词（「面包」）", "at": "2020-01-01T00:00:00Z"},
        {"account_id": aid, "job_id": 1, "kind": "search", "level": "怪", "text": "  打开页面   www.douyin.com/search  "},
        {"account_id": stranger["id"], "job_id": 2, "kind": "search", "level": "info", "text": "别人的账号"},
        {"account_id": aid, "job_id": 1, "kind": "search", "level": "info", "text": ""},
    ])
    assert first == {"watch": [], "show": [], "mute": []}
    # 没人在看：不收画面
    assert frame() is False
    assert client.get("/api/v1/runner/live", headers=runner.h).status_code == 405

    seen = client.get(f"/api/v1/accounts/{aid}/live", headers=user["h"], params={"watch": 1}).json()
    assert [event["text"] for event in seen["events"]] == ["开始：搜索关键词（「面包」）", "打开页面 www.douyin.com/search"]
    assert seen["events"][1]["level"] == "info" and seen["frame"] is None and seen["show_window"] is False and seen["mute_audio"] is False and seen["job"] is None
    # 执行端的钟差得太远：用服务器收到的时间
    assert seen["events"][0]["at"] > "2026"
    assert report([]) == {"watch": [aid], "show": [], "mute": []}
    assert frame(b"not a jpeg") is False and frame(b"\xff\xd8" + b"0" * (consts.LIVE_FRAME_MAX_BYTES + 1)) is False
    assert frame(runner=stranger_runner) is False
    assert frame() is True
    picture = client.get(f"/api/v1/accounts/{aid}/live/frame", headers=user["h"])
    assert picture.status_code == 200 and picture.content == jpeg and picture.headers["cache-control"] == "no-store"
    more = report([{"account_id": aid, "job_id": 1, "kind": "search", "level": "warn", "text": "结果不确定"}])
    assert more["watch"] == [aid]
    after = client.get(f"/api/v1/accounts/{aid}/live", headers=user["h"], params={"after": seen["last_id"]}).json()
    assert [event["text"] for event in after["events"]] == ["结果不确定"] and after["frame"]["fresh"] is True

    # 显示浏览器窗口：账号上的开关，执行端下一次上报时拿到
    assert client.post(f"/api/v1/accounts/{aid}/window", headers=user["h"], json={"show": True}).json() == {"show_window": True}
    assert report([])["show"] == [aid]
    assert client.get("/api/v1/accounts", headers=user["h"]).json()[0]["show_window"] is True
    assert client.post(f"/api/v1/accounts/{aid}/window", headers=user["h"], json={"show": False}).json() == {"show_window": False}
    assert client.post(f"/api/v1/accounts/{aid}/window", headers=user["h"], json={}).status_code == 400
    assert client.post(f"/api/v1/accounts/{aid}/window", headers=user["h"], json={"mute": True}).json() == {"mute_audio": True}
    assert report([])["mute"] == [aid]
    assert client.get("/api/v1/accounts", headers=user["h"]).json()[0]["mute_audio"] is True
    assert client.post(f"/api/v1/accounts/{aid}/window", headers=user["h"], json={"mute": False}).json() == {"mute_audio": False}

    # 别的工作区看不到，也控制不了
    assert client.get(f"/api/v1/accounts/{aid}/live", headers=other["h"]).status_code == 404
    assert client.get(f"/api/v1/accounts/{aid}/live/frame", headers=other["h"]).status_code == 404
    assert client.post(f"/api/v1/accounts/{aid}/window", headers=other["h"], json={"show": True}).status_code == 404

    # 面板关了一会儿：不再收画面；正在跑的任务出现在账号上
    row = db.get(PlatformAccount, aid)
    row.live_watch_until = utcnow() - timedelta(seconds=1)
    db.commit()
    assert report([]) == {"watch": [], "show": [], "mute": []} and frame() is False
    assert client.post(f"/api/v1/accounts/{aid}/check", headers=user["h"]).status_code == 200
    job = runner.lease()[0]
    current = client.get(f"/api/v1/accounts/{aid}", headers=user["h"]).json()["current_job"]
    assert current["id"] == job["id"] and current["kind"] == consts.KIND_CHECK_SESSION

    # 记录只留几天
    old = db.scalar(select(LiveEvent).order_by(LiveEvent.id))
    old.created_at = utcnow() - timedelta(days=consts.LIVE_KEEP_DAYS + 1)
    db.commit()
    cleanup(db)
    assert old.id not in [row.id for row in db.scalars(select(LiveEvent)).all()]
    assert db.scalar(select(LiveEvent)) is not None
