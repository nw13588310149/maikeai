#!/bin/bash
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/scripts/common.sh"
mk_paths
if [[ ! -x "$INSTALL/runtime/bin/python3" ]]; then
  mk_say "这台 Mac 上还没有装好脉客助手。先双击「安装」。"
  exit 1
fi
text="$(mk_status_text 2>&1)" || {
  mk_say "读不到脉客助手的状态。"
  exit 1
}
mk_say "$text"
