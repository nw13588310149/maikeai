"""官方抖音 CLI 桥接的纯逻辑测试。"""

from __future__ import annotations

import base64

import pytest

from mkrunner.adapters.douyin import DouyinAdapter
from mkrunner.adapters.douyin.official_cli import (
    DouyinOpenCLI,
    _json_payload,
    comments_from_cli,
    items_from_cli,
    profile_from_cli,
    qr_bytes,
)


def test_json_payload_accepts_cli_prefix():
    assert _json_payload('提示\n{"ok":true,"data":{"logged_in":false}}') == {
        "ok": True,
        "data": {"logged_in": False},
    }


def test_items_from_cli_maps_official_video_shape():
    items = items_from_cli(
        {
            "videos": [
                {
                    "item_id": "123",
                    "title": "作品标题",
                    "high_quality_text": "完整口播文案",
                    "author": {"sec_uid": "u-1", "nickname": "作者"},
                    "statistics": {"digg_count": "1,234", "comment_count": 18},
                    "publish_time": 1764000000000,
                }
            ]
        },
        10,
    )
    assert len(items) == 1
    assert items[0].platform_item_id == "123"
    assert items[0].title == "作品标题"
    assert items[0].content == "完整口播文案"
    assert items[0].like_count == 1234
    assert items[0].comment_count == 18
    assert items[0].author_uid == "u-1"
    assert items[0].extra["source"] == "official_cli"


def test_comments_and_profile_map_to_existing_contract():
    comments = comments_from_cli(
        {
            "comments": [
                {
                    "cid": "c-1",
                    "text": "多少钱",
                    "reply_id": "0",
                    "user": {"uid": "u-2", "nickname": "小王"},
                    "digg_count": 3,
                    "ip_label": "上海",
                }
            ]
        },
        10,
    )
    assert comments[0].platform_comment_id == "c-1"
    assert comments[0].parent_comment_id is None
    assert comments[0].user.platform_uid == "u-2"
    assert comments[0].content == "多少钱"
    assert comments[0].ip_location == "上海"

    profile = profile_from_cli({"user": {"uid": "u-3", "nickname": "我的账号"}})
    assert profile.platform_uid == "u-3"
    assert profile.nickname == "我的账号"
    assert profile.extra["source"] == "official_cli"


def test_qr_bytes_reads_png_data_uri(tmp_path):
    png = b"\x89PNG\r\n\x1a\ncli-test"
    encoded = base64.b64encode(png).decode("ascii")
    assert qr_bytes({"qr_base64": "data:image/png;base64," + encoded}) == png
    path = tmp_path / "qr.png"
    path.write_bytes(png)
    assert qr_bytes({"qr_path": str(path)}) == png


def test_cli_mode_and_default_path(monkeypatch):
    cli = DouyinOpenCLI()
    monkeypatch.setenv("MK_DOUYIN_CLI_MODE", "invalid")
    assert cli.mode == "auto"
    monkeypatch.setenv("MK_DOUYIN_CLI_MODE", "off")
    assert cli.enabled() is False


@pytest.mark.asyncio
async def test_adapter_prefers_supported_cli_command(monkeypatch):
    adapter = DouyinAdapter()
    monkeypatch.setenv("MK_DOUYIN_CLI_MODE", "auto")
    monkeypatch.setenv("MK_DOUYIN_CLI_PATH", "douyin-open-cli")
    monkeypatch.setattr(adapter.cli, "enabled", lambda: True)
    monkeypatch.setattr(adapter.cli, "supports", lambda command: _supported(command))
    async def _supported(command):
        return command == ("search", "video")

    async def cli_search(keyword, limit, sort):
        del keyword, limit, sort
        return items_from_cli({"videos": [{"item_id": "cli-1", "title": "官方结果"}]})

    async def browser_search(*args):
        raise AssertionError("CLI 已支持时不应走网页搜索")

    adapter._cli_search = cli_search
    adapter.engage.search = browser_search
    found = await adapter.search(None, "关键词", 1, "general")
    assert [item.platform_item_id for item in found] == ["cli-1"]
