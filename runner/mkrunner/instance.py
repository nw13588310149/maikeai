"""单实例锁和停止信号（契约第 24.5 节）。

run 启动时在数据目录写 runner.lock（进程号和启动时间）并一直持有独占锁，正常退出时删除。
stop 命令按锁文件找到正在运行的那一个：先在数据目录放一个 runner.stop 请它自己收尾，等不到再强制结束。
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

from mkrunner.config import now_iso

LOCK_FILE = "runner.lock"
STOP_FILE = "runner.stop"
# Windows 上被锁住的字节别的进程读不了，所以锁的是文件内容之外很远的一个字节，内容（进程号）照常可读。
LOCK_OFFSET = 1 << 20
STOP_WAIT_S = 15.0
KILL_WAIT_S = 5.0


def _try_lock(handle) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(LOCK_OFFSET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(handle) -> None:
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(LOCK_OFFSET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def _open(path: Path):
    """读写方式打开，不存在就建，不清空已有内容（里面可能是正在运行的那个实例写的）。

    不带缓冲：加锁看的是系统层面的文件位置，带缓冲时 seek 不一定真的动它。
    """
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
    return os.fdopen(os.open(str(path), flags), "r+b", buffering=0)


class InstanceLock:
    def __init__(self, home: Path):
        self.home = home
        self.path = home / LOCK_FILE
        self.handle = None

    def acquire(self) -> bool:
        """拿独占锁并写下自己的进程号。已经有一个实例在运行时返回 False。"""
        self.home.mkdir(parents=True, exist_ok=True)
        try:
            handle = _open(self.path)
        except OSError:
            return False
        if not _try_lock(handle):
            handle.close()
            return False
        body = json.dumps({"pid": os.getpid(), "started_at": now_iso()}).encode("utf-8")
        handle.seek(0)
        handle.truncate(0)
        handle.write(body)
        handle.flush()
        self.handle = handle
        # 上一个实例被强制结束时可能留下没人处理的停止请求，不能让它把新实例停掉。
        clear_stop(self.home)
        return True

    def release(self) -> None:
        if self.handle is None:
            return
        _unlock(self.handle)
        try:
            self.handle.close()
        except OSError:
            pass
        self.handle = None
        try:
            self.path.unlink()
        except OSError:
            pass


def read_lock(home: Path) -> dict | None:
    """锁文件里记的进程号和启动时间。文件不存在或内容看不懂返回 None。"""
    path = home / LOCK_FILE
    try:
        with open(path, "rb") as handle:
            raw = handle.read(4096)
        data = json.loads(raw.decode("utf-8"))
        pid = int(data.get("pid"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if pid <= 0:
        return None
    return {"pid": pid, "started_at": str(data.get("started_at") or "")}


def lock_held(home: Path) -> bool:
    """有没有进程正拿着锁。自己能拿到说明没有（拿到后马上放开）。"""
    path = home / LOCK_FILE
    if not path.exists():
        return False
    try:
        handle = open(path, "r+b", buffering=0)
    except OSError:
        return False
    try:
        if _try_lock(handle):
            _unlock(handle)
            return False
        return True
    finally:
        handle.close()


def _kernel():
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    return kernel


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        # 不能用 os.kill(pid, 0)：在 Windows 上它会真的把进程结束掉。
        kernel = _kernel()
        # 0x1000：只要求查询权限。
        handle = kernel.OpenProcess(0x1000, 0, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            # 259 表示进程还在运行。
            return code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def running_instance(home: Path) -> dict | None:
    """正在运行的那个实例 {pid, started_at}；没有在运行返回 None。锁文件、锁本身、进程三样都在才算。"""
    info = read_lock(home)
    if info is None:
        return None
    if not lock_held(home) or not pid_alive(info["pid"]):
        return None
    return info


def clear_stop(home: Path) -> None:
    try:
        (home / STOP_FILE).unlink()
    except OSError:
        pass


def stop_requested(home: Path) -> bool:
    """有没有人请这个进程停下。停止请求里写着目标进程号，不是给自己的不理会。"""
    path = home / STOP_FILE
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    if raw and raw != str(os.getpid()):
        return False
    clear_stop(home)
    return True


def _force_kill(pid: int) -> None:
    try:
        if sys.platform == "win32":
            kernel = _kernel()
            # 0x0001：结束进程的权限。
            handle = kernel.OpenProcess(0x0001, 0, int(pid))
            if handle:
                kernel.TerminateProcess(handle, 1)
                kernel.CloseHandle(handle)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _wait_gone(home: Path, pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not pid_alive(pid) or not lock_held(home):
            return True
        time.sleep(0.2)
    return not pid_alive(pid)


def stop_instance(home: Path, wait_s: float = STOP_WAIT_S) -> str:
    """停掉正在运行的那个实例。返回 not_running / stopped / killed。只动锁文件里记的那一个进程。"""
    info = running_instance(home)
    if info is None:
        clear_stop(home)
        return "not_running"
    pid = info["pid"]
    (home / STOP_FILE).write_text(str(pid), encoding="utf-8")
    if sys.platform != "win32":
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    outcome = "stopped"
    if not _wait_gone(home, pid, wait_s):
        _force_kill(pid)
        _wait_gone(home, pid, KILL_WAIT_S)
        outcome = "killed"
    clear_stop(home)
    if not lock_held(home):
        try:
            (home / LOCK_FILE).unlink()
        except OSError:
            pass
    return outcome
