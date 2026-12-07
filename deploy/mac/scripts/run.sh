#!/bin/bash
# 开机和安装结束后由 launchd 调用。不读用户 shell 里的 PYTHONPATH。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
cd "$ROOT" || exit 1
exec env -u PYTHONPATH -u PYTHONHOME PYTHONNOUSERSITE=1 "$ROOT/runtime/bin/python3" -X utf8 -m mkrunner run
