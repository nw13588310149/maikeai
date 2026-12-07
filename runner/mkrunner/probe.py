"""probe：在页面上逐个键核对选择器命中了第几个候选（契约第 23.6 节）。

只在本机用：结果和截图写到 runner/var/probe/，可能含账号信息，不上传。只看页面，不点任何会提交的东西。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from mkrunner import __version__
from mkrunner.adapters import get_registry
from mkrunner.adapters.base import AdapterContext, ProbePage
from mkrunner.browser import BrowserPool
from mkrunner.config import account_name, load_settings, now_iso
from mkrunner.evidence import Evidence
from mkrunner.human import Human
from mkrunner.loop import setup_logging
from mkrunner.selectors import SelectorMap, SelectorStore

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "var" / "probe"
SURFACES = ("creator", "web")


def probe_dir() -> Path:
    """结果目录。默认是 runner/var/probe；环境变量 MK_PROBE_DIR 可以改（测试用）。"""
    override = os.environ.get("MK_PROBE_DIR", "").strip()
    return Path(override) if override else DEFAULT_DIR


def _safe(name: str) -> str:
    return re.sub(r"[^0-9A-Za-z_-]+", "-", name or "page").strip("-") or "page"


def keys_for(selectors: SelectorMap, groups: tuple[str, ...]) -> list[str]:
    """这一页要核对的键：groups 里写的是前缀（publish 表示 publish.*）或完整键名。"""
    found = []
    for key in selectors.keys():
        if any(key == group or key.startswith(group + ".") for group in groups):
            found.append(key)
    return found


async def probe_key(page: Any, key: str, candidates: list[str]) -> dict:
    """一个键的每个候选各命中几个元素、第一个看不看得见。hit 是第一个看得见的候选的序号（从 1 起），都看不见为 None。"""
    rows = []
    hit = None
    for index, selector in enumerate(candidates):
        row = {"index": index + 1, "selector": selector, "count": 0, "visible": False}
        try:
            locator = page.locator(selector)
            row["count"] = await locator.count()
            if row["count"] > 0:
                row["visible"] = bool(await locator.first.is_visible())
        except Exception as exc:
            row["error"] = str(exc).splitlines()[0][:200] if str(exc) else exc.__class__.__name__
        rows.append(row)
        if row["visible"] and hit is None:
            hit = index + 1
    return {"key": key, "hit": hit, "candidates": rows}


async def qr_showing(page: Any, candidates: list[str]) -> bool:
    """页面上有没有看得见的登录二维码。写错的候选跳过，不算命中。"""
    for selector in candidates:
        try:
            locator = page.locator(selector)
            if await locator.count() > 0 and await locator.first.is_visible():
                return True
        except Exception:
            continue
    return False


async def probe_page(ctx: AdapterContext, spec: ProbePage, out: Path, prefix: str, settle: float) -> dict:
    page = ctx.page
    entry: dict = {
        "name": spec.name,
        "surface": spec.surface,
        "url": spec.url,
        "final_url": "",
        "error": None,
        "note": None,
        "screenshot": None,
        "keys": [],
    }
    try:
        await page.goto(spec.url, wait_until="domcontentloaded", timeout=30000)
    except Exception as exc:
        entry["error"] = f"打开页面失败：{exc.__class__.__name__}"
    else:
        if spec.prepare is not None:
            try:
                await spec.prepare(ctx)
            except Exception as exc:
                entry["note"] = f"页面上的准备动作没有成功：{exc.__class__.__name__}"
        await asyncio.sleep(max(0.0, settle))
    entry["final_url"] = page.url
    at_login = ctx.at_login(page.url)
    if at_login and not ctx.at_login(spec.url):
        entry["note"] = "被带到了登录页，这个面可能没有登录"
    for key in keys_for(ctx.selectors, spec.groups):
        row = await probe_key(page, key, ctx.selectors.candidates(key))
        row["optional"] = key in spec.optional
        entry["keys"].append(row)
    if at_login or await qr_showing(page, ctx.selectors.candidates("login.qr")):
        # 有登录二维码的页面不存图：图里的码别人拿去能扫。
        if not at_login:
            entry["note"] = "页面上有登录二维码，没有存截图"
        return entry
    shot = out / f"{prefix}-{_safe(spec.name)}.jpg"
    try:
        await page.screenshot(path=str(shot), type="jpeg", quality=60, full_page=False)
        entry["screenshot"] = shot.name
    except Exception as exc:
        entry["note"] = f"截图没有成功：{exc.__class__.__name__}"
    return entry


def summarize(pages: list[dict]) -> dict:
    total = 0
    hit = 0
    missed = []
    optional_missing = []
    fallback = []
    for entry in pages:
        for row in entry["keys"]:
            total += 1
            where = {"page": entry["name"], "key": row["key"]}
            if row["hit"] is None:
                if row.get("optional"):
                    optional_missing.append(where)
                else:
                    missed.append(where)
                continue
            hit += 1
            if row["hit"] > 1:
                fallback.append({**where, "hit": row["hit"]})
    return {
        "keys": total,
        "hit": hit,
        "missed": missed,
        "optional_missing": optional_missing,
        "fallback": fallback,
        "page_errors": [entry["name"] for entry in pages if entry["error"]],
    }


def print_report(pages: list[dict], summary: dict, path: Path) -> None:
    for entry in pages:
        print(f"【{entry['name']}】{entry['final_url'] or entry['url']}", flush=True)
        if entry["error"]:
            print(f"  {entry['error']}", flush=True)
        if entry["note"]:
            print(f"  {entry['note']}", flush=True)
        for row in entry["keys"]:
            count = len(row["candidates"])
            if row["hit"] is None:
                state = "没有命中（静止时本来就看不到）" if row.get("optional") else "没有命中"
                print(f"  {row['key']}: {state}，共 {count} 个候选", flush=True)
                continue
            picked = row["candidates"][row["hit"] - 1]
            print(
                f"  {row['key']}: 第 {row['hit']} 个候选（共 {count} 个），命中 {picked['count']} 个元素，可见",
                flush=True,
            )
    print(
        f"共 {summary['keys']} 个键，命中 {summary['hit']} 个，没命中 {len(summary['missed'])} 个，"
        f"用了后备候选的 {len(summary['fallback'])} 个。",
        flush=True,
    )
    print(f"结果文件：{path}", flush=True)


async def wait_for_operator(ctx: AdapterContext) -> None:
    del ctx
    print("浏览器窗口已经打开。请在窗口里登录好这个账号，然后回到这里按回车开始核对。", flush=True)
    await asyncio.to_thread(sys.stdin.readline)


async def run_probe(args: Any, *, before: Any = None) -> int:
    """probe 命令的主体。before 是 async (ctx) -> None：打开第一个页面之后、开始核对之前做的事（命令行里是等人登录）。"""
    settings = load_settings()
    setup_logging(settings.logs_dir)
    registry = get_registry()
    adapter = registry.get(args.platform)
    if adapter is None:
        print(f"没有找到平台适配器：{args.platform}", flush=True)
        return 1
    try:
        account = account_name(args.account)
    except ValueError as exc:
        print(str(exc), flush=True)
        return 1
    surface = str(getattr(args, "surface", "") or "")
    pages = [spec for spec in adapter.probe_pages() if not surface or spec.surface == surface]
    if not pages:
        print("这个平台（或这个面）没有可以核对的页面清单。", flush=True)
        return 1
    # 校准要人看着做：窗口留在屏幕上。只有设置了 MK_HEADLESS 才没有界面（自动化测试用）。
    settings.show_browser = True
    out = probe_dir()
    out.mkdir(parents=True, exist_ok=True)
    prefix = f"{args.platform}-{time.strftime('%Y%m%d-%H%M%S')}"
    started_at = now_iso()
    browsers = BrowserPool(settings)
    info = {"id": account, "platform": args.platform, "runtime": "local", "proxy": None, "storage_state": None}
    try:
        page = await browsers.acquire(info)
        store = SelectorStore(settings.selectors_dir, registry)
        ctx = AdapterContext(
            account_id=account,
            platform=args.platform,
            page=page,
            context=browsers.context_for(account),
            selectors=store.for_platform(args.platform),
            human=Human(page, settings.human_speed),
            evidence=Evidence(page, settings.shots_dir),
            log=logging.getLogger("mkrunner.probe"),
            remote=False,
            deadline=time.monotonic() + 3600,
            login_url=getattr(adapter, "is_login_url", None),
        )
        try:
            await page.goto(pages[0].url, wait_until="domcontentloaded", timeout=30000)
        except Exception as exc:
            print(f"打开页面失败：{exc.__class__.__name__}", flush=True)
        if before is not None:
            await before(ctx)
        done = []
        for spec in pages:
            done.append(await probe_page(ctx, spec, out, prefix, float(getattr(args, "settle", 2.0))))
    except Exception as exc:
        print(f"核对没有做完：{exc}", flush=True)
        return 1
    finally:
        await browsers.close_all()
    summary = summarize(done)
    report = {
        "platform": args.platform,
        "account": account,
        "surface": surface or None,
        "started_at": started_at,
        "finished_at": now_iso(),
        "runner_version": __version__,
        "selectors_version": int(store.versions.get(args.platform, 0)),
        "pages": done,
        "summary": summary,
    }
    path = out / f"{prefix}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print_report(done, summary, path)
    return 1 if summary["missed"] or summary["page_errors"] else 0
