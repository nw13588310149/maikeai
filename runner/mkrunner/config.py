"""数据目录、服务器地址和 token。"""

from __future__ import annotations

import json
import os
import re
import socket
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from mkrunner import __version__

RUNNER_FILE = "runner.json"
RUNTIME_FILE = "runtime.json"


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def default_home() -> Path:
    override = os.environ.get("MK_RUNNER_HOME", "").strip()
    if override:
        return Path(override)
    if sys.platform == "win32":
        root = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(root) / "Maike"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Maike"
    return Path.home() / ".maike"


def ensure_dirs(home: Path) -> None:
    for name in ("profiles", "selectors", "shots", "logs"):
        (home / name).mkdir(parents=True, exist_ok=True)
    assets_cache_dir(home).mkdir(parents=True, exist_ok=True)


def assets_cache_dir(home: Path) -> Path:
    """发布用素材的本机缓存目录：<数据目录>/cache/assets。"""
    return home / "cache" / "assets"


def account_name(account: str) -> str:
    """本地账号名就是配置目录的最后一段，不能带路径符号。"""
    name = str(account).strip()
    if not name or name in {".", ".."} or any(ch in name for ch in "\\/:*?\"<>|"):
        raise ValueError("账号名只能是一个目录名，不能包含路径符号")
    return name


def account_profile_dir(home: Path, account: str) -> Path:
    return home / "profiles" / account_name(account)


def machine_os() -> str:
    import platform

    system = platform.system()
    if system == "Darwin":
        mac = platform.mac_ver()[0] or platform.release()
        return f"macOS {mac}"[:40]
    return f"{system} {platform.release()}"[:40]


def machine_host() -> str:
    return socket.gethostname()[:80]


def version_tuple(value: str) -> tuple[int, ...]:
    if not value:
        return ()
    parts: list[int] = []
    for piece in str(value).split("."):
        digits = ""
        for ch in piece:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def version_lt(local: str, required: str) -> bool:
    """本地版本是否低于服务器要求。要求为空时不限制。"""
    if not required:
        return False
    left = version_tuple(local)
    right = version_tuple(required)
    width = max(len(left), len(right))
    left = left + (0,) * (width - len(left))
    right = right + (0,) * (width - len(right))
    return left < right


def normalize_pair_code(raw: str) -> str:
    """去掉短横线和空白，转成 8 位大写。不合规则抛 ValueError。"""
    cleaned = re.sub(r"[^0-9A-Za-z]", "", raw or "").upper()
    if len(cleaned) != 8:
        raise ValueError("配对码应为 8 位字母或数字")
    return cleaned


@dataclass
class Settings:
    home: Path
    server: str
    token: str
    runner_id: int | None
    name: str
    workspace_name: str
    paired: bool
    credential_source: str
    headless: bool
    show_browser: bool
    max_parallel: int
    browser_channel: str
    human_speed: float
    heartbeat_interval: float
    idle_close_s: float
    lease_wait: int
    os_name: str
    hostname: str

    @property
    def shots_dir(self) -> Path:
        return self.home / "shots"

    @property
    def selectors_dir(self) -> Path:
        return self.home / "selectors"

    @property
    def profiles_dir(self) -> Path:
        return self.home / "profiles"

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    @property
    def assets_dir(self) -> Path:
        return assets_cache_dir(self.home)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_settings() -> Settings:
    home = default_home()
    ensure_dirs(home)
    saved = _read_json(home / RUNNER_FILE)
    env_server = os.environ.get("MK_SERVER", "").strip()
    env_token = os.environ.get("MK_RUNNER_TOKEN", "").strip()
    if env_server or env_token:
        server = env_server or str(saved.get("server") or "")
        token = env_token or str(saved.get("token") or "")
        source = "env" if env_token and env_server else ("env" if env_token or env_server else "file")
        if env_token and env_server:
            source = "env"
        elif token and server and not (env_token and env_server):
            source = "mixed" if (env_token or env_server) else "file"
    else:
        server = str(saved.get("server") or "")
        token = str(saved.get("token") or "")
        source = "file" if token and server else "none"
    runner_id = saved.get("runner_id")
    try:
        runner_id = int(runner_id) if runner_id is not None else None
    except (TypeError, ValueError):
        runner_id = None
    name = str(saved.get("name") or "")
    channel = os.environ.get("MK_BROWSER_CHANNEL", "").strip().lower()
    return Settings(
        home=home,
        server=server.rstrip("/"),
        token=token,
        runner_id=runner_id,
        name=name,
        workspace_name=str(saved.get("workspace_name") or ""),
        paired=bool(server and token),
        credential_source=source if (server and token) else "none",
        headless=env_flag("MK_HEADLESS"),
        show_browser=env_flag("MK_SHOW_BROWSER"),
        max_parallel=env_int("MK_MAX_PARALLEL", 2),
        browser_channel=channel,
        human_speed=env_float("MK_HUMAN_SPEED", 1.0),
        heartbeat_interval=env_float("MK_HEARTBEAT_INTERVAL", 20.0),
        idle_close_s=env_float("MK_IDLE_CLOSE_S", 300.0),
        lease_wait=min(25, env_int("MK_LEASE_WAIT", 20, minimum=1)),
        os_name=machine_os(),
        hostname=machine_host(),
    )


def save_credentials(home: Path, payload: dict) -> None:
    ensure_dirs(home)
    path = home / RUNNER_FILE
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def clear_credentials(home: Path) -> bool:
    path = home / RUNNER_FILE
    if not path.exists():
        return False
    path.unlink()
    return True


def write_runtime(home: Path, payload: dict) -> None:
    ensure_dirs(home)
    (home / RUNTIME_FILE).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def read_runtime(home: Path) -> dict:
    return _read_json(home / RUNTIME_FILE)


def update_runtime(home: Path, changes: dict) -> None:
    """只改运行时文件里的几个键，其余保持原样。"""
    payload = read_runtime(home)
    payload.update(changes)
    write_runtime(home, payload)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
