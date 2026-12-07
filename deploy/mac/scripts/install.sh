#!/bin/bash
# 把解压出来的脉客助手复制到这台 Mac 上，配对，并设成登录后自动运行。
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/scripts/common.sh"
mk_paths
mk_check_machine
if ! mk_has_browser; then
  mk_die 3 "这台 Mac 上没有找到 Chrome 或 Edge。先安装其中一个，再运行「安装」。"
fi
mk_log "开始安装"
mk_claim
mk_stop
if ! mk_copy; then
  mk_die 1 "文件没能复制到程序目录。"
fi
mk_log "文件已复制到 $INSTALL"
pair_rc=0
mk_pair || pair_rc=$?
if [[ "$pair_rc" -ne 0 ]]; then
  exit "$pair_rc"
fi
mk_shortcuts
if ! mk_launch; then
  mk_die 1 "没能设成登录后自动运行。"
fi
if mk_wait_online; then
  mk_log "已经连上"
  mk_say "这台电脑已经连上脉客星球，回到网页继续。"
  exit 0
fi
mk_log "装好了但还没连上"
mk_say "已安装，但还没连上服务器。日志在 $DATA/logs"
exit 4
