"""第二阶段 P1 的零散对齐：发布限额、平台开关、下发前的检查、几处返回字段、额度的单一实现、未定义名字检查。

对应核查第 3、13、24、27、28、32、33 条和工单第二步末尾的「未定义名字清零」。
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from random import Random

import pytest
from sqlalchemy import select

from api.core import site
from api.core.db import utcnow
from api.core.errors import AppError
from api.mk import aiquota, consts, limits, phase2_service, platforms, usage
from api.mk.jobs import job_mk_dispatch, job_mk_score
from api.mk.models import Campaign, Item, Job, Lead, OutreachAction, PlatformAccount, Product, Runner
from api.models import WorkspaceSubscription

from .helpers import make_admin
from .mk_helpers import FakeRunner, make_logged_in_account, register_merchant
from .studio_helpers import build_team, full_day, workspace_of

ROOT = Path(__file__).resolve().parents[2]


# ───────── 发布限额（第 3、32 条） ─────────


def test_limit_defaults_carry_publish_keys(db):
    settings = site.get(db, "limits")
    for platform in ("xhs", "douyin", "*"):
        assert settings["platforms"][platform]["daily_publish"] == 3
        assert settings["platforms"][platform]["publish_gap_s"] == 1800
    assert settings["max"]["daily_publish"] == 10
    # 营销域原有的键不能被冲掉
    assert settings["max"]["daily_reply"] == 80 and settings["platforms"]["xhs"]["daily_dm"] == 0
    assert settings["warmup"] and settings["warmup_floor"] == 3


def test_caps_today_has_publish_and_custom_limit_is_capped(client, db):
    user = register_merchant(client, db, "13998000001")
    _, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    assert set(limits.caps_today(db, row)) == {"reply", "comment", "dm", "publish"}
    assert limits.dispatch_capacity(db, row, consts.KIND_PUBLISH) == 3
    out = client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()
    assert set(out["caps_today"]) == set(out["used_today"]) == {"reply", "comment", "dm", "publish"}
    assert out["limits"]["daily_publish"] == 3 and out["limits"]["publish_gap_s"] == 1800

    over = client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"limits": {"daily_publish": 11}})
    assert over.status_code == 400 and over.json()["error"]["code"] == "invalid_limits"
    ok = client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"limits": {"daily_publish": 10}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["limits"]["daily_publish"] == 10
    # 新号放量对发布同样适用：第 1 天 ×0.3，不低于 warmup_floor
    assert ok.json()["caps_today"]["publish"] == 3

    # 库里存的是旧的 limits（没有发布键）时，封顶仍然有效
    old = site.get(db, "limits")
    old["max"] = {"daily_reply": 80, "daily_comment": 30, "daily_dm": 30, "min_gap_s": 60}
    for values in old["platforms"].values():
        values.pop("daily_publish", None)
        values.pop("publish_gap_s", None)
    site.put(db, "limits", old)
    db.commit()
    assert client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"limits": {"daily_publish": 11}}).status_code == 400
    assert limits.effective_limits(db, row)["publish_gap_s"] == 1800


# ───────── 平台开关（第 27 条） ─────────


def _platform(client, code: str) -> dict:
    return next(item for item in client.get("/api/v1/platforms").json() if item["code"] == code)


def test_platforms_follow_switch(client, db):
    xhs = _platform(client, "xhs")
    assert xhs["enabled"] is False and xhs["capabilities"] == [] and xhs["note"] == "即将开放"
    assert xhs["defaults"]["daily_publish"] == 3 and xhs["max"]["daily_publish"] == 10
    fake = _platform(client, "fake")
    assert fake["enabled"] is True and "publish" in fake["capabilities"] and "search" in fake["capabilities"]
    assert _platform(client, "kuaishou")["enabled"] is False

    site.put(db, "platform_switch", {"xhs": {"publish": True, "engage": False}, "douyin": {"publish": False, "engage": True}})
    db.commit()
    assert _platform(client, "xhs")["capabilities"] == ["publish"] and _platform(client, "xhs")["enabled"] is True
    douyin = _platform(client, "douyin")
    assert douyin["enabled"] is True and "publish" not in douyin["capabilities"] and "reply" in douyin["capabilities"]
    # 执行端的抖音适配器没有私信，这里就不声明，网页上显示「抖音不支持」
    assert "dm" not in douyin["capabilities"]
    assert platforms.has_capability(db, "xhs", "publish") and not platforms.has_capability(db, "xhs", "search")
    assert platforms.platforms_with(db, "publish") == ["xhs", "fake"]


def test_create_account_needs_open_platform(client, db):
    user = register_merchant(client, db, "13998000002")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    body = {"platform": "xhs", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True}
    closed = client.post("/api/v1/accounts", headers=user["h"], json=body)
    assert closed.status_code == 403, closed.text
    assert closed.json()["error"] == {"code": "platform_disabled", "message": "这个平台还没有开放"}
    assert client.post("/api/v1/accounts", headers=user["h"], json={**body, "platform": "kuaishou"}).status_code == 403
    assert client.post("/api/v1/accounts", headers=user["h"], json={**body, "platform": "nope"}).status_code == 403

    site.put(db, "platform_switch", {"xhs": {"publish": True, "engage": False}})
    db.commit()
    opened = client.post("/api/v1/accounts", headers=user["h"], json=body)
    assert opened.status_code == 200, opened.text


def test_fake_platform_can_be_switched_off(client, db, monkeypatch):
    user = register_merchant(client, db, "13998000009")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    monkeypatch.setenv("MK_FAKE_PLATFORM", "0")
    assert "fake" not in {item["code"] for item in client.get("/api/v1/platforms").json()}
    assert not platforms.has_capability(db, "fake", "publish")
    body = {"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True}
    refused = client.post("/api/v1/accounts", headers=user["h"], json=body)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "platform_disabled"


def test_admin_can_edit_platform_switch(client, db):
    user = register_merchant(client, db, "13998000003")
    make_admin(db, user["user"]["id"])
    assert client.get("/api/v1/admin/settings", headers=user["h"]).json()["platform_switch"]["xhs"] == {"publish": False, "engage": False}
    saved = client.put("/api/v1/admin/settings/platform_switch", headers=user["h"], json={"xhs": {"publish": True, "engage": False}})
    assert saved.status_code == 200, saved.text
    assert _platform(client, "xhs")["capabilities"] == ["publish"]
    bad = client.put("/api/v1/admin/settings/platform_switch", headers=user["h"], json={"xhs": {"publish": "yes"}})
    assert bad.status_code == 400


# ───────── 下发前的检查（第 28 条） ─────────


def _approved_action(db, account: PlatformAccount, uid: str = "u1") -> OutreachAction:
    product = Product(workspace_id=account.workspace_id, name="测试产品")
    db.add(product)
    db.flush()
    campaign = Campaign(workspace_id=account.workspace_id, product_id=product.id, name="测试任务", platforms=[account.platform], keywords=["编程"], account_ids=[account.id])
    db.add(campaign)
    db.flush()
    item = Item(workspace_id=account.workspace_id, campaign_id=campaign.id, platform=account.platform, platform_item_id=f"item-{uid}", title="标题")
    db.add(item)
    db.flush()
    lead = Lead(
        workspace_id=account.workspace_id, campaign_id=campaign.id, product_id=product.id, platform=account.platform, item_id=item.id,
        source="comment", platform_comment_id=f"c-{uid}", platform_uid=uid, content="怎么报名", status=consts.LEAD_QUEUED,
    )
    db.add(lead)
    db.flush()
    action = OutreachAction(
        workspace_id=account.workspace_id, campaign_id=campaign.id, lead_id=lead.id, account_id=account.id, platform=account.platform,
        kind=consts.ACTION_KIND_REPLY, origin=consts.ORIGIN_OUTREACH, target_uid=uid, text="你好", state=consts.ACTION_APPROVED,
    )
    db.add(action)
    db.commit()
    return action


def test_dispatch_checks_cap_gap_hours_and_runner(client, db):
    user = register_merchant(client, db, "13998000004")
    full_day(client, user["h"])
    runner, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    action = _approved_action(db, row)
    ws_id = row.workspace_id

    # 今天这种触达已经到上限
    cap = limits.caps_today(db, row)["reply"]
    usage.bump(db, ws_id, "reply", cap, account_id=row.id)
    db.commit()
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    usage.bump(db, ws_id, "reply", -cap, account_id=row.id)
    # 还没到下一次可以发的时间
    row.next_action_at = utcnow() + timedelta(minutes=5)
    db.commit()
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    row.next_action_at = None
    db.commit()
    # 不在活跃时段
    later = utcnow() + timedelta(hours=10)
    client.put("/api/v1/workspace", headers=user["h"], json={"settings": {"active_start": later.strftime("%H:%M"), "active_end": (later + timedelta(minutes=1)).strftime("%H:%M")}})
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    full_day(client, user["h"])
    db.expire_all()
    assert db.get(OutreachAction, action.id).state == consts.ACTION_APPROVED and db.scalar(select(Job.id).where(Job.kind == consts.KIND_REPLY_COMMENT)) is None

    runner.heartbeat()
    assert job_mk_dispatch(db, rng=Random(1)) == 1
    db.expire_all()
    assert db.get(OutreachAction, action.id).state == consts.ACTION_QUEUED
    assert db.get(PlatformAccount, account["id"]).next_action_at > utcnow()


def test_dispatch_skips_closed_platform(client, db):
    user = register_merchant(client, db, "13998000005")
    full_day(client, user["h"])
    _, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    _approved_action(db, row)
    # 账号所在平台的获客能力被关掉：与「账号没有该能力」同样处理，不下发
    row.platform = "xhs"
    db.commit()
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    site.put(db, "platform_switch", {"xhs": {"publish": False, "engage": True}})
    db.commit()
    assert job_mk_dispatch(db, rng=Random(1)) == 1


def test_search_result_skips_comments_when_platform_closed(client, db):
    from api.mk.queue import enqueue
    from api.mk.results import handle_search

    user = register_merchant(client, db, "13998000015")
    _, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    row.platform = "xhs"
    db.commit()
    search = enqueue(db, kind=consts.KIND_SEARCH, account=row, payload={"campaign_id": 0, "keyword": "编程"})
    db.commit()
    # 搜索下发之后获客开关被关：内容照常入库，不再派取评论
    handle_search(db, search, {"items": [{"platform_item_id": "p-1", "title": "帖子"}]})
    db.commit()
    assert db.scalar(select(Item.id).where(Item.platform_item_id == "p-1")) is not None
    assert db.scalar(select(Job.id).where(Job.kind == consts.KIND_FETCH_COMMENTS)) is None
    site.put(db, "platform_switch", {"xhs": {"publish": False, "engage": True}})
    db.commit()
    handle_search(db, search, {"items": [{"platform_item_id": "p-1", "title": "帖子"}]})
    db.commit()
    assert db.scalar(select(Job.id).where(Job.kind == consts.KIND_FETCH_COMMENTS)) is not None


# ───────── 返回字段（第 13、24 条） ─────────


def test_overview_counts_runners(client, db):
    user = register_merchant(client, db, "13998000006")
    assert client.get("/api/v1/overview", headers=user["h"]).json()["runners"] == {"total": 0, "online": 0}
    first = FakeRunner(client, user["h"], "一号")
    first.pair()
    first.heartbeat()
    second = FakeRunner(client, user["h"], "二号")
    second.pair()
    db.get(Runner, second.runner_id).last_seen_at = utcnow() - timedelta(minutes=10)
    db.commit()
    assert client.get("/api/v1/overview", headers=user["h"]).json()["runners"] == {"total": 2, "online": 1}
    client.delete(f"/api/v1/runners/{second.runner_id}", headers=user["h"])
    assert client.get("/api/v1/overview", headers=user["h"]).json()["runners"] == {"total": 1, "online": 1}


def test_workspace_has_assistant_phase(client, db, studio):
    user = register_merchant(client, db, "13998000007")
    body = client.get("/api/v1/workspace", headers=user["h"]).json()
    assert body["assistant_phase"] == "interview" and set(body["onboarding"]) == {"runner", "account", "product", "campaign"}
    build_team(client, user["h"])
    assert client.get("/api/v1/workspace", headers=user["h"]).json()["assistant_phase"] == "ready"


def test_runner_download_reports_size_and_hash(client, db, monkeypatch, tmp_path):
    empty = client.get("/api/v1/runners/download").json()
    assert set(empty) == {"windows_url", "version", "notes", "size", "sha256", "mac"}
    assert empty["mac"] == []
    monkeypatch.setenv("DIST_DIR", str(tmp_path))
    assert client.get("/api/v1/runners/download").json() == {"windows_url": "", "version": "", "notes": "", "size": None, "sha256": None, "mac": []}

    latest = {"version": "1.2.3", "file": "maike-runner-win-1.2.3.zip", "sha256": "ab" * 32, "size": 12345}
    (tmp_path / "runner-latest.json").write_text(json.dumps(latest), encoding="utf-8")
    out = client.get("/api/v1/runners/download").json()
    assert out["windows_url"].endswith("/download/maike-runner-win-1.2.3.zip")
    assert (out["version"], out["size"], out["sha256"]) == ("1.2.3", 12345, "ab" * 32)
    assert out["mac"] == []
    # 这个地址真的能下到包；目录里别的文件、别的写法一律不给
    (tmp_path / "maike-runner-win-1.2.3.zip").write_bytes(b"PK-fake-package")
    got = client.get("/download/maike-runner-win-1.2.3.zip")
    assert got.status_code == 200 and got.content == b"PK-fake-package"
    assert client.get("/download/runner-latest.json").status_code == 404
    assert client.get("/download/maike-runner-win-9.9.9.zip").status_code == 404
    assert client.get("/download/maike-runner-mac-arm64-1.2.3.zip").status_code == 404

    # 后台填了地址就用后台的；这时包不一定是本机打的，大小和校验值不乱报。Mac 仍看本机这份清单
    site.put(db, "runner", {"windows_url": "https://cdn.example.test/r.zip", "version": "9.9", "min_version": "", "notes": "说明"})
    db.commit()
    custom = client.get("/api/v1/runners/download").json()
    assert custom == {"windows_url": "https://cdn.example.test/r.zip", "version": "9.9", "notes": "说明", "size": None, "sha256": None, "mac": []}
    # 文件名不合规矩的一律不认
    (tmp_path / "runner-latest.json").write_text(json.dumps({**latest, "file": "../evil.zip"}), encoding="utf-8")
    site.put(db, "runner", {"windows_url": "", "version": "", "min_version": "", "notes": ""})
    db.commit()
    assert client.get("/api/v1/runners/download").json()["windows_url"] == ""

    mac_latest = {
        **latest,
        "mac": [
            {"arch": "x64", "file": "maike-runner-mac-x64-1.2.3.zip", "sha256": "ef" * 32, "size": 88},
            {"arch": "arm64", "file": "maike-runner-mac-arm64-1.2.3.zip", "sha256": "cd" * 32, "size": 99},
            {"arch": "arm64", "file": "../evil.zip", "sha256": "ab" * 32, "size": 1},
            {"arch": "ppc", "file": "maike-runner-mac-arm64-1.2.3.zip", "sha256": "ab" * 32, "size": 1},
        ],
    }
    (tmp_path / "maike-runner-mac-arm64-1.2.3.zip").write_bytes(b"mac-arm")
    (tmp_path / "maike-runner-mac-x64-1.2.3.zip").write_bytes(b"mac-x64")
    (tmp_path / "runner-latest.json").write_text(json.dumps(mac_latest), encoding="utf-8")
    mac = client.get("/api/v1/runners/download").json()["mac"]
    assert [item["arch"] for item in mac] == ["arm64", "x64"]
    assert mac[0]["url"].endswith("/download/maike-runner-mac-arm64-1.2.3.zip")
    assert mac[1]["url"].endswith("/download/maike-runner-mac-x64-1.2.3.zip")
    assert (mac[0]["size"], mac[0]["sha256"]) == (99, "cd" * 32)
    assert client.get("/download/maike-runner-mac-arm64-1.2.3.zip").content == b"mac-arm"
    assert client.get("/download/maike-runner-mac-x64-1.2.3.zip").content == b"mac-x64"


def test_admin_llm_has_chat_and_vision_models(client, db):
    user = register_merchant(client, db, "13998000008")
    make_admin(db, user["user"]["id"])
    current = client.get("/api/v1/admin/llm", headers=user["h"]).json()
    assert current["model_chat"] == "" and current["model_vision"] == ""
    saved = client.put("/api/v1/admin/llm", headers=user["h"], json={"model_chat": "chat-x", "model_vision": "vision-x", "model_draft": "draft-x", "api_key": "sk-test-1234"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["model_chat"] == "chat-x" and saved.json()["model_vision"] == "vision-x"
    assert saved.json()["api_key_set"] is True and saved.json()["api_key_hint"].endswith("1234") and "api_key" not in saved.json()
    cfg = aiquota.llm_config(db)
    assert (cfg.model_chat, cfg.model_vision, cfg.model_draft, cfg.api_key) == ("chat-x", "vision-x", "draft-x", "sk-test-1234")
    # 只改一项时别的不动
    client.put("/api/v1/admin/llm", headers=user["h"], json={"model_vision": ""})
    after = client.get("/api/v1/admin/llm", headers=user["h"]).json()
    assert after["model_chat"] == "chat-x" and after["model_vision"] == "" and after["api_key_set"] is True


# ───────── 额度只有一套实现（第 33 条） ─────────


def test_quota_and_llm_config_share_one_implementation(client, db):
    user = register_merchant(client, db, "13998000009")
    ws_id = workspace_of(db, user).id
    assert phase2_service.llm_config(db) == aiquota.llm_config(db)
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws_id))
    assert aiquota.quota(db, ws_id) == sub.ai_units == 5000

    # 两个入口记的是同一个计数，看到的余量一致
    phase2_service.add_usage(db, ws_id, "ai_units", 4990)
    aiquota.charge(db, ws_id, 5)
    db.commit()
    assert aiquota.used(db, ws_id) == 4995 and aiquota.remaining(db, ws_id) == 5
    phase2_service.check_ai_quota(db, ws_id, 5)
    aiquota.ensure(db, ws_id, 5)
    for check in (phase2_service.check_ai_quota, aiquota.ensure):
        with pytest.raises(AppError) as caught:
            check(db, ws_id, 6)
        assert caught.value.code == "ai_quota_exceeded" and caught.value.status == 402

    # 订阅到期：旧入口报「没有有效订阅」，新入口报额度不够，这两种说法原样保留
    sub.expire_at = utcnow() - timedelta(seconds=1)
    db.commit()
    with pytest.raises(AppError) as caught:
        phase2_service.check_ai_quota(db, ws_id, 1)
    assert caught.value.code == "subscription_required" and caught.value.status == 402
    with pytest.raises(AppError) as caught:
        aiquota.ensure(db, ws_id, 1)
    assert caught.value.code == "ai_quota_exceeded"


def test_score_writes_qualified_counter(client, db, monkeypatch):
    """战报的 qualified 取的就是这个计数：打分达标时写入（核查第 19 条）。"""
    monkeypatch.setenv("LLM_FAKE", "1")
    user = register_merchant(client, db, "13998000010")
    _, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    action = _approved_action(db, row)
    lead = db.get(Lead, action.lead_id)
    lead.status = consts.LEAD_NEW
    lead.content = "多少钱，怎么买，想要一个"
    campaign = db.get(Campaign, lead.campaign_id)
    campaign.min_score = 0
    db.commit()
    assert job_mk_score(db) == 1
    db.expire_all()
    assert db.get(Lead, lead.id).status == consts.LEAD_QUALIFIED
    assert usage.read(db, row.workspace_id, "qualified") == 1


# ───────── 未定义名字 ─────────


def test_no_undefined_names_in_api():
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "check_names.py"), "api"], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]


def test_name_checker_catches_the_known_mistakes(tmp_path):
    """检查工具自己要靠得住：核查里出过的三种写法都得能查出来。"""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from __future__ import annotations\n"
        "import os\n"
        "class Body:\n"
        "    ops: list[dict[str, Any]]\n"
        "def stream() -> Iterator[str]:\n"
        "    return get_prefs(os.getcwd())\n"
        "def fine(value: int) -> str:\n"
        "    local = [item for item in range(value)]\n"
        "    return str(len(local))\n",
        encoding="utf-8",
    )
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "check_names.py"), str(sample)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1
    for name in ("Any", "Iterator", "get_prefs"):
        assert name in done.stdout
    assert len(done.stdout.strip().splitlines()) == 3, done.stdout
