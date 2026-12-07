"""命令行：pair / run / status / stop / unpair / probe / debug。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
from pathlib import Path

from mkrunner import __version__
from mkrunner.client import ApiError, NetworkError, RunnerClient
from mkrunner.config import (
    Settings,
    clear_credentials,
    load_settings,
    machine_host,
    normalize_pair_code,
    now_iso,
    read_runtime,
    save_credentials,
)
from mkrunner.debug import debug_open, run_debug
from mkrunner.instance import InstanceLock, running_instance, stop_instance, stop_requested
from mkrunner.loop import RunnerApp
from mkrunner.probe import SURFACES, run_probe, wait_for_operator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mkrunner", description="脉客星球执行端")
    sub = parser.add_subparsers(dest="cmd", required=True)

    pair = sub.add_parser("pair", help="用配对码连接控制面")
    pair.add_argument("--server", required=True)
    pair.add_argument("--code", required=True)
    pair.add_argument("--name", default="")

    sub.add_parser("run", help="领取并执行任务")
    status = sub.add_parser("status", help="查看配对、版本和运行情况")
    status.add_argument("--json", action="store_true", help="输出一行 JSON，给状态窗口和安装脚本用")
    sub.add_parser("stop", help="停掉正在运行的脉客助手")
    sub.add_parser("unpair", help="删除保存在本机的凭证")

    probe = sub.add_parser("probe", help="在页面上核对选择器（只在本机用，结果不上传）")
    probe.add_argument("platform", help="平台代码")
    probe.add_argument("--account", required=True, help="本地账号标识，对应浏览器配置目录名")
    probe.add_argument("--surface", choices=SURFACES, default="", help="只核对一个面；不填两个面都核对")
    probe.add_argument("--no-wait", action="store_true", help="不等人登录，打开就开始核对（账号已经登录过时用）")
    probe.add_argument("--settle", type=float, default=2.0, help="每个页面打开后等几秒再核对")

    debug = sub.add_parser("debug", help="打开窗口，或单独运行一个适配器方法")
    debug.add_argument("platform", help="平台代码，或 open")
    debug.add_argument("method", nargs="?", help="适配器方法；open 时不用填")
    debug.add_argument("--account", default=None, help="本地账号名，对应配置目录名")
    debug.add_argument("--url", default="", help="debug open 要打开的地址")
    debug.add_argument("--keyword", default="测试")
    debug.add_argument("--limit", type=int, default=5)
    debug.add_argument("--sort", default="general")
    debug.add_argument("--timeout", type=int, default=60)
    debug.add_argument("--text", default="你好")
    debug.add_argument("--uid", default="u-1001")
    debug.add_argument("--item-url", default="")
    debug.add_argument("--item-id", default="")
    debug.add_argument("--comment-id", default="")
    debug.add_argument("--comment-text", default="", help="reply_comment 要回的那条评论的原文（抖音按原文和昵称找评论）")
    debug.add_argument("--comment-nick", default="", help="reply_comment 要回的那条评论的作者昵称")
    debug.add_argument("--max-age", type=int, default=60)
    debug.add_argument("--kinds", default="dm,comment")
    debug.add_argument("--since", default="")
    debug.add_argument("--remote", action="store_true")
    debug.add_argument("--title", default="调试发布", help="publish 的标题")
    debug.add_argument("--body", default="", help="publish 的正文")
    debug.add_argument("--tags", default="", help="publish 的话题，多个用空格分开")
    debug.add_argument("--file", action="append", default=[], help="publish 要上传的本机文件，图文可以写多次")
    debug.add_argument("--cover", default="", help="publish 的封面文件，可不填")
    debug.add_argument("--image", action="append", default=[], help="comment / reply_comment 附带的本机图片，可写多次")
    debug.add_argument("--format", default="", help="image_text 或 video；不填按文件类型判断")
    debug.add_argument("--declare-ai", action="store_true", help="publish 时勾选「内容由 AI 生成」")
    debug.add_argument("--dry-run", action="store_true", help="写操作走到提交之前停下：截图，不点击（只有命令行有这个开关）")
    debug.add_argument("--topics", default="", help="browse 的话题，多个用英文逗号分开")
    debug.add_argument("--minutes", type=int, default=1, help="browse 的时长（分钟）")
    return parser


async def cmd_pair(server: str, code: str, name: str) -> int:
    try:
        normalized = normalize_pair_code(code)
    except ValueError as exc:
        print(str(exc), flush=True)
        return 1
    settings = load_settings()
    if not name:
        name = machine_host()
    client = RunnerClient(server)
    try:
        data = await client.pair(
            code=normalized,
            name=name,
            os_name=settings.os_name,
            version=__version__,
            hostname=settings.hostname,
        )
    except ApiError as exc:
        print(exc.message or "配对失败", flush=True)
        return 1
    except NetworkError as exc:
        print(f"无法连接控制面：{exc}", flush=True)
        return 1
    finally:
        await client.aclose()
    if not isinstance(data, dict) or not data.get("token"):
        print("配对失败：服务器没有返回凭证", flush=True)
        return 1
    save_credentials(
        settings.home,
        {
            "server": server.rstrip("/"),
            "token": data.get("token") or "",
            "runner_id": data.get("runner_id"),
            "name": name,
            "workspace_name": data.get("workspace_name") or "",
            "paired_at": now_iso(),
        },
    )
    workspace = data.get("workspace_name") or ""
    print(f"配对成功。执行端编号 {data.get('runner_id')}，工作区 {workspace}。", flush=True)
    return 0


def cmd_status() -> int:
    settings = load_settings()
    runtime = read_runtime(settings.home)
    print(f"版本：{__version__}", flush=True)
    print(f"数据目录：{settings.home}", flush=True)
    instance = running_instance(settings.home)
    print(f"正在运行（进程号 {instance['pid']}）" if instance else "没有在运行", flush=True)
    if not settings.paired:
        print("尚未配对。请先执行：python -m mkrunner pair --server <控制面地址> --code <配对码>", flush=True)
        return 0
    print("已配对", flush=True)
    print(f"服务器：{settings.server}", flush=True)
    print(f"名称：{settings.name or '（未命名）'}", flush=True)
    if settings.runner_id is not None:
        print(f"编号：{settings.runner_id}", flush=True)
    if settings.workspace_name:
        print(f"工作区：{settings.workspace_name}", flush=True)
    print(f"凭据来源：{settings.credential_source}", flush=True)
    note = str(runtime.get("upgrade") or "")
    if note:
        print(note, flush=True)
    return 0


def status_payload(settings: Settings) -> dict:
    """status --json 的内容（契约第 24.5 节）。running 由锁文件、锁本身和进程是否存在一起判断。"""
    runtime = read_runtime(settings.home)
    instance = running_instance(settings.home)
    return {
        "version": __version__,
        "paired": bool(settings.paired),
        "server": settings.server,
        "runner_id": settings.runner_id,
        "name": settings.name,
        "workspace_name": settings.workspace_name,
        "running": instance is not None,
        "pid": instance["pid"] if instance else None,
        "last_heartbeat_at": runtime.get("last_heartbeat_at") or None,
        "last_error": str(runtime.get("last_error") or ""),
        "browser_channel": str(runtime.get("browser_channel") or settings.browser_channel or "auto"),
        "upgrade": str(runtime.get("upgrade") or ""),
    }


def cmd_status_json() -> int:
    print(json.dumps(status_payload(load_settings()), ensure_ascii=False), flush=True)
    return 0


def cmd_stop() -> int:
    settings = load_settings()
    outcome = stop_instance(settings.home)
    if outcome == "not_running":
        print("脉客助手没有在运行。", flush=True)
    elif outcome == "killed":
        print("脉客助手没有在 15 秒内自己退出，已经强制结束。", flush=True)
    else:
        print("脉客助手已停止。", flush=True)
    return 0


def cmd_unpair() -> int:
    settings = load_settings()
    removed = clear_credentials(settings.home)
    if removed:
        print("已取消配对，本地凭证已删除。", flush=True)
    else:
        print("当前没有已保存的配对信息。", flush=True)
    if os.environ.get("MK_SERVER", "").strip() and os.environ.get("MK_RUNNER_TOKEN", "").strip():
        print("环境变量 MK_SERVER 和 MK_RUNNER_TOKEN 仍会作为凭据。", flush=True)
    return 0


async def _watch_stop(app: RunnerApp, home: Path) -> None:
    """stop 命令在数据目录放了停止请求就收尾退出。Windows 上没有界面的进程收不到信号，只能这样通知。"""
    while not app.stop_event.is_set():
        if stop_requested(home):
            app.request_stop()
            return
        await asyncio.sleep(0.5)


async def _serve(settings: Settings) -> int:
    app = RunnerApp(settings)
    loop = asyncio.get_running_loop()

    def handle(*_args) -> None:
        loop.call_soon_threadsafe(app.request_stop)

    signal.signal(signal.SIGINT, handle)
    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, handle)
        except (ValueError, OSError):
            pass
    watcher = asyncio.create_task(_watch_stop(app, settings.home))
    try:
        return await app.run()
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


def cmd_run(settings: Settings) -> int:
    """单实例：拿不到锁说明已经有一个在运行，说一句话后以退出码 3 结束。"""
    lock = InstanceLock(settings.home)
    if not lock.acquire():
        print("脉客助手已经在运行，不用再启动一次。", flush=True)
        return 3
    try:
        return asyncio.run(_serve(settings))
    finally:
        lock.release()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "pair":
        return asyncio.run(cmd_pair(args.server, args.code, args.name))
    if args.cmd == "status":
        if args.json:
            return cmd_status_json()
        return cmd_status()
    if args.cmd == "stop":
        return cmd_stop()
    if args.cmd == "unpair":
        return cmd_unpair()
    if args.cmd == "probe":
        return asyncio.run(run_probe(args, before=None if args.no_wait else wait_for_operator))
    if args.cmd == "debug":
        if args.platform == "open":
            if not args.account or not args.url:
                print("用法：python -m mkrunner debug open --account <账号名> --url <地址>", flush=True)
                return 1
            return asyncio.run(debug_open(args.account, args.url))
        if not args.method:
            print("请指定方法，例如：python -m mkrunner debug fake search --account <账号名>", flush=True)
            return 1
        if not args.account:
            args.account = "debug"
        return asyncio.run(run_debug(args))
    settings = load_settings()
    if not settings.paired:
        print(
            "尚未配对，无法领取任务。请先执行：python -m mkrunner pair --server <控制面地址> --code <配对码>",
            flush=True,
        )
        return 2
    return cmd_run(settings)


if __name__ == "__main__":
    raise SystemExit(main())
