import random
from datetime import datetime, timedelta

from api.mk import limits


def _simulate(monkeypatch, cap, settings, start_hour=0):
    sent = []
    monkeypatch.setattr(limits, "effective_limits", lambda db, account: {"min_gap_s": 180, "max_gap_s": 600})
    monkeypatch.setattr(limits, "dispatch_capacity", lambda db, account, kind, now: cap - len(sent))
    rng = random.Random(3)
    # 北京时间当天 start_hour 点，换成库里用的 UTC naive 时间
    now = datetime(2026, 12, 6, start_hour) - timedelta(hours=8)
    end = datetime(2026, 12, 7) - timedelta(hours=8)
    while now < end and len(sent) < cap:
        if limits.active_now(settings, now):
            sent.append(now)
            now += timedelta(seconds=limits.paced_gap_s(None, None, "reply", workspace_settings=settings, now=now, rng=rng))
        else:
            now += timedelta(minutes=1)
    return [(t + timedelta(hours=8)).hour for t in sent]


def test_full_day_reaches_cap_and_is_light_at_night(monkeypatch):
    hours = _simulate(monkeypatch, 80, {"active_start": "00:00", "active_end": "23:59"})
    assert 72 <= len(hours) <= 80
    night = sum(1 for h in hours if h < 6)
    evening = sum(1 for h in hours if 19 <= h <= 22)
    assert night <= 8
    assert evening >= 4 * 3  # 晚高峰每小时至少三条
    assert evening > night * 2


def test_gap_never_below_min_gap(monkeypatch):
    monkeypatch.setattr(limits, "effective_limits", lambda db, account: {"min_gap_s": 180, "max_gap_s": 600})
    monkeypatch.setattr(limits, "dispatch_capacity", lambda db, account, kind, now: 500)
    rng = random.Random(1)
    now = datetime(2026, 12, 6, 12) - timedelta(hours=8)
    gaps = [limits.paced_gap_s(None, None, "reply", workspace_settings={"active_start": "00:00", "active_end": "23:59"}, now=now, rng=rng) for _ in range(50)]
    assert min(gaps) >= 180


def test_started_late_still_spreads_rest_of_day(monkeypatch):
    hours = _simulate(monkeypatch, 80, {"active_start": "00:00", "active_end": "23:59"}, start_hour=14)
    assert 70 <= len(hours) <= 80
    assert max(hours) >= 22


def test_no_daily_cap_uses_plain_random_gap(monkeypatch):
    monkeypatch.setattr(limits, "effective_limits", lambda db, account: {"min_gap_s": 180, "max_gap_s": 600})
    rng = random.Random(2)
    gap = limits.paced_gap_s(None, None, "reply", workspace_settings=None, now=datetime(2026, 12, 6, 4), rng=rng, daily=False)
    assert 180 <= gap <= 600
