"""运营工作台（flow、content）用例共用的小工具。用例要带上 conftest 里的 `studio` 夹具。"""

from __future__ import annotations

import io
import json
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from api.content import consts as content_consts
from api.content.jobs import media_produce
from api.content.models import ContentItem, RenderJob
from api.core.db import utcnow
from api.flow.models import Workflow
from api.flow.workflow import create_workflow, default_definition
from api.models import Workspace

from .mk_helpers import make_logged_in_account, register_merchant

# 假访谈按固定顺序问四项：行业、卖什么、卖给谁、平台
INTERVIEW_ANSWERS = ("我们是做少儿编程培训的", "主要卖线下小班课", "卖给 6 到 12 岁孩子的家长", "想做小红书")


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    """把流式返回拆成（事件名，数据）的列表。"""
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        name, data = "", None
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if name:
            events.append((name, data if data is not None else {}))
    return events


def names(events: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [name for name, _ in events]


def last(events: list[tuple[str, dict[str, Any]]], name: str) -> dict[str, Any]:
    found = [data for event, data in events if event == name]
    assert found, f"流里没有 {name} 事件：{names(events)}"
    return found[-1]


def say(client, headers: dict[str, str], text: str, path: str = "/api/v1/assistant/messages") -> list[tuple[str, dict[str, Any]]]:
    response = client.post(path, headers=headers, json={"text": text})
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def interview(client, headers: dict[str, str], path: str = "/api/v1/assistant/messages") -> list[tuple[str, dict[str, Any]]]:
    """把四个问题答完，返回最后一轮的事件。"""
    events: list[tuple[str, dict[str, Any]]] = []
    for answer in INTERVIEW_ANSWERS:
        events = say(client, headers, answer, path)
    return events


def build_team(client, headers: dict[str, str]) -> list[tuple[str, dict[str, Any]]]:
    """访谈 → 出定位卡 → 搭建团队，返回搭建那个流的事件。"""
    assert client.get("/api/v1/assistant", headers=headers).status_code == 200
    interview(client, headers)
    response = client.post("/api/v1/assistant/start", headers=headers)
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def workspace_of(db, user: dict[str, Any]) -> Workspace:
    return db.scalar(select(Workspace).where(Workspace.owner_id == user["user"]["id"]))


def make_workflow(db, user: dict[str, Any], **stages: dict[str, Any]) -> Workflow:
    """不走访谈，直接给工作区建一条默认工作流；`stages` 里按阶段名覆盖配置。"""
    definition = default_definition()
    for stage in definition["stages"]:
        stage.update(stages.get(stage["type"], {}))
    workflow = create_workflow(db, workspace_of(db, user), definition)
    db.commit()
    return workflow


def full_day(client, headers: dict[str, str]) -> None:
    """把活跃时段放开到全天，用例不受跑的钟点影响。"""
    response = client.put("/api/v1/workspace", headers=headers, json={"settings": {"active_start": "00:00", "active_end": "23:59"}})
    assert response.status_code == 200, response.text


def merchant(client, db, phone: str, *, workflow: bool = True) -> dict[str, Any]:
    """注册一个有订阅的商家，活跃时段放开；默认带一条工作流。"""
    user = register_merchant(client, db, phone)
    full_day(client, user["h"])
    if workflow:
        make_workflow(db, user)
    return user


def merchant_with_account(client, db, phone: str) -> tuple[dict[str, Any], Any, dict[str, Any]]:
    user = merchant(client, db, phone)
    runner, account = make_logged_in_account(client, db, user)
    return user, runner, account


def run_media(db, rounds: int = 12) -> None:
    """把排着的媒体任务跑完（等同于媒体进程转了几圈）。"""
    for _ in range(rounds):
        db.expire_all()
        waiting = db.scalar(select(RenderJob.id).where(RenderJob.status.in_((content_consts.RENDER_QUEUED, content_consts.RENDER_RUNNING))).limit(1))
        if waiting is None:
            return
        media_produce(db, now=utcnow() + timedelta(minutes=5))
    db.expire_all()


def make_content(client, db, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    """新建一条内容并做完，返回做好之后的详情。"""
    payload = {"format": "image_text", "topic": "小班课怎么选不踩坑", **body}
    created = client.post("/api/v1/contents", headers=headers, json=payload)
    assert created.status_code == 200, created.text
    run_media(db)
    detail = client.get(f"/api/v1/contents/{created.json()['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    return detail.json()


def content_row(db, content_id: int) -> ContentItem:
    db.expire_all()
    return db.get(ContentItem, content_id)


def image_bytes(color: tuple[int, int, int] = (200, 80, 60), size: tuple[int, int] = (320, 240), fmt: str = "PNG") -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def upload(client, headers: dict[str, str], name: str = "店面.png", data: bytes | None = None, mime: str = "image/png", path: str = "/api/v1/assets"):
    return client.post(path, headers=headers, files={"file": (name, data if data is not None else image_bytes(), mime)})
