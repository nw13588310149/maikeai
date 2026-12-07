"""把执行端打成 Windows 安装包「脉客助手」（契约第 24.7 节）。

用法（在 marketing/ 下）::

    python tools/pack_runner.py --python-embed <嵌入式发行版.zip> --wheels <轮子目录> [--server https://你的域名] [--verify]

两样输入从哪里来（本工具不联网）：

- 嵌入式发行版：Python 官网下载页里的 Windows embeddable package (64-bit)，文件名形如 python-3.13.5-embed-amd64.zip。
- 轮子：pip download -r runner/requirements.txt -d <目录> --only-binary=:all: --platform win_amd64 --python-version <版本>

输出：var/dist/maike-runner-win-<版本>.zip 和 var/dist/runner-latest.json。同样的输入产出字节一致的包。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
RUNNER_DIR = ROOT / "runner"
WINDOWS_DIR = ROOT / "deploy" / "windows"
OUT_DIR = ROOT / "var" / "dist"

TOP = "脉客助手"
INSTALL_CMD = "安装.cmd"
SCRIPTS = ("common.ps1", "install.ps1", "protocol.ps1", "status.ps1", "uninstall.ps1")
LATEST = "runner-latest.json"
BOM = b"\xef\xbb\xbf"
# 包里每个文件都用这个时间，这样同样的输入打出来的包逐字节相同。
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
AMD64 = 0x8664
LICENSE_NAME = re.compile(r"(?i)^(licen[cs]e|copying|notice|authors)")
LICENSE_BODY = re.compile(r"(?i)^(licen[cs]e|copying)")
EMBED_NAME = re.compile(r"python-(\d+)\.(\d+)\.(\d+)[^-]*-embed", re.IGNORECASE)

HOW_TO_GET = (
    "两样输入从哪里来：\n"
    "  嵌入式发行版：Python 官网下载页里的 Windows embeddable package (64-bit)\n"
    "  轮子：pip download -r runner/requirements.txt -d <目录> --only-binary=:all: "
    "--platform win_amd64 --python-version <版本>"
)


class PackError(Exception):
    """输入不齐或者对不上。消息是给总控看的中文说明。"""


@dataclass
class Embed:
    files: dict[str, bytes]
    python: tuple[int, int]
    full_version: str
    pth_name: str


@dataclass
class Wheel:
    path: Path
    project: str
    version: object
    label: str
    requires: list = field(default_factory=list)
    requires_python: str = ""
    dist_info: str = ""


def _packaging():
    try:
        import packaging.markers
        import packaging.requirements
        import packaging.specifiers
        import packaging.tags
        import packaging.utils
        import packaging.version
    except ImportError as exc:
        raise PackError("打包工具要用 packaging 这个库来读轮子的依赖：先执行 pip install packaging") from exc
    return packaging


def runner_version(runner_dir: Path) -> str:
    source = (runner_dir / "mkrunner" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'(?m)^__version__\s*=\s*["\']([0-9][0-9A-Za-z.]*)["\']', source)
    if not found:
        raise PackError("在 runner/mkrunner/__init__.py 里没找到 __version__")
    return found.group(1)


def pe_machine(data: bytes) -> int:
    """可执行文件是给哪种处理器的（PE 头里的 Machine）。不是可执行文件返回 0。"""
    if len(data) < 0x40 or data[:2] != b"MZ":
        return 0
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if offset + 6 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        return 0
    return struct.unpack_from("<H", data, offset + 4)[0]


def read_embed(path: Path) -> Embed:
    if not path.is_file():
        raise PackError(f"找不到嵌入式发行版：{path}\n{HOW_TO_GET}")
    try:
        with zipfile.ZipFile(path) as archive:
            files = {info.filename: archive.read(info) for info in archive.infolist() if not info.is_dir()}
    except zipfile.BadZipFile as exc:
        raise PackError(f"{path.name} 不是一个 zip 文件，要的是 Python 官网的 Windows embeddable package (64-bit)") from exc
    for name in files:
        _check_member(name, path.name)
    pth = [name for name in files if re.fullmatch(r"python3\d+\._pth", name)]
    if len(pth) != 1:
        raise PackError(f"{path.name} 里没有 python3xx._pth，这不是嵌入式发行版（不要拿安装程序或源码包）")
    tag = pth[0][len("python"):-len("._pth")]
    python = (int(tag[0]), int(tag[1:]))
    needed = ["python.exe", "pythonw.exe", f"python{tag}.dll", f"python{tag}.zip", "LICENSE.txt"]
    missing = [name for name in needed if name not in files]
    if missing:
        raise PackError(f"{path.name} 里缺这些文件：{'、'.join(missing)}")
    if pe_machine(files["python.exe"]) != AMD64:
        raise PackError(f"{path.name} 不是 64 位的，要 Windows embeddable package (64-bit)，文件名里带 amd64")
    full = f"{python[0]}.{python[1]}.0"
    named = EMBED_NAME.search(path.name)
    if named:
        if (int(named.group(1)), int(named.group(2))) != python:
            raise PackError(f"{path.name} 的文件名和里面的 {pth[0]} 版本对不上")
        full = f"{named.group(1)}.{named.group(2)}.{named.group(3)}"
    return Embed(files=files, python=python, full_version=full, pth_name=pth[0])


def _check_member(name: str, owner: str) -> None:
    parts = name.split("/")
    if name.startswith("/") or "\\" in name or ":" in name or ".." in parts:
        raise PackError(f"{owner} 里有不该出现的路径：{name}")


def read_requirements(path: Path) -> list:
    """requirements.txt 里的每一条依赖。支持注释、空行和 -r 引用另一个文件。"""
    requirement = _packaging().requirements
    found = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-r"):
            found.extend(read_requirements(path.parent / line[2:].strip()))
            continue
        if line.startswith("-"):
            raise PackError(f"{path.name} 里有打包工具不认识的写法：{line}")
        try:
            found.append(requirement.Requirement(line))
        except requirement.InvalidRequirement as exc:
            raise PackError(f"{path.name} 里这一行看不懂：{line}") from exc
    return found


def marker_env(embed: Embed) -> dict[str, str]:
    """安装包里那个 Python 的环境，用来判断带条件的依赖要不要装。"""
    common = {
        "implementation_name": "cpython",
        "implementation_version": embed.full_version,
        "platform_python_implementation": "CPython",
        "python_full_version": embed.full_version,
        "python_version": f"{embed.python[0]}.{embed.python[1]}",
    }
    if getattr(embed, "system", "Windows") == "Darwin":
        return {
            **common,
            "os_name": "posix",
            "platform_machine": getattr(embed, "machine", "arm64"),
            "platform_release": "24.0.0",
            "platform_system": "Darwin",
            "platform_version": "Darwin Kernel Version 24.0.0",
            "sys_platform": "darwin",
        }
    return {
        **common,
        "os_name": "nt",
        "platform_machine": "AMD64",
        "platform_release": "10",
        "platform_system": "Windows",
        "platform_version": "10.0",
        "sys_platform": "win32",
    }


def supported_tags(python: tuple[int, int], platforms: list[str] | None = None) -> set:
    tags = _packaging().tags
    interpreter = f"cp{python[0]}{python[1]}"
    chosen = list(platforms or ["win_amd64"])
    found = set(tags.cpython_tags(python, [interpreter], chosen))
    found.update(tags.compatible_tags(python, interpreter, chosen))
    return found


def read_wheel_metadata(wheel: Wheel) -> None:
    requirement = _packaging().requirements
    with zipfile.ZipFile(wheel.path) as archive:
        names = [name for name in archive.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", name)]
        if len(names) != 1:
            raise PackError(f"{wheel.label} 里没有 METADATA，这个轮子是坏的")
        wheel.dist_info = names[0].split("/")[0]
        text = archive.read(names[0]).decode("utf-8", errors="replace")
    header = text.replace("\r\n", "\n").split("\n\n", 1)[0]
    for line in header.split("\n"):
        key, _, value = line.partition(":")
        value = value.strip()
        if key == "Requires-Dist":
            try:
                wheel.requires.append(requirement.Requirement(value))
            except requirement.InvalidRequirement as exc:
                raise PackError(f"{wheel.label} 的依赖声明看不懂：{value}") from exc
        elif key == "Requires-Python":
            wheel.requires_python = value


def scan_wheels(folder: Path, embed: Embed) -> tuple[dict[str, list[Wheel]], dict[str, list[str]]]:
    """目录里的轮子，按库名分组。返回（这个 Python 能用的，版本或平台对不上的文件名）。"""
    if not folder.is_dir():
        raise PackError(f"找不到轮子目录：{folder}\n{HOW_TO_GET}")
    packaging = _packaging()
    allowed = supported_tags(embed.python, getattr(embed, "platforms", None))
    usable: dict[str, list[Wheel]] = {}
    rejected: dict[str, list[str]] = {}
    for path in sorted(folder.glob("*.whl")):
        try:
            name, version, _build, tags = packaging.utils.parse_wheel_filename(path.name)
        except (packaging.utils.InvalidWheelFilename, packaging.version.InvalidVersion) as exc:
            raise PackError(f"轮子的文件名看不懂：{path.name}") from exc
        project = packaging.utils.canonicalize_name(name)
        if not allowed & set(tags):
            rejected.setdefault(project, []).append(path.name)
            continue
        wheel = Wheel(path=path, project=project, version=version, label=path.name)
        read_wheel_metadata(wheel)
        if wheel.requires_python:
            wanted = packaging.specifiers.SpecifierSet(wheel.requires_python)
            if not wanted.contains(embed.full_version, prereleases=True):
                rejected.setdefault(project, []).append(path.name)
                continue
        usable.setdefault(project, []).append(wheel)
    for wheels in usable.values():
        wheels.sort(key=lambda item: item.version, reverse=True)
    return usable, rejected


def resolve(requirements: list, usable: dict[str, list[Wheel]], rejected: dict[str, list[str]], embed: Embed) -> list[Wheel]:
    """从 requirements 出发把依赖一层层找齐。缺的、版本对不上的一次列全。"""
    canonicalize = _packaging().utils.canonicalize_name
    env = marker_env(embed)
    target = getattr(embed, "label", None) or f"Python {embed.python[0]}.{embed.python[1]}（64 位 Windows）"
    chosen: dict[str, Wheel] = {}
    missing: list[str] = []
    mismatched: list[str] = []
    queue = [(item, "runner/requirements.txt", ("",)) for item in requirements]
    seen: set[tuple[str, str]] = set()
    while queue:
        requirement, wanted_by, extras = queue.pop(0)
        if requirement.marker is not None:
            if not any(requirement.marker.evaluate({**env, "extra": extra}) for extra in extras):
                continue
        project = canonicalize(requirement.name)
        key = (project, ",".join(sorted(requirement.extras)))
        current = chosen.get(project)
        if current is not None:
            if not requirement.specifier.contains(current.version, prereleases=True):
                mismatched.append(f"{wanted_by} 要 {requirement}，目录里选中的是 {current.label}")
            if key in seen:
                continue
        else:
            fits = [item for item in usable.get(project, []) if requirement.specifier.contains(item.version, prereleases=True)]
            if not fits:
                if usable.get(project):
                    have = "、".join(item.label for item in usable[project])
                    mismatched.append(f"{wanted_by} 要 {requirement}，目录里只有 {have}")
                elif rejected.get(project):
                    mismatched.append(f"{'、'.join(rejected[project])} 不是给 {target} 用的")
                else:
                    missing.append(f"{requirement.name}（{wanted_by} 要用）")
                continue
            current = fits[0]
            chosen[project] = current
        seen.add(key)
        wanted_extras = tuple(sorted(requirement.extras)) or ("",)
        queue.extend((item, current.label, wanted_extras) for item in current.requires)
    problems = []
    if mismatched:
        problems.append("轮子和嵌入式发行版的版本不匹配：\n  " + "\n  ".join(dict.fromkeys(mismatched)))
    if missing:
        problems.append("轮子不齐，缺：\n  " + "\n  ".join(dict.fromkeys(missing)))
    if problems:
        raise PackError("\n".join(problems) + "\n" + HOW_TO_GET)
    return sorted(chosen.values(), key=lambda item: item.project)


def unpack_wheel(wheel: Wheel) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """把一个轮子解开。返回（放进 site-packages 的文件，许可证文本）。路径都是相对路径，用正斜杠。"""
    files: dict[str, bytes] = {}
    licenses: dict[str, bytes] = {}
    strange: list[str] = []
    with zipfile.ZipFile(wheel.path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename
            _check_member(name, wheel.label)
            parts = name.split("/")
            target = name
            if parts[0].endswith(".data") and len(parts) > 2:
                if parts[1] in ("purelib", "platlib"):
                    target = "/".join(parts[2:])
                elif parts[1] == "headers":
                    # 给 C 扩展编译用的头文件，运行时用不到。
                    continue
                else:
                    strange.append(name)
                    continue
            content = archive.read(info)
            files[target] = content
            if parts[0] == wheel.dist_info:
                inner = parts[1:]
                if inner[0] == "licenses" and len(inner) > 1:
                    licenses["/".join(inner[1:])] = content
                elif len(inner) == 1 and LICENSE_NAME.match(inner[0]):
                    licenses[inner[0]] = content
    if strange:
        shown = "、".join(strange[:5])
        raise PackError(f"{wheel.label} 里有打包工具处理不了的内容（{shown}），不能悄悄漏掉，先看它是做什么用的")
    return files, licenses


def normalize_cmd(raw: bytes, name: str) -> bytes:
    """批处理文件：只能有 ASCII 字符（中文交给 PowerShell 脚本），换行统一成 CRLF。"""
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise PackError(f"{name} 里只能有 ASCII 字符，第 {exc.start} 个字节不是") from exc
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def normalize_ps1(raw: bytes, name: str) -> bytes:
    """PowerShell 脚本：UTF-8 带 BOM（Windows 自带的 PowerShell 5.1 没有 BOM 会把中文读坏），换行统一成 CRLF。"""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PackError(f"{name} 不是 UTF-8 编码") from exc
    return BOM + text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")


def clean_server(server: str) -> str:
    value = server.strip().rstrip("/")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        raise PackError(f"--server 要写成 https://你的域名 这样的地址，现在是：{server}")
    return value


def stage_scripts(windows_dir: Path, server: str = "") -> dict[str, bytes]:
    """安装.cmd 和 scripts/ 下的脚本，编码和换行都整理好。填了服务器地址就多一个 scripts/server.txt。"""
    wanted = [windows_dir / INSTALL_CMD] + [windows_dir / "scripts" / name for name in SCRIPTS]
    missing = [str(path.relative_to(windows_dir)) for path in wanted if not path.is_file()]
    if missing:
        raise PackError(f"安装脚本不齐，{windows_dir} 下缺：{'、'.join(missing)}")
    staged = {INSTALL_CMD: normalize_cmd(wanted[0].read_bytes(), INSTALL_CMD)}
    for path in wanted[1:]:
        staged[f"scripts/{path.name}"] = normalize_ps1(path.read_bytes(), path.name)
    if server:
        staged["scripts/server.txt"] = (clean_server(server) + "\r\n").encode("utf-8")
    return staged


def stage_app(runner_dir: Path) -> dict[str, bytes]:
    """执行端源码：只有 mkrunner 这个包，不带测试、假站点和编译缓存。"""
    package = runner_dir / "mkrunner"
    staged = {}
    for path in sorted(package.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
            continue
        staged[f"app/mkrunner/{path.relative_to(package).as_posix()}"] = path.read_bytes()
    if "app/mkrunner/__main__.py" not in staged:
        raise PackError(f"{package} 里没有 __main__.py，这不是执行端的源码目录")
    return staged


def pth_content(embed: Embed) -> bytes:
    """让包里的 Python 找得到 site-packages 和 app；有这个文件时它不读任何环境变量，也不看电脑上别的 Python。"""
    tag = f"{embed.python[0]}{embed.python[1]}"
    return f"python{tag}.zip\r\n.\r\n..\\site-packages\r\n..\\app\r\n".encode("ascii")


def licenses_readme(embed: Embed, wheels: list[Wheel]) -> bytes:
    lines = [
        "这个文件夹里是脉客助手用到的 Python 和每个第三方库的许可证原文。",
        "",
        f"Python-{embed.full_version}：Python 运行环境（嵌入式发行版）",
    ]
    lines.extend(f"{wheel.dist_info[:-len('.dist-info')]}：随包分发，没有改动" for wheel in wheels)
    lines.extend(
        [
            "ported-sources：页面操作流程参考并改写过的开源项目，各自的许可证",
            "",
            "patchright 自带一个 Node.js 运行环境和 Playwright 驱动，它们的许可证和第三方声明在",
            "site-packages\\patchright\\driver\\LICENSE 和 site-packages\\patchright\\driver\\package\\ThirdPartyNotices.txt。",
        ]
    )
    return BOM + "\r\n".join(lines + [""]).encode("utf-8")


def build_entries(embed: Embed, wheels: list[Wheel], runner_dir: Path, windows_dir: Path, server: str = "") -> dict[str, bytes]:
    """包里的全部文件：相对「脉客助手/」的路径 → 内容。"""
    version = runner_version(runner_dir)
    entries = stage_scripts(windows_dir, server)
    entries.update(stage_app(runner_dir))
    entries["VERSION"] = (version + "\n").encode("ascii")
    for name, content in embed.files.items():
        entries[f"runtime/{name}"] = pth_content(embed) if name == embed.pth_name else content
    entries[f"LICENSES/Python-{embed.full_version}/LICENSE.txt"] = embed.files["LICENSE.txt"]
    without_license = []
    clashes = []
    for wheel in wheels:
        files, licenses = unpack_wheel(wheel)
        if not any(LICENSE_BODY.match(name.split("/")[-1]) for name in licenses):
            without_license.append(wheel.label)
        for name, content in files.items():
            target = f"site-packages/{name}"
            if entries.get(target, content) != content:
                clashes.append(f"{name}（{wheel.label}）")
            entries[target] = content
        folder = wheel.dist_info[:-len(".dist-info")]
        for name, content in licenses.items():
            entries[f"LICENSES/{folder}/{name}"] = content
    if without_license:
        raise PackError("这些库的轮子里找不到许可证文本，不能随包分发：\n  " + "\n  ".join(without_license))
    if clashes:
        raise PackError("两个轮子要往同一个位置放不同的文件：\n  " + "\n  ".join(clashes[:10]))
    ported = runner_dir / "licenses"
    if ported.is_dir():
        for path in sorted(ported.iterdir()):
            if path.is_file():
                entries[f"LICENSES/ported-sources/{path.name}"] = path.read_bytes()
    entries["LICENSES/README.txt"] = licenses_readme(embed, wheels)
    return entries


def write_zip(target: Path, entries: dict[str, bytes]) -> None:
    """按路径排序、固定时间戳写出压缩包。先写到临时文件再改名，下载目录里不会出现写了一半的包。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(f"{TOP}/{name}", date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            archive.writestr(info, entries[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    os.replace(partial, target)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def update_latest(
    out_dir: Path,
    version: str,
    *,
    file: str | None = None,
    sha256: str | None = None,
    size: int | None = None,
    mac: dict | None = None,
) -> dict:
    """写 runner-latest.json。同一版本再打包时保留另一套系统的条目；版本变了就丢掉旧条目。"""
    path = out_dir / LATEST
    previous: dict = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            loaded = {}
        if isinstance(loaded, dict) and str(loaded.get("version") or "") == version:
            previous = loaded
    data: dict = {"version": version}
    if file is not None:
        data["file"] = file
        data["sha256"] = sha256
        data["size"] = size
    elif isinstance(previous.get("file"), str):
        data["file"] = previous["file"]
        data["sha256"] = previous.get("sha256")
        data["size"] = previous.get("size")
    mac_items = [item for item in (previous.get("mac") or []) if isinstance(item, dict)]
    if mac is not None:
        mac_items = [item for item in mac_items if item.get("arch") != mac.get("arch")]
        mac_items.append(mac)
        mac_items.sort(key=lambda item: str(item.get("arch") or ""))
    if mac_items:
        data["mac"] = mac_items
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def pack(
    embed_path: Path,
    wheels_dir: Path,
    out_dir: Path,
    server: str = "",
    runner_dir: Path = RUNNER_DIR,
    windows_dir: Path = WINDOWS_DIR,
) -> dict:
    """打包并写 runner-latest.json。返回 {version, file, sha256, size, path, files, python, wheels}。"""
    embed = read_embed(embed_path)
    usable, rejected = scan_wheels(wheels_dir, embed)
    wheels = resolve(read_requirements(runner_dir / "requirements.txt"), usable, rejected, embed)
    entries = build_entries(embed, wheels, runner_dir, windows_dir, server)
    version = runner_version(runner_dir)
    target = out_dir / f"maike-runner-win-{version}.zip"
    write_zip(target, entries)
    with zipfile.ZipFile(target) as archive:
        broken = archive.testzip()
    if broken:
        raise PackError(f"写出来的包校验没过，坏的是：{broken}")
    latest = update_latest(
        out_dir,
        version,
        file=target.name,
        sha256=file_sha256(target),
        size=target.stat().st_size,
    )
    return {
        "version": version,
        "file": target.name,
        "sha256": latest["sha256"],
        "size": latest["size"],
        "path": target,
        "files": len(entries),
        "python": embed.full_version,
        "wheels": [item.label for item in wheels],
    }


VERIFY_CODE = (
    "import json, subprocess, sys;"
    "import mkrunner, httpx, greenlet;"
    "from patchright._impl._driver import compute_driver_executable;"
    "node, cli = compute_driver_executable();"
    "out = subprocess.run([node, cli, '--version'], capture_output=True, text=True, timeout=60);"
    "print(json.dumps({'version': mkrunner.__version__, 'driver': out.stdout.strip(), 'code': out.returncode,"
    " 'prefix': sys.prefix, 'path': sys.path}))"
)


def verify(package: Path, version: str) -> str:
    """把刚打好的包解到临时目录，用包里自己的 Python 跑一遍：模块都导得进来，浏览器驱动起得来。只在 Windows 上能做。"""
    if sys.platform != "win32":
        raise PackError("--verify 要运行包里的 Windows 程序，只能在 Windows 上做")
    with tempfile.TemporaryDirectory(prefix="maike-pack-") as folder:
        with zipfile.ZipFile(package) as archive:
            archive.extractall(folder)
        root = Path(folder) / TOP
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("PYTHON", "MK_"))}
        env["MK_RUNNER_HOME"] = str(Path(folder) / "home")
        python = str(root / "runtime" / "python.exe")
        checked = subprocess.run(
            [python, "-X", "utf8", "-c", VERIFY_CODE], cwd=folder, env=env, capture_output=True, timeout=180
        )
        if checked.returncode != 0:
            raise PackError("包里的 Python 跑不起来：\n" + checked.stderr.decode("utf-8", errors="replace")[-2000:])
        report = json.loads(checked.stdout.decode("utf-8").strip().splitlines()[-1])
        if report["version"] != version or report["code"] != 0 or not report["driver"]:
            raise PackError(f"包里的程序和预期对不上：{report}")
        outside = [item for item in report["path"] if not Path(item).resolve().is_relative_to(root.resolve())]
        if outside:
            raise PackError(f"包里的 Python 还在找包外面的目录：{outside}")
        status = subprocess.run(
            [python, "-X", "utf8", "-m", "mkrunner", "status", "--json"], cwd=folder, env=env, capture_output=True, timeout=120
        )
        if status.returncode != 0:
            raise PackError("包里的脉客助手查不了状态：\n" + status.stderr.decode("utf-8", errors="replace")[-2000:])
        if json.loads(status.stdout.decode("utf-8").strip().splitlines()[-1])["version"] != version:
            raise PackError("包里的脉客助手版本号不对")
        return str(report["driver"])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pack_runner.py",
        description="把执行端打成 Windows 安装包「脉客助手」。本工具不联网，两样输入要先准备好。",
        epilog=HOW_TO_GET,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--python-embed", default="", help="Python 官方嵌入式发行版 zip 的路径（64 位）")
    parser.add_argument("--wheels", default="", help="放轮子的目录：runner/requirements.txt 的全部依赖，win_amd64")
    parser.add_argument("--server", default="", help="控制面的公开地址，写进包里，商家安装时不用填；不填则安装窗口会多一个地址输入框")
    parser.add_argument("--out", default=str(OUT_DIR), help="输出目录，默认 var/dist")
    parser.add_argument("--verify", action="store_true", help="打完后把包解到临时目录，用包里的 Python 实际跑一遍（只在 Windows 上）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.python_embed or not args.wheels:
        print("要同时给出 --python-embed 和 --wheels。\n" + HOW_TO_GET)
        return 2
    try:
        result = pack(Path(args.python_embed), Path(args.wheels), Path(args.out), args.server)
        print(f"{result['path']}")
        print(f"  版本 {result['version']}，{result['files']} 个文件，{result['size'] / 1024 / 1024:.1f} MB")
        print(f"  sha256 {result['sha256']}")
        print(f"  Python {result['python']}；随包的库：{'、'.join(result['wheels'])}")
        if args.server and not args.server.strip().lower().startswith("https://"):
            print("  提醒：--server 不是 https 地址，只适合本机测试")
        if not args.server:
            print("  提醒：没有填 --server，商家安装时要自己输入服务器地址")
        if args.verify:
            driver = verify(result["path"], result["version"])
            print(f"  已用包里的 Python 实际跑过：模块齐全，浏览器驱动 {driver}")
    except PackError as exc:
        print(f"打包失败：{exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
