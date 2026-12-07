"""安装包相关测试共用的东西：载入打包工具，现造假的嵌入式发行版、假轮子和一份够用的假安装包。"""

from __future__ import annotations

import importlib.util
import struct
import sys
import zipfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
RUNNER_DIR = PROJECT / "runner"
WINDOWS_DIR = PROJECT / "deploy" / "windows"
DIST_DIR = PROJECT / "var" / "dist"
TOP = "脉客助手"


def load_packer():
    """tools/pack_runner.py 不在任何包里，按路径载入。"""
    if "pack_runner" in sys.modules:
        return sys.modules["pack_runner"]
    spec = importlib.util.spec_from_file_location("pack_runner", PROJECT / "tools" / "pack_runner.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["pack_runner"] = module
    spec.loader.exec_module(module)
    return module


def fake_exe(machine=0x8664) -> bytes:
    """只有文件头的假可执行文件，够打包工具判断是不是 64 位。"""
    data = bytearray(0x80)
    data[0:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x40)
    data[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<H", data, 0x44, machine)
    return bytes(data)


def fake_embed(folder: Path, tag="313", patch="5", machine=0x8664, name=None) -> Path:
    path = folder / (name or f"python-{tag[0]}.{tag[1:]}.{patch}-embed-amd64.zip")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("python.exe", fake_exe(machine))
        archive.writestr("pythonw.exe", fake_exe(machine))
        archive.writestr(f"python{tag}.dll", b"dll")
        archive.writestr(f"python{tag}.zip", b"stdlib")
        archive.writestr(f"python{tag}._pth", f"python{tag}.zip\n.\n\n# Uncomment to run site.main() automatically\n#import site\n")
        archive.writestr("_socket.pyd", b"pyd")
        archive.writestr("LICENSE.txt", "PSF LICENSE AGREEMENT（假的，测试用）".encode("utf-8"))
    return path


def fake_wheel(folder: Path, name: str, version: str, tag="py3-none-any", requires=(), license_text="MIT License", extra=None) -> Path:
    """现造一个轮子。extra 是额外要放进去的文件 {路径: 内容}。license_text 为空时不带许可证。"""
    folder.mkdir(parents=True, exist_ok=True)
    module = name.replace("-", "_")
    info = f"{module}-{version}.dist-info"
    metadata = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    metadata.extend(f"Requires-Dist: {item}" for item in requires)
    path = folder / f"{module}-{version}-{tag}.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{module}/__init__.py", f'__version__ = "{version}"\n')
        archive.writestr(f"{info}/METADATA", "\n".join(metadata) + "\n\n说明文字\n")
        archive.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\n")
        archive.writestr(f"{info}/RECORD", "")
        if license_text:
            archive.writestr(f"{info}/licenses/LICENSE", license_text)
        for member, content in (extra or {}).items():
            archive.writestr(member, content)
    return path


def fake_runner(folder: Path, requirements: str, version="1.2.3") -> Path:
    """一个最小的执行端源码目录：requirements.txt、mkrunner 包、移植来源的许可证。"""
    package = folder / "mkrunner"
    (package / "adapters").mkdir(parents=True)
    (package / "__pycache__").mkdir()
    (package / "__init__.py").write_text(f'"""假的执行端。"""\n\n__version__ = "{version}"\n', encoding="utf-8")
    (package / "__main__.py").write_text("print('ok')\n", encoding="utf-8")
    (package / "adapters" / "selectors.json").write_text("{}", encoding="utf-8")
    (package / "__pycache__" / "__init__.cpython-313.pyc").write_bytes(b"cache")
    (folder / "licenses").mkdir()
    (folder / "licenses" / "upstream.LICENSE").write_text("Apache License 2.0", encoding="utf-8")
    (folder / "requirements.txt").write_text(requirements, encoding="utf-8")
    return folder


def stage_package(folder: Path, server="", version=None) -> Path:
    """在 folder 下摆一份「够用的假包」：真的安装脚本和真的执行端源码，没有 runtime 和 site-packages。

    安装脚本要靠环境变量 MK_PYTHON 借用本机的 Python 才跑得起来。version 不为空时把包里的版本号改掉，
    这样能看出跑起来的确实是装进去的那一份，而不是源码目录里的。
    """
    packer = load_packer()
    entries = packer.stage_scripts(WINDOWS_DIR, server)
    entries.update(packer.stage_app(RUNNER_DIR))
    real = packer.runner_version(RUNNER_DIR)
    if version:
        source = entries["app/mkrunner/__init__.py"].decode("utf-8")
        assert real in source
        entries["app/mkrunner/__init__.py"] = source.replace(f'"{real}"', f'"{version}"').encode("utf-8")
    entries["VERSION"] = ((version or real) + "\n").encode("ascii")
    root = folder / TOP
    for name, content in entries.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return root
