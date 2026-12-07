"""本机演示用：在已启动的控制面上建一个演示商家，并把本机执行端配对上。

用法（在 marketing/ 下，控制面已经在 8100 端口运行，环境变量与控制面相同）::

    python tools/demo_seed.py

商家账号已存在时直接登录。图形验证码的答案直接写库（只用于本机演示）。
DEMO_PHONE / DEMO_PASSWORD / MK_SERVER 可覆盖默认值。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SERVER = os.environ.get("MK_SERVER", "http://127.0.0.1:8100").rstrip("/")
API = SERVER + "/api/v1"
PHONE = os.environ.get("DEMO_PHONE", "13900000001")
PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo12345")


def solve_captcha(client: httpx.Client) -> dict[str, str]:
    from api.core.crypto import sha256_hex
    from api.core.db import new_session
    from api.models import Captcha

    captcha = client.get("/auth/captcha").json()
    db = new_session()
    try:
        db.get(Captcha, captcha["id"]).answer_hash = sha256_hex("DEMO")
        db.commit()
    finally:
        db.close()
    return {"captcha_id": captcha["id"], "captcha_code": "demo"}


def login_or_register(client: httpx.Client) -> str:
    body = {"account": PHONE, "password": PASSWORD, "device_id": "demo-seed"}
    response = client.post("/auth/login", json=body)
    if response.status_code == 200:
        return response.json()["token"]
    body = {"phone": PHONE, "password": PASSWORD, "agree": True, "device_id": "demo-seed", **solve_captcha(client)}
    response = client.post("/auth/register", json=body)
    response.raise_for_status()
    return response.json()["token"]


def main() -> int:
    client = httpx.Client(base_url=API, timeout=30)
    token = login_or_register(client)
    headers = {"authorization": f"Bearer {token}"}
    # 演示时活跃时段放开到全天，否则夜里不会发送
    client.put("/workspace", json={"settings": {"active_start": "00:00", "active_end": "23:59"}}, headers=headers)
    runners = client.get("/runners", headers=headers).json()
    if runners:
        print(f"商家 {PHONE} 已有执行端，跳过配对")
        return 0
    pair = client.post("/runners/pair-codes", headers=headers).json()
    subprocess.run(
        [sys.executable, "-m", "mkrunner", "pair", "--server", SERVER, "--code", pair["code"], "--name", "本机执行端"],
        cwd=ROOT / "runner",
        check=True,
    )
    print(f"商家 {PHONE} / {PASSWORD} 已就绪，执行端已配对")
    return 0


if __name__ == "__main__":
    sys.exit(main())
