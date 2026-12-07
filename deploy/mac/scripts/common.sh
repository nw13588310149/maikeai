#!/bin/bash
# 安装、状态、卸载共用。不要直接运行。

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  echo "这个文件要由安装脚本调用，不要直接运行。"
  exit 1
fi

mk_say() {
  local text="$1"
  printf '%s\n' "$text"
  if [[ "${MK_QUIET:-}" == "1" || "$(uname -s)" != "Darwin" ]]; then
    return 0
  fi
  osascript - "$text" <<'EOF' >/dev/null 2>&1 || true
on run argv
  display dialog (item 1 of argv) buttons {"好"} default button "好" with title "脉客助手"
end run
EOF
}

mk_die() {
  local code="$1"
  shift
  mk_say "$*"
  exit "$code"
}

mk_log() {
  mkdir -p "$DATA/logs" 2>/dev/null || return 0
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$DATA/logs/install.log" 2>/dev/null || true
}

mk_paths() {
  if [[ -n "${MK_INSTALL_DIR:-}" || -n "${MK_RUNNER_HOME:-}" || -n "${MK_LAUNCH_DIR:-}" || -n "${MK_APPS_DIR:-}" ]]; then
    if [[ -z "${MK_INSTALL_DIR:-}" || -z "${MK_RUNNER_HOME:-}" || -z "${MK_LAUNCH_DIR:-}" || -z "${MK_APPS_DIR:-}" ]]; then
      mk_die 1 "测试安装要同时设置 MK_INSTALL_DIR、MK_RUNNER_HOME、MK_LAUNCH_DIR、MK_APPS_DIR，少了任何一个都不装。"
    fi
    INSTALL="$MK_INSTALL_DIR"
    DATA="$MK_RUNNER_HOME"
    LAUNCH_DIR="$MK_LAUNCH_DIR"
    APPS_DIR="$MK_APPS_DIR"
    export MK_RUNNER_HOME
  else
    INSTALL="$HOME/Library/Application Support/Maike/runner"
    DATA="$HOME/Library/Application Support/Maike"
    LAUNCH_DIR="$HOME/Library/LaunchAgents"
    APPS_DIR="$HOME/Applications/脉客助手"
  fi
  PLIST="$LAUNCH_DIR/cn.maikeai.assistant.plist"
}

mk_python() {
  env -u PYTHONPATH -u PYTHONHOME PYTHONNOUSERSITE=1 "$INSTALL/runtime/bin/python3" -X utf8 -m mkrunner "$@"
}

mk_ask() {
  local prompt="$1"
  local default="${2:-}"
  local answer
  answer="$(osascript - "$prompt" "$default" <<'EOF'
on run argv
  set thePrompt to item 1 of argv
  set theDefault to item 2 of argv
  try
    set reply to display dialog thePrompt default answer theDefault with title "脉客助手" buttons {"取消", "连接"} default button "连接"
  on error
    return ""
  end try
  return text returned of reply
end run
EOF
)" || return 1
  if [[ -z "$answer" ]]; then
    return 1
  fi
  printf '%s' "$answer"
}

mk_choose() {
  local prompt="$1"
  local first="$2"
  local second="$3"
  local answer
  answer="$(osascript - "$prompt" "$first" "$second" <<'EOF'
on run argv
  set thePrompt to item 1 of argv
  set theFirst to item 2 of argv
  set theSecond to item 3 of argv
  try
    set reply to display dialog thePrompt with title "脉客助手" buttons {theFirst, theSecond} default button theFirst
  on error
    return ""
  end try
  return button returned of reply
end run
EOF
)" || return 1
  if [[ -z "$answer" ]]; then
    return 1
  fi
  printf '%s' "$answer"
}

mk_check_machine() {
  if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "脉客助手的这个安装包只能在 Mac 上运行。"
    exit 1
  fi
  local want have major
  want="$(tr -d '[:space:]' < "$ROOT/ARCH")"
  case "$(uname -m)" in
    arm64) have=arm64 ;;
    x86_64) have=x64 ;;
    *) have="$(uname -m)" ;;
  esac
  if [[ "$want" != "$have" ]]; then
    if [[ "$want" == "arm64" ]]; then
      mk_die 1 "这个安装包是给 Apple 芯片的 Mac 的，这台电脑不是。回到网页下载 Intel 版。"
    fi
    mk_die 1 "这个安装包是给 Intel 芯片的 Mac 的，这台电脑不是。回到网页下载 Apple 芯片版。"
  fi
  major="$(sw_vers -productVersion | cut -d. -f1)"
  if [[ "$major" -lt 11 ]]; then
    mk_die 1 "需要 macOS 11 或更新的系统。"
  fi
}

