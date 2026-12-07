#!/usr/bin/env bash
# 在一台 Linux 云电脑上一键拉起脉客全套演示环境：
# 控制面 8100、定时任务、假平台站 8190、商家控制台 5273、管理后台 5274、本机执行端。
# 用法：在 marketing/ 下执行  bash deploy/box_up.sh
# 可选环境变量：LLM_BASE_URL / LLM_API_KEY / LLM_MODEL_SCORE / LLM_MODEL_DRAFT（不给则用模拟 AI）
#               MEDIA_WORKERS（媒体进程并发数，默认 2）
#               ADMIN_PHONE / ADMIN_PASSWORD / DEMO_PHONE / DEMO_PASSWORD（不给则随机生成密码）
# 再次执行会先停掉旧进程再启动，数据库和账号保留。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VAR="$ROOT/var"
LOGS="$VAR/logs"
PIDS="$VAR/pids"
mkdir -p "$LOGS" "$PIDS"

say() { printf '\n==> %s\n' "$*"; }

bash "$ROOT/deploy/box_down.sh" >/dev/null 2>&1 || true

# ---------- 账号与参数（首次生成后固定在 var/box.env） ----------
ENV_FILE="$VAR/box.env"
if [[ ! -f "$ENV_FILE" ]]; then
  rand() { python3 -c 'import secrets;print(secrets.token_urlsafe(9))'; }
  cat >"$ENV_FILE" <<EOF
ADMIN_PHONE=${ADMIN_PHONE:-13800000000}
ADMIN_PASSWORD=${ADMIN_PASSWORD:-Adm$(rand)}
DEMO_PHONE=${DEMO_PHONE:-13900000001}
DEMO_PASSWORD=${DEMO_PASSWORD:-Mk$(rand)}
EOF
  chmod 600 "$ENV_FILE"
fi
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
export APP_ENV=dev
export DATABASE_URL="sqlite:///$VAR/app.db"
export ARTIFACT_DIR="$VAR/artifacts"
export PUBLIC_BASE_URL=http://127.0.0.1:8100
export WEB_BASE_URL=http://127.0.0.1:5273
export CORS_ORIGINS=http://127.0.0.1:5273,http://127.0.0.1:5274
export ENABLE_MOCK_PAY=1
export WORKER_FAST=1
export MEDIA_WORKERS="${MEDIA_WORKERS:-2}"
export PYTHONIOENCODING=utf-8
export PYTHONUNBUFFERED=1
if [[ -n "${LLM_API_KEY:-}" ]]; then export LLM_FAKE=0; else export LLM_FAKE=1; fi
export MK_SERVER=http://127.0.0.1:8100
export MK_RUNNER_HOME="$VAR/runner-home"
export FAKESITE_URL=http://127.0.0.1:8190
export MK_FAKE_AUTOLOGIN=1
# 有桌面时让执行端的浏览器窗口可见，方便在云电脑画面里扫码登录
if [[ -n "${DISPLAY:-}" ]]; then export MK_SHOW_BROWSER=1; else export MK_HEADLESS=1; fi
set +a

# ---------- 依赖 ----------
say "检查 Python 与 Node"
command -v python3 >/dev/null || { echo "缺少 python3（需要 3.11 及以上）"; exit 1; }
command -v npm >/dev/null || { echo "缺少 Node.js 与 npm（需要 Node 20 及以上）"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 11), sys.version' \
  || { echo "Python 版本过低，需要 3.11 及以上"; exit 1; }

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  say "创建 Python 虚拟环境"
  python3 -m venv "$ROOT/.venv"
fi
PY="$ROOT/.venv/bin/python"
say "安装 Python 依赖"
"$PY" -m pip install -q --upgrade pip
"$PY" -m pip install -q -r requirements.txt -r runner/requirements.txt

say "安装执行端浏览器（Chromium）"
if ! "$PY" -m patchright install --with-deps chromium; then
  "$PY" -m patchright install chromium
fi

for app in web admin; do
  if [[ ! -d "$ROOT/$app/node_modules" ]]; then
    say "安装 $app 前端依赖"
    (cd "$ROOT/$app" && (npm ci --no-audit --no-fund || npm install --no-audit --no-fund))
  fi
done

# ---------- 数据库 ----------
say "建库并创建管理员"
"$PY" -m api.db_init

# ---------- 启动 ----------
start() { # 名称 目录 命令...
  local name="$1" dir="$2"; shift 2
  (cd "$dir" && setsid nohup "$@" >"$LOGS/$name.log" 2>&1 & echo $! >"$PIDS/$name.pid")
  echo "  已启动 $name（日志 var/logs/$name.log）"
}
wait_http() { # 地址 名称
  for _ in $(seq 1 90); do
    if curl -fsS -o /dev/null "$1"; then return 0; fi
    sleep 2
  done
  echo "等待 $2 超时，请看 var/logs 下的日志"; exit 1
}

say "启动服务"
start api "$ROOT" "$PY" -m uvicorn api.main:app --host 0.0.0.0 --port 8100
start fakesite "$ROOT/runner" "$PY" -m fakesite --port 8190
wait_http http://127.0.0.1:8100/api/v1/health 控制面
start worker "$ROOT" "$PY" -m api.worker
start media-worker "$ROOT" "$PY" -m api.media_worker
start web "$ROOT/web" npm run dev
start admin "$ROOT/admin" npm run dev

say "建演示商家并配对执行端"
"$PY" tools/demo_seed.py
start runner "$ROOT/runner" "$PY" -m mkrunner run

wait_http http://127.0.0.1:5273/ 商家控制台
wait_http http://127.0.0.1:5274/admin/ 管理后台

cat <<EOF

================ 脉客已启动 ================
商家控制台  http://127.0.0.1:5273     账号 $DEMO_PHONE   密码 $DEMO_PASSWORD
管理后台    http://127.0.0.1:5274/admin/  账号 $ADMIN_PHONE   密码 $ADMIN_PASSWORD
假平台站    http://127.0.0.1:8190
AI 模式     $([[ "$LLM_FAKE" == 1 ]] && echo "模拟（未配置 LLM_API_KEY）" || echo "真实模型 $LLM_BASE_URL")
账号密码保存在 var/box.env；日志在 var/logs；停止：bash deploy/box_down.sh
============================================
EOF
