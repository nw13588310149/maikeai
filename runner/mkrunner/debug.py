"""单独打开一个浏览器，跑一个适配器方法，把结果打到标准输出。"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import time
from pathlib import Path
from typing import Any

from mkrunner.adapters import get_registry
from mkrunner.adapters.base import AdapterContext, AdapterError, DryRunStop
from mkrunner.browser import BrowserPool
from mkrunner.config import account_profile_dir, load_settings
from mkrunner.evidence import Evidence
from mkrunner.human import Human
from mkrunner.jobs import KINDS, WRITE_KINDS, invoke, wrap_result
from mkrunner.loop import setup_logging
from mkrunner.selectors import SelectorStore
from mkrunner.types import PUBLISH_FORMATS, FileRef, PublishPost, UserRef, clean_hashtags

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}


def _payload(args) -> dict:
    item = {
        "platform_item_id": args.item_id,
        "url": args.item_url,
        "title": "",
        "content": "",
        "author_uid": "",
        "author_name": "",
        "like_count": 0,
        "comment_count": 0,
        "published_at": None,
        "extra": {},
    }
    comment_text = str(getattr(args, "comment_text", "") or "").strip()
    # 给了原评论文字时按文字找：昵称只用命令行给的，不拿用户编号冒充昵称
    nick = str(getattr(args, "comment_nick", "") or "").strip() if comment_text else args.uid
    comment = {
        "platform_comment_id": args.comment_id,
        "parent_comment_id": None,
        "user": UserRef(platform_uid=args.uid, nickname=nick).as_dict(),
        "content": comment_text,
        "created_at": None,
        "like_count": 0,
        "ip_location": None,
        "extra": {},
    }
    user = UserRef(platform_uid=args.uid, nickname=args.uid).as_dict()
    since = args.since or "1970-01-01T00:00:00Z"
    kinds = [part.strip() for part in str(args.kinds or "").split(",") if part.strip()]
    topics = [part.strip() for part in str(getattr(args, "topics", "") or "").split(",") if part.strip()]
    return {
        # 命令行里没有控制面来判断要不要互动，所以调试浏览只看不动，预算是空的。
        "topics": topics,
        "minutes": int(getattr(args, "minutes", 1) or 1),
        "budget": {},
        "timeout_s": args.timeout,
        "keyword": args.keyword,
        "limit": args.limit,
        "sort": args.sort,
        "max_age_days": args.max_age,
        "text": args.text,
        "item": item,
        "comment": comment,
        "user": user,
        "since": since,
        "kinds": kinds or ["dm", "comment"],
    }


def _local_ref(raw: str) -> FileRef:
    path = Path(raw).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"找不到文件：{raw}")
    return FileRef(
        asset_id=0,
        name=path.name,
        mime=mimetypes.guess_type(path.name)[0] or "",
        size=path.stat().st_size,
        sha256="",
        path=str(path),
    )


def local_post(args: Any) -> PublishPost:
    """debug publish 用本机文件直接拼一条内容，不经过控制面的取素材接口。参数不对抛 ValueError。"""
    files = [_local_ref(raw) for raw in (args.file or [])]
    if not files:
        raise ValueError("请用 --file 指定要发布的本机文件（图文可以写多次，视频只写一个）")
    kind = str(args.format or "")
    if not kind:
        # 没指定形式：只有一个文件而且是视频扩展名就按视频发，否则按图文发。
        single_video = len(files) == 1 and Path(files[0].name).suffix.lower() in VIDEO_SUFFIXES
        kind = "video" if single_video else "image_text"
    if kind not in PUBLISH_FORMATS:
        raise ValueError("--format 只能是 image_text 或 video")
    if kind == "video" and len(files) != 1:
        raise ValueError("视频一次只能发一个文件")
    return PublishPost(
        format=kind,
        title=str(args.title or "").strip(),
        body=str(args.body or "").strip(),
        hashtags=clean_hashtags(str(args.tags or "").split()),
        images=files if kind == "image_text" else [],
        video=files[0] if kind == "video" else None,
        cover=_local_ref(args.cover) if args.cover else None,
        declare_ai=bool(args.declare_ai),
    )


async def run_debug(args, *, prepare: Any = None) -> int:
    """单独跑一个适配器方法。prepare 是 async (ctx, adapter) -> None，在方法之前执行（测试里用来先登录）。

    --dry-run 只在这里有：写操作走到提交界线（mark_submitted）就停下，截一张图，不点击。
    """
    settings = load_settings()
    setup_logging(settings.logs_dir)
    registry = get_registry()
    adapter = registry.get(args.platform)
    if adapter is None:
        print(f"没有找到平台适配器：{args.platform}")
        return 1
    if args.method not in KINDS:
        print(f"不支持的方法：{args.method}")
        return 1
    dry_run = bool(getattr(args, "dry_run", False))
    if dry_run and args.method not in WRITE_KINDS:
        print("--dry-run 只对会提交内容的方法有意义（publish、comment、like 等）", flush=True)
        return 1
    post = None
    budget = max(30, int(args.timeout) + 30)
    if args.method == "browse":
        budget = max(budget, int(getattr(args, "minutes", 1) or 1) * 60 + 120)
    if args.method == "publish":
        try:
            post = local_post(args)
        except ValueError as exc:
            print(str(exc), flush=True)
            return 1
        # 发布要等文件传完，时限按 publish 任务的租约（900 秒）给。
        budget = max(budget, 900)
    images: list[FileRef] = []
    if args.method in ("comment", "reply_comment") and getattr(args, "image", None):
        try:
            images = [_local_ref(raw) for raw in args.image]
        except ValueError as exc:
            print(str(exc), flush=True)
            return 1
    browsers = BrowserPool(settings)
    account = {
        "id": args.account or "debug",
        "platform": args.platform,
        "runtime": "cloud" if args.remote else "local",
        "proxy": None,
        "storage_state": None,
    }
    try:
        page = await browsers.acquire(account)
        store = SelectorStore(settings.selectors_dir, registry)
        ctx = AdapterContext(
            account_id=args.account,
            platform=args.platform,
            page=page,
            context=browsers.context_for(args.account),
            selectors=store.for_platform(args.platform),
            human=Human(page, settings.human_speed),
            evidence=Evidence(page, settings.shots_dir),
            log=logging.getLogger("mkrunner.debug"),
            remote=bool(args.remote),
            deadline=time.monotonic() + budget,
            login_url=getattr(adapter, "is_login_url", None),
        )
        if prepare is not None:
            await prepare(ctx, adapter)
        # 试运行的开关只在命令行这条路上打开。
        ctx.dry_run = dry_run
        if args.method == "login":
            await browsers.present(args.account)
        raw = await invoke(adapter, args.method, ctx, _payload(args), post=post, images=images)
        storage = None
        if args.method == "login" and args.remote:
            storage = await browsers.storage_state(args.account)
        result, status, error_code, error = wrap_result(
            args.method,
            raw,
            remote=bool(args.remote),
            storage_state=storage,
        )
        print(json.dumps(
            {"status": status, "result": result, "error_code": error_code, "error": error},
            ensure_ascii=False,
            indent=2,
            default=str,
        ))
        return 0 if status == "done" else 1
    except DryRunStop:
        shot = ""
        try:
            shot = str(await ctx.shot("dry-run"))
        except Exception as exc:
            print(f"截图没有成功：{exc.__class__.__name__}", flush=True)
        shots = [str(path) for path in ctx.evidence.paths]
        print(json.dumps(
            {"status": "dry_run", "submitted": ctx.submitted, "screenshot": shot, "shots": shots, "note": "已经走到提交之前，没有提交"},
            ensure_ascii=False,
            indent=2,
        ))
        return 0
    except AdapterError as exc:
        print(json.dumps({"status": "failed", "error_code": exc.code, "error": exc.message}, ensure_ascii=False))
        return 1
    finally:
        await browsers.conceal(args.account or "debug")
        await browsers.close_all()


async def debug_open(account: str, url: str) -> int:
    """打开有界面的窗口，复用该账号的配置目录，关掉窗口后退出。"""
    settings = load_settings()
    setup_logging(settings.logs_dir)
    try:
        profile = account_profile_dir(settings.home, account)
    except ValueError as exc:
        print(str(exc), flush=True)
        return 1
    settings.headless = False
    settings.show_browser = True
    browsers = BrowserPool(settings)
    info = {
        "id": account.strip(),
        "platform": "fake",
        "runtime": "local",
        "proxy": None,
        "storage_state": None,
    }
    exit_code = 0
    try:
        page = await browsers.acquire(info)
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        print("窗口已在屏幕上打开。关掉窗口后程序才会退出。", flush=True)
        while True:
            try:
                closed = page.is_closed()
            except Exception:
                closed = True
            if closed:
                break
            await asyncio.sleep(0.4)
    except Exception as exc:
        print(f"打开浏览器失败：{exc}", flush=True)
        exit_code = 1
    finally:
        print(f"配置目录：{profile}", flush=True)
        await browsers.close_all()
    return exit_code
