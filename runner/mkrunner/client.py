"""执行端协议客户端，字段名按契约第 6 节、第 28.3 节、第 28.5 节。"""

from __future__ import annotations

import base64
import hashlib
import logging
import ssl
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

log = logging.getLogger("mkrunner.client")

# 下载素材：连接 30 秒；两块数据之间最多等 60 秒。整体时限由任务租约管。
DOWNLOAD_TIMEOUT = httpx.Timeout(30.0, read=60.0)
DOWNLOAD_CHUNK = 256 * 1024


class NetworkError(Exception):
    """连接失败、超时或服务端 5xx。调用方退避重试。"""


class AuthRevoked(Exception):
    """401，token 被吊销。"""


class LeaseLost(Exception):
    """409 lease_lost，结果必须丢弃。"""


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message or code or f"HTTP {status}")
        self.status = status
        self.code = code
        self.message = message


def _error_bits(response: httpx.Response) -> tuple[str, str]:
    try:
        body = response.json()
    except Exception:
        return "", response.text[:200]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("code") or ""), str(err.get("message") or "")
    return "", ""


def _raise_for_error(response: httpx.Response) -> None:
    """把出错的状态码转成约定的异常。调用前响应体必须已经读完。"""
    if response.status_code == 401:
        raise AuthRevoked("登录凭证已失效，请重新配对")
    if response.status_code == 409:
        code, message = _error_bits(response)
        if code == "lease_lost":
            raise LeaseLost(message or "租约已失效")
        raise ApiError(409, code, message)
    if response.status_code >= 500:
        raise NetworkError(f"服务器错误 {response.status_code}")
    if response.status_code >= 400:
        code, message = _error_bits(response)
        raise ApiError(response.status_code, code, message or response.text[:200])


_ssl_context: ssl.SSLContext | None = None


def shared_ssl_context() -> ssl.SSLContext:
    """校验服务器证书用的上下文，整个进程只建一次。

    建一次要把整份根证书装载一遍，有的电脑上要好几秒；内容和每个客户端自己建的那份完全一样，照常校验证书。
    """
    global _ssl_context
    if _ssl_context is None:
        _ssl_context = httpx.create_ssl_context()
    return _ssl_context


