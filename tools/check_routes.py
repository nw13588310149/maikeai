"""接口齐全性检查：对照契约列出的接口，看控制面里是否都已注册。

用法（在 marketing/ 下）::

    python tools/check_routes.py base    # 通用底座（契约第 4 节「原样保留」和第 5 节「保留」的接口）
    python tools/check_routes.py m1      # M1 营销域（商家端、执行端协议、管理端新增）
    python tools/check_routes.py all

路径参数名不参与比较（`/orders/{no}` 与 `/orders/{order_no}` 视为相同）。
缺少接口时逐条列出并以退出码 1 结束。
"""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PREFIX = "/api/v1"

BASE = """
GET    /health
GET    /health/deep
GET    /site
GET    /auth/captcha
POST   /auth/register
POST   /auth/login
POST   /auth/logout
GET    /me
PATCH  /me
POST   /me/password
GET    /me/sessions
POST   /me/sessions/revoke-others
DELETE /me/sessions/{id}
GET    /messages
GET    /messages/unread-count
POST   /messages/read-all
POST   /messages/{id}/read
GET    /plans
GET    /recharge-packages
GET    /billing/config
GET    /wallet
POST   /cardkey/redeem
GET    /orders
POST   /orders
GET    /orders/{no}
POST   /orders/{no}/pay
GET    /orders/{no}/pay-options
POST   /orders/{no}/check
POST   /orders/{no}/cancel
POST   /orders/{no}/claim-transfer
POST   /pay/mock/{no}/complete
POST   /pay/notify/{channel}/{merchant_id}
GET    /pay/wechat/oauth
GET    /pay/wechat/oauth/callback
GET    /agent
POST   /agent/apply
GET    /agent/commissions
GET    /agent/downlines
POST   /agent/downlines/{uid}/promote
PATCH  /agent/downlines/{uid}/rate
POST   /agent/to-balance
GET    /agent/withdrawals
POST   /agent/withdrawals
GET    /workspace
PUT    /workspace
GET    /admin/dashboard
GET    /admin/users
GET    /admin/users/{uid}
PATCH  /admin/users/{uid}
POST   /admin/users/{uid}/balance
POST   /admin/users/{uid}/password
GET    /admin/orders
GET    /admin/orders/{no}
POST   /admin/orders/{no}/close
POST   /admin/orders/{no}/confirm-paid
POST   /admin/orders/{no}/query
POST   /admin/orders/{no}/refund
GET    /admin/pay-notifies
GET    /admin/merchants
POST   /admin/merchants
PUT    /admin/merchants/{mid}
DELETE /admin/merchants/{mid}
POST   /admin/merchants/{mid}/test
GET    /admin/plans
POST   /admin/plans
PUT    /admin/plans/{pid}
GET    /admin/recharge-packages
POST   /admin/recharge-packages
PUT    /admin/recharge-packages/{pid}
GET    /admin/cardkeys
POST   /admin/cardkeys
GET    /admin/cardkeys/batches
POST   /admin/cardkeys/disable
GET    /admin/agent-rates
PUT    /admin/agent-rates
GET    /admin/withdrawals
POST   /admin/withdrawals/{wid}
GET    /admin/settings
PUT    /admin/settings/{key}
GET    /admin/reports/daily
GET    /admin/reports/orders.csv
GET    /admin/audit
POST   /admin/alerts/test
GET    /admin/workspaces
GET    /admin/workspaces/{wid}
POST   /admin/workspaces/{wid}/grant
POST   /admin/workspaces/{wid}/status
"""

M1 = """
GET    /platforms
GET    /overview
GET    /usage
GET    /runners
POST   /runners/pair-codes
GET    /runners/download
PUT    /runners/{id}
DELETE /runners/{id}
GET    /accounts
POST   /accounts
GET    /accounts/{id}
PUT    /accounts/{id}
DELETE /accounts/{id}
POST   /accounts/{id}/login
POST   /accounts/{id}/pause
POST   /accounts/{id}/resume
POST   /accounts/{id}/check
GET    /products
POST   /products
POST   /products/ai-draft
GET    /products/{id}
PUT    /products/{id}
DELETE /products/{id}
GET    /campaigns
POST   /campaigns
POST   /campaigns/suggest-keywords
GET    /campaigns/{id}
PUT    /campaigns/{id}
DELETE /campaigns/{id}
POST   /campaigns/{id}/start
POST   /campaigns/{id}/pause
POST   /campaigns/{id}/scan
GET    /leads
POST   /leads/batch
GET    /leads/{id}
POST   /leads/{id}/draft
GET    /actions
POST   /actions/batch
PUT    /actions/{id}
POST   /actions/{id}/regenerate
POST   /actions/{id}/resolve
GET    /artifacts/{id}
GET    /blacklist
POST   /blacklist
DELETE /blacklist/{id}
POST   /runner/pair
POST   /runner/heartbeat
POST   /runner/jobs/lease
POST   /runner/jobs/{id}/result
POST   /runner/artifacts
GET    /runner/selectors/{platform}
GET    /admin/runners
POST   /admin/runners
PUT    /admin/runners/{id}
DELETE /admin/runners/{id}
GET    /admin/platform-accounts
GET    /admin/jobs
GET    /admin/selectors
POST   /admin/selectors
POST   /admin/selectors/{id}/enable
POST   /admin/selectors/{id}/disable
GET    /admin/llm
PUT    /admin/llm
POST   /admin/llm/test
GET    /admin/ai-usage
"""

GROUPS = {"base": BASE, "m1": M1}


def normalize(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path)


def parse(block: str) -> list[tuple[str, str]]:
    wanted = []
    for line in block.strip().splitlines():
        method, path = line.split()
        wanted.append((method, normalize(PREFIX + path)))
    return wanted


def registered() -> set[tuple[str, str]]:
    from api.main import app

    found: set[tuple[str, str]] = set()
    for route in app.routes:
        for method in getattr(route, "methods", None) or ():
            found.add((method, normalize(route.path)))
    return found


def main(argv: list[str]) -> int:
    choice = argv[0] if argv else "all"
    names = list(GROUPS) if choice == "all" else [choice]
    if any(name not in GROUPS for name in names):
        print("用法: python tools/check_routes.py [base|m1|all]")
        return 2
    found = registered()
    missing_total = 0
    for name in names:
        wanted = parse(GROUPS[name])
        missing = [item for item in wanted if item not in found]
        missing_total += len(missing)
        print(f"[{name}] 应有 {len(wanted)} 个接口，缺 {len(missing)} 个")
        for method, path in missing:
            print(f"  缺少 {method:6} {path}")
    return 1 if missing_total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
