"""启动假平台站和假控制面。测试结束时把它们关掉。"""

from __future__ import annotations

import faulthandler
import functools
import os
import socket
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fakesite.app import app as site_app
from tests.fake_control import Control, build_app
from tests.helpers import HTTP

# 单条测试最长跑这么久（秒）。超过就把各线程的调用栈打出来并结束整个测试进程，不让一条挂住的测试拖住全部。
# 环境变量 MK_TEST_HARD_TIMEOUT 可以改，设成 0 关掉。
HARD_TIMEOUT_S = 300
_real_stderr = None


def pytest_configure(config):
    # 测试运行时标准错误被 pytest 接管了；这个钩子执行时还是真正的终端，先留一份，超时的调用栈才打得出来。
    global _real_stderr
    del config
    if _real_stderr is None:
        try:
            _real_stderr = os.fdopen(os.dup(sys.__stderr__.fileno()), "w", encoding="utf-8", errors="replace")
        except (OSError, ValueError, AttributeError):
            _real_stderr = None


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item):
    try:
        limit = int(os.environ.get("MK_TEST_HARD_TIMEOUT") or HARD_TIMEOUT_S)
    except ValueError:
        limit = HARD_TIMEOUT_S
    if limit <= 0 or _real_stderr is None:
        return (yield)
    faulthandler.dump_traceback_later(limit, exit=True, file=_real_stderr)
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()


class QuietServer(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        return


class ThreadServer:
    def __init__(self, app, port: int):
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        self.server = QuietServer(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.port = port

    def start(self) -> None:
        self.thread.start()
        deadline = time.time() + 15
        while time.time() < deadline:
            if self.server.started:
                return
            if not self.thread.is_alive():
                raise RuntimeError(f"服务 {self.port} 提前退出")
            time.sleep(0.05)
        raise RuntimeError(f"服务 {self.port} 没有启动")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=8)


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture(scope="session")
def control():
    return Control()


@pytest.fixture(scope="session")
def control_url(control):
    server = ThreadServer(build_app(control), free_port())
    server.start()
    yield f"http://127.0.0.1:{server.port}"
    server.stop()


@pytest.fixture(scope="session")
def site_url():
    server = ThreadServer(site_app, free_port())
    server.start()
    url = f"http://127.0.0.1:{server.port}"
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if HTTP.get(url + "/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield url
    server.stop()


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        return


@pytest.fixture(scope="session")
def fixtures_url():
    """把 tests/fixtures 当静态站点起在本机（契约第 23.7 节）。地址形如 <fixtures_url>/<platform>/<文件名>。"""
    handler = functools.partial(QuietHandler, directory=str(FIXTURES))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=8)


@pytest.fixture
def runner_env(tmp_path, control, control_url, site_url, monkeypatch):
    control.reset()
    HTTP.post(site_url + "/__control/reset", timeout=10)
    monkeypatch.setenv("MK_RUNNER_HOME", str(tmp_path))
    monkeypatch.setenv("MK_SERVER", control_url)
    monkeypatch.setenv("MK_RUNNER_TOKEN", control.token)
    monkeypatch.setenv("FAKESITE_URL", site_url)
    monkeypatch.setenv("MK_HEADLESS", "1")
    monkeypatch.setenv("MK_HUMAN_SPEED", "100")
    monkeypatch.setenv("MK_HEARTBEAT_INTERVAL", "0.25")
    monkeypatch.setenv("MK_LEASE_WAIT", "1")
    monkeypatch.setenv("MK_FAKE_AUTOLOGIN", "1")
    monkeypatch.setenv("MK_MAX_PARALLEL", "2")
    monkeypatch.setenv("MK_IDLE_CLOSE_S", "300")
    # probe 的结果默认写到 runner/var/probe，测试里改到临时目录。
    monkeypatch.setenv("MK_PROBE_DIR", str(tmp_path / "probe"))
    return tmp_path
