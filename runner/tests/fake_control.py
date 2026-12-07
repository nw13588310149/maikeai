"""测试用的最小控制面，只实现契约第 6 节、第 18 节、第 28.3 节、第 28.5 节里执行端会调用的接口。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import threading
import time

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse

# 取素材接口的几种表现，测试按需要选。
ASSET_MODES = ("ok", "corrupt", "corrupt_once", "truncated", "missing", "error", "slow")
# 进度上报接口认的阶段；done、failed 由控制面按任务结果自己记，执行端不报。
STAGES = ("opening", "qr", "scanned")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
QR_MAX_BYTES = 512 * 1024


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _flip(content: bytes) -> bytes:
    """长度不变、内容不同：大小对得上，sha256 对不上。"""
    if not content:
        return b"x"
    return bytes([content[0] ^ 0xFF]) + content[1:]


def payload_asset_ids(payload: dict | None) -> set[str]:
    """任务载荷里引用的全部素材编号。取素材接口只放行这些。"""
    post = (payload or {}).get("post")
    if not isinstance(post, dict):
        return set()
    refs = list(post.get("images") or [])
    refs.append(post.get("video"))
    refs.append(post.get("cover"))
    found = set()
    for ref in refs:
        if isinstance(ref, dict) and ref.get("asset_id") is not None:
            found.add(str(ref["asset_id"]))
    return found


class Control:
    def __init__(self):
        self.lock = threading.Lock()
        self.token = "test-token"
        self.runner_id = 7
        self.workspace = "测试空间"
        self.jobs: list[dict] = []
        self.next_id = 1
        self.results: dict = {}
        self.attempts: list[dict] = []
        self.artifacts: dict = {}
        self.next_artifact = 1
        self.heartbeats: list[dict] = []
        self.pairs: list[dict] = []
        self.cancel_ids: set[int] = set()
        self.lost: set[str] = set()
        self.selectors: dict = {}
        self.min_version = ""
        self.revoked = False
        self.leased_at: dict = {}
        self.finished_at: dict = {}
        self.leased: dict = {}
        self.assets: dict[str, dict] = {}
        self.asset_hits: list[dict] = []
        self.next_asset = 1
        # 进度上报和 judge 两个接口可以关掉（返回 404），用来测「控制面还没有这两个接口」。
        self.progress_enabled = True
        self.judge_enabled = True
        self.progress: list[dict] = []
        self.judge_calls: list[dict] = []
        # judge 的回答：callable(items) -> actions。不设就回空清单。
        self.judge_reply = None
        # 实时查看（契约第 30.3 节）：关掉就返回 404，用来测老控制面。watch / show 是回给执行端的两份账号清单。
        self.live_enabled = True
        self.live_calls: list[dict] = []
        self.live_frames: list[dict] = []
        self.watch: set = set()
        self.show: set = set()
        self.mute: set = set()

    def live_events(self, account_id=None) -> list[dict]:
        with self.lock:
            rows = [dict(event) for call in self.live_calls for event in call["events"]]
        return [row for row in rows if account_id is None or str(row.get("account_id")) == str(account_id)]

    def progress_of(self, job_id) -> list[dict]:
        with self.lock:
            return [dict(item) for item in self.progress if item["job_id"] == job_id]

    def judge_calls_of(self, job_id) -> list[dict]:
        with self.lock:
            return [dict(item) for item in self.judge_calls if item["job_id"] == job_id]

    def reset(self) -> None:
        with self.lock:
            self.jobs.clear()
            self.results.clear()
            self.attempts.clear()
            self.artifacts.clear()
            self.heartbeats.clear()
            self.pairs.clear()
            self.cancel_ids.clear()
            self.lost.clear()
            self.selectors.clear()
            self.min_version = ""
            self.revoked = False
            self.leased_at.clear()
            self.finished_at.clear()
            self.leased.clear()
            self.assets.clear()
            self.asset_hits.clear()
            self.progress_enabled = True
            self.judge_enabled = True
            self.progress.clear()
            self.judge_calls.clear()
            self.judge_reply = None
            self.live_enabled = True
            self.live_calls.clear()
            self.live_frames.clear()
            self.watch.clear()
            self.show.clear()
            self.mute.clear()

    def add_asset(
        self,
        content: bytes,
        *,
        name: str,
        mime: str,
        mode: str = "ok",
        chunk_delay: float = 0.2,
    ) -> dict:
        """登记一个素材，返回任务载荷里用的 FileRef。mode 决定取素材接口怎么回。

        ok 正确内容；corrupt 一直返回错误内容；corrupt_once 第一次错、之后对；truncated 少一截；
        missing 返回 404；error 返回 500；slow 内容正确但一小块一小块地慢慢给。
        """
        if mode not in ASSET_MODES:
            raise ValueError(f"不认识的素材模式 {mode}")
        with self.lock:
            asset_id = self.next_asset
            self.next_asset += 1
            self.assets[str(asset_id)] = {
                "content": bytes(content),
                "mime": mime,
                "mode": mode,
                "chunk_delay": float(chunk_delay),
                "served": 0,
            }
        return {
            "asset_id": asset_id,
            "name": name,
            "mime": mime,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }

    def set_asset_mode(self, asset_id, mode: str) -> None:
        if mode not in ASSET_MODES:
            raise ValueError(f"不认识的素材模式 {mode}")
        with self.lock:
            self.assets[str(asset_id)]["mode"] = mode
            self.assets[str(asset_id)]["served"] = 0

    def asset_requests(self, asset_id=None) -> int:
        """取素材接口被调了多少次（通过鉴权的）。不传编号就数全部。"""
        with self.lock:
            if asset_id is None:
                return len(self.asset_hits)
            return len([hit for hit in self.asset_hits if hit["asset_id"] == str(asset_id)])

    def enqueue(
        self,
        *,
        kind: str,
        account_id,
        platform: str = "fake",
        payload: dict | None = None,
        lease_seconds: int = 90,
        account: dict | None = None,
        lost: bool = False,
    ) -> int:
        with self.lock:
            job_id = self.next_id
            self.next_id += 1
            if account is None:
                account = {
                    "id": account_id,
                    "platform": platform,
                    "runtime": "local",
                    "proxy": None,
                    "storage_state": None,
                }
            job = {
                "id": job_id,
                "kind": kind,
                "account_id": account_id,
                "platform": platform,
                "payload": payload or {},
                "lease_token": f"lease-{job_id}",
                "lease_seconds": lease_seconds,
                "account": account,
            }
            self.jobs.append(job)
            if lost:
                self.lost.add(str(job_id))
            return job_id

    def take(self, max_jobs: int, busy) -> list:
        with self.lock:
            if max_jobs <= 0:
                return []
            chosen = []
            remain = []
            seen = {str(item) for item in busy}
            for job in self.jobs:
                account = str(job.get("account_id"))
                if len(chosen) < max_jobs and account not in seen:
                    chosen.append(job)
                    seen.add(account)
                    self.leased_at[job["id"]] = time.time()
                    self.leased[str(job["id"])] = job
                else:
                    remain.append(job)
            self.jobs = remain
            return chosen

    def authorized(self, request: Request) -> bool:
        header = request.headers.get("authorization") or ""
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        with self.lock:
            if self.revoked:
                return False
            return token == self.token

    def set_selector(self, platform: str, version: int, config: dict) -> None:
        with self.lock:
            self.selectors[platform] = {"version": int(version), "config": config}

    def add_cancel(self, job_id: int) -> None:
        with self.lock:
            self.cancel_ids.add(int(job_id))


def _unauthorized() -> JSONResponse:
    body = {"error": {"code": "unauthorized", "message": "凭证已失效"}}
    return JSONResponse(body, status_code=401)


def _lease_lost() -> JSONResponse:
    body = {"error": {"code": "lease_lost", "message": "租约已失效"}}
    return JSONResponse(body, status_code=409)


def _not_found() -> JSONResponse:
    """和没有注册这条路由时框架自己的回答一样。"""
    return JSONResponse({"detail": "Not Found"}, status_code=404)


def _bad_params(message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": "bad_params", "message": message}}, status_code=400)


def _conflict(message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": "conflict", "message": message}}, status_code=409)


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        body = {}
    return body if isinstance(body, dict) else {}


def build_app(control: Control) -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/api/v1/runner/pair")
    async def pair(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        with control.lock:
            control.pairs.append(dict(body))
        code = str(body.get("code") or "")
        if len(code) != 8:
            return JSONResponse(
                {"error": {"code": "pair_code_invalid", "message": "配对码无效"}},
                status_code=400,
            )
        return {
            "runner_id": control.runner_id,
            "token": control.token,
            "workspace_name": control.workspace,
        }

    @app.post("/api/v1/runner/heartbeat")
    async def heartbeat(request: Request):
        if not control.authorized(request):
            return _unauthorized()
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        with control.lock:
            control.heartbeats.append(
                {
                    "at": time.time(),
                    "running": list(body.get("running") or []),
                    "open_accounts": list(body.get("open_accounts") or []),
                }
            )
            selectors = {name: int(item["version"]) for name, item in control.selectors.items()}
            cancel = list(control.cancel_ids)
            minimum = control.min_version
        return {
            "ok": True,
            "server_time": _now(),
            "min_version": minimum,
            "latest_version": "0.1.0",
            "download_url": "",
            "selectors": selectors,
            "cancel": cancel,
        }

    @app.post("/api/v1/runner/jobs/lease")
    async def lease(request: Request):
        if not control.authorized(request):
            return _unauthorized()
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        max_jobs = int(body.get("max") or 0)
        wait = max(0, min(25, int(body.get("wait") or 0)))
        busy = body.get("busy_accounts") or []
        deadline = time.monotonic() + wait
        while True:
            # 执行端已经断开（退出或取消了这次长轮询）就不再发任务，
            # 否则后面入队的任务会被发给一个收不到的连接，再也没人执行。
            if await request.is_disconnected():
                return {"jobs": []}
            jobs = control.take(max_jobs, busy)
            if jobs or time.monotonic() >= deadline:
                return {"jobs": jobs}
            await _asleep(0.05)

    @app.post("/api/v1/runner/jobs/{job_id}/result")
    async def result(job_id: int, request: Request):
        if not control.authorized(request):
            return _unauthorized()
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        stored = json.loads(json.dumps(body))
        with control.lock:
            control.attempts.append(
                {
                    "id": job_id,
                    "at": time.time(),
                    "status": stored.get("status"),
                    "error_code": stored.get("error_code"),
                }
            )
            if str(job_id) in control.lost or stored.get("lease_token") != f"lease-{job_id}":
                return _lease_lost()
            if job_id not in control.results:
                control.results[job_id] = stored
                control.finished_at[job_id] = time.time()
        return {"ok": True}

    @app.post("/api/v1/runner/jobs/{job_id}/progress")
    async def progress(job_id: int, request: Request):
        """登录进度上报（契约第 28.3 节）：{lease_token, stage, qr_png_base64?, surface?}。图只记摘要，不存内容。"""
        if not control.authorized(request):
            return _unauthorized()
        if not control.progress_enabled:
            return _not_found()
        body = await _json_body(request)
        stage = str(body.get("stage") or "")
        surface = body.get("surface")
        raw = body.get("qr_png_base64")
        image = None
        if raw is not None:
            try:
                image = base64.b64decode(str(raw), validate=True)
            except ValueError:
                return _bad_params("qr_png_base64 不是合法的 base64")
            if not image.startswith(PNG_MAGIC) or len(image) > QR_MAX_BYTES:
                return _bad_params("二维码必须是 PNG，不超过 512 KB")
        if stage not in STAGES or surface not in (None, "creator", "web"):
            return _bad_params("stage 或 surface 不认识")
        with control.lock:
            job = control.leased.get(str(job_id))
            if job is None or str(job_id) in control.lost or body.get("lease_token") != f"lease-{job_id}":
                return _lease_lost()
            if job.get("kind") != "login" or job_id in control.results:
                return _conflict("任务不是登录任务或已经结束")
            control.progress.append(
                {
                    "job_id": job_id,
                    "at": time.time(),
                    "stage": stage,
                    "surface": surface,
                    "has_qr": image is not None,
                    "qr_sha256": hashlib.sha256(image).hexdigest() if image else None,
                    "qr_size": len(image) if image else 0,
                    "keys": sorted(body),
                }
            )
        return {"ok": True}

    @app.post("/api/v1/runner/jobs/{job_id}/judge")
    async def judge(job_id: int, request: Request):
        """浏览中的判断（契约第 28.5 节）：{lease_token, items} → {actions}。一次最多 12 条，一次浏览最多 6 次。"""
        if not control.authorized(request):
            return _unauthorized()
        if not control.judge_enabled:
            return _not_found()
        body = await _json_body(request)
        items = body.get("items")
        if not isinstance(items, list) or not items or len(items) > 12:
            return _bad_params("items 应该是 1 到 12 条")
        for item in items:
            if not isinstance(item, dict) or set(item) - {"url"} != {"ref", "title", "author", "summary", "kind"}:
                return _bad_params("items 里每条应该是 {ref, title, author, summary, kind, url?}")
            if not isinstance(item.get("url", ""), str):
                return _bad_params("url 应该是字符串")
            if item["kind"] not in ("post", "video"):
                return _bad_params("kind 只能是 post 或 video")
        with control.lock:
            job = control.leased.get(str(job_id))
            if job is None or str(job_id) in control.lost or body.get("lease_token") != f"lease-{job_id}":
                return _lease_lost()
            if job.get("kind") != "browse" or job_id in control.results:
                return _conflict("任务不是浏览任务或已经结束")
            made = len([call for call in control.judge_calls if call["job_id"] == job_id])
            if made >= 6:
                return _conflict("这次浏览的判断次数已经用完")
            control.judge_calls.append({"job_id": job_id, "at": time.time(), "items": json.loads(json.dumps(items))})
            reply = control.judge_reply
        actions = reply(items) if reply is not None else []
        return {"actions": actions}

    @app.post("/api/v1/runner/artifacts")
    async def artifacts(
        request: Request,
        job_id: str = Form(...),
        lease_token: str = Form(...),
        kind: str = Form(...),
        file: UploadFile = File(...),
    ):
        if not control.authorized(request):
            return _unauthorized()
        data = await file.read()
        if len(data) > 2 * 1024 * 1024:
            return JSONResponse(
                {"error": {"code": "too_large", "message": "超过 2MB"}},
                status_code=400,
            )
        with control.lock:
            if str(job_id) in control.lost or lease_token != f"lease-{job_id}":
                return _lease_lost()
            art = control.next_artifact
            control.next_artifact += 1
            control.artifacts[art] = {
                "job_id": int(job_id),
                "kind": kind,
                "size": len(data),
                "magic": data[:3],
            }
        return {"artifact_id": art}

    @app.post("/api/v1/runner/live")
    async def live(request: Request):
        """实时查看（契约第 30.3 节）：{events, accounts} → {watch, show, mute}。"""
        if not control.authorized(request):
            return _unauthorized()
        if not control.live_enabled:
            return _not_found()
        body = await _json_body(request)
        events = body.get("events")
        accounts = body.get("accounts")
        if not isinstance(events, list) or not isinstance(accounts, list) or len(events) > 100:
            return _bad_params("events、accounts 应该是数组，events 一次最多 100 条")
        for event in events:
            if not isinstance(event, dict) or set(event) != {"account_id", "job_id", "kind", "level", "text", "at"}:
                return _bad_params("events 里每条应该是 {account_id, job_id, kind, level, text, at}")
            if event["level"] not in ("info", "warn", "error") or not isinstance(event["text"], str) or len(event["text"]) > 200:
                return _bad_params("level 或 text 不对")
        for row in accounts:
            if not isinstance(row, dict) or set(row) != {"id", "open", "job_id", "kind"}:
                return _bad_params("accounts 里每条应该是 {id, open, job_id, kind}")
        with control.lock:
            control.live_calls.append({"at": time.time(), "events": json.loads(json.dumps(events)), "accounts": json.loads(json.dumps(accounts))})
            return {
                "watch": sorted(control.watch, key=str),
                "show": sorted(control.show, key=str),
                "mute": sorted(control.mute, key=str),
            }

    @app.post("/api/v1/runner/live/frame")
    async def live_frame(request: Request, account_id: str = Form(...), file: UploadFile = File(...)):
        if not control.authorized(request):
            return _unauthorized()
        if not control.live_enabled:
            return _not_found()
        data = await file.read()
        with control.lock:
            watched = account_id in {str(item) for item in control.watch}
            control.live_frames.append({"at": time.time(), "account_id": account_id, "size": len(data), "magic": data[:3], "watched": watched})
        return {"ok": watched and data.startswith(b"\xff\xd8") and len(data) <= 400 * 1024}

    @app.get("/api/v1/runner/selectors/{platform}")
    def selectors(platform: str, request: Request, have: int = 0):
        if not control.authorized(request):
            return _unauthorized()
        with control.lock:
            item = control.selectors.get(platform)
        if not item or int(item["version"]) == int(have):
            return {"version": int(have), "config": None}
        return {"version": int(item["version"]), "config": item["config"]}

    @app.get("/api/v1/runner/assets/{asset_id}")
    async def asset(asset_id: str, request: Request, job_id: str = "", lease_token: str = ""):
        """取素材（契约第 18 节）：任务必须正被租着，而且只能取这个任务载荷里引用的素材。"""
        if not control.authorized(request):
            return _unauthorized()
        with control.lock:
            control.asset_hits.append(
                {
                    "asset_id": asset_id,
                    "job_id": job_id,
                    "lease_token": lease_token,
                    "accept_encoding": request.headers.get("accept-encoding") or "",
                    "at": time.time(),
                }
            )
            job = control.leased.get(str(job_id))
            lost = job is None or str(job_id) in control.lost or lease_token != f"lease-{job_id}"
            allowed = job is not None and asset_id in payload_asset_ids(job.get("payload"))
            item = control.assets.get(asset_id)
            mode = item["mode"] if item else "missing"
            if item is not None:
                item["served"] += 1
                served = item["served"]
            else:
                served = 0
        if lost:
            return _lease_lost()
        if not allowed:
            return JSONResponse(
                {"error": {"code": "forbidden", "message": "这个任务没有引用该素材"}},
                status_code=403,
            )
        if item is None or mode == "missing":
            return JSONResponse(
                {"error": {"code": "not_found", "message": "素材不存在"}},
                status_code=404,
            )
        if mode == "error":
            return JSONResponse(
                {"error": {"code": "internal", "message": "服务器内部错误"}},
                status_code=500,
            )
        content = item["content"]
        if mode == "corrupt" or (mode == "corrupt_once" and served == 1):
            content = _flip(content)
        if mode == "truncated":
            content = content[: max(0, len(content) - 7)]
        if mode == "slow":
            return StreamingResponse(
                _trickle(content, item["chunk_delay"]),
                media_type=item["mime"] or "application/octet-stream",
                headers={"Content-Length": str(len(content))},
            )
        return Response(content, media_type=item["mime"] or "application/octet-stream")

    return app


async def _trickle(content: bytes, delay: float):
    """一小块一小块地给，中间停一下。用来测下载期间的取消和时限。"""
    step = max(1, len(content) // 200)
    for start in range(0, len(content), step):
        yield content[start : start + step]
        await asyncio.sleep(delay)


async def _asleep(seconds: float) -> None:
    await asyncio.sleep(seconds)
