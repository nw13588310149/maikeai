"""不打开浏览器的纯函数测试。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from fakesite.data import comments_for, posts_for
from mkrunner.adapters import get_registry
from mkrunner.adapters.base import (
    AccountRestricted,
    AdapterError,
    BrowserCrashed,
    CancelledJob,
    CaptchaRequired,
    NeedLogin,
    NotAllowed,
    RateLimited,
    Rejected,
    SelectorBroken,
    TargetGone,
    Unsupported,
)
from mkrunner.config import account_profile_dir, normalize_pair_code, version_lt
from mkrunner.jobs import EXPLICIT_REJECT, RUNNER_ERROR_CODES, classify_failure, normalize_browser_error, send_status
from mkrunner.reltime import BJ, parse_relative_time
from mkrunner.selectors import SelectorMap, merge_selectors

NOW = datetime(2026, 6, 15, 4, 0, tzinfo=timezone.utc)


def test_relative_time_forms():
    assert parse_relative_time("刚刚", NOW) == NOW
    assert parse_relative_time("3分钟前", NOW) == NOW - timedelta(minutes=3)
    assert parse_relative_time("2小时前", NOW) == NOW - timedelta(hours=2)
    assert parse_relative_time("3天前", NOW) == NOW - timedelta(days=3)
    assert parse_relative_time("2周前", NOW) == NOW - timedelta(weeks=2)
    assert parse_relative_time("1个月前", NOW) == NOW - timedelta(days=30)
    yesterday = parse_relative_time("昨天 12:30", NOW).astimezone(BJ)
    assert (yesterday.month, yesterday.day, yesterday.hour, yesterday.minute) == (6, 14, 12, 30)
    day_before = parse_relative_time("前天 01:05", NOW).astimezone(BJ)
    assert (day_before.month, day_before.day, day_before.hour, day_before.minute) == (6, 13, 1, 5)
    today = parse_relative_time("今天 08:00", NOW).astimezone(BJ)
    assert (today.day, today.hour) == (15, 8)
    rolled = parse_relative_time("11-02", NOW).astimezone(BJ)
    assert (rolled.year, rolled.month, rolled.day) == (2025, 11, 2)
    kept = parse_relative_time("06-01 09:30", NOW).astimezone(BJ)
    assert (kept.year, kept.month, kept.day, kept.hour, kept.minute) == (2026, 6, 1, 9, 30)
    parsed = parse_relative_time("2026-06-01T00:00:00Z", NOW)
    assert parsed == datetime(2026, 6, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        parse_relative_time("", NOW)
    with pytest.raises(ValueError):
        parse_relative_time("看不懂", NOW)


def test_pair_code_and_version():
    assert normalize_pair_code(" abcd-ef12 ") == "ABCDEF12"
    assert normalize_pair_code("ABCDEF12") == "ABCDEF12"
    assert normalize_pair_code("ab中cd-ef12") == "ABCDEF12"
    with pytest.raises(ValueError):
        normalize_pair_code("abc")
    with pytest.raises(ValueError):
        normalize_pair_code("")
    assert version_lt("0.1.0", "0.2.0")
    assert version_lt("0.1.0", "0.1.1")
    assert not version_lt("0.1.0", "0.1.0")
    assert not version_lt("1.0.0", "0.9.9")
    assert not version_lt("0.1.0", "")


def test_selector_merge_and_registry():
    merged = merge_selectors(
        {"search.input": "a", "search.item": "b"},
        {"search.item": "c"},
    )
    assert merged["search.input"] == "a"
    assert merged["search.item"] == "c"
    mapping = SelectorMap(merged)
    assert mapping.sel("search.input") == "a"
    with pytest.raises(SelectorBroken):
        mapping.sel("no.such")
    registry = get_registry(reload=True)
    assert "fake" in registry
    assert registry["fake"].capabilities == frozenset(
        {"search", "comments", "reply", "comment", "dm", "inbox", "publish", "browse", "like", "favorite", "follow"}
    )


def test_error_mapping():
    cases = {
        "need_login": NeedLogin(),
        "captcha": CaptchaRequired(),
        "rate_limited": RateLimited(),
        "account_restricted": AccountRestricted(),
        "target_gone": TargetGone(),
        "not_allowed": NotAllowed(),
        "rejected": Rejected(),
        "selector_broken": SelectorBroken("comment.mine"),
        "timeout": TimeoutError(),
        "network": AdapterError("network", "网络中断"),
        "browser_crashed": BrowserCrashed(),
        "unsupported": Unsupported(),
        "cancelled": CancelledJob(),
        "internal": RuntimeError("boom"),
    }
    assert set(cases) == set(RUNNER_ERROR_CODES)
    for code, exc in cases.items():
        before = classify_failure(exc, kind="comment", submitted=False)
        assert before[0] == "failed", code
        assert before[1] == code
        after = classify_failure(exc, kind="reply_comment", submitted=True)
        assert after[1] == code
        if code in EXPLICIT_REJECT:
            assert after[0] == "failed", code
        else:
            assert after[0] == "uncertain", code
        read = classify_failure(exc, kind="search", submitted=False)
        assert read[:2] == ("failed", code)
    closed = normalize_browser_error(RuntimeError("target closed"))
    assert classify_failure(closed, kind="send_dm", submitted=True)[:2] == ("uncertain", "browser_crashed")
    assert classify_failure(closed, kind="send_dm", submitted=False)[:2] == ("failed", "browser_crashed")
    assert send_status("sent") == "done"
    assert send_status("failed") == "failed"
    assert send_status("uncertain") == "uncertain"


def test_debug_open_requires_flags():
    from mkrunner.__main__ import main

    assert main(["debug", "open"]) == 1


def test_account_profile_dir(tmp_path):
    path = account_profile_dir(tmp_path, "测试号")
    assert path == tmp_path / "profiles" / "测试号"
    again = account_profile_dir(tmp_path, "测试号")
    assert again == path
    with pytest.raises(ValueError):
        account_profile_dir(tmp_path, "a/b")


def test_fake_data_is_deterministic():
    moment = datetime(2026, 6, 1, tzinfo=timezone.utc)
    first = posts_for("手机", "http://127.0.0.1:9", moment)
    second = posts_for("手机", "http://127.0.0.1:9", moment)
    assert first == second
    assert len(first) == 12
    rows = comments_for(first[0]["platform_item_id"], "http://127.0.0.1:9", moment)
    parents = [row for row in rows if not row["parent_comment_id"]]
    assert len(parents) == 30
    intent = 0
    for row in parents:
        content = row["content"]
        if "多少钱" in content or "怎么买" in content or "求链接" in content:
            intent += 1
        elif "推荐" in content or "在哪买" in content:
            intent += 1
    assert intent >= 8
    assert any(row["parent_comment_id"] for row in rows)
