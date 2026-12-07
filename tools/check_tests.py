"""测试迁移检查：原项目里与游戏无关的测试用例，必须都迁到 `marketing/api/tests` 里（契约第 12.2 节）。

用法（在 marketing/ 下）::

    python tools/check_tests.py

按用例名核对。下表里的名字来自 `product/api/tests`；两个与游戏号绑定有关的用例改了名字，
语义换成工作区订阅。用例内容要保持原来的断言强度，只把托管时长、游戏号换成工作区订阅。
缺用例时逐条列出并以退出码 1 结束。
"""

from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTS = ROOT / "api" / "tests"

REQUIRED: dict[str, list[str]] = {
    "test_agent_admin.py": [
        "test_nearest_commission_settles_into_balance",
        "test_settled_commission_refund_takes_balance_then_debt",
        "test_legacy_withdrawal_reject_goes_to_balance",
        "test_diff_mode_and_rate_constraints",
        "test_refund_reverses_commission_and_time",
        "test_admin_roles_and_balance",
        "test_merchant_secrets_never_returned",
        "test_bank_confirm_and_report",
        "test_settings_validation",
    ],
    "test_payments.py": [
        "test_alipay_notify_idempotent",
        "test_alipay_amount_mismatch",
        "test_alipay_create_f2f_and_wap",
        "test_alipay_tampered_response_rejected",
        "test_wechat_notify",
        "test_wechat_native_h5_jsapi",
        "test_shengpay_notify_and_create",
        "test_lakala_create_and_notify",
        "test_routing_priority_and_limits",
        "test_unknown_merchant_and_bad_signature_logged",
        "test_rsa_formats",
        "test_scene_detect",
        "test_messages_have_staff_alert",
    ],
    "test_qrpay.py": [
        "test_qr_options_only_when_enabled",
        "test_recharge_page_knows_pay_is_manual",
        "test_qr_claim_confirm_plan",
        "test_qr_recharge_credits_balance",
        "test_trial_limit_shown_in_plans",
        "test_trial_limit_reset_by_ops",
        "test_day_plan",
        "test_promo_plan_only_sold_in_window",
        "test_admin_plan_window_in_beijing_time",
        "test_qr_settings_validation",
    ],
    "test_invite_gift.py": [
        "test_invite_register_gifts_both_one_day",
        "test_no_invite_code_no_gift",
        "test_invite_gift_days_zero_disables",
        "test_invite_gift_extends_active_subscription",        # 原名 ..._extends_active_then_unbound
        "test_invite_gift_revives_expired_subscription",       # 原名 ..._revives_expired_account
        "test_invite_gift_no_commission_paid_order_still_commissions",
    ],
    "test_pg_compat.py": [
        "test_migrations_render_as_postgresql_ddl",
        "test_strict_guard_rejects_what_postgresql_would",
    ],
    "test_risk_ack.py": [
        "test_public_site_exposes_risk_notice",
        "test_admin_validates_risk_setting",
    ],
}


def existing() -> dict[str, int]:
    """现有的全部用例名 → 用例体的语句数（用来发现空壳用例）。"""
    found: dict[str, int] = {}
    for path in sorted(TESTS.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                asserts = sum(1 for item in ast.walk(node) if isinstance(item, ast.Assert))
                found[node.name] = asserts
    return found


def main() -> int:
    found = existing()
    missing = 0
    hollow = 0
    total = 0
    for source, names in REQUIRED.items():
        for name in names:
            total += 1
            if name not in found:
                missing += 1
                print(f"缺少用例 {name}（来自 {source}）")
            elif found[name] == 0:
                hollow += 1
                print(f"用例没有任何断言 {name}（来自 {source}）")
    print(f"应迁入 {total} 个用例，缺 {missing} 个，空壳 {hollow} 个；现有用例共 {len(found)} 个")
    return 1 if missing or hollow else 0


if __name__ == "__main__":
    sys.exit(main())
