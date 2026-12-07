"""打包工具（契约第 24.7 节）：用现造的假嵌入式发行版和假轮子跑通；输入不齐、版本对不上、缺许可证都要明确失败。"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile

import pytest

from tests.packing import PROJECT, RUNNER_DIR, TOP, WINDOWS_DIR, fake_embed, fake_runner, fake_wheel, load_packer

packer = load_packer()

REQUIREMENTS = "# 测试用\nalpha==1.0\nbeta>=2  # 带二进制的那个\n"
UNPACK_HINT = "请先把压缩包整个解压出来，再双击解压出来的文件夹里的「安装」。"


@pytest.fixture
def inputs(tmp_path):
    """一套齐全的输入：alpha 依赖 gamma（只在 Windows 上要）和两个用不到的库；beta 是带二进制的轮子。"""
    wheels = tmp_path / "wheels"
    fake_wheel(
        wheels,
        "alpha",
        "1.0",
        requires=['gamma>=1; sys_platform == "win32"', 'linux-only; sys_platform == "linux"', 'fancy; extra == "fancy"'],
    )
    fake_wheel(wheels, "gamma", "1.5", requires=["alpha"])
    fake_wheel(
        wheels,
        "beta",
        "2.1",
        tag="cp313-cp313-win_amd64",
        extra={
            "beta-2.1.data/purelib/beta_pure/__init__.py": "pure = True\n",
            "beta-2.1.data/platlib/beta_plat/_speed.pyd": b"binary",
            "beta-2.1.data/headers/beta.h": "/* 头文件 */",
            "beta/driver/node.exe": b"node",
        },
    )
    return {
        "embed": fake_embed(tmp_path),
        "wheels": wheels,
        "runner": fake_runner(tmp_path / "runner", REQUIREMENTS),
        "out": tmp_path / "out",
    }


def build(inputs, out=None, server="https://example.test/"):
    return packer.pack(inputs["embed"], inputs["wheels"], out or inputs["out"], server, inputs["runner"], WINDOWS_DIR)


def members(path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def test_pack_layout_and_latest_file(inputs):
    result = build(inputs)
    package = inputs["out"] / "maike-runner-win-1.2.3.zip"
    assert result["path"] == package and package.is_file()
    assert re.fullmatch(r"maike-runner-win-[A-Za-z0-9._-]+\.zip", package.name)
    files = members(package)
    assert all(name.startswith(TOP + "/") for name in files), "解压后只能有一个顶层目录"
    inner = {name[len(TOP) + 1:]: content for name, content in files.items()}

    # 脚本：批处理只有 ASCII；PowerShell 脚本带 BOM、CRLF 换行；服务器地址写进包里，去掉末尾的斜杠。
    inner["安装.cmd"].decode("ascii")
    assert b"\r\n" in inner["安装.cmd"] and b"\n" not in inner["安装.cmd"].replace(b"\r\n", b"")
    for name in ("common.ps1", "install.ps1", "status.ps1", "uninstall.ps1"):
        body = inner[f"scripts/{name}"]
        assert body.startswith(b"\xef\xbb\xbf")
        assert b"\n" not in body.replace(b"\r\n", b"")
        body.decode("utf-8-sig")
    assert inner["scripts/server.txt"].decode("utf-8").strip() == "https://example.test"

    # 运行环境：._pth 改写成能找到 site-packages 和 app，其余文件原样。
    assert inner["runtime/python313._pth"].decode("ascii").split("\r\n") == ["python313.zip", ".", "..\\site-packages", "..\\app", ""]
    assert inner["runtime/python.exe"][:2] == b"MZ" and inner["runtime/_socket.pyd"] == b"pyd"

    # 依赖闭包：gamma 是按条件带进来的；只在别的系统或别的附加项才要的库不在包里。
    assert inner["site-packages/alpha/__init__.py"] and inner["site-packages/gamma/__init__.py"]
    assert not any("linux_only" in name or "fancy" in name for name in inner)
    # .data 下的 purelib、platlib 平铺到 site-packages；头文件不带；轮子里别的目录（比如驱动）完整保留。
    assert inner["site-packages/beta_pure/__init__.py"] == b"pure = True\n"
    assert inner["site-packages/beta_plat/_speed.pyd"] == b"binary"
    assert inner["site-packages/beta/driver/node.exe"] == b"node"
    assert not any(name.endswith("beta.h") or ".data/" in name for name in inner)
    assert "site-packages/beta-2.1.dist-info/METADATA" in inner

    # 执行端源码：不带编译缓存。
    assert inner["app/mkrunner/__main__.py"] == (inputs["runner"] / "mkrunner" / "__main__.py").read_bytes()
    assert "app/mkrunner/adapters/selectors.json" in inner
    assert not any("__pycache__" in name or name.endswith(".pyc") for name in inner)
    assert inner["VERSION"] == b"1.2.3\n"

    # 许可证：Python、每个库、移植来源各一份，外加一个说明。
    assert "LICENSES/Python-3.13.5/LICENSE.txt" in inner
    for folder in ("alpha-1.0", "beta-2.1", "gamma-1.5"):
        assert inner[f"LICENSES/{folder}/LICENSE"] == b"MIT License"
    assert inner["LICENSES/ported-sources/upstream.LICENSE"] == b"Apache License 2.0"
    assert "alpha-1.0" in inner["LICENSES/README.txt"].decode("utf-8-sig")

    latest = json.loads((inputs["out"] / "runner-latest.json").read_text(encoding="utf-8"))
    assert set(latest) == {"version", "file", "sha256", "size"}
    assert latest["version"] == "1.2.3" and latest["file"] == package.name
    assert latest["size"] == package.stat().st_size
    assert latest["sha256"] == hashlib.sha256(package.read_bytes()).hexdigest()
    assert result["python"] == "3.13.5" and len(result["wheels"]) == 3


def test_pack_is_reproducible(inputs, tmp_path):
    first = build(inputs)
    second = build(inputs, out=tmp_path / "again")
    assert first["sha256"] == second["sha256"]
    assert first["path"].read_bytes() == second["path"].read_bytes()
    # 没填服务器地址时包里没有 server.txt，安装窗口会多一个地址输入框。
    third = build(inputs, out=tmp_path / "plain", server="")
    assert f"{TOP}/scripts/server.txt" not in members(third["path"])
    assert third["sha256"] != first["sha256"]


def test_missing_wheel_is_listed(inputs):
    (inputs["wheels"] / "gamma-1.5-py3-none-any.whl").unlink()
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    message = str(caught.value)
    assert "轮子不齐" in message and "gamma" in message and "pip download" in message
    assert not inputs["out"].exists(), "没打成功就不该留下半个包"


def test_missing_license_is_listed(inputs):
    (inputs["wheels"] / "gamma-1.5-py3-none-any.whl").unlink()
    fake_wheel(inputs["wheels"], "gamma", "1.5", license_text="")
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    assert "许可证" in str(caught.value) and "gamma-1.5-py3-none-any.whl" in str(caught.value)


def test_python_version_mismatch(inputs):
    (inputs["wheels"] / "beta-2.1-cp313-cp313-win_amd64.whl").unlink()
    fake_wheel(inputs["wheels"], "beta", "2.1", tag="cp312-cp312-win_amd64")
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    message = str(caught.value)
    assert "不匹配" in message and "beta-2.1-cp312-cp312-win_amd64.whl" in message and "Python 3.13" in message


def test_version_pin_not_satisfied(inputs):
    (inputs["wheels"] / "alpha-1.0-py3-none-any.whl").unlink()
    fake_wheel(inputs["wheels"], "alpha", "1.1")
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    assert "alpha==1.0" in str(caught.value) and "alpha-1.1-py3-none-any.whl" in str(caught.value)


def test_embed_must_be_64bit_embeddable(inputs, tmp_path):
    inputs["embed"] = fake_embed(tmp_path, machine=0x014C, name="python-3.13.5-embed-win32.zip")
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    assert "64 位" in str(caught.value)

    other = tmp_path / "source.zip"
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("Python-3.13.5/README.rst", "source")
    inputs["embed"] = other
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    assert "嵌入式发行版" in str(caught.value)

    inputs["embed"] = tmp_path / "nothing.zip"
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    assert "embeddable package" in str(caught.value)


def test_unknown_wheel_content_is_not_dropped_silently(inputs):
    fake_wheel(inputs["wheels"], "gamma", "1.6", extra={"gamma-1.6.data/scripts/gamma-cli.exe": b"exe"})
    with pytest.raises(packer.PackError) as caught:
        build(inputs)
    assert "gamma-1.6.data/scripts/gamma-cli.exe" in str(caught.value)


def test_script_encoding_rules():
    with pytest.raises(packer.PackError):
        packer.normalize_cmd("echo 安装\r\n".encode("utf-8"), "安装.cmd")
    assert packer.normalize_cmd(b"@echo off\necho hi\r\n", "x.cmd") == b"@echo off\r\necho hi\r\n"
    assert packer.normalize_ps1("Write-Host '好'\n".encode("utf-8"), "x.ps1") == b"\xef\xbb\xbf" + "Write-Host '好'\r\n".encode("utf-8")
    # 已经带 BOM 的不会再加一层。
    once = packer.normalize_ps1("# 注释\r\n".encode("utf-8"), "x.ps1")
    assert packer.normalize_ps1(once, "x.ps1") == once
    with pytest.raises(packer.PackError):
        packer.clean_server("maikeai.cn")
    assert packer.clean_server(" https://maikeai.cn/ ") == "https://maikeai.cn"


def test_install_cmd_spells_the_unpack_hint():
    """安装.cmd 里没解压时的提示是用字符编号拼出来的，核对拼的确实是那句话。"""
    text = (WINDOWS_DIR / "安装.cmd").read_bytes().decode("ascii")
    spelled = ["".join(chr(int(value)) for value in group.split(",")) for group in re.findall(r"\[char\[\]\]\(([0-9,]+)\)", text)]
    assert spelled == [UNPACK_HINT, "脉客助手"]
    assert "runtime\\python.exe" in text and "scripts\\install.ps1" in text
    assert "-ExecutionPolicy Bypass" in text


def test_main_explains_missing_inputs(inputs, capsys):
    assert packer.main([]) == 2
    assert "embeddable package" in capsys.readouterr().out
    code = packer.main(["--python-embed", str(inputs["embed"]), "--wheels", str(inputs["wheels"] / "nowhere"), "--out", str(inputs["out"])])
    assert code == 1
    said = capsys.readouterr().out
    assert "打包失败" in said and "找不到轮子目录" in said


def test_latest_keeps_mac_builds_of_the_same_version(tmp_path):
    first = packer.update_latest(tmp_path, "1.2.3", file="maike-runner-win-1.2.3.zip", sha256="ab" * 32, size=10)
    assert set(first) == {"version", "file", "sha256", "size"}
    second = packer.update_latest(
        tmp_path,
        "1.2.3",
        mac={"arch": "arm64", "file": "maike-runner-mac-arm64-1.2.3.zip", "sha256": "cd" * 32, "size": 20},
    )
    assert second["file"] == "maike-runner-win-1.2.3.zip"
    assert second["mac"] == [{"arch": "arm64", "file": "maike-runner-mac-arm64-1.2.3.zip", "sha256": "cd" * 32, "size": 20}]
    third = packer.update_latest(tmp_path, "1.2.4", file="maike-runner-win-1.2.4.zip", sha256="ef" * 32, size=11)
    assert "mac" not in third and third["file"] == "maike-runner-win-1.2.4.zip"


def test_real_inputs_resolve_to_the_expected_closure():
    """总控下载好的真实输入（var/pack-inputs）在的话，核对依赖闭包是齐的。不在就跳过。"""
    folder = PROJECT / "var" / "pack-inputs"
    embeds = sorted(folder.glob("python-*-embed-amd64.zip"))
    if not embeds or not (folder / "wheels").is_dir():
        pytest.skip("没有 var/pack-inputs")
    embed = packer.read_embed(embeds[-1])
    usable, rejected = packer.scan_wheels(folder / "wheels", embed)
    wheels = packer.resolve(packer.read_requirements(RUNNER_DIR / "requirements.txt"), usable, rejected, embed)
    names = {item.project for item in wheels}
    assert {"patchright", "greenlet", "pyee", "httpx", "httpcore", "h11", "anyio", "idna", "certifi"} <= names
