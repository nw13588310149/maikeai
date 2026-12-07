#!/usr/bin/env bash
# 停掉 box_up.sh 拉起的全部进程。数据保留在 var/。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIDS="$ROOT/var/pids"
[[ -d "$PIDS" ]] || exit 0
for file in "$PIDS"/*.pid; do
  [[ -f "$file" ]] || continue
  pid="$(cat "$file")"
  if kill -0 "$pid" 2>/dev/null; then
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
    echo "已停止 $(basename "$file" .pid)"
  fi
  rm -f "$file"
done
