#!/bin/bash
# 卸掉装到这台 Mac 上的脉客助手。解压出来的那份文件夹留着，由你自己删。
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/scripts/common.sh"
mk_paths
# 从已经装好的那份里运行时，脚本自己就在要删的目录里。先复制到临时目录再删。
if [[ "${MK_UNINSTALL_STAGE:-}" != "1" && "$ROOT" == "$INSTALL" ]]; then
  stage="$(mktemp -d)"
  mkdir -p "$stage/scripts"
  cp "$ROOT/scripts/common.sh" "$ROOT/scripts/uninstall.sh" "$stage/scripts/"
  export MK_UNINSTALL_STAGE=1
  export MK_INSTALL_DIR="$INSTALL"
  export MK_RUNNER_HOME="$DATA"
  export MK_LAUNCH_DIR="$LAUNCH_DIR"
  export MK_APPS_DIR="$APPS_DIR"
  exec /bin/bash "$stage/scripts/uninstall.sh"
fi
if [[ "$INSTALL" == "$ROOT" ]]; then
  mk_die 1 "请先运行「安装」。卸载删的是装到电脑里的那一份，不会删你解压出来的文件夹。"
fi
if [[ ! -f "$INSTALL/VERSION" || ! -d "$INSTALL/app/mkrunner" ]]; then
  mk_say "没有找到已安装的脉客助手。"
  exit 1
fi
remove_data=0
if [[ "${MK_QUIET:-}" == "1" ]]; then
  if [[ "${MK_REMOVE_DATA:-}" == "1" ]]; then
    remove_data=1
  fi
else
  choice="$(mk_choose "卸载脉客助手。账号的登录状态在这台 Mac 上，要一起删掉吗？" "保留" "删除")" || exit 5
  if [[ "$choice" == "删除" ]]; then
    remove_data=1
  fi
fi
mk_log "开始卸载"
mk_stop
rm -rf "$INSTALL"
rm -f "$PLIST"
if [[ -f "$APPS_DIR/状态.command" ]] && grep -q 'maike-assistant' "$APPS_DIR/状态.command"; then
  rm -f "$APPS_DIR/状态.command"
fi
if [[ -f "$APPS_DIR/卸载.command" ]] && grep -q 'maike-assistant' "$APPS_DIR/卸载.command"; then
  rm -f "$APPS_DIR/卸载.command"
fi
rmdir "$APPS_DIR" 2>/dev/null || true
if [[ "$remove_data" -eq 1 ]]; then
  rm -rf "$DATA/profiles" "$DATA/logs" "$DATA/shots" "$DATA/selectors" "$DATA/cache"
  rm -f "$DATA/runner.json" "$DATA/runtime.json" "$DATA/runner.lock" "$DATA/runner.stop"
  mk_say "脉客助手已卸载，这台 Mac 上的登录状态也删了。"
else
  mk_say "脉客助手已卸载。登录状态还留在这台 Mac 上，以后重装不用重新扫码。"
fi
exit 0
