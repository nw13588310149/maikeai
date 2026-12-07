"""不打开浏览器的测试：候选链、新任务种类的登记和结果结构、浏览的账本、进度和 judge 两个接口的客户端、单实例锁。"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import logging
import os
import time
from pathlib import Path

import pytest

import mkrunner.jobs as jobs_module
import mkrunner.loop as loop_module
from mkrunner.adapters import get_registry
from mkrunner.adapters.base import (
    CAPABILITIES,
    JUDGE_BATCH,
    JUDGE_CALLS,
    AdapterContext,
    AdapterError,
    BrowseRun,
    CaptchaRequired,
    DryRunStop,
    PlatformAdapter,
    Rejected,
    SelectorBroken,
    TargetGone,
    Unsupported,
)
from mkrunner.client import LeaseLost, RunnerClient
from mkrunner.config import load_settings
from mkrunner.instance import InstanceLock, read_lock, running_instance, stop_instance, stop_requested
from mkrunner.jobs import CAPABILITY, KINDS, WRITE_KINDS, JobRunner, classify_failure, parse_browse, wrap_result, write_result
from mkrunner.selectors import SelectorMap, SelectorStore, merge_selectors
from mkrunner.types import BrowseAction, BrowseResult, BrowseTarget, Item, Profile, SendResult, UserRef, clean_topics
from tests.helpers import BROWSE_KEYS, SEND_KEYS

PNG = b"\x89PNG\r\n\x1a\n" + os.urandom(64)
NEW_KINDS = {"browse", "like", "favorite", "follow"}


def test_selector_candidates():
    mapping = SelectorMap(
        {
            "search.input": "#q",
            "publish.submit": ["text=发布", "role=button[name=\"发布\"]", ".btn-publish"],
            "login": {"qr": [".qr-new", ".qr-old"], "scanned": ".scanned"},
            "empty.list": [],
            "mixed": ["  .a  ", "", 3, None, ".b"],
            "bad.number": 5,
        }
    )
    # sel 的行为不变：返回第一个候选。
    assert mapping.sel("search.input") == "#q"
    assert mapping.sel("publish.submit") == "text=发布"
    assert mapping.sel("login.qr") == ".qr-new"
    assert mapping.candidates("search.input") == ["#q"]
    assert mapping.candidates("publish.submit") == ["text=发布", "role=button[name=\"发布\"]", ".btn-publish"]
    assert mapping.candidates("login.scanned") == [".scanned"]
    assert mapping.candidates("mixed") == [".a", ".b"]
    assert mapping.candidates("no.such") == []
    assert mapping.candidates("empty.list") == []
    assert mapping.candidates("bad.number") == []
    assert mapping.has("login.qr") and not mapping.has("empty.list")
    for key in ("no.such", "empty.list", "bad.number"):
        with pytest.raises(SelectorBroken) as broken:
            mapping.sel(key)
        assert broken.value.key == key
    # 返回的是副本，改它不影响原来的表。
    mapping.candidates("publish.submit").append("x")
    assert len(mapping.candidates("publish.submit")) == 3


def test_selector_overlay_replaces_whole_key(tmp_path):
    defaults = {"a.one": ["x1", "x2"], "a.two": "y", "a.three": ["z1", "z2"]}
    merged = SelectorMap(merge_selectors(defaults, {"a.one": "only", "a": {"two": ["n1", "n2"]}}))
    # 下发的值整体覆盖内置值，不和内置的候选拼在一起。
    assert merged.candidates("a.one") == ["only"]
    assert merged.candidates("a.two") == ["n1", "n2"]
    assert merged.candidates("a.three") == ["z1", "z2"]
    registry = get_registry()
    store = SelectorStore(tmp_path / "selectors", registry)
    builtin = store.for_platform("fake")
    assert builtin.candidates("login.qr") == ["[data-testid='login-qr']", "img.qr"]
    assert builtin.sel("login.qr") == "[data-testid='login-qr']"
    store.save("fake", 3, {"login.qr": ["#new-qr"], "search.item": ["#a", "#b"]})
    # 存到磁盘再读回来，数组还是数组。
    again = SelectorStore(tmp_path / "selectors", registry).for_platform("fake")
    assert again.candidates("login.qr") == ["#new-qr"]
    assert again.candidates("search.item") == ["#a", "#b"]
    assert again.sel("search.input") == "[data-testid='search-input']"


def test_new_kinds_are_registered():
    assert NEW_KINDS <= CAPABILITIES
    assert NEW_KINDS <= KINDS
    for name in NEW_KINDS:
        assert CAPABILITY[name] == name
    # 点赞、收藏、关注是写任务；浏览是读任务。
    assert {"like", "favorite", "follow"} <= WRITE_KINDS
    assert "browse" not in WRITE_KINDS
    assert set(CAPABILITY.values()) <= CAPABILITIES
    assert NEW_KINDS <= get_registry()["fake"].capabilities <= CAPABILITIES
    for kind in ("like", "favorite", "follow"):
        before = classify_failure(AdapterError("selector_broken", "x"), kind=kind, submitted=False)
        assert before[:2] == ("failed", "selector_broken")
        after = classify_failure(AdapterError("selector_broken", "x"), kind=kind, submitted=True)
        assert after[:2] == ("uncertain", "selector_broken")
        assert classify_failure(Rejected("操作失败"), kind=kind, submitted=True) == ("failed", "rejected", "操作失败")
        assert classify_failure(TimeoutError(), kind=kind, submitted=True)[:2] == ("uncertain", "timeout")
        sent, status, code, error = wrap_result(kind, SendResult(state="sent"), remote=False, storage_state=None)
        assert set(sent) == SEND_KEYS and status == "done" and code is None and error is None
        assert set(write_result({}, "failed", "captcha", "出现验证码", kind=kind)) == SEND_KEYS
    assert classify_failure(CaptchaRequired(), kind="browse", submitted=True)[:2] == ("failed", "captcha")


@pytest.mark.asyncio
async def test_base_adapter_new_methods_are_unsupported():
    adapter = PlatformAdapter()
    assert not NEW_KINDS & adapter.capabilities
    with pytest.raises(Unsupported):
        await adapter.browse(None, [], 5, {}, None)
    with pytest.raises(Unsupported):
        await adapter.like(None, None)
    with pytest.raises(Unsupported):
        await adapter.favorite(None, None)
    with pytest.raises(Unsupported):
        await adapter.follow(None, None, None)
    # 签名按契约第 28.5 节。
    assert list(inspect.signature(adapter.browse).parameters) == ["ctx", "topics", "minutes", "budget", "judge"]
    assert list(inspect.signature(adapter.like).parameters) == ["ctx", "item"]
    assert list(inspect.signature(adapter.favorite).parameters) == ["ctx", "item"]
    assert list(inspect.signature(adapter.follow).parameters) == ["ctx", "user", "item"]
    assert adapter.probe_pages() == []
    assert adapter.is_login_url("https://example.invalid/login") and not adapter.is_login_url("https://example.invalid/")


def test_profile_extra_and_browse_result_shape():
    profile = Profile(platform_uid="u1", nickname="陈麦", extra={"surfaces": {"creator": True, "web": False}})
    data = profile.as_dict()
    assert data == {"platform_uid": "u1", "nickname": "陈麦", "avatar_url": None, "extra": {"surfaces": {"creator": True, "web": False}}}
    assert Profile.from_dict(data).surfaces() == {"creator": True, "web": False}
    assert Profile.from_dict({"platform_uid": "u2", "extra": "不是对象"}).extra == {}
    assert Profile(platform_uid="u3", nickname="").as_dict()["extra"] == {}

    result = BrowseResult(minutes=5, viewed=18, liked=1, topics=["烘焙", "探店"])
    result.actions.append(
        BrowseAction(
            action="like",
            state="done",
            reason="和客群对得上",
            target=BrowseTarget(kind="post", title="标题", author="林晓", url="http://x/post/1"),
            artifact_id=9,
        )
    )
    result.actions.append(
        BrowseAction(
            action="comment",
            state="uncertain",
            reason="想留一句",
            target=BrowseTarget(kind="post", title="标题二", author="周琪", url="http://x/post/2"),
            text="写得真好",
            error="发送后没有得到确认",
        )
    )
    data = result.as_dict()
    assert set(data) == BROWSE_KEYS
    assert data["summary"] == "按「烘焙、探店」看了 18 条内容，点赞 1"
    assert data["actions"][0] == {
        "action": "like",
        "state": "done",
        "reason": "和客群对得上",
        "target": {"kind": "post", "title": "标题", "author": "林晓", "url": "http://x/post/1"},
        "artifact_id": 9,
    }
    assert data["actions"][1]["text"] == "写得真好" and data["actions"][1]["error"] == "发送后没有得到确认"
    assert "artifact_id" not in data["actions"][1]
    assert BrowseResult().as_dict()["summary"] == "在推荐里看了 0 条内容，没有互动"
    wrapped, status, code, error = wrap_result("browse", result, remote=False, storage_state=None)
    assert wrapped == data and (status, code, error) == ("done", None, None)
    assert clean_topics([" 烘焙 ", "", None, "烘焙", "探店", 3]) == ["烘焙", "探店", "3"]
    assert clean_topics("不是列表") == []


def test_parse_browse_payload():
    topics, minutes, budget = parse_browse({"topics": ["烘焙", " "], "minutes": 10, "budget": {"like": 2}})
    assert (topics, minutes, budget) == (["烘焙"], 10, {"like": 2})
    assert parse_browse({"minutes": "5"}) == ([], 5, {})
    assert parse_browse({"minutes": 3, "budget": "乱写"})[2] == {}
    for bad in ({}, {"minutes": 0}, {"minutes": -2}, {"minutes": "很久"}, None):
        with pytest.raises(AdapterError) as wrong:
            parse_browse(bad)
        assert wrong.value.code == "internal" and "minutes" in wrong.value.message


class StubPage:
    def __init__(self):
        self.closed = False
        self.shots = 0

    def is_closed(self) -> bool:
        return self.closed

    async def screenshot(self, path, **kwargs):
        self.shots += 1
        Path(path).write_bytes(b"\xff\xd8\xff\xe0" + os.urandom(200))


class StubEvidence:
    def __init__(self, directory: Path):
        self.directory = directory
        self.paths: list[Path] = []

    async def shot(self, name: str) -> Path:
        path = self.directory / f"{len(self.paths)}-{name}-{time.time_ns()}.jpg"
        path.write_bytes(b"\xff\xd8\xff")
        self.paths.append(path)
        return path


def stub_ctx(tmp_path, *, seconds=300.0, uploader=None) -> AdapterContext:
    return AdapterContext(
        account_id="a1",
        platform="fake",
        page=StubPage(),
        context=None,
        selectors=SelectorMap({}),
        human=None,
        evidence=StubEvidence(tmp_path),
        log=logging.getLogger("mkrunner.adapters.fake"),
        remote=False,
        deadline=time.monotonic() + seconds,
        uploader=uploader,
    )


def cards(count):
    return [{"title": f"标题{i}", "author": f"作者{i}", "summary": "摘要" * 300, "kind": "video" if i == 1 else "weird"} for i in range(count)]


@pytest.mark.asyncio
async def test_browse_run_ask_trims_to_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "60")
    asked = []

    async def judge(items):
        asked.append(items)
        return [
            {"ref": "1", "action": "like", "reason": "理由一"},
            {"ref": "2", "action": "like", "reason": "理由二"},
            {"ref": "3", "action": "like", "reason": "超出预算"},
            {"ref": "1", "action": "like", "reason": "重复"},
            {"ref": "1", "action": "favorite", "reason": "x" * 500},
            {"ref": "2", "action": "follow", "reason": "没有授权关注"},
            {"ref": "1", "action": "comment", "text": "  写得真好  ", "reason": "留一句"},
            {"ref": "2", "action": "comment", "text": " ", "reason": "没有内容的评论"},
            {"ref": "99", "action": "favorite", "reason": "编号不存在"},
            {"ref": "abc", "action": "like", "reason": "编号不是数字"},
            {"ref": "1", "action": "share", "reason": "不认识的动作"},
            "不是对象",
        ]

    ctx = stub_ctx(tmp_path)
    run = BrowseRun(ctx, ["烘焙", " ", "烘焙"], 10, {"like": 2, "favorite": 1, "comment": 3, "follow": 0, "乱写": 9}, judge)
    assert run.topics == ["烘焙"]
    assert ctx.partial is run.result
    assert run.budget == {"like": 2, "favorite": 1, "follow": 0, "comment": 3}
    picked = await run.ask(cards(15))
    # 一次最多报 12 条；每条只有契约里的五个字段，文字截短。
    assert len(asked) == 1 and len(asked[0]) == JUDGE_BATCH == 12
    assert [item["ref"] for item in asked[0]] == [str(n) for n in range(1, 13)]
    assert all(set(item) - {"url"} == {"ref", "title", "author", "summary", "kind"} for item in asked[0])
    assert asked[0][1]["kind"] == "video" and asked[0][0]["kind"] == "post"
    assert len(asked[0][0]["summary"]) == 300
    assert picked == [
        {"index": 0, "action": "like", "text": None, "reason": "理由一"},
        {"index": 1, "action": "like", "text": None, "reason": "理由二"},
        {"index": 0, "action": "favorite", "text": None, "reason": "x" * 200},
        {"index": 0, "action": "comment", "text": "写得真好", "reason": "留一句"},
    ]
    # 刚问过，没到下一次该问的时候：不问。
    assert await run.ask(cards(3)) == []
    assert len(asked) == 1


@pytest.mark.asyncio
async def test_browse_run_ask_limits(tmp_path, monkeypatch):
    # 「一分钟」缩到 0.06 秒：6 分钟的浏览一共 0.36 秒，问的机会每 0.06 秒一次。
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "0.06")
    calls = 0

    async def judge(items):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("控制面出错")
        return [{"ref": "1", "action": "like", "reason": "好"}]

    ctx = stub_ctx(tmp_path)
    run = BrowseRun(ctx, [], 6, {"like": 100}, judge)
    assert run.minute_s == 0.06
    assert 0.2 < run.span <= 0.37
    answers = []
    for _ in range(12):
        answers.append(await run.ask(cards(2)))
        await asyncio.sleep(0.07)
    # 一次浏览最多问 6 次；第二次控制面出错，当作空清单。
    assert calls == JUDGE_CALLS == 6
    assert answers[1] == []
    assert len([answer for answer in answers if answer]) == 5
    assert run.expired()
    # 没有回调、没有内容、预算全是零：都不问。
    silent = BrowseRun(stub_ctx(tmp_path), [], 5, {"like": 1}, None)
    assert await silent.ask(cards(2)) == []
    broke = BrowseRun(stub_ctx(tmp_path), [], 5, {}, judge)
    assert await broke.ask(cards(2)) == [] and calls == 6
    empty = BrowseRun(stub_ctx(tmp_path), [], 5, {"like": 1}, judge)
    assert await empty.ask([]) == [] and calls == 6


@pytest.mark.asyncio
async def test_browse_run_time_is_capped_by_the_job(tmp_path, monkeypatch):
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "60")
    # 任务只剩 100 秒：10 分钟的浏览也要在时限前留出收尾的时间。
    run = BrowseRun(stub_ctx(tmp_path, seconds=100), [], 10, {}, None)
    assert 70 < run.time_left() <= 80
    short = BrowseRun(stub_ctx(tmp_path, seconds=1000), [], 2, {}, None)
    assert 115 < short.time_left() <= 120
    began = time.monotonic()
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "0.6")
    quick = BrowseRun(stub_ctx(tmp_path), [], 1, {}, None)
    await quick.dwell(4, 9)
    # 停留时间跟着「一分钟」的长度缩短（4 到 9 秒的百分之一）。
    assert time.monotonic() - began < 0.5
    cancelled = BrowseRun(stub_ctx(tmp_path), [], 1, {}, None)
    cancelled.ctx.cancel_event.set()
    with pytest.raises(AdapterError) as stopped:
        await cancelled.dwell(4, 9)
    assert stopped.value.code == "cancelled"
    quick.seen(6)
    assert quick.finish().as_dict()["minutes"] == 1


@pytest.mark.asyncio
async def test_browse_run_act_keeps_the_books(tmp_path, monkeypatch):
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "60")
    uploaded = []

    async def uploader(path):
        uploaded.append(path)
        return 100 + len(uploaded)

    ctx = stub_ctx(tmp_path, uploader=uploader)
    run = BrowseRun(ctx, ["烘焙"], 10, {"like": 2, "favorite": 2, "follow": 1, "comment": 2}, None)
    target = BrowseTarget(kind="post", title="标题", author="林晓", url="http://x/post/1")
    seen_submitted = []

    def sender(result=None, error=None, submit=True):
        async def send():
            if submit:
                ctx.mark_submitted()
            seen_submitted.append(ctx.submitted)
            if error is not None:
                raise error
            return result

        return send

    assert await run.act("like", target, "理由", sender(SendResult(state="sent"))) == "done"
    # 每个动作做完都把提交标记复位，下一个动作重新以 mark_submitted() 为界。
    assert ctx.submitted is False
    # 点了但确认不了：不确定，也算用掉一次预算（可能真的点上了）。
    unsure = SendResult(state="uncertain", error_code="timeout", error="页面没有变化")
    assert await run.act("like", target, "理由", sender(unsure)) == "uncertain"
    # 预算用完：直接跳过，连页面都不碰。
    before = len(seen_submitted)
    assert await run.act("like", target, "理由", sender(SendResult(state="sent"))) == "skipped"
    assert len(seen_submitted) == before
    assert await run.act("share", target, "不认识的动作", sender(SendResult(state="sent"))) == "skipped"
    # 平台明确拒绝这一条：记失败，不占预算，接着看。
    assert await run.act("favorite", target, "理由", sender(error=Rejected("操作失败"))) == "failed"
    assert await run.act("favorite", target, "理由", sender(error=TargetGone(), submit=False)) == "failed"
    # 点过之后出了说不清的错：这一条记不确定（占预算），而且整次浏览停下，不带着问题接着点。
    with pytest.raises(RuntimeError):
        await run.act("comment", target, "理由", sender(error=RuntimeError("boom")), text="写得真好")
    assert run.used == {"like": 2, "favorite": 0, "follow": 0, "comment": 1}
    # 风控：记下这一条，然后把异常抛出去，整次浏览停下。
    with pytest.raises(CaptchaRequired):
        person = BrowseTarget(kind="user", author="林晓", url="http://x/user/1")
        await run.act("follow", person, "理由", sender(error=CaptchaRequired(), submit=False))
    with pytest.raises(SelectorBroken):
        await run.act("favorite", target, "理由", sender(error=SelectorBroken("post.favorite"), submit=False))
    assert ctx.submitted is False

    data = run.finish().as_dict()
    assert set(data) == BROWSE_KEYS
    assert (data["liked"], data["favorited"], data["followed"], data["commented"]) == (1, 0, 0, 0)
    states = [(row["action"], row["state"]) for row in data["actions"]]
    assert states == [
        ("like", "done"),
        ("like", "uncertain"),
        ("favorite", "failed"),
        ("favorite", "failed"),
        ("comment", "uncertain"),
        ("follow", "failed"),
        ("favorite", "failed"),
    ]
    # 每个动作都先截图上传，再记进结果；传上去的截图不再留在待传清单里。
    assert [row["artifact_id"] for row in data["actions"]] == [101, 102, 103, 104, 105, 106, 107]
    assert len(uploaded) == 7 and ctx.evidence.paths == []
    assert "error" not in data["actions"][0]
    assert data["actions"][1]["error"] == "页面没有变化"
    assert data["actions"][2]["error"] == "操作失败"
    assert data["actions"][4]["text"] == "写得真好" and data["actions"][4]["error"] == "boom"
    assert "text" not in data["actions"][0]
    assert data["actions"][5]["target"] == {"kind": "user", "title": "", "author": "林晓", "url": "http://x/user/1"}

    # 截图传不上去：动作照记，图留在清单里等任务结束再传。
    async def broken(path):
        return None

    later = stub_ctx(tmp_path, uploader=broken)
    run = BrowseRun(later, [], 5, {"like": 1}, None)
    assert await run.act("like", target, "理由", sender(SendResult(state="sent"), submit=False)) == "done"
    assert "artifact_id" not in run.result.as_dict()["actions"][0]
    assert len(later.evidence.paths) == 1


def test_dry_run_stops_at_the_submit_line(tmp_path):
    ctx = stub_ctx(tmp_path)
    assert ctx.dry_run is False
    ctx.mark_submitted()
    assert ctx.submitted is True
    dry = stub_ctx(tmp_path)
    dry.dry_run = True
    with pytest.raises(DryRunStop) as stop:
        dry.mark_submitted()
    assert stop.value.code == "dry_run"
    assert dry.submitted is False


def lease(control, kind, payload=None, **kwargs):
    job_id = control.enqueue(kind=kind, account_id=kwargs.pop("account_id", 1), payload=payload or {}, **kwargs)
    taken = control.take(5, [])
    return next(item for item in taken if item["id"] == job_id)


@pytest.mark.asyncio
async def test_client_progress_and_judge(runner_env, control, control_url):
    client = RunnerClient(control_url, control.token)
    try:
        login = lease(control, "login", {"timeout_s": 60})
        token = login["lease_token"]
        assert await client.progress(login["id"], token, "opening") is True
        assert await client.progress(login["id"], token, "qr", qr_png=PNG, surface="creator") is True
        assert await client.progress(login["id"], token, "qr", surface="web") is True
        assert await client.progress(login["id"], token, "scanned", None, "web") is True
        rows = control.progress_of(login["id"])
        assert [(row["stage"], row["surface"], row["has_qr"]) for row in rows] == [
            ("opening", None, False),
            ("qr", "creator", True),
            ("qr", "web", False),
            ("scanned", "web", False),
        ]
        # 请求体的字段：lease_token、stage，有图才带 qr_png_base64，有面才带 surface。
        assert rows[0]["keys"] == ["lease_token", "stage"]
        assert rows[1]["keys"] == ["lease_token", "qr_png_base64", "stage", "surface"]
        assert rows[2]["keys"] == ["lease_token", "stage", "surface"]
        assert rows[1]["qr_sha256"] == hashlib.sha256(PNG).hexdigest() and rows[1]["qr_size"] == len(PNG)
        with pytest.raises(LeaseLost):
            await client.progress(login["id"], "别人的租约", "opening")

        browse = lease(control, "browse", {"topics": [], "minutes": 5, "budget": {}}, account_id=2)
        control.judge_reply = lambda items: [{"ref": items[0]["ref"], "action": "like", "reason": "好"}, "乱七八糟"]
        items = [{"ref": "1", "title": "标题", "author": "林晓", "summary": "摘要", "kind": "post"}]
        assert await client.judge(browse["id"], browse["lease_token"], items) == [{"ref": "1", "action": "like", "reason": "好"}]
        assert control.judge_calls_of(browse["id"])[0]["items"] == items
        with pytest.raises(LeaseLost):
            await client.judge(browse["id"], "别人的租约", items)

        # 控制面还没有这两个接口（404）：progress 静默跳过，judge 返回空清单。
        control.progress_enabled = False
        control.judge_enabled = False
        assert await client.progress(login["id"], token, "qr", qr_png=PNG, surface="web") is False
        assert await client.judge(browse["id"], browse["lease_token"], items) == []
        assert len(control.progress_of(login["id"])) == 4
        assert len(control.judge_calls_of(browse["id"])) == 1
    finally:
        await client.aclose()


class RecordingAdapter(PlatformAdapter):
    """记下任务执行路径交给适配器的上下文是什么样的。"""

    platform = "stub"
    capabilities = frozenset({"like", "browse"})

    def __init__(self):
        self.seen: list[dict] = []

    async def like(self, ctx, item):
        self.seen.append({"dry_run": ctx.dry_run, "item": item.platform_item_id, "reporter": ctx.reporter, "uploader": ctx.uploader})
        ctx.mark_submitted()
        return SendResult(state="sent", platform_ref="ok")

    async def browse(self, ctx, topics, minutes, budget, judge):
        run = BrowseRun(ctx, topics, minutes, budget, judge)
        run.seen(3)
        picked = await run.ask([{"title": "标题", "author": "林晓", "summary": "摘要", "kind": "post"}])
        self.seen.append({"dry_run": ctx.dry_run, "picked": picked, "reporter": ctx.reporter, "uploader": ctx.uploader is not None})
        target = BrowseTarget(kind="post", title="标题", author="林晓", url="http://x/post/1")

        async def send():
            ctx.mark_submitted()
            return SendResult(state="sent")

        for plan in picked:
            await run.act(plan["action"], target, plan["reason"], send)
        raise CaptchaRequired("浏览到一半出现验证码")


class PageBrowsers:
    """不开真浏览器：交出一个只会截图的假页面。"""

    def __init__(self):
        self.page = StubPage()

    def pin(self, account_id):
        return None

    def unpin(self, account_id):
        return None

    async def acquire(self, account):
        return self.page

    async def conceal(self, account_id):
        return None

    async def present(self, account_id):
        return None

    async def drop(self, account_id):
        return None

    def context_for(self, account_id):
        return None

    async def storage_state(self, account_id):
        return None


def stub_runner(control):
    settings = load_settings()
    client = RunnerClient(settings.server, settings.token)
    adapter = RecordingAdapter()
    registry = {"stub": adapter}
    jobs = JobRunner(settings, client, PageBrowsers(), SelectorStore(settings.selectors_dir, registry), registry)
    return jobs, client, adapter


@pytest.mark.asyncio
async def test_job_path_never_reads_the_dry_run_switch(runner_env, control, monkeypatch):
    # 任务执行路径的源码里根本没有这个开关。
    for module in (jobs_module, loop_module):
        source = inspect.getsource(module)
        assert "dry_run" not in source and "dry-run" not in source and "DryRun" not in source
    # 环境变量、任务、载荷里怎么写都没用：适配器拿到的上下文不是试运行，提交界线照常越过。
    for name in ("MK_DRY_RUN", "DRY_RUN", "MKRUNNER_DRY_RUN"):
        monkeypatch.setenv(name, "1")
    jobs, client, adapter = stub_runner(control)
    try:
        payload = {"item": {"platform_item_id": "p-1", "url": "http://x/post/p-1"}, "dry_run": True, "dry-run": True}
        job = lease(control, "like", payload, platform="stub")
        job["dry_run"] = True
        job["account"]["dry_run"] = True
        await jobs.execute(job)
        assert adapter.seen == [{"dry_run": False, "item": "p-1", "reporter": None, "uploader": None}]
        with control.lock:
            body = control.results[job["id"]]
        assert body["status"] == "done"
        assert body["result"] == {"state": "sent", "platform_ref": "ok", "error_code": None, "error": None}
        assert len(body["artifact_ids"]) == 1
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_browse_job_reports_partial_result_on_risk(runner_env, control, monkeypatch):
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "1")
    control.judge_reply = lambda items: [{"ref": "1", "action": "like", "reason": "和客群对得上"}]
    jobs, client, adapter = stub_runner(control)
    try:
        payload = {"topics": ["烘焙"], "minutes": 5, "budget": {"like": 1, "favorite": 0, "follow": 0, "comment": 0}}
        job = lease(control, "browse", payload, platform="stub", lease_seconds=120)
        await jobs.execute(job)
        with control.lock:
            body = control.results[job["id"]]
            artifacts = dict(control.artifacts)
        # 浏览到一半遇到风控：外层失败并带错误码，已经做的照常上报。
        assert (body["status"], body["error_code"]) == ("failed", "captcha")
        assert body["error"] == "浏览到一半出现验证码"
        result = body["result"]
        assert set(result) == BROWSE_KEYS
        assert (result["viewed"], result["liked"]) == (3, 1)
        assert result["summary"] == "按「烘焙」看了 3 条内容，点赞 1"
        action = result["actions"][0]
        assert (action["action"], action["state"], action["reason"]) == ("like", "done", "和客群对得上")
        # 动作的截图在动作做完时就传了；结束时再补一张停在哪个页面的截图。
        assert artifacts[action["artifact_id"]]["job_id"] == job["id"]
        assert len(body["artifact_ids"]) == 1 and body["artifact_ids"][0] != action["artifact_id"]
        assert adapter.seen[0]["picked"] == [{"index": 0, "action": "like", "text": None, "reason": "和客群对得上"}]
        assert adapter.seen[0]["uploader"] is True and adapter.seen[0]["reporter"] is None
        assert control.judge_calls_of(job["id"])[0]["items"] == [
            {"ref": "1", "title": "标题", "author": "林晓", "summary": "摘要", "kind": "post"}
        ]

        # 载荷不对：不碰页面，按 internal 失败，结果仍是 BrowseResult 的结构。
        bad = lease(control, "browse", {"topics": ["烘焙"]}, platform="stub", account_id=3)
        await jobs.execute(bad)
        with control.lock:
            body = control.results[bad["id"]]
        assert (body["status"], body["error_code"]) == ("failed", "internal")
        assert set(body["result"]) == BROWSE_KEYS and body["result"]["viewed"] == 0
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_judge_callback_survives_a_missing_or_refusing_control(runner_env, control):
    jobs, client, _adapter = stub_runner(control)
    items = [{"ref": "1", "title": "标题", "author": "林晓", "summary": "摘要", "kind": "post"}]
    try:
        # 控制面没有 judge 接口：空清单，任务不算丢。
        control.judge_enabled = False
        job = lease(control, "browse", {"minutes": 5}, platform="stub")
        event = asyncio.Event()
        judge = jobs._judge(job, str(job["id"]), event, time.monotonic() + 60)
        assert await judge(items) == []
        assert not event.is_set() and not jobs.lost

        # 控制面说这个任务不能判断（409，但不是租约丢失）：后面不再问，已经做的照常上报。
        control.judge_enabled = True
        control.judge_reply = lambda rows: [{"ref": "1", "action": "like", "reason": "好"}]
        login = lease(control, "login", {"timeout_s": 60}, platform="stub", account_id=2)
        refused = jobs._judge(login, str(login["id"]), event, time.monotonic() + 60)
        assert await refused(items) == []
        assert await refused(items) == []
        assert control.judge_calls_of(login["id"]) == []
        assert not event.is_set() and not jobs.lost

        # 租约丢了：让浏览停下，结果丢弃。
        gone = lease(control, "browse", {"minutes": 5}, platform="stub", account_id=3, lost=True)
        stop = asyncio.Event()
        lost = jobs._judge(gone, str(gone["id"]), stop, time.monotonic() + 60)
        assert await lost(items) == []
        assert stop.is_set() and jobs.lost == {str(gone["id"])}

        # 正常时原样拿回动作清单；任务快到时限了就不再问。
        fine = jobs._judge(job, str(job["id"]), event, time.monotonic() + 60)
        assert await fine(items) == [{"ref": "1", "action": "like", "reason": "好"}]
        late = jobs._judge(job, str(job["id"]), event, time.monotonic() + 0.5)
        assert await late(items) == []
        assert len(control.judge_calls_of(job["id"])) == 1
    finally:
        await client.aclose()


def test_instance_lock(tmp_path):
    first = InstanceLock(tmp_path)
    assert running_instance(tmp_path) is None
    assert first.acquire() is True
    info = read_lock(tmp_path)
    assert info["pid"] == os.getpid() and info["started_at"].endswith("Z")
    assert running_instance(tmp_path) == info
    # 第二个实例拿不到锁，也不会改掉锁文件里的内容。
    second = InstanceLock(tmp_path)
    assert second.acquire() is False
    assert read_lock(tmp_path) == info
    first.release()
    assert not (tmp_path / "runner.lock").exists()
    assert running_instance(tmp_path) is None
    assert second.acquire() is True
    second.release()

    # 上次没来得及删的锁文件（没人拿着锁，或者进程已经不在）：不算在运行，新实例照常能启动。
    (tmp_path / "runner.lock").write_text('{"pid": 999999, "started_at": "2026-01-01T00:00:00Z"}', encoding="utf-8")
    assert running_instance(tmp_path) is None
    assert stop_instance(tmp_path) == "not_running"
    (tmp_path / "runner.lock").write_text("不是 JSON", encoding="utf-8")
    assert read_lock(tmp_path) is None
    third = InstanceLock(tmp_path)
    # 上一个实例留下的停止请求不能把新实例停掉。
    (tmp_path / "runner.stop").write_text(str(os.getpid()), encoding="utf-8")
    assert third.acquire() is True
    assert not (tmp_path / "runner.stop").exists()
    assert stop_requested(tmp_path) is False
    # 停止请求里写的是别的进程号：不理会；写的是自己：收下并清掉。
    (tmp_path / "runner.stop").write_text("999999", encoding="utf-8")
    assert stop_requested(tmp_path) is False
    (tmp_path / "runner.stop").write_text(str(os.getpid()), encoding="utf-8")
    assert stop_requested(tmp_path) is True
    assert not (tmp_path / "runner.stop").exists()
    third.release()


def test_item_and_user_helpers_for_new_payloads():
    payload = {"user": {"platform_uid": "u-1", "nickname": "林晓"}}
    assert jobs_module.optional_item(payload) is None
    item = jobs_module.optional_item({"item": {"platform_item_id": "p-1", "author_uid": "u-1"}})
    assert isinstance(item, Item) and item.author_uid == "u-1"
    assert UserRef.from_dict(payload["user"]).platform_uid == "u-1"
