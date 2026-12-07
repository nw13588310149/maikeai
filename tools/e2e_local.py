"""本机全链路验收：起控制面、定时任务、假平台站、执行端，走完
注册 → 配对 → 登录平台账号 → 建产品和获客任务 → 出线索 → AI 起草 → 确认 → 发出。

用法（在 marketing/ 下）::

    python tools/e2e_local.py                # 无界面浏览器，跑完清理
    python tools/e2e_local.py --headful      # 让执行端用有界面的浏览器
    python tools/e2e_local.py --keep         # 跑完保留临时目录和日志，方便排查

全部走 HTTP，和真实用户一样。只有一处直接改库代替人：图形验证码的答案。
不依赖任何真实平台和真实大模型（平台用 fake，AI 用 LLM_FAKE=1）。
数据都放在系统临时目录里，不碰 marketing/var。
"""

from __future__ import annotations

import argparse
import base64
import os
import random
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
RUNNER_DIR = ROOT / "runner"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Stack:
    """被测的四个进程和它们的日志。"""

    def __init__(self, workdir: Path, headful: bool):
        self.workdir = workdir
        self.api_port = free_port()
        self.fake_port = free_port()
        self.api_url = f"http://127.0.0.1:{self.api_port}"
        self.fake_url = f"http://127.0.0.1:{self.fake_port}"
        self.procs: dict[str, subprocess.Popen] = {}
        self.logs: dict[str, Path] = {}
        self.env = dict(os.environ)
        self.env.update(
            {
                "APP_ENV": "dev",
                "APP_MASTER_KEY": base64.b64encode(secrets.token_bytes(32)).decode(),
                "DATABASE_URL": f"sqlite:///{(workdir / 'e2e.db').as_posix()}",
                "ARTIFACT_DIR": str(workdir / "artifacts"),
                "PUBLIC_BASE_URL": self.api_url,
                "ENABLE_MOCK_PAY": "1",
                "LLM_FAKE": "1",
                "WORKER_FAST": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUNBUFFERED": "1",
                "MK_RUNNER_HOME": str(workdir / "runner-home"),
                "MK_FAKE_AUTOLOGIN": "1",
                "MK_HUMAN_SPEED": "20",
                "MK_HEARTBEAT_INTERVAL": "5",
                "MK_LEASE_WAIT": "5",
                "FAKESITE_URL": self.fake_url,
            }
        )
        if headful:
            self.env.pop("MK_HEADLESS", None)
        else:
            self.env["MK_HEADLESS"] = "1"

    def start(self, name: str, args: list[str], cwd: Path) -> None:
        log_path = self.workdir / f"{name}.log"
        self.logs[name] = log_path
        handle = open(log_path, "w", encoding="utf-8", errors="replace")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        self.procs[name] = subprocess.Popen(
            [sys.executable, *args],
            cwd=cwd,
            env=self.env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )

    def run(self, args: list[str], cwd: Path, timeout: int = 120) -> str:
        result = subprocess.run(
            [sys.executable, *args],
            cwd=cwd,
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            raise AssertionError(f"命令失败 {' '.join(args)}\n{output[-1500:]}")
        return output

    def check_alive(self) -> None:
        for name, proc in self.procs.items():
            if proc.poll() is not None:
                raise AssertionError(f"进程 {name} 已退出（退出码 {proc.returncode}）")

    def stop(self) -> None:
        for proc in self.procs.values():
            if proc.poll() is not None:
                continue
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
            else:
                proc.terminate()
        for proc in self.procs.values():
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()

    def tail(self, name: str, lines: int = 25) -> str:
        path = self.logs.get(name)
        if not path or not path.exists():
            return ""
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(text[-lines:])


class Scenario:
    def __init__(self, stack: Stack):
        self.stack = stack
        self.http = httpx.Client(base_url=stack.api_url + "/api/v1", timeout=30)
        self.fake = httpx.Client(base_url=stack.fake_url, timeout=15)
        self.headers: dict[str, str] = {}
        self.step_no = 0
        self.started = time.monotonic()

    def step(self, title: str) -> None:
        self.step_no += 1
        elapsed = time.monotonic() - self.started
        print(f"[{self.step_no:02d}] {elapsed:6.1f}s  {title}", flush=True)

    def call(self, method: str, path: str, expect: int = 200, **kw: Any) -> Any:
        response = self.http.request(method, path, headers=self.headers, **kw)
        if response.status_code != expect:
            raise AssertionError(f"{method} {path} → {response.status_code} {response.text[:400]}")
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return response

    def wait(self, title: str, probe: Callable[[], Any], timeout: float, interval: float = 2.0) -> Any:
        """反复调用 probe，直到它返回真值；超时则失败。期间确认四个进程都还活着。"""
        deadline = time.monotonic() + timeout
        last: Any = None
        while time.monotonic() < deadline:
            self.stack.check_alive()
            last = probe()
            if last:
                return last
            time.sleep(interval)
        raise AssertionError(f"等待超时（{timeout:.0f} 秒）：{title}；最后一次结果：{last!r}")

    def wait_server(self, client: httpx.Client, path: str, name: str) -> None:
        def probe() -> bool:
            try:
                return client.get(path).status_code < 500
            except httpx.TransportError:
                return False

        self.wait(f"{name} 启动", probe, timeout=120, interval=1.0)

    def register(self) -> None:
        """注册一个商家。图形验证码的答案直接写库（唯一一处代替人的地方）。"""
        from api.core.crypto import sha256_hex
        from api.core.db import new_session
        from api.models import Captcha

        captcha = self.call("GET", "/auth/captcha")
        db = new_session()
        try:
            db.get(Captcha, captcha["id"]).answer_hash = sha256_hex("E2E1")
            db.commit()
        finally:
            db.close()
        phone = "199" + "".join(random.choice("0123456789") for _ in range(8))
        body = {
            "phone": phone,
            "password": "e2e-Pass123",
            "agree": True,
            "captcha_id": captcha["id"],
            "captcha_code": "e2e1",
            "device_id": f"e2e-{phone}",
        }
        data = self.call("POST", "/auth/register", json=body)
        self.headers = {"authorization": f"Bearer {data['token']}"}

    def run(self) -> None:
        stack = self.stack

        self.step("建库并启动控制面、定时任务、假平台站")
        stack.run(["-m", "api.db_init"], cwd=ROOT, timeout=300)
        stack.start("api", ["-m", "uvicorn", "api.main:app", "--port", str(stack.api_port), "--log-level", "warning"], cwd=ROOT)
        stack.start("fakesite", ["-m", "fakesite", "--port", str(stack.fake_port)], cwd=RUNNER_DIR)
        self.wait_server(self.http, "/health", "控制面")
        self.wait_server(self.fake, "/login", "假平台站")
        stack.start("worker", ["-m", "api.worker"], cwd=ROOT)
        stack.start("media-worker", ["-m", "api.media_worker"], cwd=ROOT)

        self.step("注册商家，确认自动得到工作区和试用订阅")
        self.register()
        workspace = self.call("GET", "/workspace")
        assert workspace["subscription"] and workspace["subscription"]["active"], workspace
        assert workspace["onboarding"] == {"runner": False, "account": False, "product": False, "campaign": False}, workspace
        # 把活跃时段放开到全天，否则夜里跑验收时调度器不会发送
        self.call("PUT", "/workspace", json={"settings": {"active_start": "00:00", "active_end": "23:59"}})

        self.step("生成配对码，执行端配对并上线")
        pair = self.call("POST", "/runners/pair-codes")
        assert pair["server_url"] == stack.api_url, pair
        stack.run(["-m", "mkrunner", "pair", "--server", stack.api_url, "--code", pair["code"], "--name", "验收执行端"],
                  cwd=RUNNER_DIR)
        stack.start("runner", ["-m", "mkrunner", "run"], cwd=RUNNER_DIR)
        runner = self.wait(
            "执行端上线",
            lambda: next((item for item in self.call("GET", "/runners") if item["online"]), None),
            timeout=90,
        )

        self.step("添加假平台账号并登录")
        platforms = {item["code"]: item for item in self.call("GET", "/platforms")}
        assert platforms["fake"]["enabled"] and "reply" in platforms["fake"]["capabilities"], platforms.get("fake")
        refused = self.http.post("/accounts", headers=self.headers,
                                 json={"platform": "fake", "runtime": "local", "runner_id": runner["id"]})
        assert refused.status_code in (400, 409) and "risk_ack" in refused.text, (
            f"没有确认风险告知时应当被拒绝，实际 {refused.status_code} {refused.text[:200]}"
        )
        account = self.call("POST", "/accounts",
                            json={"platform": "fake", "runtime": "local", "runner_id": runner["id"], "risk_ack": True})
        assert account["state"] == "new", account
        self.call("POST", f"/accounts/{account['id']}/login")
        account = self.wait(
            "账号登录成功",
            lambda: (lambda row: row if row["state"] == "active" else None)(self.call("GET", f"/accounts/{account['id']}")),
            timeout=180,
        )
        assert account["nickname"] and account["platform_uid"], account

        self.step("建产品档案和获客任务，开始并立即扫描")
        product = self.call("POST", "/products", json={
            "name": "折叠收纳箱",
            "summary": "可折叠、带滑轮的衣物收纳箱，适合换季整理。",
            "selling_points": "折叠后只有 6 厘米厚；承重 30 公斤；带滑轮可以推到床底。",
            "audience": "租房、小户型、换季要整理衣物的人。",
            "intent_signals": "问价格、问怎么买、求链接、求推荐。",
            "exclude_signals": "同行、只是路过感叹的人。",
            "tone": "真诚自然",
            "cta": "可以先看看主页置顶的尺寸对照。",
        })
        campaign = self.call("POST", "/campaigns", json={
            "name": "验收任务",
            "product_id": product["id"],
            "platforms": ["fake"],
            "keywords": ["收纳"],
            "account_ids": [account["id"]],
            "targets": ["comment"],
            "actions": ["reply"],
            "min_score": 60,
            "auto_draft": True,
            "max_items": 2,
            "max_comments": 30,
            "comment_max_age_days": 90,
        })
        self.call("POST", f"/campaigns/{campaign['id']}/start")
        self.call("POST", f"/campaigns/{campaign['id']}/scan")

        self.step("等待搜索、取评论、AI 打分，出现合格线索")
        def qualified_leads() -> list:
            page = self.call("GET", "/leads", params={"campaign_id": campaign["id"], "size": 100})
            return [item for item in page["items"] if item["status"] in ("qualified", "drafted", "queued", "contacted")]

        leads = self.wait("出现合格线索", qualified_leads, timeout=420, interval=3.0)
        total = self.call("GET", "/leads", params={"campaign_id": campaign["id"], "size": 1})["total"]
        print(f"      线索 {total} 条，其中合格 {len(leads)} 条")
        assert all(item["score"] is not None and item["score"] >= 60 for item in leads), leads[:2]

        self.step("等待 AI 起草，出现待确认的草稿")
        drafts = self.wait(
            "出现草稿",
            lambda: self.call("GET", "/actions", params={"state": "draft", "campaign_id": campaign["id"]})["items"],
            timeout=180,
            interval=3.0,
        )
        draft = next((item for item in drafts if item["check"]["ok"]), drafts[0])
        assert draft["kind"] == "reply" and draft["text"].strip(), draft
        print(f"      草稿：{draft['text'][:40]}")

        self.step("确认一条草稿，等待按节奏发出")
        outcome = self.call("POST", "/actions/batch", json={"ids": [draft["id"]], "op": "approve", "force": True})
        assert outcome["ok"] == 1, outcome

        def sent_action() -> Any:
            rows = self.call("GET", "/actions", params={"state": "sent,failed,uncertain"})["items"]
            return next((item for item in rows if item["id"] == draft["id"]), None)

        action = self.wait("草稿发出", sent_action, timeout=240, interval=3.0)
        assert action["state"] == "sent", f"发送结果不是已发送：{action['state']} {action.get('error_code')} {action.get('error')}"

        self.step("核对：假平台站确实收到了这一条，而且只收到一次；有截图；计数加一")
        outbox = self.fake.get("/__control/outbox").json()["items"]
        hits = [item for item in outbox if draft["text"] in str(item)]
        assert len(hits) == 1, f"假平台站收到 {len(hits)} 条相同内容，应当正好 1 条"
        assert action["artifact_id"], action
        shot = self.http.get(f"/artifacts/{action['artifact_id']}", headers=self.headers)
        assert shot.status_code == 200 and shot.headers["content-type"].startswith("image/jpeg"), shot.status_code
        assert shot.content[:3] == b"\xff\xd8\xff", "截图不是 JPEG"
        account = self.call("GET", f"/accounts/{account['id']}")
        assert account["used_today"]["reply"] == 1, account["used_today"]
        assert account["next_action_at"], "发出后应当有下一次可发送时间"
        overview = self.call("GET", "/overview")
        assert overview["today"]["sent"] == 1, overview["today"]
        lead = self.call("GET", f"/leads/{action['lead']['id']}")
        assert lead["status"] == "contacted", lead["status"]
        workspace = self.call("GET", "/workspace")
        assert workspace["onboarding"] == {"runner": True, "account": True, "product": True, "campaign": True}, workspace
        assert workspace["subscription"]["ai_used"] > 0, workspace["subscription"]

        self.step("核对：再等一个调度周期，同一条不会被重发")
        time.sleep(12)
        outbox = self.fake.get("/__control/outbox").json()["items"]
        hits = [item for item in outbox if draft["text"] in str(item)]
        assert len(hits) == 1, f"同一条内容被发了 {len(hits)} 次"


def main() -> int:
    parser = argparse.ArgumentParser(description="脉客星球本机全链路验收")
    parser.add_argument("--headful", action="store_true", help="执行端用有界面的浏览器")
    parser.add_argument("--keep", action="store_true", help="跑完保留临时目录和日志")
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="mk-e2e-"))
    stack = Stack(workdir, headful=args.headful)
    # 本进程也要能连同一个库（只用来写验证码答案）
    os.environ.update({key: stack.env[key] for key in ("APP_ENV", "APP_MASTER_KEY", "DATABASE_URL", "ARTIFACT_DIR")})
    sys.path.insert(0, str(ROOT))

    scenario = Scenario(stack)
    failed = False
    try:
        scenario.run()
        print(f"全链路验收通过，用时 {time.monotonic() - scenario.started:.0f} 秒")
    except (AssertionError, httpx.HTTPError, KeyError, subprocess.TimeoutExpired) as exc:
        failed = True
        print(f"\n验收失败（第 {scenario.step_no} 步）：{exc}")
        for name in stack.logs:
            tail = stack.tail(name)
            if tail:
                print(f"\n--- {name} 日志末尾 ---\n{tail}")
    finally:
        stack.stop()
        if args.keep or failed:
            print(f"\n临时目录保留在：{workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
