"""小红书适配器的发布：图文、视频（等上传、标题正文话题、AI 声明、点发布、正向确认），
被拒、确认不了、上传失败、没传完、创作面登录失效，以及 debug publish --dry-run 停在提交界线。

全部对本机的假设页面跑（tests/fixtures/xhs/publish.html），验证的是流程逻辑，不代表选择器对真实页面有效。
"""

from __future__ import annotations

import json
import os

import pytest

import mkrunner.adapters.xhs.publish as publish
from mkrunner.adapters import get_registry
from mkrunner.adapters.base import EXPLICIT_REJECT, AdapterError, NeedLogin, Rejected, SelectorBroken
from mkrunner.adapters.xhs import urls
from mkrunner.debug import run_debug
from mkrunner.types import FileRef, PublishPost
from tests.fixtures.xhs.site import xhs, xhs_ctx, xhs_site  # noqa: F401
from tests.test_xhs_engage import debug_args


def adapter():
    return get_registry(reload=True)["xhs"]


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(publish, "PUBLISH_CONFIRM_S", 2.0)
    monkeypatch.setattr(publish, "TOPIC_WAIT_S", 1.5)


@pytest.fixture
def files(tmp_path):
    made = {}
    for name in ("一.jpg", "二.jpg", "封面.jpg", "片子.mp4"):
        path = tmp_path / name
        path.write_bytes(os.urandom(20_000))
        made[name] = FileRef(asset_id=1, name=name, mime="", size=20_000, sha256="0" * 64, path=str(path))
    return made


def image_post(files, **changes):
    values = {
        "format": "image_text",
        "title": "周末去露营带了这些装备清单分享给大家",
        "body": "第一次露营，记录一下。",
        "hashtags": ["露营", "装备"],
        "images": [files["一.jpg"], files["二.jpg"]],
        "declare_ai": True,
    }
    values.update(changes)
    return PublishPost(**values)


@pytest.mark.asyncio
async def test_publish_image_text(xhs, quick, files):
    # 联想列表里没有「装备」这个话题：留成普通文字；功能引导卡挡着：先关掉。
    xhs.set(no_topic=["装备"], guide=True)
    async with xhs_ctx(seconds=120) as ctx:
        result = await adapter().publish(ctx, image_post(files))
        shots = [path.name for path in ctx.evidence.paths]
    assert result.state == "sent" and result.platform_ref == "n-pub-1"
    assert result.url == urls.note("n-pub-1")
    [sent] = xhs.posts("publish")
    assert sent["format"] == "image" and sent["files"] == 2
    # 标题超过 20 字，在本地截断了；页面就不会提示超长。
    assert sent["title"] == "周末去露营带了这些装备清单分享给大家"[:20]
    assert sent["topics"] == ["露营"]
    assert "第一次露营，记录一下。" in sent["desc"] and "#装备" in sent["desc"]
    assert sent["ai_declared"] is True
    # 点发布之前截了一张填好的页面。
    assert any("publish-ready" in name for name in shots)


@pytest.mark.asyncio
async def test_publish_video_confirmed_by_success_page(xhs, quick, files):
    """只看到跳到发布成功页（没看到发布请求）也算发出；封面设置不了只记日志；页面没有 AI 声明也照常发。"""
    xhs.set(publish="redirect_only", declare=False)
    post = PublishPost(format="video", title="一分钟看完", body="", hashtags=[], video=files["片子.mp4"], cover=files["封面.jpg"], declare_ai=True)
    async with xhs_ctx(seconds=120) as ctx:
        result = await adapter().publish(ctx, post)
    assert result.state == "sent" and result.platform_ref is None and result.url == ""
    assert xhs.posts("publish") == [] and len(xhs.posts("publish_page")) == 1


@pytest.mark.asyncio
async def test_publish_rejected_and_unconfirmed(xhs, quick, files):
    async with xhs_ctx(seconds=120) as ctx:
        xhs.set(publish="rejected")
        with pytest.raises(Rejected) as rejected:
            await adapter().publish(ctx, image_post(files, hashtags=[]))
        assert "违禁词" in rejected.value.message
        assert ctx.submitted and rejected.value.code in EXPLICIT_REJECT

        xhs.reset()
        xhs.set(publish="silent")
        ctx.reset_submitted()
        unsure = await adapter().publish(ctx, image_post(files, hashtags=[], declare_ai=False))
        assert unsure.state == "uncertain" and unsure.error_code == "timeout" and "核对" in unsure.error


@pytest.mark.asyncio
async def test_publish_fails_before_submit(xhs, quick, files, monkeypatch):
    async with xhs_ctx(seconds=120) as ctx:
        # 页面提示上传失败：还没点发布，记失败。
        xhs.set(upload="error")
        with pytest.raises(Rejected) as failed:
            await adapter().publish(ctx, image_post(files))
        assert "上传失败" in failed.value.message and not ctx.submitted

        # 视频一直在传：到时限按「文件没传完」失败。
        monkeypatch.setattr(publish, "UPLOAD_WAIT_S", 2.0)
        xhs.reset()
        xhs.set(upload="stuck")
        with pytest.raises(AdapterError) as stuck:
            await adapter().publish(ctx, PublishPost(format="video", title="t", body="", video=files["片子.mp4"]))
        assert stuck.value.code == "timeout" and "文件没传完" in stuck.value.message and not ctx.submitted

        # 创作面登录失效：说清楚要重新扫哪个码。
        xhs.reset()
        xhs.set(creator_login=False)
        with pytest.raises(NeedLogin) as relogin:
            await adapter().publish(ctx, image_post(files))
        assert "创作服务平台" in relogin.value.message and not ctx.submitted
    assert xhs.posts("publish") == []


@pytest.mark.asyncio
async def test_publish_stops_when_image_tab_not_opened(xhs, quick, files, monkeypatch):
    """没切到「上传图文」时页面上只有收视频的选择框：明确报错停下，不把图片往里放。"""

    async def stay(ctx, key):
        return None

    monkeypatch.setattr(publish, "_open_tab", stay)
    monkeypatch.setattr(publish, "FILE_BOX_WAIT_S", 1.0)
    async with xhs_ctx(seconds=120) as ctx:
        with pytest.raises(SelectorBroken) as broken:
            await adapter().publish(ctx, image_post(files))
        assert "没有切到「上传图文」" in broken.value.message and not ctx.submitted
    assert xhs.posts("publish") == []


@pytest.mark.asyncio
async def test_debug_publish_dry_run(xhs, quick, files, capsys):
    args = debug_args(
        method="publish",
        title="试运行的标题",
        body="正文",
        tags="露营",
        file=[files["一.jpg"].path, files["二.jpg"].path],
        declare_ai=True,
    )
    code = await run_debug(args)
    out = capsys.readouterr().out
    assert code == 0, out
    outcome = json.loads(out[out.index("{"):])
    assert outcome["status"] == "dry_run" and outcome["submitted"] is False
    # 填好的发布页（点发布之前那张）和停下时的截图都在。
    assert len(outcome["shots"]) == 2
    assert xhs.posts("publish") == [] and xhs.posts("publish_page") == []
