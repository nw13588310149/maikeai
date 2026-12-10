"""获客统计：首页漏斗、注册来源、被邀请人是否用起来、战报里的成交和带客最多的内容。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from api.content import consts as content_consts
from api.content.models import Publication
from api.content.report import top_content
from api.core.db import utcnow
from api.mk import consts
from api.mk.models import Campaign, Item, Lead, Product
from api.models import FunnelEvent, User

from .helpers import make_admin, register, solve_captcha
from .studio_helpers import make_content, merchant_with_account, workspace_of

VISITOR = "v_test_visitor_01"
SOURCE = {
    "utm_source": "xhs",
    "utm_campaign": "dec",
    "referrer": "https://www.xiaohongshu.com/explore/abc?x=1",
    "landing": "/for/cafe?utm_source=xhs",
    "anything_else": "丢掉",
}


def _today() -> str:
    return (utcnow() + timedelta(hours=8)).strftime("%Y-%m-%d")


def track(client, event: str, visitor: str = VISITOR, **extra) -> None:
    r = client.post("/api/v1/track", json={"event": event, "visitor_id": visitor, "path": "/", **extra})
    assert r.status_code == 204, r.text


def test_funnel_and_signup_source(client, db):
    track(client, "visit", source=SOURCE)
    track(client, "visit", source=SOURCE)          # 同一天同一个访客只记一次
    track(client, "chat_start")
    track(client, "card_ready")
    track(client, "card_save")
    track(client, "register")                      # 注册只认注册接口自己记的
    track(client, "hack")                          # 不认识的事件
    track(client, "visit", visitor="bad id!")      # 访客编号格式不对
    assert db.scalar(select(func.count()).select_from(FunnelEvent)) == 4

    body = {"phone": "13995500001", "password": "abc12345", "agree": True, **solve_captcha(client),
            "source": SOURCE, "visitor_id": VISITOR}
    r = client.post("/api/v1/auth/register", json=body)
    assert r.status_code == 200, r.text
    user = db.get(User, r.json()["user"]["id"])
    # 来源网址只留域名，落地页去掉参数，别的键丢掉
    assert user.signup_source == {"utm_source": "xhs", "utm_campaign": "dec", "referrer": "xiaohongshu.com", "landing": "/for/cafe"}

    merchant_h = {"authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/v1/admin/growth/funnel", headers=merchant_h).status_code in (401, 403)

    admin = register(client)
    make_admin(db, admin["user"]["id"])
    data = client.get("/api/v1/admin/growth/funnel", headers=admin["h"], params={"days": 7}).json()
    # 管理员自己注册也记了一次「注册」（没有访客编号时用账号编号代替），但不算进用户注册数
    assert [(s["key"], s["count"]) for s in data["steps"]] == [("visit", 1), ("chat_start", 1), ("card_ready", 1), ("register", 2)]
    assert data["card_saves"] == 1
    assert len(data["trend"]) == 7 and data["trend"][-1]["day"] == _today() and data["trend"][-1]["visit"] == 1
    assert {"source": "utm:xhs", "visitors": 1, "signups": 1} in data["sources"]
    assert data["landings"] == [{"landing": "/for/cafe", "signups": 1}]
    assert data["signups"] == 1 and data["invited_signups"] == 0


def test_register_without_source_still_works(client, db):
    user = register(client)
    assert db.get(User, user["user"]["id"]).signup_source is None


def _lead(ws_id: int, campaign: Campaign, product: Product, item: Item, n: int, status: str) -> Lead:
    return Lead(
        workspace_id=ws_id, campaign_id=campaign.id, product_id=product.id, platform=item.platform, item_id=item.id,
        source="comment", platform_comment_id=f"c{n}", platform_uid=f"u{n}", nickname=f"客人{n}",
        content="多少钱", status=status, score=80,
    )


def test_invite_activation_and_report_won_and_top_content(client, db, studio):
    inviter = register(client)
    invitee, _runner, account = merchant_with_account(client, db, "13995500011")
    db.get(User, invitee["user"]["id"]).parent_id = inviter["user"]["id"]
    db.commit()

    summary = client.get("/api/v1/agent", headers=inviter["h"]).json()
    assert summary["direct_users"] == 1 and summary["active_users"] == 0
    row = client.get("/api/v1/agent/downlines", headers=inviter["h"]).json()["items"][0]
    assert row["activated"] is False and row["first_published_at"] is None

    content = make_content(client, db, invitee["h"])
    ws = workspace_of(db, invitee)
    now = utcnow()
    db.add(Publication(workspace_id=ws.id, content_id=content["id"], account_id=account["id"], platform=account["platform"],
                       state=content_consts.PUB_PUBLISHED, scheduled_at=now, published_at=now, platform_ref="note-ours"))
    db.commit()

    summary = client.get("/api/v1/agent", headers=inviter["h"]).json()
    assert summary["active_users"] == 1
    row = client.get("/api/v1/agent/downlines", headers=inviter["h"]).json()["items"][0]
    assert row["activated"] is True and row["first_published_at"]

    # 自己的帖子带来 3 位（其中 1 位成交），别人的帖子带来 1 位；没达标的不算
    product = Product(workspace_id=ws.id, name="小班课")
    db.add(product)
    db.flush()
    campaign = Campaign(workspace_id=ws.id, product_id=product.id, name="找客户", status="active", keywords=["小班课"], platforms=[account["platform"]])
    db.add(campaign)
    db.flush()
    ours = Item(workspace_id=ws.id, campaign_id=campaign.id, platform=account["platform"], platform_item_id="note-ours", title="平台上的标题")
    other = Item(workspace_id=ws.id, campaign_id=campaign.id, platform=account["platform"], platform_item_id="note-other", title="别人的帖子")
    db.add_all([ours, other])
    db.flush()
    db.add_all([
        _lead(ws.id, campaign, product, ours, 1, consts.LEAD_QUALIFIED),
        _lead(ws.id, campaign, product, ours, 2, consts.LEAD_CONTACTED),
        _lead(ws.id, campaign, product, ours, 3, consts.LEAD_WON),
        _lead(ws.id, campaign, product, other, 4, consts.LEAD_QUALIFIED),
        _lead(ws.id, campaign, product, other, 5, consts.LEAD_UNQUALIFIED),
    ])
    db.commit()

    top = top_content(db, ws.id, _today())
    assert [(t["title"], t["ours"], t["leads"], t["won"]) for t in top] == [
        (content["title"], True, 3, 1),
        ("别人的帖子", False, 1, 0),
    ]
    report = client.get("/api/v1/report", headers=invitee["h"]).json()
    assert report["won"] == 1
    assert report["top_content"] == top
    assert "1 位客人标成了成交" in report["highlights"]

    # 策划拿到的只有自己的内容
    from api.flow.topics import _winners

    assert _winners(db, ws.id, (utcnow() + timedelta(hours=8)).date()) == [{"title": content["title"], "leads": 3, "won": 1}]
