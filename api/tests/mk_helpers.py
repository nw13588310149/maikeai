from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from api.core.db import utcnow
from api.models import Plan, Workspace
from api.workspaces.service import apply_plan
from api.mk import consts
from api.mk.models import PlatformAccount

from .helpers import register


class FakeRunner:
    """测试用执行端，走真实 HTTP 协议。"""

    def __init__(self, client, headers: dict[str, str], name: str = "测试执行端"):
        self.client = client
        self.headers = headers
        self.name = name
        self.runner_id: int | None = None
        self.token: str | None = None
        self.h: dict[str, str] = {}

    def pair(self) -> dict[str, Any]:
        r = self.client.post("/api/v1/runners/pair-codes", headers=self.headers)
        assert r.status_code == 200, r.text
        code = r.json()["code"]
        p = self.client.post(
            "/api/v1/runner/pair",
            json={"code": code, "name": self.name, "os": "test", "version": "1.0", "hostname": "fake"},
        )
        assert p.status_code == 200, p.text
        data = p.json()
        self.runner_id = data["runner_id"]
        self.token = data["token"]
        self.h = {"authorization": f"Bearer {self.token}"}
        return data

    def heartbeat(self, running: list[int] | None = None) -> dict[str, Any]:
        r = self.client.post(
            "/api/v1/runner/heartbeat",
            headers=self.h,
            json={"version": "1.0", "os": "test", "running": running or [], "open_accounts": []},
        )
        assert r.status_code == 200, r.text
        return r.json()

    def lease(self, max_jobs: int = 5, wait: int = 0, busy_accounts: list[int] | None = None) -> list[dict[str, Any]]:
        r = self.client.post(
            "/api/v1/runner/jobs/lease",
            headers=self.h,
            json={"max": max_jobs, "wait": wait, "busy_accounts": busy_accounts or []},
        )
        assert r.status_code == 200, r.text
        return r.json()["jobs"]

    def report(self, job: dict[str, Any], status: str = "done", result: dict[str, Any] | None = None,
               error_code: str | None = None, error: str | None = None):
        body = {
            "lease_token": job["lease_token"],
            "status": status,
            "result": result or {},
            "error_code": error_code,
            "error": error,
            "artifact_ids": [],
            "duration_ms": 10,
        }
        return self.client.post(f"/api/v1/runner/jobs/{job['id']}/result", headers=self.h, json=body)

    def upload_jpeg(self, job: dict[str, Any], data: bytes = b"\xff\xd8\xff\xd9"):
        return self.client.post(
            "/api/v1/runner/artifacts",
            headers=self.h,
            data={"job_id": str(job["id"]), "lease_token": job["lease_token"], "kind": "screenshot"},
            files={"file": ("shot.jpg", data, "image/jpeg")},
        )


def register_merchant(client, db, phone: str = "13990000001") -> dict[str, Any]:
    user = register(client, phone=phone)
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == user["user"]["id"]))
    plan = db.scalar(select(Plan).where(Plan.code == "starter_30"))
    sub = apply_plan(db, workspace, plan, 30)
    sub.expire_at = utcnow() + timedelta(days=30)
    # 活跃时段放开到全天：下发任务要看活跃时段，用例不能因为跑的钟点不同而结果不同
    workspace.settings = {**(workspace.settings or {}), "active_start": "00:00", "active_end": "23:59"}
    db.commit()
    return user


def make_logged_in_account(client, db, user: dict[str, Any], platform: str = "fake") -> tuple[FakeRunner, dict[str, Any]]:
    runner = FakeRunner(client, user["h"])
    runner.pair()
    runner.heartbeat()
    r = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": platform, "runtime": "local", "runner_id": runner.runner_id, "label": "账号", "risk_ack": True},
    )
    assert r.status_code == 200, r.text
    account = r.json()
    login = client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    assert login.status_code == 200, login.text
    job = runner.lease()[0]
    result = {"profile": {"platform_uid": f"{platform}-uid-{account['id']}", "nickname": "假账号", "avatar_url": ""}}
    done = runner.report(job, result=result)
    assert done.status_code == 200, done.text
    db.expire_all()
    row = db.get(PlatformAccount, account["id"])
    assert row.state == consts.ACCOUNT_ACTIVE
    return runner, account
