"""把执行端打成 Mac 安装包「脉客助手」。

在 Windows 上打包，不在这台电脑上运行里面的 Python。Apple 芯片和 Intel 各打一份。

用法（在 marketing/ 下）::

    python tools/pack_runner_mac.py --python <install_only.tar.gz> --wheels <轮子目录> --arch arm64 --server https://你的域名
    python tools/pack_runner_mac.py --python <install_only.tar.gz> --wheels <轮子目录> --arch x64 --server https://你的域名

先打 Windows 包（tools/pack_runner.py），再打这两份。三份的版本号都是 runner/mkrunner/__init__.py 里的 __version__。
runner-latest.json 里 Windows 仍是 file/sha256/size，Mac 写在 mac 数组。同一版本再打时互相保留。
"""

from __future__ import annotations

import argparse
import stat
import struct
import sys
import tarfile
import zipfile
from pathlib import Path

from pack_runner import (
    FIXED_TIME,
    LATEST,
    OUT_DIR,
    ROOT,
    RUNNER_DIR,
    TOP,
    Embed,
    PackError,
    clean_server,
    file_sha256,
    read_requirements,
    resolve,
    runner_version,
    scan_wheels,
    stage_app,
    unpack_wheel,
    update_latest,
)

MAC_DIR = ROOT / "deploy" / "mac"
COMMANDS = ("安装.command", "状态.command", "卸载.command")
SHELLS = ("common.sh", "install.sh", "status.sh", "uninstall.sh", "run.sh")
CPU_ARM64 = 0x0100000C
CPU_X86_64 = 0x01000007
ARCHES = {
    "arm64": {
        "cpu": CPU_ARM64,
        "machine": "arm64",
        "platforms": ["macosx_11_0_arm64", "macosx_11_0_universal2"],
        "label": "Python 3.13（Apple 芯片的 Mac）",
        "filename_ok": ("aarch64", "arm64"),
        "filename_bad": ("x86_64",),
    },
    "x64": {
        "cpu": CPU_X86_64,
        "machine": "x86_64",
        "platforms": ["macosx_11_0_x86_64", "macosx_10_13_x86_64", "macosx_11_0_universal2"],
        "label": "Python 3.13（Intel 芯片的 Mac）",
        "filename_ok": ("x86_64",),
        "filename_bad": ("aarch64", "arm64"),
    },
}


def macho_cpu(data: bytes) -> int | None:
    if len(data) < 8:
        return None
    if data[:4] == b"\xcf\xfa\xed\xfe":
        return struct.unpack_from("<I", data, 4)[0]
    if data[:4] == b"\xfe\xed\xfa\xcf":
        return struct.unpack_from(">I", data, 4)[0]
    return None


def python_version_from_name(path: Path) -> str:
    import re

    found = re.search(r"cpython-(\d+\.\d+\.\d+)", path.name)
    if not found:
        raise PackError(f"{path.name} 的文件名里没有 cpython-x.y.z，看不出 Python 版本")
    version = found.group(1)
    if not version.startswith("3.13."):
        raise PackError(f"{path.name} 不是 Python 3.13，和执行端的轮子对不上")
    return version


def read_python_tree(path: Path, arch: str) -> tuple[dict[str, bytes], dict[str, int], dict[str, str], str]:
    """读 install_only 压缩包。返回（文件内容，权限，符号链接，Python 版本）。路径相对于安装包根。"""
    spec = ARCHES[arch]
    name = path.name.lower()
    if any(token in name for token in spec["filename_bad"]):
        raise PackError(f"{path.name} 的文件名是另一套芯片的，--arch 是 {arch}")
    if not any(token in name for token in spec["filename_ok"]):
        raise PackError(f"{path.name} 的文件名里看不出是不是 {arch}")
    version = python_version_from_name(path)
    files: dict[str, bytes] = {}
    modes: dict[str, int] = {}
    links: dict[str, str] = {}
    try:
        archive = tarfile.open(path)
    except tarfile.TarError as exc:
        raise PackError(f"{path.name} 解不开，要的是 python-build-standalone 的 install_only.tar.gz") from exc
    with archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            raw = member.name
            if raw.startswith("./"):
                raw = raw[2:]
            if not raw.startswith("python/") or ".." in raw.split("/"):
                raise PackError(f"{path.name} 里有意料之外的路径：{member.name}")
            rel = "runtime/" + raw[len("python/"):]
            if not rel or rel.endswith("/"):
                continue
            if member.issym():
                links[rel] = member.linkname
                modes[rel] = stat.S_IFLNK | 0o777
                continue
            if member.islnk():
                raise PackError(f"{path.name} 里有硬链接，打包工具还不会处理：{member.name}")
            if not member.isfile():
                continue
            handle = archive.extractfile(member)
            if handle is None:
                raise PackError(f"{path.name} 里读不出：{member.name}")
            files[rel] = handle.read()
            base = stat.S_IMODE(member.mode)
            if base & 0o111:
                base |= 0o755
            else:
                base |= 0o644
            modes[rel] = stat.S_IFREG | base
    needed = (
        "runtime/bin/python3.13",
        "runtime/lib/libpython3.13.dylib",
        "runtime/lib/python3.13/LICENSE.txt",
    )
    missing = [item for item in needed if item not in files]
    if missing:
        raise PackError(f"{path.name} 里缺这些文件：{'、'.join(missing)}")
    if "runtime/bin/python3" not in links:
        raise PackError(f"{path.name} 里 python3 不是指向 python3.13 的符号链接")
    cpu = macho_cpu(files["runtime/bin/python3.13"])
    if cpu != spec["cpu"]:
        raise PackError(f"{path.name} 里的 python3.13 不是 {arch} 的程序")
    return files, modes, links, version


