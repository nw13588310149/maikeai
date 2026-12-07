"""有界面窗口位置。默认跳过，MK_TEST_HEADFUL=1 才跑。"""

from __future__ import annotations

import asyncio
import os

import pytest

from mkrunner.browser import BrowserPool
from mkrunner.config import load_settings
from mkrunner.loop import RunnerApp

pytestmark = pytest.mark.skipif(
    os.environ.get("MK_TEST_HEADFUL") != "1",
    reason="设置 MK_TEST_HEADFUL=1 才在有界面模式下验证窗口位置",
)


def off_screen(bounds: dict) -> bool:
    return int(bounds.get("left", 0)) < 0 or int(bounds.get("top", 0)) < 0


def on_screen(bounds: dict) -> bool:
    left = int(bounds.get("left", -1))
    top = int(bounds.get("top", -1))
    return left >= 0 and top >= 0 and left < 2400 and top < 1600


async def sample(pool: BrowserPool, account_id, seconds: float) -> list[dict]:
    found = []
    deadline = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < deadline:
        bounds = await pool.window_bounds(account_id)
        if bounds:
            found.append(dict(bounds))
        await asyncio.sleep(0.15)
    return found


class Running:
    def __init__(self, app, task):
        self.app = app
        self.task = task

    async def stop(self):
        self.app.request_stop()
        try:
            await asyncio.wait_for(self.task, 40)
        except TimeoutError:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)


def account(account_id):
    return {
        "id": account_id,
        "platform": "fake",
        "runtime": "local",
        "proxy": None,
        "storage_state": None,
    }


async def wait_result(control, job_id, timeout=80):
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        with control.lock:
            if job_id in control.results:
                return control.results[job_id]
        await asyncio.sleep(0.1)
    raise AssertionError(f"任务 {job_id} 没有结果")


@pytest.mark.asyncio
async def test_headful_window_positions(runner_env, control, site_url, monkeypatch):
    monkeypatch.delenv("MK_HEADLESS", raising=False)
    monkeypatch.delenv("MK_SHOW_BROWSER", raising=False)
    settings = load_settings()
    assert settings.headless is False
    assert settings.show_browser is False
    pool = BrowserPool(settings)
    try:
        page = await pool.acquire(account(8))
        hidden = await pool.window_bounds(8)
        print("WINDOW_DEFAULT", hidden)
        assert hidden and off_screen(hidden), hidden
        await page.goto(site_url + "/login", wait_until="domcontentloaded")
        await page.locator("[data-testid='login-scan']").click()
        await page.locator("[data-testid='nav-nickname']").wait_for(state="visible", timeout=15000)
        field = page.locator("[data-testid='search-input']")
        await field.click()
        await page.keyboard.insert_text("屏幕外输入")
        shot = runner_env / "shots" / "headful-offscreen.jpg"
        shot.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(shot), type="jpeg", quality=40)
        assert shot.stat().st_size > 100
        still = await pool.window_bounds(8)
        print("WINDOW_AFTER_ACTION", still)
        assert still and off_screen(still), still
    finally:
        await pool.close_all()

    login_id = control.enqueue(
        kind="login",
        account_id=8,
        account=account(8),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    app = RunnerApp(load_settings())
    task = asyncio.create_task(app.run())
    runner = Running(app, task)
    seen_on = []
    try:
        async def watch():
            while not task.done():
                if app.browsers is not None:
                    bounds = await app.browsers.window_bounds(8)
                    if bounds and on_screen(bounds):
                        seen_on.append(dict(bounds))
                        print("WINDOW_LOGIN_ON", bounds)
                await asyncio.sleep(0.1)

        watcher = asyncio.create_task(watch())
        login = await wait_result(control, login_id, 90)
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        assert login["status"] == "done", login
        assert seen_on, "登录期间没有看到窗口回到屏幕内"
        away = await app.browsers.window_bounds(8)
        print("WINDOW_AFTER_LOGIN", away)
        assert away and off_screen(away), away
        search_id = control.enqueue(
            kind="search",
            account_id=8,
            account=account(8),
            payload={"keyword": "窗口", "limit": 1, "sort": "latest"},
            lease_seconds=90,
        )
        searched = await wait_result(control, search_id, 60)
        assert searched["status"] == "done", searched
        during = await sample(app.browsers, 8, 0.2)
        print("WINDOW_DURING_OFFSCREEN", during[-1] if during else None)
        assert during and off_screen(during[-1]), during
        reply_id = control.enqueue(
            kind="comment",
            account_id=8,
            account=account(8),
            payload={"action_id": 81, "item": searched["result"]["items"][0], "text": "屏幕外也能回复"},
            lease_seconds=90,
        )
        replied = await wait_result(control, reply_id, 60)
        assert replied["status"] == "done", replied
        assert replied["result"]["state"] == "sent"
        assert replied.get("artifact_ids")
    finally:
        await runner.stop()

    monkeypatch.setenv("MK_SHOW_BROWSER", "1")
    show_id = control.enqueue(
        kind="login",
        account_id=9,
        account=account(9),
        payload={"timeout_s": 25},
        lease_seconds=90,
    )
    app2 = RunnerApp(load_settings())
    task2 = asyncio.create_task(app2.run())
    runner2 = Running(app2, task2)
    shown = []
    try:
        async def watch_show():
            while not task2.done():
                if app2.browsers is not None:
                    bounds = await app2.browsers.window_bounds(9)
                    if bounds:
                        shown.append(dict(bounds))
                await asyncio.sleep(0.15)

        watcher = asyncio.create_task(watch_show())
        showed = await wait_result(control, show_id, 90)
        await asyncio.sleep(0.4)
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        assert showed["status"] == "done", showed
        print("WINDOW_SHOW_BROWSER", shown)
        assert shown, "没有读到窗口位置"
        assert all(on_screen(item) for item in shown), shown
    finally:
        await runner2.stop()
