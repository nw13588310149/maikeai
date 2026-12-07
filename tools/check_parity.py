"""通用接口返回结构对照：同一套场景分别在 `product/api`（原项目）和 `marketing/api` 里跑一遍，
比较各接口返回的 JSON 字段是否一致（契约第 12.2 节）。

用法（在 marketing/ 下）::

    python tools/check_parity.py            # 只列出差异
    python tools/check_parity.py -v         # 同时列出一致的接口

允许的差异（游戏相关字段被去掉、工作区与套餐相关字段被加上）写在下面两张表里，其余差异都算问题。
有问题时以退出码 1 结束。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

MARKETING = Path(__file__).resolve().parent.parent
PRODUCT = MARKETING.parent / "product"
PROBE = Path(__file__).resolve().parent / "parity_probe.py"

# 原项目有、新项目可以没有的字段（游戏业务）
PRODUCT_ONLY_OK = re.compile(
    r"(game_account|subscription|instance|hosting|slot|gift|tech_rush|silicon|server_name|role_name|credential"
    r"|^GET /admin/dashboard:(accounts|instances|instance_stats)"
    r"|^GET /admin/users/\{uid\}:(accounts|subscriptions)"
    r"|^GET /me:stats\.accounts"
    r"|risk_ack|risk$|\.risk\.)"
)
# 新项目有、原项目没有的字段（工作区、套餐档位、看板新指标）
MARKETING_ONLY_OK = re.compile(
    r"(workspace|plan_name|plan_code|expire_at|tier|local_seats|cloud_seats|ai_units|features|meta$"
    r"|^GET /admin/dashboard:(workspaces_active|runners_online|ai_units_month|trend|today\.sent))"
)


def probe(root: Path) -> dict:
    result = subprocess.run(
        [sys.executable, str(PROBE), str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    for line in result.stdout.splitlines():
        if line.startswith("@@PROBE@@"):
            return json.loads(line[len("@@PROBE@@"):])
    tail = (result.stderr or result.stdout).strip().splitlines()[-12:]
    raise SystemExit(f"探针在 {root} 运行失败：\n" + "\n".join(tail))


def diff(path: str, old, new, out: list[tuple[str, str]]) -> None:
    """递归比较两个结构，把差异写进 out：(哪一侧独有, 路径)。"""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            child = f"{path}.{key}" if not path.endswith(":") else f"{path}{key}"
            if key not in new:
                out.append(("product", child))
            elif key not in old:
                out.append(("marketing", child))
            else:
                diff(child, old[key], new[key], out)
        return
    if isinstance(old, list) and isinstance(new, list):
        if old and new:
            diff(path + "[]", old[0], new[0], out)
        elif old and not new:
            out.append(("empty-marketing", path))
        elif new and not old:
            out.append(("empty-product", path))
        return
    if type(old) is not type(new):
        out.append(("type", path))


def main(argv: list[str]) -> int:
    verbose = "-v" in argv
    old = probe(PRODUCT)
    new = probe(MARKETING)
    problems = 0

    for label in sorted(set(old["errors"]) | set(new["errors"])):
        in_old = old["errors"].get(label)
        in_new = new["errors"].get(label)
        if in_new and not in_old:
            problems += 1
            print(f"[失败] {label}\n       原项目正常，新项目：{in_new}")
        elif in_old and in_new:
            print(f"[跳过] {label}：两边都失败（原项目：{in_old[:80]}）")
        elif in_old:
            print(f"[跳过] {label}：原项目失败（{in_old[:80]}），新项目正常")

    for label in sorted(set(old["shapes"]) & set(new["shapes"])):
        found: list[tuple[str, str]] = []
        diff(label + ":", old["shapes"][label], new["shapes"][label], found)
        lines = []
        for side, path in found:
            if side == "product" and not PRODUCT_ONLY_OK.search(path):
                lines.append(f"       缺少字段      {path}")
            elif side == "marketing" and not MARKETING_ONLY_OK.search(path):
                lines.append(f"       多出字段      {path}")
            elif side == "type":
                lines.append(f"       类型不同      {path}")
            elif side == "empty-marketing":
                lines.append(f"       新项目为空列表，原项目有数据  {path}")
            elif side == "empty-product":
                lines.append(f"       原项目为空列表，新项目有数据  {path}")
        if lines:
            problems += len(lines)
            print(f"[不一致] {label}")
            print("\n".join(lines))
        elif verbose:
            print(f"[一致] {label}")

    only_old = sorted(set(old["shapes"]) - set(new["shapes"]) - set(new["errors"]))
    for label in only_old:
        problems += 1
        print(f"[失败] {label}：新项目没有返回结果")

    compared = len(set(old["shapes"]) & set(new["shapes"]))
    print(f"对照 {compared} 个接口，{problems} 处问题")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
