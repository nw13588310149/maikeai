"""用无界面浏览器在假平台站上走通：扫码登录的进度和二维码回传、点赞、收藏、关注、浏览，以及候选链回退和页面改版。"""

from __future__ import annotations

import asyncio
import logging

import pytest

from mkrunner.browser import BrowserPool
from tests.helpers import (
    BROWSE_KEYS,
    SEND_KEYS,
    attempts_of,
    check_artifacts,
    job,
    login_job,
    outbox,
    phone,
    site_flags,
    site_get,
    start,
    wait_file_version,
    wait_result,
    wait_until,
)

QR_KEYS = ["lease_token", "qr_png_base64", "stage", "surface"]
ENGAGE = ("like", "favorite", "follow")


def rows_of(control, job_id, stage=None, surface=None, has_qr=None):
    found = []
    for row in control.progress_of(job_id):
        if stage is not None and row["stage"] != stage:
            continue
        if surface is not None and row["surface"] != surface:
            continue
        if has_qr is not None and row["has_qr"] != has_qr:
            continue
        found.append(row)
    return found


def engage_submits(site_url):
    """假平台站一共收到了多少次点赞、收藏、关注的提交（含被拒绝和被丢弃的）。"""
    return [row for row in outbox(site_url) if row.get("kind") in ENGAGE]


async def search_items(control, account_id, keyword, limit):
    search_id = job(control, "search", account_id, {"keyword": keyword, "limit": limit, "sort": "general"})
    searched = await wait_result(control, search_id, 50)
    assert searched["status"] == "done", searched
    return searched["result"]["items"]