def mac_embed(version: str, arch: str) -> Embed:
    spec = ARCHES[arch]
    embed = Embed(files={}, python=(3, 13), full_version=version, pth_name="")
    embed.system = "Darwin"
    embed.machine = spec["machine"]
    embed.platforms = list(spec["platforms"])
    embed.label = spec["label"]
    return embed


def normalize_shell(raw: bytes, name: str) -> bytes:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PackError(f"{name} 不是 UTF-8 编码") from exc
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("#!"):
        raise PackError(f"{name} 第一行要是 #!")
    if not text.endswith("\n"):
        text += "\n"
    return text.encode("utf-8")


def stage_mac_scripts(server: str) -> tuple[dict[str, bytes], dict[str, int]]:
    wanted = [MAC_DIR / name for name in COMMANDS] + [MAC_DIR / "scripts" / name for name in SHELLS]
    missing = [str(path.relative_to(MAC_DIR)) for path in wanted if not path.is_file()]
    if missing:
        raise PackError(f"Mac 安装脚本不齐，缺：{'、'.join(missing)}")
    files: dict[str, bytes] = {}
    modes: dict[str, int] = {}
    for path in wanted:
        rel = path.name if path.parent == MAC_DIR else f"scripts/{path.name}"
        files[rel] = normalize_shell(path.read_bytes(), rel)
        modes[rel] = stat.S_IFREG | 0o755
    if server:
        files["scripts/server.txt"] = (clean_server(server) + "\n").encode("utf-8")
        modes["scripts/server.txt"] = stat.S_IFREG | 0o644
    return files, modes


def wheel_exec_modes(wheel) -> dict[str, int]:
    """轮子里本来就能执行的文件（例如 patchright 的 node），装到 Mac 上要保留执行权限。"""
    modes: dict[str, int] = {}
    with zipfile.ZipFile(wheel.path) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            unix = info.external_attr >> 16
            if not unix & 0o111:
                continue
            parts = info.filename.split("/")
            target = info.filename
            if parts[0].endswith(".data") and len(parts) > 2:
                if parts[1] in ("purelib", "platlib"):
                    target = "/".join(parts[2:])
                else:
                    continue
            modes[f"site-packages/{target}"] = stat.S_IFREG | 0o755
    return modes


def mac_readme(version: str, wheels) -> bytes:
    lines = [
        "这个文件夹里是脉客助手用到的 Python 和每个第三方库的许可证原文。",
        "",
        f"Python-{version}：Python 运行环境（python-build-standalone 的 install_only，原样分发）",
        "这棵树里还带着它自己的 pip，执行端不用，许可证留在运行环境里面。",
    ]
    lines.extend(f"{wheel.dist_info[:-len('.dist-info')]}：随包分发，没有改动" for wheel in wheels)
    lines.extend(
        [
            "ported-sources：页面操作流程参考并改写过的开源项目，各自的许可证",
            "",
            "patchright 自带一个 Node.js 运行环境和 Playwright 驱动，它们的许可证和第三方声明在",
            "site-packages/patchright/driver/LICENSE 和 site-packages/patchright/driver/package/ThirdPartyNotices.txt。",
            "",
        ]
    )
    return "\n".join(lines).encode("utf-8")


