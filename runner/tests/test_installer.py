"""安装、状态、卸载三个脚本（契约第 24.2 到 24.5 节），在这台 Windows 上真的跑一遍。

程序目录、数据目录、快捷方式全都指到临时目录（MK_INSTALL_DIR、MK_RUNNER_HOME、MK_SHORTCUT_DIR），
连的是本机的假控制面。**绝不碰真实的 %LOCALAPPDATA%\\Maike、%APPDATA%\\Maike、启动文件夹和开始菜单**：
三个环境变量没有全部指到临时目录时，run_script 直接拒绝运行脚本。

窗口界面用 MK_UI_SNAPSHOT 检查：脚本不把窗口显示出来，而是画成图片、把提示文字记下来，
这样带窗口的那条路也走得到（真人看到的样子和点击手感，自动化测不了）。
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

from tests.packing import DIST_DIR, RUNNER_DIR, TOP, stage_package

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="安装脚本只在 Windows 上运行")

POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
SANDBOX_KEYS = ("MK_INSTALL_DIR", "MK_RUNNER_HOME", "MK_SHORTCUT_DIR")
GOOD_CODE = "AB12-CD34"
FAKE_VERSION = "9.9.9"


class Sandbox:
    """一次测试用的全套临时目录和环境变量。路径里特意带中文和空格。"""

    def __init__(self, base: Path, control_url: str, fake_python=True):
        self.base = base
        self.control_url = control_url
        self.install = base / "程序 目录" / "runner"
        self.home = base / "数据 目录"
        self.shortcuts = base / "快捷方式"
        self.shots = base / "窗口截图"
        self.env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("MK_", "PYTHON"))}
        self.env.update(
            {
                "MK_INSTALL_DIR": str(self.install),
                "MK_RUNNER_HOME": str(self.home),
                "MK_SHORTCUT_DIR": str(self.shortcuts),
                "MK_HEARTBEAT_INTERVAL": "0.25",
                "MK_LEASE_WAIT": "1",
                "MK_HEADLESS": "1",
            }
        )
        if fake_python:
            self.env["MK_PYTHON"] = sys.executable

    @property
    def links(self) -> dict[str, Path]:
        return {
            "startup": self.shortcuts / "Startup" / "脉客助手.lnk",
            "status": self.shortcuts / "Programs" / "脉客助手" / "脉客助手.lnk",
            "uninstall": self.shortcuts / "Programs" / "脉客助手" / "卸载脉客助手.lnk",
        }

    def status(self) -> dict:
        """直接问执行端（不经过安装脚本），用来核对脚本说的是不是实话。"""
        env = dict(self.env)
        env["PYTHONIOENCODING"] = "utf-8"
        done = subprocess.run(
            [sys.executable, "-m", "mkrunner", "status", "--json"], cwd=str(RUNNER_DIR), env=env, capture_output=True, timeout=60
        )
        assert done.returncode == 0, done.stderr.decode("utf-8", errors="replace")
        return json.loads(done.stdout.decode("utf-8").strip().splitlines()[-1])

    def stop(self) -> None:
        subprocess.run([sys.executable, "-m", "mkrunner", "stop"], cwd=str(RUNNER_DIR), env=dict(self.env), capture_output=True, timeout=60)


def check_sandbox(env: dict) -> None:
    """三个目录没有全部指到临时目录就不让跑：安装脚本会动到真实的程序目录、数据目录或开始菜单。"""
    for key in SANDBOX_KEYS:
        value = env.get(key, "")
        if not value:
            raise RuntimeError(f"没有设置 {key}，拒绝运行安装脚本：它会动到真实的程序目录、数据目录或开始菜单")
        for real in ("APPDATA", "LOCALAPPDATA"):
            root = os.environ.get(real, "")
            if root and Path(value).resolve().is_relative_to(Path(root).resolve() / "Maike"):
                raise RuntimeError(f"{key} 指到了真实的 Maike 目录，拒绝运行")


def run_script(script: Path, *args: str, env: dict, timeout=180, extra=None):
    """运行一个安装脚本，返回（退出码，它写到标准输出的字）。没有指到临时目录时拒绝运行。"""
    check_sandbox(env)
    child = dict(env)
    child.update(extra or {})
    command = [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args]
    done = subprocess.run(command, env=child, cwd=str(script.parent.parent.parent), capture_output=True, timeout=timeout)
    said = done.stdout.decode("utf-8", errors="replace")
    return done.returncode, said + done.stderr.decode("utf-8", errors="replace")


def read_link(path: Path) -> dict:
    """读一个快捷方式指向哪里。结果用 base64 带回来，不受控制台代码页影响。"""
    code = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:MK_TEST_LINK); "
        "$j = @{ target = $s.TargetPath; arguments = $s.Arguments; workdir = $s.WorkingDirectory } | ConvertTo-Json -Compress; "
        "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($j))"
    )
    env = dict(os.environ)
    env["MK_TEST_LINK"] = str(path)
    done = subprocess.run([str(POWERSHELL), "-NoProfile", "-Command", code], env=env, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(base64.b64decode(done.stdout.strip()).decode("utf-8"))


def pid_alive(pid: int) -> bool:
    from mkrunner.instance import pid_alive as alive

    return alive(pid)


def wait_gone(pid: int, seconds=15.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.2)
    return not pid_alive(pid)


@pytest.fixture
def sandbox(tmp_path, control, control_url):
    control.reset()
    box = Sandbox(tmp_path, control_url)
    box.package = stage_package(tmp_path / "下载 的文件", version=FAKE_VERSION)
    yield box
    # 不管测试走到哪一步，它启动的执行端都要停掉。
    pid = (box.status() or {}).get("pid")
    box.stop()
    if pid:
        assert wait_gone(pid), "测试启动的执行端没有停下来"


def test_scripts_refuse_to_run_outside_a_sandbox(tmp_path, monkeypatch):
    script = stage_package(tmp_path) / "scripts" / "install.ps1"
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("MK_")}
    with pytest.raises(RuntimeError, match="拒绝运行"):
        run_script(script, "-Quiet", env=env)
    env.update({"MK_INSTALL_DIR": str(tmp_path / "i"), "MK_RUNNER_HOME": str(tmp_path / "h")})
    with pytest.raises(RuntimeError, match="MK_SHORTCUT_DIR"):
        run_script(script, "-Quiet", env=env)
    real = Path(os.environ["APPDATA"]) / "Maike"
    env.update({"MK_SHORTCUT_DIR": str(tmp_path / "s"), "MK_RUNNER_HOME": str(real)})
    with pytest.raises(RuntimeError, match="真实的 Maike 目录"):
        run_script(script, "-Quiet", env=env)

    # 脚本自己也守着这一条：只设了程序目录、没设另外两个，它第一步就停下，什么都不建。
    # 这一次绕过了 run_script 的检查，所以把系统的两个应用数据目录也指到临时目录，多一层保险。
    only = {key: value for key, value in os.environ.items() if not key.upper().startswith("MK_")}
    only.update({"MK_INSTALL_DIR": str(tmp_path / "only"), "APPDATA": str(tmp_path / "roaming"), "LOCALAPPDATA": str(tmp_path / "local")})
    done = subprocess.run(
        [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Quiet"],
        env=only,
        capture_output=True,
        timeout=120,
    )
    assert done.returncode == 1
    assert "必须同时设置 MK_RUNNER_HOME 和 MK_SHORTCUT_DIR" in done.stdout.decode("utf-8")
    assert not (tmp_path / "only").exists()
    assert not (tmp_path / "roaming" / "Maike").exists() and not (tmp_path / "local" / "Maike").exists()


def test_pair_failure_gives_the_reason(sandbox, control):
    script = sandbox.package / "scripts" / "install.ps1"

    code, said = run_script(script, "-Quiet", "-Server", sandbox.control_url, env=sandbox.env)
    assert code == 2 and "配对码" in said

    code, said = run_script(script, "-Quiet", "-Code", "abc", "-Server", sandbox.control_url, env=sandbox.env)
    assert code == 2, said
    assert "连接没有成功" in said and "8" in said, said

    # 服务器连不上：原因里不出现「控制面」这种开发说法。
    code, said = run_script(script, "-Quiet", "-Code", GOOD_CODE, "-Server", "http://127.0.0.1:9", env=sandbox.env)
    assert code == 2, said
    assert "脉客星球的服务器" in said and "控制面" not in said, said

    # 没连上：文件已经装好，但没有快捷方式，也没有东西在运行，没有留下凭证。
    assert (sandbox.install / "app" / "mkrunner" / "__main__.py").is_file()
    assert not any(path.exists() for path in sandbox.links.values())
    assert not (sandbox.home / "runner.json").exists()
    assert sandbox.status()["running"] is False
    log = (sandbox.home / "logs" / "install.log").read_text(encoding="utf-8")
    assert "退出码 2" in log and "AB12" not in log and "CD34" not in log, "安装日志里不能有配对码"


def test_no_browser_stops_before_anything_is_copied(sandbox):
    script = sandbox.package / "scripts" / "install.ps1"
    extra = {"MK_BROWSER_PATHS": str(sandbox.base / "没有" / "chrome.exe")}
    code, said = run_script(script, "-Quiet", "-Code", GOOD_CODE, "-Server", sandbox.control_url, env=sandbox.env, extra=extra)
    assert code == 3, said
    assert "Chrome" in said and "Edge" in said
    assert not sandbox.install.exists()


def uninstall_leftovers() -> set[str]:
    """卸载时脚本会把自己复制到系统临时目录再运行，跑完要删掉。这里列出还留着的。"""
    return {item.name for item in Path(tempfile.gettempdir()).glob("maike-uninstall-*")}


def test_install_upgrade_status_uninstall(sandbox, control):
    script = sandbox.package / "scripts" / "install.ps1"
    leftovers = uninstall_leftovers()

    # ---- 第一次安装：配对、建快捷方式、启动、等到第一次心跳 ----
    code, said = run_script(script, "-Quiet", "-Code", GOOD_CODE, "-Server", sandbox.control_url, env=sandbox.env)
    assert code == 0, said
    assert "这台电脑已经连上脉客星球，回到网页继续。" in said
    assert str(sandbox.install) in said
    assert control.pairs[-1]["code"] == "AB12CD34"
    assert control.pairs[-1]["version"] == FAKE_VERSION, "去配对的应该是装进程序目录的那一份，不是源码目录里的"
    assert control.heartbeats, "执行端应该已经来过心跳"

    first = sandbox.status()
    assert first["running"] is True and first["paired"] is True and first["last_error"] == ""
    assert first["server"] == sandbox.control_url
    for name in ("app", "scripts"):
        assert (sandbox.install / name).is_dir()
    assert (sandbox.install / "VERSION").read_text(encoding="ascii").strip() == FAKE_VERSION
    assert (sandbox.install / "安装.cmd").is_file()

    links = {name: read_link(path) for name, path in sandbox.links.items()}
    assert Path(links["startup"]["target"]).name.lower() == "pythonw.exe"
    assert links["startup"]["arguments"] == "-X utf8 -m mkrunner run"
    assert Path(links["startup"]["workdir"]) == sandbox.home
    assert Path(links["status"]["target"]).name.lower() == "powershell.exe"
    assert str(sandbox.install / "scripts" / "status.ps1") in links["status"]["arguments"]
    assert str(sandbox.install / "scripts" / "uninstall.ps1") in links["uninstall"]["arguments"]

    # ---- 再装一次（升级）：数据目录不动，不重新配对，旧文件不残留，换了一个新进程 ----
    credentials = (sandbox.home / "runner.json").read_bytes()
    keep = sandbox.home / "profiles" / "账号一" / "登录状态.txt"
    keep.parent.mkdir(parents=True)
    keep.write_text("不能丢", encoding="utf-8")
    stale = sandbox.install / "app" / "mkrunner" / "旧版本才有的文件.py"
    stale.write_text("# 旧的\n", encoding="utf-8")
    pairs_before = len(control.pairs)

    code, said = run_script(script, "-Quiet", env=sandbox.env)
    assert code == 0, said
    assert (sandbox.home / "runner.json").read_bytes() == credentials
    assert keep.read_text(encoding="utf-8") == "不能丢"
    assert not stale.exists()
    assert len(control.pairs) == pairs_before
    second = sandbox.status()
    assert second["running"] is True and second["pid"] != first["pid"]
    assert wait_gone(first["pid"]), "升级时旧的那个进程应该已经停掉"

    # ---- 状态脚本：说的是人话；停止、启动 ----
    status_script = sandbox.install / "scripts" / "status.ps1"
    code, said = run_script(status_script, "-Quiet", env=sandbox.env)
    assert code == 0, said
    assert "状态：正在运行" in said and "已经连上「测试空间」" in said and f"版本：{FAKE_VERSION}" in said
    assert "最近的问题：没有" in said and "还没有联系过" not in said
    assert "执行端" not in said and "token" not in said.lower()

    code, said = run_script(status_script, "-Quiet", "-Action", "stop", env=sandbox.env)
    assert code == 0 and "状态：没有在运行" in said, said
    assert wait_gone(second["pid"])
    code, said = run_script(status_script, "-Quiet", "-Action", "start", env=sandbox.env)
    assert code == 0 and "状态：正在运行" in said, said
    third = sandbox.status()
    assert third["running"] is True

    # 状态窗口搭得起来（画成图片，不显示）；按钮照人点的方式触发一遍。
    shot = {"MK_UI_SNAPSHOT": str(sandbox.shots)}
    code, said = run_script(status_script, env=sandbox.env, extra=shot)
    assert code == 0, said
    assert (sandbox.shots / "status.png").stat().st_size > 3000
    code, said = run_script(status_script, env=sandbox.env, extra={**shot, "MK_UI_CLICK": "停止"})
    assert code == 0, said
    assert sandbox.status()["running"] is False and wait_gone(third["pid"])
    code, said = run_script(status_script, env=sandbox.env, extra={**shot, "MK_UI_CLICK": "启动"})
    assert code == 0, said
    assert sandbox.status()["running"] is True
    # 重新配对：先问一句，答「是」，填新的配对码，连上以后用新的连接接着运行。
    again = {**shot, "MK_UI_CLICK": "重新配对", "MK_UI_ANSWER": "yes", "MK_UI_CODE": "ZZ99-YY88"}
    code, said = run_script(status_script, env=sandbox.env, extra=again)
    assert code == 0, said
    assert len(control.pairs) == pairs_before + 1 and control.pairs[-1]["code"] == "ZZ99YY88"
    assert "重新配对要用脉客星球网页上新的配对码" in (sandbox.shots / "messages.txt").read_text(encoding="utf-8")
    third = sandbox.status()
    assert third["running"] is True and third["paired"] is True
    # 重新配对时把问题答成「否」：什么都不变。
    code, said = run_script(status_script, env=sandbox.env, extra={**shot, "MK_UI_CLICK": "重新配对"})
    assert code == 0 and len(control.pairs) == pairs_before + 1, said
    assert sandbox.status()["pid"] == third["pid"]
    credentials = (sandbox.home / "runner.json").read_bytes()

    # ---- 卸载：从程序目录里的脚本发起，程序目录和快捷方式都没了，数据默认留着 ----
    code, said = run_script(sandbox.install / "scripts" / "uninstall.ps1", "-Quiet", env=sandbox.env)
    assert code == 0, said
    assert "脉客助手已经卸载" in said and str(sandbox.home) in said
    assert not sandbox.install.exists()
    assert not any(path.exists() for path in sandbox.links.values())
    assert not (sandbox.shortcuts / "Programs" / "脉客助手").exists()
    assert wait_gone(third["pid"])
    assert (sandbox.home / "runner.json").read_bytes() == credentials
    assert keep.is_file()

    code, said = run_script(sandbox.package / "scripts" / "uninstall.ps1", "-Quiet", env=sandbox.env)
    assert code == 0 and "没有装脉客助手" in said, said

    # ---- 以前配对过、网页上已经把这台电脑移除：重装后连不上，说清楚原因，不假装成功 ----
    control.revoked = True
    code, said = run_script(script, "-Quiet", env=sandbox.env)
    assert code == 4, said
    assert "已安装，但还没连上服务器" in said and "重新配对" in said and str(sandbox.home / "logs") in said
    assert sandbox.status()["running"] is False

    # ---- 卸载并且连数据一起删 ----
    code, said = run_script(sandbox.install / "scripts" / "uninstall.ps1", "-Quiet", "-RemoveData", env=sandbox.env)
    assert code == 0, said
    assert "登录信息和日志也删掉了" in said
    assert not sandbox.install.exists() and not sandbox.home.exists()
    assert uninstall_leftovers() == leftovers, "卸载脚本在临时目录里留下了东西"


def test_window_flow_without_showing_windows(sandbox, control):
    """不带 -Quiet 的那条路：窗口画成图片，提示框的字记到 messages.txt。"""
    script = sandbox.package / "scripts" / "install.ps1"
    shots = sandbox.shots
    messages = shots / "messages.txt"

    # 配对码填错：窗口里显示原因；人把窗口关掉，装好但没连接。
    extra = {"MK_UI_SNAPSHOT": str(shots), "MK_UI_CODE": "abc"}
    code, said = run_script(script, "-Server", sandbox.control_url, env=sandbox.env, extra=extra)
    assert code == 5, said
    for name in ("progress.png", "pair.png", "pair-failed.png"):
        assert (shots / name).stat().st_size > 2000, name
    assert "已经装好，但还没有连接脉客星球" in messages.read_text(encoding="utf-8")
    assert not any(path.exists() for path in sandbox.links.values())
    (shots / "pair.png").unlink()

    # 包里没有服务器地址：窗口多一个地址输入框，填对了就连上。
    messages.unlink()
    extra = {"MK_UI_SNAPSHOT": str(shots), "MK_UI_CODE": GOOD_CODE, "MK_UI_SERVER": sandbox.control_url}
    code, said = run_script(script, env=sandbox.env, extra=extra)
    assert code == 0, said + messages.read_text(encoding="utf-8")
    assert "这台电脑已经连上脉客星球，回到网页继续。" in messages.read_text(encoding="utf-8")
    assert sandbox.status()["running"] is True
    assert all(path.exists() for path in sandbox.links.values())
    (shots / "pair.png").replace(shots / "pair-with-server.png")

    # 卸载的两个问题都答「是」：程序和数据都删掉。
    messages.unlink()
    extra = {"MK_UI_SNAPSHOT": str(shots), "MK_UI_ANSWER": "yes"}
    code, said = run_script(sandbox.package / "scripts" / "uninstall.ps1", env=sandbox.env, extra=extra)
    assert code == 0, said
    asked = messages.read_text(encoding="utf-8")
    assert "确定要卸载脉客助手吗" in asked and "要同时删掉" in asked and "也删掉了" in asked
    assert not sandbox.install.exists() and not sandbox.home.exists()


def test_uninstall_keeps_data_when_answering_no(sandbox):
    script = sandbox.package / "scripts" / "install.ps1"
    code, said = run_script(script, "-Quiet", "-Code", GOOD_CODE, "-Server", sandbox.control_url, env=sandbox.env)
    assert code == 0, said
    # 第一个问题（要不要卸载）答「否」：什么都不动。
    extra = {"MK_UI_SNAPSHOT": str(sandbox.shots)}
    code, said = run_script(sandbox.package / "scripts" / "uninstall.ps1", env=sandbox.env, extra=extra)
    assert code == 0, said
    assert sandbox.install.is_dir() and sandbox.status()["running"] is True
    assert all(path.exists() for path in sandbox.links.values())


def test_real_package_end_to_end(tmp_path, control, control_url):
    """总控打好的真包（var/dist）在的话：解压，用包里自己的 Python 装一遍、连上、再卸掉。不在就跳过。"""
    latest = DIST_DIR / "runner-latest.json"
    if not latest.is_file():
        pytest.skip("还没有打出真正的安装包（var/dist/runner-latest.json 不存在）")
    info = json.loads(latest.read_text(encoding="utf-8"))
    package = DIST_DIR / info["file"]
    if not package.is_file():
        pytest.skip("runner-latest.json 指的安装包不在")
    control.reset()
    unpacked = tmp_path / "解压 出来"
    with zipfile.ZipFile(package) as archive:
        archive.extractall(unpacked)
    assert [item.name for item in unpacked.iterdir()] == [TOP]
    root = unpacked / TOP
    # 包里写的是线上的服务器地址。测试用的这一份改成本机的假控制面，绝不去碰线上。
    server_file = root / "scripts" / "server.txt"
    if server_file.exists():
        server_file.write_text(control_url + "\r\n", encoding="utf-8")
    box = Sandbox(tmp_path, control_url, fake_python=False)
    try:
        # 照商家的做法走：运行「安装.cmd」。窗口不显示出来，配对码由环境变量替人填进配对窗口。
        env = {**box.env, "MK_UI_SNAPSHOT": str(box.shots), "MK_UI_CODE": GOOD_CODE, "MK_UI_SERVER": control_url}
        check_sandbox(env)
        done = subprocess.run(["cmd.exe", "/c", str(root / "安装.cmd")], env=env, cwd=str(tmp_path), capture_output=True, timeout=300)
        said = (box.shots / "messages.txt").read_text(encoding="utf-8") if (box.shots / "messages.txt").exists() else ""
        assert done.returncode == 0, said + done.stdout.decode("utf-8", errors="replace")
        assert "这台电脑已经连上脉客星球，回到网页继续。" in said
        assert control.pairs[-1]["code"] == "AB12CD34" and control.pairs[-1]["version"] == info["version"]
        assert control.heartbeats
        status = box.status()
        assert status["running"] is True and status["paired"] is True and status["version"] == info["version"]
        startup = read_link(box.links["startup"])
        assert Path(startup["target"]) == box.install / "runtime" / "pythonw.exe"
        assert (box.install / "site-packages" / "patchright" / "driver" / "node.exe").is_file()
        assert (box.install / "LICENSES" / "README.txt").is_file()

        code, said = run_script(box.install / "scripts" / "status.ps1", "-Quiet", env=box.env)
        assert code == 0 and "状态：正在运行" in said and f"版本：{info['version']}" in said, said

        code, said = run_script(box.install / "scripts" / "uninstall.ps1", "-Quiet", "-RemoveData", env=box.env, timeout=300)
        assert code == 0, said
        assert not box.install.exists() and not box.home.exists()
        assert wait_gone(status["pid"])
    finally:
        box.stop()