@pytest.mark.asyncio
async def test_login_reports_qr_progress(runner_env, control, site_url, monkeypatch, caplog):
    monkeypatch.setenv("MK_FAKE_AUTOLOGIN", "0")
    # 二维码每 1.5 秒换一张；创作中心要单独再扫一次。
    site_flags(site_url, qr_refresh=1.5, two_surfaces=True)
    caplog.set_level(logging.INFO)
    job_id = login_job(control, 1, timeout_s=70, lease_seconds=150)
    runner = start()
    try:
        # 打开登录页先报 opening，找到二维码后报 qr 并带图。
        await wait_until(lambda: rows_of(control, job_id, "qr", "web", True), 40, "社区登录页的二维码")
        first = control.progress_of(job_id)
        assert (first[0]["stage"], first[0]["surface"], first[0]["has_qr"]) == ("opening", "web", False)
        assert first[0]["keys"] == ["lease_token", "stage", "surface"]

        # 二维码刷新：图变了再报一次。
        def refreshed():
            return len({row["qr_sha256"] for row in rows_of(control, job_id, "qr", "web", True)}) >= 2

        await wait_until(refreshed, 20, "刷新后的二维码")

        # 手机上扫了码还没确认：报 scanned；这期间页面上没有二维码，不再报图。
        phone(site_url, "scan")
        await wait_until(lambda: rows_of(control, job_id, "scanned", "web"), 15, "已扫码待确认")
        count = len(control.progress_of(job_id))
        await asyncio.sleep(2.0)
        assert len(control.progress_of(job_id)) == count
        assert control.progress_of(job_id)[-1]["stage"] == "scanned"

        # 确认之后社区登上了，接着是创作中心：stage 回到 opening / qr，surface 换成 creator。
        phone(site_url, "confirm")
        await wait_until(lambda: rows_of(control, job_id, "qr", "creator", True), 30, "创作中心登录页的二维码")
        assert rows_of(control, job_id, "opening", "creator")
        web_images = {row["qr_sha256"] for row in rows_of(control, job_id, "qr", "web", True)}
        creator_images = {row["qr_sha256"] for row in rows_of(control, job_id, "qr", "creator", True)}
        assert not web_images & creator_images

        # 扫了又在手机上取消：页面回到二维码，要重新报 qr，网页才会从「已扫码」退回来。
        phone(site_url, "scan", "creator")
        await wait_until(lambda: rows_of(control, job_id, "scanned", "creator"), 15, "创作中心已扫码")
        phone(site_url, "cancel", "creator")

        def back_to_qr():
            rows = [row for row in control.progress_of(job_id) if row["surface"] == "creator"]
            return rows[-1]["stage"] == "qr" and rows[-1]["has_qr"]

        await wait_until(back_to_qr, 15, "取消后重新出现的二维码")
        phone(site_url, "scan", "creator")

        def scanned_again():
            return len(rows_of(control, job_id, "scanned", "creator")) >= 2

        await wait_until(scanned_again, 15, "创作中心再次已扫码")
        phone(site_url, "confirm", "creator")

        body = await wait_result(control, job_id, 40)
        assert body["status"] == "done", body
        profile = body["result"]["profile"]
        assert profile["platform_uid"] == "me-001" and profile["nickname"] == "陈麦"
        assert profile["extra"] == {"surfaces": {"creator": True, "web": True}}
        assert "artifact_ids" not in body

        rows = control.progress_of(job_id)
        # 只会报这三个阶段；先是社区的，全部结束后才是创作中心的。
        assert {row["stage"] for row in rows} == {"opening", "qr", "scanned"}
        surfaces = [row["surface"] for row in rows]
        assert surfaces == sorted(surfaces, key=lambda name: 0 if name == "web" else 1)
        for row in rows:
            if row["has_qr"]:
                assert row["stage"] == "qr" and row["keys"] == QR_KEYS and row["qr_size"] > 100
        # 二维码截图只在内存里：没有落盘，也没有进日志。
        assert list((runner_env / "shots").iterdir()) == []
        leaked = [path for path in runner_env.rglob("*.png") if "profiles" not in path.parts]
        assert leaked == []
        assert "登录二维码已回传" in caplog.text
        assert "iVBOR" not in caplog.text and "base64" not in caplog.text

        # 检查登录态：两个面分别看。
        check_id = job(control, "check_session", 1, {})
        checked = await wait_result(control, check_id, 40)
        assert checked["status"] == "done", checked
        assert checked["result"]["logged_in"] is True
        assert checked["result"]["profile"]["extra"] == {"surfaces": {"creator": True, "web": True}}
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_login_fallbacks(runner_env, control, site_url, monkeypatch):
    monkeypatch.setenv("MK_FAKE_AUTOLOGIN", "0")
    presented = []
    original = BrowserPool.present

    async def present(self, account_id):
        presented.append(account_id)
        await original(self, account_id)

    monkeypatch.setattr(BrowserPool, "present", present)
    runner = start()
    try:
        # 登录页上找不到二维码：不带图上报 qr，网页会退回「到电脑上扫码」的说法；登录本身照常能完成。
        site_flags(site_url, hide_qr=True)
        blind_id = login_job(control, 2, timeout_s=50, lease_seconds=120)
        await wait_until(lambda: rows_of(control, blind_id, "qr", "web", False), 40, "不带图的 qr 上报")
        assert rows_of(control, blind_id, has_qr=True) == []
        phone(site_url, "confirm")
        blind = await wait_result(control, blind_id, 40)
        assert blind["status"] == "done", blind
        assert len(rows_of(control, blind_id, "qr")) == 1
        # 只登上了社区、创作中心和它共用登录态：两个面都算登上。
        assert blind["result"]["profile"]["extra"] == {"surfaces": {"creator": True, "web": True}}

        # 登录页默认是手机号登录：先切到扫码，再回传二维码。
        site_flags(site_url, hide_qr=False, phone_first=True)
        phone_id = login_job(control, 3, timeout_s=50, lease_seconds=120)
        await wait_until(lambda: rows_of(control, phone_id, "qr", "web", True), 40, "切到扫码登录后的二维码")
        phone(site_url, "confirm")
        switched = await wait_result(control, phone_id, 40)
        assert switched["status"] == "done", switched

        # 控制面还没有进度上报接口（404）：登录照常完成。
        site_flags(site_url, phone_first=False)
        control.progress_enabled = False
        monkeypatch.setenv("MK_FAKE_AUTOLOGIN", "1")
        plain_id = login_job(control, 4)
        plain = await wait_result(control, plain_id, 60)
        assert plain["status"] == "done", plain
        assert plain["result"]["profile"]["platform_uid"] == "me-001"
        assert control.progress_of(plain_id) == []
        assert len(attempts_of(control, plain_id)) == 1
        # 「把浏览器窗口显示出来」的退路还在：每个登录任务都把窗口移回屏幕。
        assert presented == [2, 3, 4]
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_like_favorite_follow(runner_env, control, site_url, monkeypatch):
    import mkrunner.adapters.base as base_mod
    import mkrunner.jobs as jobs_mod

    # 下面有一步是「平台弹出验证码」：没人处理时要等满时限才报失败，测试里把时限调短（默认 10 分钟）
    monkeypatch.setattr(base_mod, "VERIFY_WAIT_S", 1.0)
    monkeypatch.setattr(jobs_mod, "VERIFY_WAIT_S", 1.0)
    login_id = login_job(control, 1)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        # 自动点「模拟扫码」的登录也回传了二维码。
        assert rows_of(control, login_id, "opening", "web") and rows_of(control, login_id, "qr", "web", True)
        items = await search_items(control, 1, "点赞", 3)
        first, second = items[0], items[1]

        async def run(kind, payload, timeout=60):
            job_id = job(control, kind, 1, payload)
            body = await wait_result(control, job_id, timeout)
            assert len(attempts_of(control, job_id)) == 1
            assert set(body["result"]) == SEND_KEYS, body
            # 写任务不管结果如何都有截图，而且先传上来了。
            check_artifacts(control, job_id, body["artifact_ids"])
            return body

        liked = await run("like", {"item": first})
        assert liked["status"] == "done" and liked["result"]["state"] == "sent", liked
        likes = site_get(site_url, "/__control/likes")
        assert likes["count"] == 1
        assert (likes["items"][0]["post_id"], likes["items"][0]["uid"]) == (first["platform_item_id"], "me-001")
        # 已经赞过的再来一次：直接算成功，不能再点（再点就成了取消）。
        again = await run("like", {"item": first})
        assert again["status"] == "done", again
        assert site_get(site_url, "/__control/likes")["count"] == 1
        assert len(engage_submits(site_url)) == 1

        saved = await run("favorite", {"item": first})
        assert saved["status"] == "done" and saved["result"]["state"] == "sent", saved
        favorites = site_get(site_url, "/__control/favorites")
        assert [row["post_id"] for row in favorites["items"]] == [first["platform_item_id"]]

        # 带着帖子来的：在帖子页上关注作者。
        author = {"platform_uid": first["author_uid"], "nickname": first["author_name"], "avatar_url": None, "extra": {}}
        followed = await run("follow", {"user": author, "item": first})
        assert followed["status"] == "done", followed
        # 只给了人：去他的主页关注。
        other = await run("follow", {"user": {"platform_uid": "u-1009", "nickname": "郑夏"}})
        assert other["status"] == "done", other
        follows = site_get(site_url, "/__control/follows")
        assert sorted(row["uid"] for row in follows["items"]) == sorted([first["author_uid"], "u-1009"])
        assert {row["by"] for row in follows["items"]} == {"me-001"}
        assert len(engage_submits(site_url)) == 4

        stranger = {"platform_uid": "u-1011", "nickname": "冯宁"}
        cases = [
            ("captcha", {"captcha": True}, "like", {"item": second}, "failed", "captcha", 0),
            ("rate", {"rate_limited": True}, "like", {"item": second}, "failed", "rate_limited", 1),
            ("fail", {"fail_send": True}, "favorite", {"item": second}, "failed", "rejected", 1),
            ("silent", {"silent_drop": True}, "follow", {"user": stranger}, "uncertain", "timeout", 1),
            ("logout", {"logged_out": True}, "favorite", {"item": second}, "failed", "need_login", 0),
        ]
        for name, flag, kind, payload, status, code, times in cases:
            site_flags(site_url, captcha=False, rate_limited=False, fail_send=False, silent_drop=False, logged_out=False)
            site_flags(site_url, **flag)
            before = len(engage_submits(site_url))
            body = await run(kind, payload)
            assert (body["status"], body["error_code"]) == (status, code), (name, body)
            assert body["result"]["state"] == status, (name, body)
            # 写任务不重试：平台最多收到一次提交。
            assert len(engage_submits(site_url)) - before == times, name
        site_flags(site_url, captcha=False, rate_limited=False, fail_send=False, silent_drop=False, logged_out=False)
        # 出过故障的那几次一个都没有真的点上。
        assert site_get(site_url, "/__control/likes")["count"] == 1
        assert site_get(site_url, "/__control/favorites")["count"] == 1
        assert site_get(site_url, "/__control/follows")["count"] == 2
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_browse_flow(runner_env, control, site_url, monkeypatch):
    # 把「一分钟」缩成 2 秒，停留时间跟着缩短。
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "2")
    login_id = login_job(control, 1)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login

        # 控制面还没有 judge 接口（404）：只看不动，任务照常完成。
        control.judge_enabled = False
        budget = {"like": 3, "favorite": 1, "follow": 1, "comment": 1}
        quiet_id = job(control, "browse", 1, {"topics": ["烘焙"], "minutes": 2, "budget": budget}, lease_seconds=150)
        quiet = await wait_result(control, quiet_id, 90)
        assert quiet["status"] == "done", quiet
        result = quiet["result"]
        assert set(result) == BROWSE_KEYS
        assert result["viewed"] >= 6 and result["viewed"] % 6 == 0
        assert (result["liked"], result["favorited"], result["followed"], result["commented"]) == (0, 0, 0, 0)
        assert result["actions"] == []
        assert result["summary"].startswith("按「烘焙」看了") and result["summary"].endswith("没有互动")
        assert 1 <= result["minutes"] <= 3
        # 总时长按任务给的分钟数（2 个「分钟」是 4 秒）。
        assert 3500 <= quiet["duration_ms"] < 30000
        assert "artifact_ids" not in quiet
        assert control.judge_calls_of(quiet_id) == []
        assert engage_submits(site_url) == [] and outbox(site_url, "comment") == []

        # judge 每次都给出比预算多的动作：执行端自己把住预算。
        control.judge_enabled = True
        asked = []

        def eager(items):
            asked.append(items)
            actions = [
                {"ref": items[0]["ref"], "action": "like", "reason": "讲的是社区店怎么做早餐套餐"},
                {"ref": items[1]["ref"], "action": "like", "reason": "和客群对得上"},
                {"ref": items[2]["ref"], "action": "follow", "reason": "作者一直在写同类内容"},
                {"ref": items[0]["ref"], "action": "comment", "text": f"学到了，第 {len(asked)} 次", "reason": "留一句"},
            ]
            if len(asked) == 1:
                actions.append({"ref": items[1]["ref"], "action": "favorite", "reason": "值得收藏"})
            return actions

        control.judge_reply = eager
        budget = {"like": 2, "favorite": 3, "follow": 1, "comment": 1}
        payload = {"topics": ["烘焙", "探店"], "minutes": 6, "budget": budget}
        busy_id = job(control, "browse", 1, payload, lease_seconds=150)
        busy = await wait_result(control, busy_id, 120)
        assert busy["status"] == "done", busy
        assert len(attempts_of(control, busy_id)) == 1
        result = busy["result"]
        assert set(result) == BROWSE_KEYS
        # 预算不超：点赞 2、关注 1、评论 1；收藏给了 3 的预算但只被建议了 1 次。
        assert (result["liked"], result["favorited"], result["followed"], result["commented"]) == (2, 1, 1, 1)
        assert result["viewed"] >= 12 and result["viewed"] % 6 == 0
        assert result["summary"].startswith("按「烘焙、探店」看了")
        assert 5 <= result["minutes"] <= 7
        # 6 个「分钟」是 12 秒：做完动作也接着看到时间为止，不提前结束，也不拖过头。
        assert 11000 <= busy["duration_ms"] < 45000
        actions = result["actions"]
        assert sorted(row["action"] for row in actions) == ["comment", "favorite", "follow", "like", "like"]
        for row in actions:
            assert row["state"] == "done", row
            assert row["reason"]
            assert set(row["target"]) == {"kind", "title", "author", "url"}
            assert row["target"]["url"].startswith(site_url) and row["target"]["author"]
            # 每个动作做完先截图上传，结果里带着截图编号。
            check_artifacts(control, busy_id, [row["artifact_id"]])
            if row["action"] == "follow":
                assert row["target"]["kind"] == "user" and "/user/" in row["target"]["url"]
            else:
                assert row["target"]["kind"] == "post" and row["target"]["title"]
            if row["action"] == "comment":
                assert row["text"] == "学到了，第 1 次"
            else:
                assert "text" not in row
        assert len({row["artifact_id"] for row in actions}) == 5
        assert not busy.get("artifact_ids")
        # 假平台站上确实只有这么多。
        assert site_get(site_url, "/__control/likes")["count"] == 2
        assert site_get(site_url, "/__control/favorites")["count"] == 1
        assert site_get(site_url, "/__control/follows")["count"] == 1
        comments = outbox(site_url, "comment")
        assert [row["text"] for row in comments] == ["学到了，第 1 次"]
        assert len(engage_submits(site_url)) == 4
        # 每屏把标题、作者、摘要交给 judge：一次不超过 12 条，一次浏览不超过 6 次。
        calls = control.judge_calls_of(busy_id)
        assert 2 <= len(calls) <= 6 and len(calls) == len(asked)
        for call in calls:
            assert 1 <= len(call["items"]) <= 12
            for item in call["items"]:
                assert set(item) == {"ref", "title", "author", "summary", "kind", "url"}
                assert item["url"].startswith("http")
                assert item["title"] and item["author"] and item["summary"]
        assert {item["kind"] for call in calls for item in call["items"]} == {"post", "video"}
        # 两个话题轮着看。
        titles = [item["title"] for call in calls for item in call["items"]]
        assert any(title.startswith("烘焙") for title in titles)
        liked_titles = [row["target"]["title"] for row in actions if row["action"] == "like"]
        assert liked_titles == [calls[0]["items"][0]["title"], calls[0]["items"][1]["title"]]
    finally:
        await runner.stop()