class RunnerClient:
    def __init__(self, server: str, token: str | None = None):
        self.server = server.rstrip("/")
        self.token = token or ""
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=40.0), verify=shared_ssl_context())

    async def aclose(self) -> None:
        await self.http.aclose()

    def _headers(self) -> dict[str, str]:
        if not self.token:
            return {}
        return {"Authorization": f"Bearer {self.token}"}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict | None = None,
        params: dict | None = None,
        data: dict | None = None,
        files: dict | None = None,
        timeout: float = 30,
        auth: bool = True,
    ) -> Any:
        url = self.server + path
        headers = self._headers() if auth else {}
        try:
            response = await self.http.request(
                method,
                url,
                json=json_body,
                params=params,
                data=data,
                files=files,
                headers=headers,
                timeout=timeout,
            )
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            raise NetworkError(str(exc)) from exc
        _raise_for_error(response)
        if not response.content:
            return {}
        return response.json()

    async def pair(self, *, code: str, name: str, os_name: str, version: str, hostname: str) -> dict:
        return await self._request(
            "POST",
            "/api/v1/runner/pair",
            json_body={
                "code": code,
                "name": name,
                "os": os_name,
                "version": version,
                "hostname": hostname,
            },
            auth=False,
            timeout=20,
        )

    async def heartbeat(self, *, version: str, os_name: str, running: list, open_accounts: list) -> dict:
        return await self._request(
            "POST",
            "/api/v1/runner/heartbeat",
            json_body={
                "version": version,
                "os": os_name,
                "running": list(running),
                "open_accounts": list(open_accounts),
            },
            timeout=20,
        )

    async def lease(self, *, max_jobs: int, wait: int, busy_accounts: list) -> dict:
        wait = max(0, min(int(wait), 25))
        return await self._request(
            "POST",
            "/api/v1/runner/jobs/lease",
            json_body={
                "max": max_jobs,
                "wait": wait,
                "busy_accounts": list(busy_accounts),
            },
            timeout=wait + 15,
        )

    async def report(self, job_id: int | str, body: dict) -> dict:
        return await self._request(
            "POST",
            f"/api/v1/runner/jobs/{job_id}/result",
            json_body=body,
            timeout=30,
        )

    async def progress(
        self,
        job_id: int | str,
        lease_token: str,
        stage: str,
        qr_png: bytes | None = None,
        surface: str | None = None,
        reason: str | None = None,
        wait_s: int | None = None,
    ) -> bool:
        """任务进度上报：登录的二维码进度（契约第 28.3 节），写任务的「在等验证」。返回控制面有没有收下。

        请求体 {lease_token, stage, qr_png_base64?, surface?, reason?}；二维码图只在这次请求里，不写文件、不进日志。
        控制面还没有这个接口（404 / 405）时返回 False，调用方照常往下走。
        """
        body: dict = {"lease_token": lease_token, "stage": stage}
        if qr_png:
            body["qr_png_base64"] = base64.b64encode(qr_png).decode("ascii")
        if surface:
            body["surface"] = surface
        if reason:
            body["reason"] = str(reason)[:200]
        if wait_s:
            # 等人验证最多等多少秒（MK_VERIFY_WAIT）：网页的倒计时按它算，不用猜默认值
            body["wait_s"] = int(wait_s)
        try:
            await self._request(
                "POST",
                f"/api/v1/runner/jobs/{job_id}/progress",
                json_body=body,
                timeout=10,
            )
        except ApiError as exc:
            if exc.status in (404, 405):
                return False
            raise
        return True

    async def judge(self, job_id: int | str, lease_token: str, items: list[dict]) -> list[dict]:
        """浏览任务里把一屏内容交给控制面判断（契约第 28.5 节），返回动作清单。

        请求体 {lease_token, items: [{ref, title, author, summary, kind}]}，返回 {actions: [{ref, action, text?, reason}]}。
        控制面还没有这个接口（404 / 405）时返回空清单：只看不动。
        """
        try:
            data = await self._request(
                "POST",
                f"/api/v1/runner/jobs/{job_id}/judge",
                json_body={"lease_token": lease_token, "items": list(items)},
                timeout=60,
            )
        except ApiError as exc:
            if exc.status in (404, 405):
                return []
            raise
        actions = data.get("actions") if isinstance(data, dict) else None
        if not isinstance(actions, list):
            return []
        return [entry for entry in actions if isinstance(entry, dict)]

    async def upload_artifact(self, job_id: int | str, lease_token: str, path: Path) -> dict:
        data = path.read_bytes()
        if len(data) > 2 * 1024 * 1024:
            raise ApiError(400, "too_large", "截图超过 2MB")
        files = {"file": (path.name, data, "image/jpeg")}
        form = {
            "job_id": str(job_id),
            "lease_token": lease_token,
            "kind": "screenshot",
        }
        return await self._request(
            "POST",
            "/api/v1/runner/artifacts",
            data=form,
            files=files,
            timeout=40,
        )

    async def live(self, *, events: list[dict], accounts: list[dict]) -> dict:
        """实时查看（契约第 30.3 节）：报几句「现在在干什么」，拿回商家正在看哪些账号、要显示哪些账号的窗口。"""
        return await self._request(
            "POST",
            "/api/v1/runner/live",
            json_body={"events": list(events), "accounts": list(accounts)},
            timeout=15,
        )

    async def live_frame(self, account_id: int | str, jpeg: bytes) -> dict:
        """实时查看的一张页面画面（压缩过的 JPEG）。只在商家正在看这个账号时才传。"""
        return await self._request(
            "POST",
            "/api/v1/runner/live/frame",
            data={"account_id": str(account_id)},
            files={"file": ("frame.jpg", jpeg, "image/jpeg")},
            timeout=15,
        )

    async def selectors(self, platform: str, have: int) -> dict:
        return await self._request(
            "GET",
            f"/api/v1/runner/selectors/{platform}",
            params={"have": int(have)},
            timeout=20,
        )

    async def resolve_element(self, *, platform: str, key: str, url: str, text: str, html: str, screenshot: bytes | None = None) -> dict:
        body = {
            "platform": platform,
            "key": key,
            "url": url,
            "text": text[:16000],
            "html": html[:60000],
        }
        if screenshot:
            body["screenshot_base64"] = base64.b64encode(screenshot).decode("ascii")
        return await self._request(
            "POST",
            "/api/v1/runner/resolve-element",
            json_body=body,
            timeout=45,
        )

    async def download_asset(
        self,
        asset_id: int | str,
        job_id: int | str,
        lease_token: str,
        dest: Path,
        *,
        limit: int | None = None,
    ) -> tuple[int, str]:
        """取素材（契约第 18 节）：流式下载到 dest，返回（收到的字节数，sha256）。

        边收边写边算摘要，不把文件整个读进内存（视频可能有几百 MB）。
        收到的字节数超过 limit 就立刻停下，调用方会按校验不过处理，不会把磁盘写满。
        只负责写 dest；写了一半的文件由调用方清理。
        """
        url = f"{self.server}/api/v1/runner/assets/{quote(str(asset_id), safe='')}"
        headers = self._headers()
        # 素材本身已经是压缩格式，要求原样返回，Content-Length 和收到的字节数才对得上。
        headers["Accept-Encoding"] = "identity"
        digest = hashlib.sha256()
        size = 0
        try:
            async with self.http.stream(
                "GET",
                url,
                params={"job_id": str(job_id), "lease_token": lease_token},
                headers=headers,
                timeout=DOWNLOAD_TIMEOUT,
                follow_redirects=True,
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    _raise_for_error(response)
                    raise ApiError(response.status_code, "bad_status", "取素材接口没有返回文件内容")
                with dest.open("wb") as handle:
                    async for chunk in response.aiter_bytes(DOWNLOAD_CHUNK):
                        size += len(chunk)
                        if limit is not None and size > limit:
                            break
                        digest.update(chunk)
                        handle.write(chunk)
        except httpx.HTTPError as exc:
            # 连接失败、超时、传到一半断开、重定向过多，都按网络错误处理。
            raise NetworkError(str(exc) or exc.__class__.__name__) from exc
        return size, digest.hexdigest()