def build_entries(python_tar: Path, wheels_dir: Path, arch: str, server: str) -> tuple[dict[str, bytes], dict[str, int], dict[str, str], str, list]:
    tree, modes, links, version = read_python_tree(python_tar, arch)
    embed = mac_embed(version, arch)
    usable, rejected = scan_wheels(wheels_dir, embed)
    wheels = resolve(read_requirements(RUNNER_DIR / "requirements.txt"), usable, rejected, embed)
    files, script_modes = stage_mac_scripts(server)
    modes.update(script_modes)
    app = stage_app(RUNNER_DIR)
    for name, content in app.items():
        files[name] = content
        modes[name] = stat.S_IFREG | 0o644
    files.update(tree)
    runner = runner_version(RUNNER_DIR)
    files["VERSION"] = (runner + "\n").encode("ascii")
    modes["VERSION"] = stat.S_IFREG | 0o644
    files["ARCH"] = (arch + "\n").encode("ascii")
    modes["ARCH"] = stat.S_IFREG | 0o644
    pth = "runtime/lib/python3.13/site-packages/maike.pth"
    files[pth] = b"../../../../site-packages\n../../../../app\n"
    modes[pth] = stat.S_IFREG | 0o644
    files[f"LICENSES/Python-{version}/LICENSE.txt"] = files["runtime/lib/python3.13/LICENSE.txt"]
    modes[f"LICENSES/Python-{version}/LICENSE.txt"] = stat.S_IFREG | 0o644
    without_license = []
    clashes = []
    for wheel in wheels:
        packed, licenses = unpack_wheel(wheel)
        if not licenses:
            without_license.append(wheel.label)
        for name, content in packed.items():
            target = f"site-packages/{name}"
            if files.get(target, content) != content:
                clashes.append(f"{name}（{wheel.label}）")
            files[target] = content
            modes.setdefault(target, stat.S_IFREG | 0o644)
        modes.update(wheel_exec_modes(wheel))
        folder = wheel.dist_info[: -len(".dist-info")]
        for name, content in licenses.items():
            target = f"LICENSES/{folder}/{name}"
            files[target] = content
            modes[target] = stat.S_IFREG | 0o644
    if without_license:
        raise PackError("这些库的轮子里找不到许可证文本，不能随包分发：\n  " + "\n  ".join(without_license))
    if clashes:
        raise PackError("两个轮子要往同一个位置放不同的文件：\n  " + "\n  ".join(clashes[:10]))
    ported = RUNNER_DIR / "licenses"
    if ported.is_dir():
        for path in sorted(ported.iterdir()):
            if path.is_file():
                target = f"LICENSES/ported-sources/{path.name}"
                files[target] = path.read_bytes()
                modes[target] = stat.S_IFREG | 0o644
    files["LICENSES/README.txt"] = mac_readme(version, wheels)
    modes["LICENSES/README.txt"] = stat.S_IFREG | 0o644
    return files, modes, links, version, wheels