mk_has_browser() {
  if [[ "${MK_BROWSER_OK:-}" == "1" ]]; then
    return 0
  fi
  [[ -d "/Applications/Google Chrome.app" || -d "$HOME/Applications/Google Chrome.app" || -d "/Applications/Microsoft Edge.app" || -d "$HOME/Applications/Microsoft Edge.app" ]]
}

mk_stop() {
  if [[ -f "$PLIST" ]]; then
    launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || launchctl unload "$PLIST" 2>/dev/null || true
  fi
  if [[ -x "$INSTALL/runtime/bin/python3" ]]; then
    mk_python stop >/dev/null 2>&1 || true
  fi
}

mk_claim() {
  if [[ -e "$INSTALL" && ! -d "$INSTALL" ]]; then
    mk_die 1 "程序目录的位置被一个文件占着，没有覆盖：$INSTALL"
  fi
  if [[ ! -d "$INSTALL" ]]; then
    return 0
  fi
  if [[ -f "$INSTALL/VERSION" || -d "$INSTALL/app/mkrunner" ]]; then
    return 0
  fi
  if find "$INSTALL" -mindepth 1 -print -quit | grep -q .; then
    mk_die 1 "程序目录里已经有别的文件，没有覆盖：$INSTALL"
  fi
}

mk_copy() {
  local name
  mkdir -p "$INSTALL"
  for name in runtime site-packages app scripts LICENSES; do
    rm -rf "$INSTALL/$name"
  done
  ditto "$ROOT/runtime" "$INSTALL/runtime" || return 1
  ditto "$ROOT/site-packages" "$INSTALL/site-packages" || return 1
  ditto "$ROOT/app" "$INSTALL/app" || return 1
  ditto "$ROOT/scripts" "$INSTALL/scripts" || return 1
  ditto "$ROOT/LICENSES" "$INSTALL/LICENSES" || return 1
  cp -f "$ROOT/VERSION" "$INSTALL/VERSION" || return 1
  cp -f "$ROOT/ARCH" "$INSTALL/ARCH" || return 1
  xattr -dr com.apple.quarantine "$INSTALL" 2>/dev/null || true
  chmod 755 "$INSTALL/scripts/"*.sh "$INSTALL/runtime/bin/python3" "$INSTALL/runtime/bin/python3.13" 2>/dev/null || true
}

mk_server() {
  local file=""
  if [[ -n "${MK_UI_SERVER:-}" ]]; then
    printf '%s' "$MK_UI_SERVER"
    return 0
  fi
  if [[ -f "$INSTALL/scripts/server.txt" ]]; then
    file="$INSTALL/scripts/server.txt"
  elif [[ -f "$ROOT/scripts/server.txt" ]]; then
    file="$ROOT/scripts/server.txt"
  fi
  if [[ -n "$file" ]]; then
    tr -d '[:space:]' < "$file"
  fi
}

mk_paired() {
  local json
  json="$(mk_python status --json 2>/dev/null || true)"
  [[ "$json" == *'"paired": true'* ]]
}

