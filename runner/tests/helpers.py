"""各个测试文件共用的小工具：起执行端、等任务结果、直接拿一个带页面的适配器上下文。"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager

import httpx

from mkrunner.adapters import get_registry
from mkrunner.adapters.base import AdapterContext
from mkrunner.browser import BrowserPool
from mkrunner.config import load_settings
from mkrunner.evidence import Evidence
from mkrunner.human import Human
from mkrunner.loop import RunnerApp
from mkrunner.selectors import SelectorMap, SelectorStore

# 测试里发给本机假平台站、假控制面的同步请求都走这一个客户端。
# 每新建一个客户端都要重新装载一遍证书，有的机器上一次要好几秒；这里全是本机的 http 地址，用不着证书。
HTTP = httpx.Client(verify=False, trust_env=False, timeout=20)

SEND_KEYS = {"state", "platform_ref", "error_code", "error"}
BROWSE_KEYS = {"minutes", "viewed", "liked", "favorited", "followed", "commented", "summary", "actions"}
JPEG_MAGIC = b"\xff\xd8"


def account(account_id, runtime="local", storage=None):
    return {
        "id": account_id,
        "platform": "fake",
        "runtime": runtime,
        "proxy": None,
        "storage_state": storage,
    }


def attempts_of(control, job_id):
    with control.lock:
        return [item for item in control.attempts if item["id"] == job_id]


def site_get(site_url, path):
    return HTTP.get(site_url + path, timeout=10).json()


def site_flags(site_url, **values):
    return HTTP.post(site_url + "/__control/state", json=values, timeout=10).json()


def phone(site_url, step, surface="web"):
    """模拟手机端：scan 扫码、confirm 确认、cancel 取消。"""
    response = HTTP.post(site_url + "/__control/scan", json={"step": step, "surface": surface}, timeout=10)
    assert response.status_code == 200, response.text


def outbox(site_url, kind=None):
    items = site_get(site_url, "/__control/outbox")["items"]
    if kind is None:
        return items
    return [item for item in items if item.get("kind") == kind]


async def wait_result(control, job_id, timeout=70):
    deadline = time.time() + timeout
    while time.time() < deadline:
        with control.lock:
            if job_id in control.results:
                return control.results[job_id]
        await asyncio.sleep(0.1)
    raise AssertionError(f"任务 {job_id} 在 {timeout} 秒内没有上报结果")


async def wait_until(check, timeout=20, what="条件"):
    """反复调 check()，直到它返回真值并把这个值交回来。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        found = check()
        if found:
            return found
        await asyncio.sleep(0.1)
    raise AssertionError(f"{timeout} 秒内没有等到：{what}")


async def wait_file_version(home, version, timeout=15):
    import json

    path = home / "selectors" / "fake.json"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("version") or 0) >= version:
                return data
        await asyncio.sleep(0.1)
    raise AssertionError(f"选择器没有更新到版本 {version}")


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


def start() -> Running:
    app = RunnerApp(load_settings())
    task = asyncio.create_task(app.run())
    return Running(app, task)


def login_job(control, account_id, timeout_s=25, lease_seconds=90):
    return control.enqueue(
        kind="login",
        account_id=account_id,
        account=account(account_id),
        payload={"timeout_s": timeout_s},
        lease_seconds=lease_seconds,
    )


def job(control, kind, account_id, payload, lease_seconds=90):
    return control.enqueue(
        kind=kind,
        account_id=account_id,
        account=account(account_id),
        payload=payload,
        lease_seconds=lease_seconds,
    )


def check_artifacts(control, job_id, artifact_ids, minimum=1):
    """上报的截图都确实传上来了：属于这个任务，是 JPEG。"""
    assert len(artifact_ids) >= minimum, artifact_ids
    for art_id in artifact_ids:
        saved = control.artifacts[art_id]
        assert saved["job_id"] == job_id
        assert saved["kind"] == "screenshot"
        assert saved["size"] > 0
        assert bytes(saved["magic"]).startswith(JPEG_MAGIC)


@asynccontextmanager
async def adapter_ctx(platform="fake", account_id="ctx-1", *, selectors=None, seconds=60.0, reporter=None, uploader=None):
    """不经过任务循环，直接开一个无界面浏览器并交出 AdapterContext。结束时把浏览器关掉。

    selectors 传字典时用它当选择器表（测候选链、测静态夹具页）；不传就用这个平台内置的。
    """
    settings = load_settings()
    registry = get_registry()
    adapter = registry.get(platform)
    pool = BrowserPool(settings)
    try:
        page = await pool.acquire(account(account_id))
        if selectors is not None:
            mapping = SelectorMap(selectors)
        else:
            mapping = SelectorStore(settings.selectors_dir, registry).for_platform(platform)
        yield AdapterContext(
            account_id=account_id,
            platform=platform,
            page=page,
            context=pool.context_for(account_id),
            selectors=mapping,
            human=Human(page, settings.human_speed),
            evidence=Evidence(page, settings.shots_dir),
            log=logging.getLogger(f"mkrunner.adapters.{platform}"),
            remote=False,
            deadline=time.monotonic() + seconds,
            reporter=reporter,
            uploader=uploader,
            login_url=getattr(adapter, "is_login_url", None),
        )
    finally:
        await pool.close_all()
