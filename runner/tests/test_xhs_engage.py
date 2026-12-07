"""小红书适配器的写动作：点赞、收藏、关注、评论、回复，以及浏览时照控制面的清单做动作。

每个写动作都测：成功、已经做过（不再点）、确认不了（uncertain）、验证码 / 登录失效 / 操作频繁三种拦截；
评论和回复再测被拒、只能从页面上确认；试运行停在提交界线。全部对本机的假设页面跑，验证的是流程逻辑。
"""

from __future__ import annotations

import argparse
import json

import pytest

import mkrunner.adapters.xhs.engage as engage
import mkrunner.adapters.xhs.read as read
from mkrunner.adapters import get_registry
from mkrunner.adapters.base import (
    EXPLICIT_REJECT,
    CaptchaRequired,
    DryRunStop,
    NeedLogin,
    RateLimited,
    Rejected,
    TargetGone,
)
from mkrunner.adapters.xhs import urls
from mkrunner.debug import run_debug
from mkrunner.types import Comment, Item, UserRef
from tests.fixtures.xhs.site import xhs, xhs_ctx, xhs_site  # noqa: F401

BLOCKS = [("rate", RateLimited), ("captcha", CaptchaRequired), ("login", NeedLogin)]


def adapter():
    return get_registry(reload=True)["xhs"]


def note(note_id="n1", author="u-author"):
    return Item(note_id, urls.note(note_id, "tok-" + note_id), "笔记", "", author, "作者一", 0, 0, None, {"xsec_token": "tok-" + note_id})


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(engage, "TOGGLE_CONFIRM_S", 1.5)
    monkeypatch.setattr(engage, "COMMENT_CONFIRM_S", 1.5)
    monkeypatch.setattr(engage, "SETTLE_S", 0.2)
    monkeypatch.setattr(engage, "PEEK_CHANCE", 0.0)
    monkeypatch.setattr(read, "NEXT_PAGE_S", 3.0)


