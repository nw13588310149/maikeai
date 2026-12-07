from datetime import timedelta

from sqlalchemy import select

from api.content.jobs import flow_publish
from api.content.models import Publication
from api.core.db import utcnow
from api.mk.models import PlatformAccount

from .studio_helpers import make_content, merchant_with_account


def _set_per_day(client, user, n: int) -> None:
    r = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "publish.per_day", "value": n}]})
    assert r.status_code == 200, r.text


def test_schedule_follows_what_the_account_can_post_each_day(client, db, studio):
    """工作流设每天 5 条，但这个号一天只能发 1 条：一天只排 1 条，不在同一天堆 5 条发不出去的。"""
    user, _, account = merchant_with_account(client, db, "13996300001")
    _set_per_day(client, user, 5)
    row = db.get(PlatformAccount, account["id"])
    row.limits = {**(row.limits or {}), "daily_publish": 1}
    db.commit()
    days = []
    for _ in range(3):
        content = make_content(client, db, user["h"])
        assert client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={}).status_code == 200
        pub = db.scalar(select(Publication).where(Publication.content_id == content["id"]))
        days.append((pub.scheduled_at + timedelta(hours=8)).date())
    assert len(set(days)) == 3, days


def test_missed_slot_moves_to_next_slot_instead_of_posting_late(client, db, studio):
    user, runner, _ = merchant_with_account(client, db, "13996300002")
    content = make_content(client, db, user["h"])
    when = utcnow().replace(microsecond=0) - timedelta(seconds=5)
    assert client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={"scheduled_at": when.isoformat() + "Z"}).status_code == 200
    pub = db.scalar(select(Publication).where(Publication.content_id == content["id"]))
    runner.heartbeat()
    later = utcnow() + timedelta(hours=3)
    # 到点三小时了还没发：不在这个钟点补发，顺延到下一个时段
    assert flow_publish(db, now=later) == 0
    db.expire_all()
    moved = db.get(Publication, pub.id)
    assert moved.state == "scheduled" and moved.scheduled_at > later
