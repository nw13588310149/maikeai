"""营销域规则的用例清单：契约里每条要紧的规则，必须有一个指定名字的用例（契约第 9、12.8、12.9 节）。

用法（在 marketing/ 下）::

    python tools/check_rules.py                # 全部分组
    python tools/check_rules.py ingest sched   # 只看指定分组

按用例名在 `api/tests/test_mk_*.py` 里核对；用例至少要有 2 条断言。
缺用例或断言太少时逐条列出并以退出码 1 结束。名字后面的中文是这个用例要固定下来的行为。
"""

from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTS = ROOT / "api" / "tests"
MIN_ASSERTS = 2

RULES: dict[str, dict[str, str]] = {
    # 结果处理与入库
    "ingest": {
        "test_usage_bump_twice_in_one_session": "同一个会话里对同一指标连加两次不报错，值正确",
        "test_search_stores_items_and_updates_counts": "搜索结果入库；已有内容更新点赞数、评论数，记下发布时间",
        "test_search_fetches_comments_only_for_new_or_grown_items": "只对新内容、或超过 24 小时且评论数增加的内容再取评论",
        "test_search_uses_campaign_limits": "取评论任务用任务自己的 max_comments、comment_max_age_days；每个关键词不超过 max_items",
        "test_search_post_target_creates_post_leads": "任务的 targets 含 post 时，内容本身作为线索入库",
        "test_comments_store_time_and_truncate_long_fields": "评论时间记到 content_at；超长的昵称、链接等被截断而不是报错",
        "test_comments_skip_own_blacklisted_old_and_short": "跳过账号自己发的、命中黑名单的、太早的、不足 2 个字的评论",
        "test_comments_duplicate_ids_in_one_batch": "同一批里重复的评论只记一条，不报错",
        "test_comments_person_already_contacted_marked_duplicate": "这个人已经触达过或正在处理时，新线索记 duplicate",
        "test_comments_respect_daily_lead_cap": "当天线索数达到任务上限后不再入库",
        "test_write_sent_updates_action_lead_usage_artifact": "已发送：动作、线索、当日计数、截图、last_action_at 都更新",
        "test_write_uncertain_stays_uncertain_with_risk_error": "上报不确定且带风控错误码：账号暂停，动作仍是不确定，不会被改成失败",
        "test_write_uncertain_without_result_state": "上报不确定但 result 里没有 state：仍按不确定处理",
        "test_write_failed_dead_target_marks_lead_lost": "目标已删除或对方不允许：线索记 lost",
        "test_write_failed_other_returns_lead_to_qualified": "其他失败：线索退回 qualified",
        "test_lease_expiry_uncertain_same_as_reported": "租约过期产生的不确定与上报的不确定处理一致（计数、线索、站内信）",
        "test_late_result_after_expiry_counts_once": "租约过期后迟到的明确结果被接受，计数只加一次",
        "test_resolve_uncertain_sent_and_failed": "人工核对：已发出与没发出两种结果，计数不变",
        "test_blacklist_matches_uid_keyword_and_platform": "黑名单按用户、按关键词、按平台匹配",
        "test_block_person_cancels_pending_and_ignores_leads": "拉黑一个人：取消他没发出的动作，线索记 ignored，重复拉黑不重复加",
    },
    # 调度
    "sched": {
        "test_scan_each_keyword_on_each_platform": "多平台任务里每个关键词在每个平台都搜；同平台多账号轮流",
        "test_scan_skips_inactive_paused_and_offline": "订阅无效、任务暂停、账号不可用、执行端离线时不下发",
        "test_scan_spacing_and_read_per_hour": "同账号读任务错开 20–90 秒；每小时不超过 read_per_hour",
        "test_scan_manual_rescan_creates_new_jobs": "手动立即扫描在同一小时内也会下发新任务",
        "test_scan_stops_at_daily_lead_cap": "当天线索数达到上限时跳过扫描",
        "test_score_checks_quota_before_model": "额度不够时不调模型，线索状态不变，站内信每月只发一次",
        "test_score_ai_unavailable_changes_nothing": "模型不可用时线索状态不变、不扣额度",
        "test_score_other_workspaces_not_blocked": "一个工作区额度用完或订阅无效，不影响其他工作区的线索被打分",
        "test_draft_kind_and_account_choice": "来源是帖子用 comment；发现账号不可用时换任务里余量最多的账号",
        "test_draft_duplicate_person_does_not_break_batch": "同一个人的第二条线索记 duplicate，同批其他线索照常起草",
        "test_draft_not_repeated_after_failed_send": "发送失败退回 qualified 的线索不会被自动重新起草",
        "test_draft_auto_mode_only_when_check_ok": "自动发送模式下只有文本检查通过才直接通过",
        "test_draft_quota_exceeded_stops_workspace_only": "额度用完时这个工作区停止起草，其他工作区不受影响",
        "test_draft_passes_recent_texts": "起草时把账号最近发过的文本传给 avoid_texts",
        "test_draft_regenerates_in_place": "已有草稿时在原动作上换文本，不新建也不报错",
        "test_dispatch_respects_gap": "没到 next_action_at 不发；发出后下一次时间在 min_gap_s 与 max_gap_s 之间",
        "test_dispatch_respects_daily_cap_with_warmup": "今日已用达到上限（含新号放量）后不发",
        "test_dispatch_outside_active_hours": "不在活跃时段不发；跨夜的时段也算对",
        "test_dispatch_requires_online_runner_and_active_account": "执行端离线、账号不是 active、订阅无效时不发",
        "test_dispatch_one_write_job_per_account": "一个账号同一时刻只有一个写任务；每次每个账号最多发一条",
        "test_dispatch_highest_score_first": "同一账号有多条待发时先发分数高的",
        "test_dispatch_payload_matches_runner_contract": "写任务载荷带 item、comment（或 user），extra 原样带回",
        "test_dispatch_cancels_blacklisted_target": "目标在黑名单里时动作改为 cancelled，不下发",
        "test_dispatch_never_second_job_for_same_action": "同一条动作在失败、不确定、过期、账号暂停后恢复等情况下都不会生成第二个写任务",
        "test_seat_trim_after_downgrade": "降档后超出执行位的账号不扫描、不起草、不发送",
    },
    # 商家端接口
    "api": {
        "test_approve_only_from_draft": "只有草稿能通过；已发送、失败、不确定的动作不能被再次通过",
        "test_reject_and_cancel_state_rules": "不发、取消的状态约束；排队中的取消连同任务一起取消；发送中的拒绝",
        "test_edit_text_rechecks_and_demotes": "改文案后用站点词表和产品禁用词重新检查；有 block 命中时已通过的退回草稿",
        "test_edit_text_validation": "文案为空或超过 500 字被拒绝",
        "test_redraft_and_regenerate_in_place": "重新起草、重新生成不报错，且同一条线索始终只有一条草稿",
        "test_draft_for_contacted_person_explains": "对已触达的人起草返回清楚的说明，不是 500",
        "test_leads_filters_sort_and_pagination": "线索列表的筛选（任务、平台、状态、最低分、搜索）、排序、分页",
        "test_actions_filters": "动作列表的筛选（状态、任务、账号、种类、来源）",
        "test_leads_batch_ops": "线索批量操作：忽略、按分数恢复、拉黑、起草、成交、无效",
        "test_blacklist_crud_and_shape": "黑名单增删查；返回结构里只有约定字段；必须给用户或关键词之一",
        "test_campaign_validation": "任务校验：关键词、平台与账号匹配、私信只在支持的平台、数值上下限",
        "test_campaign_start_pause_scan_rules": "开始需要关键词和账号；立即扫描 10 分钟内只能一次",
        "test_product_crud_and_archive_guard": "产品增删改查；有进行中的任务时不能归档",
        "test_overview_and_usage_shapes": "总览与用量接口的返回结构和数字",
        "test_ai_helpers_check_quota_and_charge": "AI 填档案、推荐关键词：先看额度、成功才扣、模型不可用时说明清楚",
        "test_stop_operations_after_subscription_expired": "订阅到期后仍能暂停任务、不发、取消、忽略、删黑名单；新建和起草被拒",
        "test_workspace_isolation_phase2": "看不到也操作不了别的工作区的产品、任务、线索、动作、黑名单",
        "test_batch_errors_are_user_messages": "批量接口的失败原因是给用户看的文案，不含异常原文",
    },
    # 管理端
    "admin": {
        "test_admin_llm_key_never_returned": "AI 配置接口只返回是否已设置和尾号；留空提交不改密钥",
        "test_admin_llm_test_reports_result": "测试连接返回成功与耗时或失败原因",
        "test_admin_ai_usage_month": "按月的 AI 用量：总计与各工作区明细、额度",
        "test_admin_platform_accounts_row_fields": "全站账号列表的行带工作区名、执行端名与在线状态、今日已发",
        "test_admin_runners_row_fields_and_filters": "执行端列表的行带工作区名、最后 IP、承载账号数；类型、在线、搜索筛选",
        "test_admin_workspace_detail_fields": "工作区详情带状态、创建时间、风险确认、所有者、账号、执行端、最近动作",
        "test_admin_dashboard_marketing_numbers": "看板里的在线执行端、今日触达、本月 AI 用量、趋势里的触达数",
        "test_admin_users_have_workspace_id": "用户列表和详情带 workspace_id",
        "test_admin_settings_nested_keys_saved_whole": "limits、risk_words 这类嵌套设置整键保存，新平台的键不会被丢掉",
        "test_admin_trial_plan_price_zero_editable": "价格为 0 的试用套餐可以在后台编辑",
        "test_admin_permissions_phase2": "新增管理接口的权限：普通用户 403，客服只读，管理员可改",
    },
}


def existing() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted(TESTS.glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                found[node.name] = sum(1 for item in ast.walk(node) if isinstance(item, ast.Assert))
    return found


def main(argv: list[str]) -> int:
    groups = argv or list(RULES)
    unknown = [name for name in groups if name not in RULES]
    if unknown:
        print(f"没有这个分组：{', '.join(unknown)}；可选：{', '.join(RULES)}")
        return 2
    found = existing()
    problems = 0
    for group in groups:
        missing = 0
        for name, meaning in RULES[group].items():
            if name not in found:
                missing += 1
                print(f"[{group}] 缺少用例 {name}：{meaning}")
            elif found[name] < MIN_ASSERTS:
                missing += 1
                print(f"[{group}] 断言太少（{found[name]} 条）{name}：{meaning}")
        problems += missing
        print(f"[{group}] 应有 {len(RULES[group])} 个用例，有问题的 {missing} 个")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
