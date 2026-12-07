"""素材与成品的存储层。目前只有本地磁盘实现；换对象存储时照 Storage 协议再写一个实现即可。"""

from __future__ import annotations

import os
import re
import secrets
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol, runtime_checkable

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
_EXT_RE = re.compile(r"^[A-Za-z0-9]{1,10}$")
_BEIJING = timezone(timedelta(hours=8))


@runtime_checkable
class Storage(Protocol):
    """存储层接口。rel 都是相对存储根目录的路径，用正斜杠分隔。"""

    def save(self, rel: str, data: bytes) -> None:
        """把一段字节存成文件（已有同名文件时整体替换）。"""

    def save_file(self, rel: str, src_path: str) -> None:
        """把本机的一个文件复制进来（源文件不动）。"""

    def local_path(self, rel: str) -> str:
        """文件在本机磁盘上的绝对路径（给 ffmpeg、文件下载接口用）。"""

    def exists(self, rel: str) -> bool:
        """文件是否存在。"""

    def delete(self, rel: str) -> None:
        """删除文件；文件本来就不存在时不报错。"""

    def size(self, rel: str) -> int:
        """文件大小（字节）；文件不存在时抛 FileNotFoundError。"""


class LocalStorage:
    """本地磁盘存储。所有路径都限制在根目录之内。"""

    def __init__(self, root: str | os.PathLike) -> None:
        self.root = Path(root).resolve()

    def _resolve(self, rel: str) -> Path:
        """把相对路径换成磁盘路径。绝对路径、盘符、反斜杠、.. 以及其他会跑出根目录的写法一律抛 ValueError。"""
        if not isinstance(rel, str) or not rel or "\x00" in rel:
            raise ValueError("存储路径不能为空")
        # 相对路径统一用正斜杠；出现反斜杠、冒号（盘符、NTFS 数据流）的一律拒绝
        if "\\" in rel or ":" in rel or _DRIVE_RE.match(rel):
            raise ValueError("存储路径里不能有反斜杠或盘符")
        if rel.startswith("/"):
            raise ValueError("存储路径必须是相对路径")
        parts = rel.split("/")
        # 空段、.、..，以及首尾带空格或以点结尾的段（Windows 会把它们悄悄改成别的名字）都不允许
        if any(part in ("", ".", "..") or part != part.strip() or part.endswith(".") for part in parts):
            raise ValueError("存储路径不合法")
        target = self.root.joinpath(*parts)
        # 最后再按解析后的真实路径核对一次（防符号链接指到根目录外面）
        resolved = target.resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise ValueError("存储路径超出了存储目录")
        if resolved == self.root:
            raise ValueError("存储路径不合法")
        return target

    def save(self, rel: str, data: bytes) -> None:
        """先写临时文件再原子改名：读文件的一方要么看到旧内容，要么看到完整的新内容。"""
        target = self._resolve(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f".{target.name}.{secrets.token_hex(6)}.tmp")
        try:
            with open(temp, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, target)
        finally:
            _remove_quietly(temp)

    def save_file(self, rel: str, src_path: str) -> None:
        """把源文件复制到同目录的临时文件，再原子改名。"""
        target = self._resolve(rel)
        if not os.path.isfile(src_path):
            raise FileNotFoundError(src_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f".{target.name}.{secrets.token_hex(6)}.tmp")
        try:
            shutil.copyfile(src_path, temp)
            os.replace(temp, target)
        finally:
            _remove_quietly(temp)

    def local_path(self, rel: str) -> str:
        return str(self._resolve(rel))

    def exists(self, rel: str) -> bool:
        return self._resolve(rel).is_file()

    def delete(self, rel: str) -> None:
        target = self._resolve(rel)
        try:
            target.unlink()
        except FileNotFoundError:
            return

    def size(self, rel: str) -> int:
        return self._resolve(rel).stat().st_size


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        return


def project_root() -> Path:
    """项目根目录（按本文件位置推算：api/media/storage.py 往上三层）。"""
    return Path(__file__).resolve().parents[2]


def get_storage() -> Storage:
    """当前的存储实现：本地磁盘，根目录取环境变量 MEDIA_DIR，缺省为 <项目根>/var/media。"""
    root = os.environ.get("MEDIA_DIR", "").strip()
    return LocalStorage(root or project_root() / "var" / "media")


def new_rel_path(workspace_id: int, kind: str, ext: str) -> str:
    """生成一个新文件的相对路径：ws{工作区}/{年月}/{种类}/{随机 16 位十六进制}.{扩展名}。年月按北京时间。"""
    kind = str(kind or "").strip().lower()
    if not _SEGMENT_RE.match(kind):
        raise ValueError("素材种类只能是字母、数字、下划线和短横线")
    ext = str(ext or "").strip().lower().lstrip(".")
    if not _EXT_RE.match(ext):
        raise ValueError("扩展名只能是字母和数字")
    month = datetime.now(_BEIJING).strftime("%Y%m")
    return f"ws{int(workspace_id)}/{month}/{kind}/{secrets.token_hex(8)}.{ext}"