# 动作名 → (怎么调, 「已…」的初始状态, 假设站点记下的请求种类)
ACTIONS = {
    "like": (lambda a, ctx: a.like(ctx, note()), "liked", "like"),
    "favorite": (lambda a, ctx: a.favorite(ctx, note()), "favorited", "collect"),
    "follow-note": (lambda a, ctx: a.follow(ctx, UserRef("u-author", "作者一"), note()), "following", "follow"),
    "follow-profile": (lambda a, ctx: a.follow(ctx, UserRef("u-x", "主页主人"), None), "user_following", "follow"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(ACTIONS))
async def test_toggle_actions(xhs, quick, name):
    call, flag, kind = ACTIONS[name]
    async with xhs_ctx() as ctx:

        async def attempt(**scenario):
            xhs.reset()
            xhs.set(**scenario)
            ctx.reset_submitted()
            return await call(adapter(), ctx)

        done = await attempt()
        assert done.state == "sent" and ctx.submitted
        assert len(xhs.posts(kind)) == 1

        # 已经是「已…」：不点（再点一次就是取消），直接算成功，也没有提交界线。
        already = await attempt(**{flag: True})
        assert already.state == "sent" and not ctx.submitted
        assert xhs.posts(kind) == []

        # 点了页面没有任何反应：确认不了，不重试。
        silent = await attempt(toggle="silent")
        assert silent.state == "uncertain" and silent.error_code == "timeout" and ctx.submitted

        for mode, error in BLOCKS:
            with pytest.raises(error) as blocked:
                await attempt(toggle=mode)
            assert blocked.value.code in EXPLICIT_REJECT and ctx.submitted
            assert len(xhs.posts(kind)) == 1, mode


@pytest.mark.asyncio
async def test_missing_note_and_relogin_fail_before_submit(xhs, quick):
    async with xhs_ctx() as ctx:
        xhs.set(missing=True)
        with pytest.raises(TargetGone):
            await adapter().like(ctx, note())
        assert not ctx.submitted
        xhs.set(missing=False, web_login=False)
        with pytest.raises(NeedLogin) as relogin:
            await adapter().favorite(ctx, note())
        assert not ctx.submitted and "网页版" in relogin.value.message
        xhs.set(web_login=True, nav="captcha")
        with pytest.raises(CaptchaRequired):
            await adapter().comment(ctx, note(), "你好")
        assert not ctx.submitted and xhs.posts() == []


@pytest.mark.asyncio
async def test_comment_outcomes(xhs, quick):
    async with xhs_ctx() as ctx:

        async def attempt(text, **scenario):
            xhs.reset()
            xhs.set(**scenario)
            ctx.reset_submitted()
            return await adapter().comment(ctx, note(), text)

        sent = await attempt("请问在哪里买的")
        assert sent.state == "sent" and sent.platform_ref == "new-1"
        assert [p["content"] for p in xhs.posts("comment")] == ["请问在哪里买的"]
        # 看不到页面自己的请求，但评论区里多了这一条：也算发出。评论区里原来就有同样的话不算。
        seen = await attempt("看起来不错", comment="dom_only")
        assert seen.state == "sent" and seen.platform_ref is None
        silent = await attempt("没反应的一条", comment="silent")
        assert silent.state == "uncertain" and silent.error_code == "timeout"
        for mode, error in BLOCKS + [("rejected", Rejected)]:
            with pytest.raises(error):
                await attempt("被拦下的一条", comment=mode)
            assert ctx.submitted


@pytest.mark.asyncio
async def test_reply_outcomes(xhs, quick):
    target = Comment("c1-2", "c1", UserRef("u-c1-2", "评论人c1-2"), "折叠起来的回复", None, 0, None)
    async with xhs_ctx() as ctx:
        # 要回复的是折叠在「展开 1 条回复」后面的那条：先展开再点它的「回复」。
        sent = await adapter().reply_comment(ctx, note(), target, "谢谢关注")
        assert sent.state == "sent" and sent.platform_ref == "new-1"
        expected = {"kind": "comment", "note_id": "n1", "content": "谢谢关注", "target_comment_id": "c1-2", "at_users": []}
        assert xhs.posts("comment") == [expected]

        # 第二页里的评论：滚动评论区让页面加载出来。
        xhs.reset()
        xhs.set(comment="dom_only")
        ctx.reset_submitted()
        later = Comment("c5", None, UserRef("u-c5", ""), "多少钱", None, 0, None)
        assert (await adapter().reply_comment(ctx, note(), later, "私信你了")).state == "sent"

        # 找不到这条评论：在提交之前就失败。
        ctx.reset_submitted()
        with pytest.raises(TargetGone):
            await adapter().reply_comment(ctx, note(), Comment("c-none", None, UserRef("", ""), "", None, 0, None), "你好")
        assert not ctx.submitted

        xhs.reset()
        xhs.set(comment="rate")
        with pytest.raises(RateLimited):
            await adapter().reply_comment(ctx, note(), target, "谢谢")
        xhs.reset()
        xhs.set(comment="silent")
        ctx.reset_submitted()
        assert (await adapter().reply_comment(ctx, note(), target, "谢谢")).state == "uncertain"


@pytest.mark.asyncio
async def test_dry_run_stops_at_the_submit_line(xhs, quick):
    async with xhs_ctx() as ctx:
        ctx.dry_run = True
        with pytest.raises(DryRunStop):
            await adapter().like(ctx, note())
        with pytest.raises(DryRunStop):
            await adapter().comment(ctx, note(), "只是试运行")
        # 停下时输入框里已经填好了，但没有点发送。
        assert "只是试运行" in await ctx.page.locator("p.content-input").inner_text()
        with pytest.raises(DryRunStop):
            await adapter().follow(ctx, UserRef("u-x", ""), None)
        assert not ctx.submitted
    assert xhs.posts() == []


def debug_args(**values):
    base = {
        "platform": "xhs", "method": "like", "account": "xhs-dry", "url": "", "keyword": "测试", "limit": 5, "sort": "general",
        "timeout": 60, "text": "你好", "uid": "", "item_url": "", "item_id": "", "comment_id": "", "max_age": 60,
        "kinds": "comment", "since": "", "remote": False, "title": "调试发布", "body": "", "tags": "", "file": [], "cover": "",
        "format": "", "declare_ai": False, "dry_run": True, "topics": "", "minutes": 1,
    }
    base.update(values)
    return argparse.Namespace(**base)


@pytest.mark.asyncio
async def test_debug_dry_run_command(xhs, quick, capsys):
    code = await run_debug(debug_args(item_url=urls.note("n1", "tok-n1")))
    out = capsys.readouterr().out
    assert code == 0, out
    outcome = json.loads(out[out.index("{"):])
    assert outcome["status"] == "dry_run" and outcome["submitted"] is False
    assert xhs.posts() == []


@pytest.mark.asyncio
async def test_browse_follows_the_judge(xhs, quick, monkeypatch):
    # 三个动作都要打开笔记页，按 6 秒一分钟可能做不完，这里放宽一点。
    monkeypatch.setenv("MK_BROWSE_MINUTE_S", "15")
    asked = []
    shots = []

    async def judge(items):
        asked.append(items)
        if len(asked) > 1:
            return []
        return [
            {"ref": "1", "action": "like", "reason": "和露营有关"},
            {"ref": "2", "action": "favorite", "reason": "装备清单值得收藏"},
            {"ref": "3", "action": "comment", "text": "这个营地在哪里", "reason": "可以聊聊"},
            {"ref": "4", "action": "follow", "reason": "预算是 0，不会做"},
        ]

    async def uploader(path):
        shots.append(path)
        return f"art-{len(shots)}"

    budget = {"like": 1, "favorite": 1, "follow": 0, "comment": 1}
    async with xhs_ctx(seconds=120, uploader=uploader) as ctx:
        result = await adapter().browse(ctx, ["露营"], 1, budget, judge)
    assert asked and len(asked[0]) == 4 and asked[0][0]["title"] == "露营笔记1-1" and asked[0][1]["kind"] == "video"
    assert (result.liked, result.favorited, result.commented, result.followed) == (1, 1, 1, 0)
    assert [a.action for a in result.actions] == ["like", "favorite", "comment"]
    assert all(a.state == "done" and a.artifact_id for a in result.actions)
    assert result.actions[0].target.url == urls.note("s1-1", "tok-s1-1")
    assert result.viewed >= 4 and "露营" in result.summary
    assert [p["kind"] for p in xhs.posts()] == ["like", "collect", "comment"]
    assert xhs.posts("comment")[0]["content"] == "这个营地在哪里"


@pytest.mark.asyncio
async def test_browse_stops_on_captcha_midway(xhs, quick):
    xhs.set(feed_risk_after=1)
    async with xhs_ctx(seconds=120) as ctx:
        with pytest.raises(CaptchaRequired):
            await adapter().browse(ctx, [], 1, {"like": 1}, None)
        # 第一屏已经看过了，停下时照常算进去。
        assert ctx.partial.viewed == 4
    assert xhs.posts() == []