def write_zip(target: Path, files: dict[str, bytes], modes: dict[str, int], links: dict[str, str]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    names = sorted(set(files) | set(links))
    with zipfile.ZipFile(partial, "w") as archive:
        for name in names:
            info = zipfile.ZipInfo(f"{TOP}/{name}", date_time=FIXED_TIME)
            info.create_system = 3
            info.flag_bits |= 0x800
            if name in links:
                info.compress_type = zipfile.ZIP_STORED
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, links[name].encode("utf-8"))
                continue
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = modes.get(name, stat.S_IFREG | 0o644) << 16
            archive.writestr(info, files[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    import os

    os.replace(partial, target)


def inspect_package(package: Path, arch: str, version: str) -> None:
    """不运行程序，只核对包的结构、芯片和执行权限。"""
    spec = ARCHES[arch]
    with zipfile.ZipFile(package) as archive:
        broken = archive.testzip()
        if broken:
            raise PackError(f"写出来的包校验没过，坏的是：{broken}")
        names = set(archive.namelist())
        prefix = f"{TOP}/"
        needed = [
            f"{prefix}安装.command",
            f"{prefix}scripts/install.sh",
            f"{prefix}scripts/run.sh",
            f"{prefix}runtime/bin/python3.13",
            f"{prefix}runtime/bin/python3",
            f"{prefix}runtime/lib/python3.13/site-packages/maike.pth",
            f"{prefix}app/mkrunner/__main__.py",
            f"{prefix}ARCH",
            f"{prefix}VERSION",
        ]
        missing = [name for name in needed if name not in names]
        if missing:
            raise PackError("包里缺文件：\n  " + "\n  ".join(missing))
        if any("__pycache__" in name or name.endswith(".pyc") for name in names if "/runtime/lib/python3.13/" not in name and name.startswith(f"{prefix}app/")):
            raise PackError("执行端源码里带了编译缓存")
        command = archive.read(f"{prefix}安装.command")
        if b"\r" in command or not command.startswith(b"#!/bin/bash\n"):
            raise PackError("安装.command 不是 Unix 换行，或第一行不是 #!")
        mode = archive.getinfo(f"{prefix}安装.command").external_attr >> 16
        if not mode & 0o111:
            raise PackError("安装.command 没有执行权限，双击打不开")
        link = archive.getinfo(f"{prefix}runtime/bin/python3")
        if not stat.S_ISLNK(link.external_attr >> 16):
            raise PackError("runtime/bin/python3 应该是符号链接")
        if archive.read(link) != b"python3.13":
            raise PackError("runtime/bin/python3 没有指向 python3.13")
        cpu = macho_cpu(archive.read(f"{prefix}runtime/bin/python3.13"))
        if cpu != spec["cpu"]:
            raise PackError("包里的 Python 芯片和 --arch 不一致")
        if archive.read(f"{prefix}ARCH") != (arch + "\n").encode("ascii"):
            raise PackError("ARCH 文件和 --arch 不一致")
        if archive.read(f"{prefix}VERSION") != (version + "\n").encode("ascii"):
            raise PackError("VERSION 和执行端版本不一致")
        pth = archive.read(f"{prefix}runtime/lib/python3.13/site-packages/maike.pth")
        if pth != b"../../../../site-packages\n../../../../app\n":
            raise PackError("maike.pth 的相对路径不对，装上之后会找不到执行端")
        node = archive.getinfo(f"{prefix}site-packages/patchright/driver/node")
        if not (node.external_attr >> 16) & 0o111:
            raise PackError("patchright 的 node 没有执行权限")


def pack(python_tar: Path, wheels_dir: Path, arch: str, out_dir: Path, server: str = "") -> dict:
    if arch not in ARCHES:
        raise PackError("--arch 只能是 arm64 或 x64")
    if not python_tar.is_file():
        raise PackError(f"找不到 Python 安装树：{python_tar}")
    files, modes, links, py_version, wheels = build_entries(python_tar, wheels_dir, arch, server)
    version = runner_version(RUNNER_DIR)
    target = out_dir / f"maike-runner-mac-{arch}-{version}.zip"
    write_zip(target, files, modes, links)
    inspect_package(target, arch, version)
    digest = file_sha256(target)
    latest = update_latest(
        out_dir,
        version,
        mac={"arch": arch, "file": target.name, "sha256": digest, "size": target.stat().st_size},
    )
    return {
        "version": version,
        "arch": arch,
        "file": target.name,
        "sha256": digest,
        "size": target.stat().st_size,
        "path": target,
        "python": py_version,
        "wheels": [item.label for item in wheels],
        "latest": latest,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="打脉客助手的 Mac 安装包")
    parser.add_argument("--python", required=True, help="python-build-standalone 的 install_only.tar.gz")
    parser.add_argument("--wheels", required=True, help="这一套芯片的轮子目录")
    parser.add_argument("--arch", required=True, choices=sorted(ARCHES))
    parser.add_argument("--server", default="", help="控制面地址，写进 scripts/server.txt")
    parser.add_argument("--out", default=str(OUT_DIR))
    return parser


def main(argv: list[str] | None = None) -> int:
    # 让 `python tools/pack_runner_mac.py` 找得到同目录的 pack_runner.py
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    args = build_parser().parse_args(argv)
    try:
        result = pack(Path(args.python), Path(args.wheels), args.arch, Path(args.out), args.server)
    except PackError as exc:
        print(f"打包失败：{exc}", file=sys.stderr)
        return 1
    print(f"已写出 {result['path']}")
    print(f"版本 {result['version']}  {result['arch']}  Python {result['python']}")
    print(f"大小 {result['size']}  校验 {result['sha256']}")
    print("轮子：" + "、".join(result["wheels"]))
    if "file" not in result["latest"]:
        print("runner-latest.json 里还没有 Windows 安装包。先运行 tools/pack_runner.py，版本要一样。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