mk_pair() {
  local server code clip out choice
  server="$(mk_server)"
  if mk_paired; then
    if [[ "${MK_QUIET:-}" == "1" ]]; then
      mk_log "已经配对过，跳过"
      return 0
    fi
    choice="$(mk_choose "这台 Mac 已经连上过脉客星球。要换成网页上的新配对码吗？" "保持原样" "换成新的")" || return 5
    if [[ "$choice" != "换成新的" ]]; then
      mk_log "保持原来的配对"
      return 0
    fi
  fi
  if [[ -z "$server" && "${MK_QUIET:-}" != "1" ]]; then
    server="$(mk_ask "安装包里没有服务器地址。把脉客星球的网址填在下面。" "https://")" || return 5
  fi
  if [[ -z "$server" ]]; then
    echo "没有服务器地址。"
    return 2
  fi
  clip="$(pbpaste 2>/dev/null | tr -d '[:space:]' || true)"
  if [[ ! "$clip" =~ ^[A-Za-z0-9]{4}-?[A-Za-z0-9]{4}$ ]]; then
    clip=""
  fi
  while true; do
    if [[ "${MK_QUIET:-}" == "1" ]]; then
      code="${MK_UI_CODE:-}"
      if [[ -z "$code" ]]; then
        echo "还没有配对。静默安装需要 MK_UI_CODE。"
        return 2
      fi
    else
      code="$(mk_ask "把脉客星球网页上的配对码填在下面，然后点「连接」。" "$clip")" || {
        mk_log "关掉了配对窗口"
        return 5
      }
    fi
    if out="$(mk_python pair --server "$server" --code "$code" 2>&1)"; then
      mk_log "配对成功"
      return 0
    fi
    mk_log "配对没成功"
    if [[ "${MK_QUIET:-}" == "1" ]]; then
      printf '%s\n' "$out"
      return 2
    fi
    choice="$(mk_choose "没有连上。${out}" "再试一次" "取消")" || return 5
    if [[ "$choice" != "再试一次" ]]; then
      return 5
    fi
  done
}

mk_shortcuts() {
  mkdir -p "$APPS_DIR"
  {
    echo '#!/bin/bash'
    echo '# maike-assistant'
    printf 'exec /bin/bash %q\n' "$INSTALL/scripts/status.sh"
  } > "$APPS_DIR/状态.command"
  {
    echo '#!/bin/bash'
    echo '# maike-assistant'
    printf 'exec /bin/bash %q\n' "$INSTALL/scripts/uninstall.sh"
  } > "$APPS_DIR/卸载.command"
  chmod 755 "$APPS_DIR/状态.command" "$APPS_DIR/卸载.command"
}

mk_xml() {
  local text="$1"
  text="${text//&/&amp;}"
  text="${text//</&lt;}"
  text="${text//>/&gt;}"
  printf '%s' "$text"
}

mk_launch() {
  local home_xml=""
  mkdir -p "$LAUNCH_DIR" "$DATA/logs"
  if [[ -n "${MK_RUNNER_HOME:-}" ]]; then
    home_xml="$(printf '    <key>MK_RUNNER_HOME</key>\n    <string>%s</string>\n' "$(mk_xml "$MK_RUNNER_HOME")")"
  fi
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>cn.maikeai.assistant</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$(mk_xml "$INSTALL/scripts/run.sh")</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$(mk_xml "$DATA")</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <false/>
  <key>EnvironmentVariables</key>
  <dict>
${home_xml}    <key>PYTHONNOUSERSITE</key>
    <string>1</string>
  </dict>
  <key>StandardOutPath</key>
  <string>$(mk_xml "$DATA/logs/launchd.out.log")</string>
  <key>StandardErrorPath</key>
  <string>$(mk_xml "$DATA/logs/launchd.err.log")</string>
</dict>
</plist>
EOF
  chmod 644 "$PLIST"
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null || launchctl load -w "$PLIST"
}

mk_wait_online() {
  local i json
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    json="$(mk_python status --json 2>/dev/null || true)"
    if [[ "$json" == *'"last_heartbeat_at": "'* ]]; then
      return 0
    fi
    sleep 1
  done
  return 1
}

mk_status_text() {
  mk_python status --json | env -u PYTHONPATH -u PYTHONHOME PYTHONNOUSERSITE=1 "$INSTALL/runtime/bin/python3" -X utf8 -c "$(cat <<'PY'
import json, sys
data = json.load(sys.stdin)
lines = [
    "版本：" + str(data.get("version") or ""),
    "正在运行" if data.get("running") else "没有在运行",
    "已配对" if data.get("paired") else "尚未配对",
]
if data.get("paired") and data.get("workspace_name"):
    lines.append("工作区：" + str(data.get("workspace_name")))
if data.get("last_error"):
    lines.append(str(data["last_error"]))
lines.append("要换配对码，再运行一次「安装」。")
print("\n".join(lines))
PY
)"
}