@pytest.mark.asyncio
async def test_browse_stops_at_risk(runner_env, control, site_url, monkeypatch):
    import mkrunner.adapters.base as base_mod
    import mkrunner.jobs as jobs_mod

    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "2")
    monkeypatch.setattr(base_mod, "VERIFY_WAIT_S", 1.0)
    monkeypatch.setattr(jobs_mod, "VERIFY_WAIT_S", 1.0)
    login_id = login_job(control, 1)
    runner = start()
    try:
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        # 推荐流给出两批之后出现验证码。
        site_flags(site_url, feed_risk_after=2)
        control.judge_reply = lambda items: [{"ref": items[0]["ref"], "action": "like", "reason": "和客群对得上"}]
        payload = {"topics": ["烘焙"], "minutes": 15, "budget": {"like": 1, "favorite": 0, "follow": 0, "comment": 0}}
        job_id = job(control, "browse", 1, payload, lease_seconds=150)
        body = await wait_result(control, job_id, 90)
        # 浏览到一半遇到风控页：立即停下，外层失败并带错误码，已经做的照常上报。
        assert (body["status"], body["error_code"]) == ("failed", "captcha"), body
        assert "验证码" in body["error"]
        assert len(attempts_of(control, job_id)) == 1
        result = body["result"]
        assert set(result) == BROWSE_KEYS
        assert result["viewed"] == 12
        assert (result["liked"], result["favorited"], result["followed"], result["commented"]) == (1, 0, 0, 0)
        assert len(result["actions"]) == 1
        action = result["actions"][0]
        assert (action["action"], action["state"], action["reason"]) == ("like", "done", "和客群对得上")
        check_artifacts(control, job_id, [action["artifact_id"]])
        # 停下时的页面也留了一张截图。
        check_artifacts(control, job_id, body["artifact_ids"])
        assert action["artifact_id"] not in body["artifact_ids"]
        # 15 个「分钟」是 30 秒，停下来的时候远没到。
        assert body["duration_ms"] < 20000
        assert site_get(site_url, "/__control/likes")["count"] == 1
        assert len(engage_submits(site_url)) == 1
        assert len(control.judge_calls_of(job_id)) == 1

        # 风控还在：后面的任务一打开页面就停，不会去点。
        blocked_id = job(control, "like", 1, {"item": {"platform_item_id": "x", "url": site_url + "/feed"}})
        blocked = await wait_result(control, blocked_id, 60)
        assert (blocked["status"], blocked["error_code"]) == ("failed", "captcha")
        assert len(engage_submits(site_url)) == 1
    finally:
        site_flags(site_url, captcha=False, feed_risk_after=0)
        await runner.stop()


