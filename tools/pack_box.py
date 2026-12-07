"""把 marketing/ 打成可以拿到 Linux 云电脑上运行的源码包（不含依赖、构建产物、数据库和密钥）。

用法（在 marketing/ 下）::

    python tools/pack_box.py            # 输出 var/maike-box.zip
"""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "var" / "maike-box.zip"

SKIP_DIRS = {
    "node_modules", "dist", "build", "var", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "screenshots", "coverage", ".vite", ".taste-skill",
}
SKIP_SUFFIXES = {".key", ".log", ".db", ".sqlite", ".pyc", ".zip"}
SKIP_NAMES = {".env"}


def wanted(rel: Path) -> bool:
    if rel.name in SKIP_NAMES or rel.suffix.lower() in SKIP_SUFFIXES:
        return False
    return not (rel.name.startswith(".env") and rel.name != ".env.example")


def files() -> list[Path]:
    found = []
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        found.extend(Path(folder) / name for name in names)
    return sorted(found)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files():
            rel = path.relative_to(ROOT)
            if not wanted(rel):
                continue
            arcname = ("marketing" / rel).as_posix()
            if path.suffix == ".sh":
                info = zipfile.ZipInfo(arcname)
                info.external_attr = 0o755 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes().replace(b"\r\n", b"\n"))
            else:
                archive.write(path, arcname)
            count += 1
    print(f"{OUT}  {count} 个文件  {OUT.stat().st_size / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
