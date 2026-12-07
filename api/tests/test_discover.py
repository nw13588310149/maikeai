"""对标看完再全网搜，客户名单按省份筛。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from api.core import site
from api.core.db import utcnow
from api.flow.models import BrandProfile
from api.mk import consts
from api.mk.discover import catch_up_wide_search, wider_queries
from api.mk.jobs import job_mk_scan
from api.mk.models import Campaign, Item, Job, Lead, PlatformAccount, Product
from api.mk.places import location_needles, province_of
from api.mk.queue import enqueue
from api.models import Workspace

from .mk_helpers import make_logged_in_account, register_merchant

OPEN = {"xhs": {"publish": True, "engage": True}, "douyin": {"publish": True, "engage": True}}
URL = "https://www.xiaohongshu.com/user/profile/abc123"
URL2 = "https://www.xiaohongshu.com/user/profile/def456"


def test_ip_location_folds_into_a_province():
    assert province_of("IP属地：广东") == "广东"
    assert province_of("杭州") == "浙江"
    assert province_of("吉林省") == "吉林"
    assert province_of("美国") == "海外"
    assert province_of("") is None
    assert province_of("不知道哪") is None
    assert "杭州" in location_needles("浙江")
    assert location_needles("火星") == []


def _ready(client, db, phone: str):
    site.put(db, "platform_switch", OPEN)
    db.commit()
    user = register_merchant(client, db, phone)
    runner, account = make_logged_in_account(client, db, user, platform="xhs")
    row = db.get(PlatformAccount, account["id"])
    return user, runner, row


def _profile(db, workspace_id: int) -> None:
    db.add(BrandProfile(
        workspace_id=workspace_id, brand_name="街角", industry="烘焙", offering="少糖面包",
        audience="滨江上班族", selling_points="当天现烤", region="杭州市", platforms=["xhs"],
    ))


def _campaign(db, row: PlatformAccount, **kwargs) -> Campaign:
    product = Product(workspace_id=row.workspace_id, name=kwargs.pop("product_name", "面包店"), summary=kwargs.pop("summary", None))
    db.add(product)
    db.flush()
    campaign = Campaign(
        workspace_id=row.workspace_id, product_id=product.id, name="找客户", status="active",
        platforms=["xhs"], account_ids=[row.id], next_scan_at=utcnow() - timedelta(minutes=1), **kwargs,
    )
    db.add(campaign)
    db.commit()
    return campaign


def _item(title: str = "新店") -> dict:
    return {
        "platform_item_id": title, "url": "https://www.xiaohongshu.com/explore/" + title, "title": title, "content": "",
        "author_uid": "abc", "author_name": "同行", "like_count": 1, "comment_count": 2, "published_at": None, "extra": {},
    }


def test_wide_search_waits_until_every_benchmark_finishes(client, db):
    _, runner, row = _ready(client, db, "13996100031")
    _profile(db, row.workspace_id)
    campaign = _campaign(
        db, row, keywords=["欧包"],
        benchmarks=[{"platform": "xhs", "url": URL, "name": "同行A"}, {"platform": "xhs", "url": URL2, "name": "同行B"}],
    )
    assert job_mk_scan(db) == 2
    first = runner.lease()[0]
    assert first["kind"] == consts.KIND_USER_POSTS and first["payload"]["wave"]
    assert runner.report(first, result={"items": [_item("note-1")]}).status_code == 200
    db.expire_all()
    assert db.scalar(select(Job.id).where(Job.kind == consts.KIND_SEARCH)) is None

    comments = runner.lease()[0]
    assert comments["kind"] == consts.KIND_FETCH_COMMENTS
    assert runner.report(comments, result={"comments": []}).status_code == 200
    second = runner.lease()[0]
    assert second["kind"] == consts.KIND_USER_POSTS
    assert runner.report(second, result={"items": [_item("note-2")]}).status_code == 200
    db.expire_all()
    words = [
        job.payload["keyword"]
        for job in db.scalars(select(Job).where(Job.kind == consts.KIND_SEARCH).order_by(Job.id)).all()
    ]
    assert words == ["欧包", "杭州少糖面包", "少糖面包", "滨江上班族", "当天现烤", "烘焙"]
    assert wider_queries(db, campaign) == words


def test_failed_benchmark_still_starts_wide_search(client, db):
    _, runner, row = _ready(client, db, "13996100032")
    _campaign(db, row, keywords=[], benchmarks=[{"platform": "xhs", "url": URL, "name": "同行A"}])
    assert job_mk_scan(db) == 1
    job = runner.lease()[0]
    assert runner.report(job, status="failed", error_code="target_gone", error="主页打不开").status_code == 200
    db.expire_all()
    search = db.scalar(select(Job).where(Job.kind == consts.KIND_SEARCH))
    assert search is not None and search.payload["keyword"] == "面包店"


def test_without_benchmarks_only_the_configured_keywords_are_searched(client, db):
    _, runner, row = _ready(client, db, "13996100033")
    _profile(db, row.workspace_id)
    _campaign(db, row, keywords=["欧包"], benchmarks=[])
    assert job_mk_scan(db) == 1
    search = runner.lease()[0]
    assert search["kind"] == consts.KIND_SEARCH and search["payload"]["keyword"] == "欧包"


def test_catch_up_enqueues_wide_search_when_the_result_handler_did_not(client, db):
    _, _, row = _ready(client, db, "13996100034")
    _campaign(db, row, keywords=["欧包"], benchmarks=[{"platform": "xhs", "url": URL, "name": "同行A"}])
    assert job_mk_scan(db) == 1
    job = db.scalar(select(Job).where(Job.kind == consts.KIND_USER_POSTS))
    job.status = consts.JOB_DONE
    job.finished_at = utcnow()
    db.commit()
    assert catch_up_wide_search(db, utcnow()) >= 1
    db.commit()
    assert db.scalar(select(Job.payload).where(Job.kind == consts.KIND_SEARCH))["keyword"] == "欧包"
    assert catch_up_wide_search(db, utcnow()) == 0


def _whole_day(db, row: PlatformAccount, start: str = "00:00", end: str = "23:59") -> None:
    ws = db.get(Workspace, row.workspace_id)
    ws.settings = {**(ws.settings or {}), "active_start": start, "active_end": end}
    db.commit()


def _finish_round(runner, items: list[dict]) -> None:
    """跑完一轮：搜索交回 items，每条内容的读评论任务都交回空评论。"""
    search = runner.lease()[0]
    assert search["kind"] == consts.KIND_SEARCH
    assert runner.report(search, result={"items": items}).status_code == 200
    for _ in items:
        job = runner.lease()[0]
        assert job["kind"] == consts.KIND_FETCH_COMMENTS
        assert runner.report(job, result={"comments": []}).status_code == 200


def test_next_round_starts_after_a_short_rest_with_the_other_sort(client, db):
    _, runner, row = _ready(client, db, "13996100036")
    _whole_day(db, row)
    campaign = _campaign(db, row, keywords=["欧包"], benchmarks=[], scan_interval_min=180)
    start = utcnow()
    assert job_mk_scan(db, start) == 1
    _finish_round(runner, [_item("note-1")])
    db.expire_all()

    assert job_mk_scan(db, start + timedelta(minutes=consts.SCAN_REST_MINUTES - 1)) == 0
    assert job_mk_scan(db, start + timedelta(minutes=consts.SCAN_REST_MINUTES + 1)) == 1
    sorts = [job.payload["sort"] for job in db.scalars(select(Job).where(Job.kind == consts.KIND_SEARCH).order_by(Job.id)).all()]
    assert sorts == ["general", "latest"]
    db.refresh(campaign)
    assert campaign.next_scan_at > start + timedelta(minutes=170)


def test_no_early_round_while_reading_or_when_nothing_new_was_found(client, db):
    _, runner, row = _ready(client, db, "13996100037")
    _whole_day(db, row)
    _campaign(db, row, keywords=["欧包"], benchmarks=[])
    start = utcnow()
    assert job_mk_scan(db, start) == 1
    later = start + timedelta(minutes=consts.SCAN_REST_MINUTES + 1)
    assert job_mk_scan(db, later) == 0

    _finish_round(runner, [])
    db.expire_all()
    assert job_mk_scan(db, later) == 0


def test_rest_counts_from_the_last_read_not_the_round_start(client, db):
    _, runner, row = _ready(client, db, "13996100039")
    _whole_day(db, row)
    _campaign(db, row, keywords=["欧包"], benchmarks=[], scan_interval_min=180)
    start = utcnow()
    assert job_mk_scan(db, start) == 1
    _finish_round(runner, [_item("note-1")])
    db.expire_all()
    # 这一轮读得慢，最后一次读评论在开始后 50 分钟才结束
    last = db.scalar(select(Job).where(Job.kind == consts.KIND_FETCH_COMMENTS).order_by(Job.id.desc()))
    last.finished_at = start + timedelta(minutes=50)
    db.commit()
    assert job_mk_scan(db, start + timedelta(minutes=consts.SCAN_REST_MINUTES + 1)) == 0
    assert job_mk_scan(db, start + timedelta(minutes=50 + consts.SCAN_REST_MINUTES + 1)) == 1


def test_no_search_while_cooling_down_after_captcha_even_if_logged_in_again(client, db):
    _, runner, row = _ready(client, db, "13996100040")
    _whole_day(db, row)
    campaign = _campaign(db, row, keywords=["欧包"], benchmarks=[], scan_interval_min=30)
    start = utcnow()
    assert job_mk_scan(db, start) == 1
    search = runner.lease()[0]
    assert runner.report(search, status="failed", error_code=consts.ERR_CAPTCHA, error="出现验证码").status_code == 200
    db.expire_all()
    # 商家重新扫码登录，账号回到正常
    account = db.get(PlatformAccount, row.id)
    account.state = consts.ACCOUNT_ACTIVE
    db.commit()
    db.refresh(campaign)
    due = campaign.next_scan_at + timedelta(minutes=1)
    assert job_mk_scan(db, due) == 0
    assert job_mk_scan(db, start + timedelta(hours=consts.RISK_COOLDOWN_HOURS, minutes=5)) == 1


def test_no_early_round_outside_active_hours(client, db):
    _, runner, row = _ready(client, db, "13996100038")
    _whole_day(db, row, start="00:00", end="00:00")
    _campaign(db, row, keywords=["欧包"], benchmarks=[])
    start = utcnow()
    assert job_mk_scan(db, start) == 1
    _finish_round(runner, [_item("note-1")])
    db.expire_all()
    assert job_mk_scan(db, start + timedelta(minutes=consts.SCAN_REST_MINUTES + 1)) == 0


def test_comments_read_recently_are_not_read_again(client, db):
    _, runner, row = _ready(client, db, "13996100039")
    campaign = _campaign(db, row, keywords=["欧包"], benchmarks=[])
    assert job_mk_scan(db) == 1
    _finish_round(runner, [_item("note-1")])
    db.expire_all()

    payload = {"campaign_id": campaign.id, "keyword": "欧包", "limit": 5, "sort": "latest"}
    enqueue(db, kind=consts.KIND_SEARCH, account=db.get(PlatformAccount, row.id), payload=payload, ref_type="campaign", ref_id=campaign.id)
    db.commit()
    job = runner.lease()[0]
    assert job["kind"] == consts.KIND_SEARCH
    assert runner.report(job, result={"items": [_item("note-1"), _item("note-2")]}).status_code == 200
    db.expire_all()
    read = [
        job.ref_id
        for job in db.scalars(select(Job).where(Job.kind == consts.KIND_FETCH_COMMENTS, Job.status == consts.JOB_QUEUED)).all()
    ]
    titles = [db.get(Item, ref).platform_item_id for ref in read]
    assert titles == ["note-2"]


def test_videos_found_by_one_keyword_are_read_before_the_next_search(client, db):
    _, runner, row = _ready(client, db, "13996100040")
    _campaign(db, row, keywords=["欧包", "贝果"], benchmarks=[])
    assert job_mk_scan(db) == 2
    first, second = db.scalars(select(Job).where(Job.kind == consts.KIND_SEARCH).order_by(Job.id)).all()
    assert second.run_after >= first.run_after + timedelta(seconds=consts.SEARCH_GAP_SECONDS[0])

    search = runner.lease()[0]
    assert search["payload"]["keyword"] == "欧包"
    assert runner.report(search, result={"items": [_item("note-1"), _item("note-2")]}).status_code == 200
    db.expire_all()
    second = db.get(Job, second.id)
    second.run_after = utcnow() - timedelta(seconds=1)
    db.commit()
    kinds = []
    for _ in range(3):
        job = runner.lease()[0]
        kinds.append(job["kind"])
        result = {"comments": []} if job["kind"] == consts.KIND_FETCH_COMMENTS else {"items": []}
        assert runner.report(job, result=result).status_code == 200
    assert kinds == [consts.KIND_FETCH_COMMENTS, consts.KIND_FETCH_COMMENTS, consts.KIND_SEARCH]


def test_leads_can_be_filtered_by_province(client, db):
    user = register_merchant(client, db, "13996100035")
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == user["user"]["id"]))
    product = Product(workspace_id=ws.id, name="面包店")
    db.add(product)
    db.flush()
    campaign = Campaign(workspace_id=ws.id, product_id=product.id, name="找客户", status="active", keywords=["欧包"], platforms=["xhs"])
    db.add(campaign)
    db.flush()
    item = Item(workspace_id=ws.id, campaign_id=campaign.id, platform="xhs", platform_item_id="note", title="帖子")
    db.add(item)
    db.flush()
    samples = [("杭州的人", "杭州", "c1"), ("上海的人", "上海", "c2"), ("国外的人", "美国", "c3"), ("没写属地", None, "c4")]
    for nickname, ip, comment_id in samples:
        db.add(Lead(
            workspace_id=ws.id, campaign_id=campaign.id, product_id=product.id, platform="xhs", item_id=item.id,
            source="comment", platform_comment_id=comment_id, platform_uid=comment_id, nickname=nickname,
            content="想了解一下", ip_location=ip, status=consts.LEAD_QUALIFIED, score=80,
        ))
    db.commit()

    def names(province: str | None) -> list[str]:
        params = {"province": province} if province is not None else None
        got = client.get("/api/v1/leads", headers=user["h"], params=params)
        assert got.status_code == 200, got.text
        return [item["nickname"] for item in got.json()["items"]]

    assert names("浙江") == ["杭州的人"]
    assert names("上海") == ["上海的人"]
    assert names("海外") == ["国外的人"]
    assert names("火星") == []
    assert set(names(None)) == {"杭州的人", "上海的人", "国外的人", "没写属地"}
