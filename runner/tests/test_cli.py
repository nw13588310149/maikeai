"""配对、状态、未配对退出、凭证失效、版本过低。"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from mkrunner.config import load_settings
from mkrunner.loop import RunnerApp
from tests.helpers import HTTP

ROOT = Path(__file__).resolve().parents[1]


def run_cli(args, env, timeout=20):
    child = os.environ.copy()
    child.update(env)
    child["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "mkrunner", *args],
        cwd=str(ROOT),
        env=child,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def clean_env(home: Path) -> dict:
    env = os.environ.copy()
    env["MK_RUNNER_HOME"] = str(home)
    env.pop("MK_SERVER", None)
    env.pop("MK_RUNNER_TOKEN", None)
    return env


def test_status_and_run_when_unpaired(tmp_path):
    env = clean_env(tmp_path)
    status = run_cli(["status"], env)
    assert status.returncode == 0
    assert "尚未配对" in status.stdout
    assert "pair" in status.stdout
    running = run_cli(["run"], env)
    assert running.returncode == 2
    assert "尚未配对" in running.stdout


def test_pair_roundtrip(tmp_path, control, control_url):
    control.reset()
    env = clean_env(tmp_path)
    bad = run_cli(["pair", "--server", control_url, "--code", "abc", "--name", "桌面机"], env)
    assert bad.returncode == 1
    assert "8" in bad.stdout
    paired = run_cli(
        ["pair", "--server", control_url, "--code", "ab-cd-ef12", "--name", "桌面机"],
        env,
    )
    assert paired.returncode == 0, paired.stdout + paired.stderr
    assert "配对成功" in paired.stdout
    saved = json.loads((tmp_path / "runner.json").read_text(encoding="utf-8"))
    assert saved["token"] == control.token
    assert saved["server"] == control_url
    assert saved["name"] == "桌面机"
    assert control.pairs[-1]["code"] == "ABCDEF12"
    status = run_cli(["status"], env)
    assert "已配对" in status.stdout
    assert "桌面机" in status.stdout
    assert __import__("mkrunner").__version__ in status.stdout
    removed = run_cli(["unpair"], env)
    assert removed.returncode == 0
    assert not (tmp_path / "runner.json").exists()
    again = run_cli(["status"], env)
    assert "尚未配对" in again.stdout


def test_revoked_token_asks_to_pair(runner_env, control_url):
    env = os.environ.copy()
    env["MK_SERVER"] = control_url
    env["MK_RUNNER_TOKEN"] = "wrong-token"
    env["MK_RUNNER_HOME"] = str(runner_env)
    proc = run_cli(["run"], env, timeout=20)
    assert proc.returncode == 2
    assert "重新配对" in proc.stdout


STATUS_KEYS = {
    "version",
    "paired",
    "server",
    "runner_id",
    "name",
    "workspace_name",
    "running",
    "pid",
    "last_heartbeat_at",
    "last_error",
    "browser_channel",
    "upgrade",
}


def status_json(env) -> dict:
    proc = run_cli(["status", "--json"], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_status_json_when_unpaired(tmp_path):
    data = status_json(clean_env(tmp_path))
    assert set(data) == STATUS_KEYS
    assert data["version"] == __import__("mkrunner").__version__
    assert data["paired"] is False and data["running"] is False and data["pid"] is None
    assert data["last_heartbeat_at"] is None and data["last_error"] == "" and data["upgrade"] == ""
    stopped = run_cli(["stop"], clean_env(tmp_path))
    assert stopped.returncode == 0
    assert "没有在运行" in stopped.stdout


def test_single_instance_status_and_stop(runner_env, control, control_url):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, "-m", "mkrunner", "run"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        data = {}
        deadline = time.time() + 40
        while time.time() < deadline:
            data = status_json(env)
            if data["running"] and data["last_heartbeat_at"]:
                break
            assert proc.poll() is None, "执行端提前退出了"
            time.sleep(0.3)
        assert set(data) == STATUS_KEYS
        assert data["running"] is True and data["paired"] is True
        assert data["server"] == control_url
        assert data["last_error"] == "" and data["browser_channel"]
        assert data["last_heartbeat_at"].endswith("Z")
        if sys.prefix == sys.base_prefix:
            assert data["pid"] == proc.pid
        lock = json.loads((runner_env / "runner.lock").read_text(encoding="utf-8"))
        assert lock["pid"] == data["pid"] and lock["started_at"].endswith("Z")
        human = run_cli(["status"], env)
        assert "正在运行" in human.stdout

        # 第二个实例：说一句话，退出码 3，不影响正在运行的那个。
        second = run_cli(["run"], env)
        assert second.returncode == 3, second.stdout + second.stderr
        assert "已经在运行" in second.stdout
        assert proc.poll() is None
        assert json.loads((runner_env / "runner.lock").read_text(encoding="utf-8")) == lock

        # stop：正在运行的那个自己收尾退出，锁文件删掉。
        stopped = run_cli(["stop"], env, timeout=40)
        assert stopped.returncode == 0, stopped.stdout + stopped.stderr
        assert "已停止" in stopped.stdout
        assert proc.wait(timeout=20) == 0
        assert not (runner_env / "runner.lock").exists()
        assert not (runner_env / "runner.stop").exists()
        after = status_json(env)
        assert after["running"] is False and after["pid"] is None
        assert after["last_heartbeat_at"] == data["last_heartbeat_at"] or after["last_heartbeat_at"] > data["last_heartbeat_at"]
        again = run_cli(["stop"], env)
        assert again.returncode == 0 and "没有在运行" in again.stdout
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


def site_post_url(site_url) -> str:
    """让假平台站记住一批帖子，返回第一条的地址。"""
    client = httpx.Client(base_url=site_url, timeout=20, verify=False, trust_env=False)
    try:
        assert client.post("/api/auth/scan").json()["ok"] is True
        return client.get("/api/search", params={"q": "试运行"}).json()["items"][0]["url"]
    finally:
        client.close()


def test_probe_and_dry_run_commands(runner_env, site_url, tmp_path):
    env = os.environ.copy()
    probe_dir = runner_env / "probe"

    # 没登录的账号去核对创作面：被带到登录页，照实报告没命中，退出码 1；登录页上有二维码，不存截图。
    fresh = run_cli(["probe", "fake", "--account", "新号", "--surface", "creator", "--no-wait", "--settle", "0.3"], env, timeout=90)
    assert fresh.returncode == 1, fresh.stdout + fresh.stderr
    reports = sorted(probe_dir.glob("fake-*.json"))
    assert len(reports) == 1
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    assert report["platform"] == "fake" and report["account"] == "新号" and report["surface"] == "creator"
    assert [page["name"] for page in report["pages"]] == ["creator", "publish"]
    assert all(page["surface"] == "creator" for page in report["pages"])
    assert all("登录页" in (page["note"] or "") and page["screenshot"] is None for page in report["pages"])
    assert {"page": "publish", "key": "publish.title"} in report["summary"]["missed"]
    assert list(probe_dir.glob("*.jpg")) == []
    assert "没有命中" in fresh.stdout
    reports[0].unlink()

    # 商家先自己登录（这里用调试命令替人点「模拟扫码」），之后再核对。
    login = run_cli(["debug", "fake", "login", "--account", "校准号", "--timeout", "40"], env, timeout=90)
    assert login.returncode == 0, login.stdout + login.stderr
    assert '"status": "done"' in login.stdout
    probed = run_cli(["probe", "fake", "--account", "校准号", "--no-wait", "--settle", "1"], env, timeout=150)
    assert probed.returncode == 0, probed.stdout + probed.stderr
    reports = sorted(probe_dir.glob("fake-*.json"))
    assert len(reports) == 1
    assert str(reports[0]) in probed.stdout
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    assert report["surface"] is None and report["runner_version"]
    names = [page["name"] for page in report["pages"]]
    assert names == ["login", "home", "creator", "publish", "search", "feed", "post", "user", "dm", "inbox", "notifications"]
    summary = report["summary"]
    assert summary["missed"] == [] and summary["page_errors"] == []
    assert summary["hit"] + len(summary["optional_missing"]) == summary["keys"]
    assert summary["fallback"] == []
    by_name = {page["name"]: page for page in report["pages"]}
    # 逐个键报告：命中的是第几个候选、每个候选命中几个元素、是否可见。
    qr = next(row for row in by_name["login"]["keys"] if row["key"] == "login.qr")
    assert qr["hit"] == 1
    assert qr["candidates"][0] == {"index": 1, "selector": "[data-testid='login-qr']", "count": 1, "visible": True}
    assert qr["candidates"][1]["selector"] == "img.qr" and qr["candidates"][1]["count"] == 1
    items = next(row for row in by_name["search"]["keys"] if row["key"] == "search.item")
    assert items["hit"] == 1 and items["candidates"][0]["count"] >= 10
    reply = next(row for row in by_name["post"]["keys"] if row["key"] == "reply.input")
    assert reply["hit"] == 1
    liked = next(row for row in by_name["post"]["keys"] if row["key"] == "post.liked")
    assert liked["hit"] is None and liked["optional"] is True
    assert {"page": "post", "key": "post.liked"} in summary["optional_missing"]
    # 每个页面一张截图，和结果放在一起；登录页除外。
    assert by_name["login"]["screenshot"] is None
    for name in names[1:]:
        shot = probe_dir / by_name[name]["screenshot"]
        assert shot.read_bytes().startswith(b"\xff\xd8"), name
    assert "共 " in probed.stdout and "没命中 0 个" in probed.stdout

    # debug publish --dry-run：走到点发布之前停下，截图，不提交。
    picture = tmp_path / "门头.jpg"
    picture.write_bytes(os.urandom(30_000))
    base = ["debug", "fake", "publish", "--account", "校准号", "--title", "试运行的标题", "--body", "正文", "--tags", "探店"]
    dry = run_cli([*base, "--file", str(picture), "--declare-ai", "--dry-run"], env, timeout=120)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    outcome = json.loads(dry.stdout[dry.stdout.index("{"):])
    assert outcome["status"] == "dry_run" and outcome["submitted"] is False
    assert Path(outcome["screenshot"]).read_bytes().startswith(b"\xff\xd8")
    # 填好的发布页（点发布之前那张）和停下时的截图都在。
    assert len(outcome["shots"]) == 2 and all(Path(path).exists() for path in outcome["shots"])
    assert HTTP.get(site_url + "/__control/posts", timeout=10).json()["count"] == 0
    assert HTTP.get(site_url + "/__control/outbox", timeout=10).json()["count"] == 0

    # 其他写操作也一样：点赞走到点击之前停下。
    url = site_post_url(site_url)
    like = run_cli(["debug", "fake", "like", "--account", "校准号", "--item-url", url, "--dry-run"], env, timeout=90)
    assert like.returncode == 0, like.stdout + like.stderr
    assert json.loads(like.stdout[like.stdout.index("{"):])["status"] == "dry_run"
    assert HTTP.get(site_url + "/__control/likes", timeout=10).json()["count"] == 0
    # 读操作没有提交这回事，带这个开关直接报错。
    wrong = run_cli(["debug", "fake", "search", "--account", "校准号", "--dry-run"], env, timeout=60)
    assert wrong.returncode == 1 and "--dry-run" in wrong.stdout

    # 不带开关才真的点下去。
    real = run_cli(["debug", "fake", "like", "--account", "校准号", "--item-url", url], env, timeout=90)
    assert real.returncode == 0, real.stdout + real.stderr
    assert HTTP.get(site_url + "/__control/likes", timeout=10).json()["count"] == 1
    unknown = run_cli(["probe", "nosuch", "--account", "x", "--no-wait"], env, timeout=60)
    assert unknown.returncode == 1 and "没有找到平台适配器" in unknown.stdout


@pytest.mark.asyncio
async def test_min_version_stops_new_jobs(runner_env, control):
    control.min_version = "9.9.0"
    job_id = control.enqueue(kind="check_session", account_id=1, payload={}, lease_seconds=60)
    app = RunnerApp(load_settings())
    task = asyncio.create_task(app.run())
    try:
        # 机器忙的时候执行端启动（建协议客户端）就要好几秒，等的时间放宽一些。
        deadline = time.time() + 30
        note = ""
        path = runner_env / "runtime.json"
        while time.time() < deadline:
            if path.exists():
                note = path.read_text(encoding="utf-8")
                if "低于" in note:
                    break
            await asyncio.sleep(0.1)
        assert "低于" in note
        assert "升级" in note
        await asyncio.sleep(0.8)
        with control.lock:
            assert job_id not in control.leased_at
            assert job_id not in control.results
    finally:
        app.request_stop()
        await asyncio.wait_for(task, 20)