@pytest.mark.asyncio
async def test_candidate_fallback_and_page_change(runner_env, control, site_url, caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    # 每个键的第一个候选都是「改版前」的写法，页面上已经没有了。
    control.set_selector(
        "fake",
        1,
        {
            "nav.nickname": ["#old-nickname", "[data-testid='nav-nickname']"],
            "search.item": ["li.old-item", "[data-testid='search-item']"],
            "post.like": ["text=喜欢", "role=button[name=\"点赞\"]"],
        },
    )
    login_id = login_job(control, 1)
    runner = start()
    try:
        await wait_file_version(runner_env, 1)
        login = await wait_result(control, login_id, 80)
        assert login["status"] == "done", login
        items = await search_items(control, 1, "改版", 2)
        assert len(items) == 2
        like_id = job(control, "like", 1, {"item": items[0]})
        liked = await wait_result(control, like_id, 60)
        assert liked["status"] == "done", liked
        assert site_get(site_url, "/__control/likes")["count"] == 1
        # 回退到第二个候选时在日志里留了一笔。
        for key in ("nav.nickname", "search.item", "post.like"):
            lines = [rec.getMessage() for rec in caplog.records if key in rec.getMessage() and "第 2 个" in rec.getMessage()]
            assert lines, key

        # 页面彻底变了：候选全不命中，页面语义也认不出来。
        import mkrunner.adapters.base as base_mod

        async def unrecognised(*_args, **_kwargs):
            return None

        monkeypatch.setattr(base_mod, "semantic_locator", unrecognised)
        control.set_selector(
            "fake",
            2,
            {"search.item": ["li.old-item", "li.older-item"], "post.like": ["text=喜欢", "#like-v0"]},
        )
        await wait_file_version(runner_env, 2)
        search_id = job(control, "search", 1, {"keyword": "改版", "limit": 2, "sort": "general"})
        broken = await wait_result(control, search_id, 60)
        # 以明确的「页面变了」错误失败，带上键名和截图。
        assert (broken["status"], broken["error_code"]) == ("failed", "selector_broken"), broken
        assert "search.item" in broken["error"]
        check_artifacts(control, search_id, broken["artifact_ids"])
        assert len(attempts_of(control, search_id)) == 1

        before = len(engage_submits(site_url))
        miss_id = job(control, "like", 1, {"item": items[1]})
        missed = await wait_result(control, miss_id, 60)
        assert (missed["status"], missed["error_code"]) == ("failed", "selector_broken"), missed
        assert "post.like" in missed["error"]
        assert missed["result"]["state"] == "failed"
        check_artifacts(control, miss_id, missed["artifact_ids"])
        # 找不到按钮就停，不乱点：假平台站没有收到任何提交。
        assert len(engage_submits(site_url)) == before
        assert site_get(site_url, "/__control/likes")["count"] == 1
    finally:
        await runner.stop()
