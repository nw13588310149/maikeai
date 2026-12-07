"""查看一次全链路验收留下的现场：库里各表的状态分布，以及各进程日志里的异常。

用法（在 marketing/ 下）::

    python tools/e2e_inspect.py                 # 看系统临时目录里最新的一次（e2e_local.py 失败或 --keep 时保留）
    python tools/e2e_inspect.py <临时目录>

只读，不改任何东西。
"""

from __future__ import annotations

import re
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path

ERROR_LINE = re.compile(r"^(sqlalchemy\.exc\.\w+|sqlite3\.\w+|[\w.]*Error|[\w.]*Exception): ?(.*)")
CODE_LINE = re.compile(r'File ".*[\\/]marketing[\\/](.+?)", line (\d+), in (\w+)')

QUERIES = [
    ("线索状态", "select status, count(*) from leads group by status"),
    ("触达动作状态", "select kind, state, count(*) from outreach_actions group by kind, state"),
    ("任务", "select kind, status, count(*) from jobs group by kind, status"),
    ("账号", "select id, platform, state, next_action_at, last_action_at from platform_accounts"),
    ("用量计数", "select period, metric, account_id, value from usage_counters order by period, metric"),
    ("同一个人有多条线索的人数", "select count(*) from (select platform_uid from leads group by platform_uid having count(*) > 1)"),
    ("没有评论时间的线索数 / 线索总数", "select sum(content_at is null), count(*) from leads"),
    ("截图", "select count(*) from artifacts"),
    ("带截图的动作数", "select count(*) from outreach_actions where artifact_id is not null"),
]


def latest_dir() -> Path:
    found = sorted(Path(tempfile.gettempdir()).glob("mk-e2e-*"), key=lambda item: item.stat().st_mtime)
    if not found:
        raise SystemExit("系统临时目录里没有 mk-e2e-* 目录")
    return found[-1]


def show_db(path: Path) -> None:
    if not path.exists():
        print("没有数据库文件")
        return
    conn = sqlite3.connect(path)
    try:
        for title, sql in QUERIES:
            try:
                rows = conn.execute(sql).fetchall()
            except sqlite3.Error as exc:
                rows = [f"查询失败：{exc}"]
            print(f"{title}: {rows}")
    finally:
        conn.close()


def show_log(path: Path) -> None:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    errors: Counter[str] = Counter()
    places: Counter[str] = Counter()
    for line in lines:
        match = ERROR_LINE.match(line)
        if match:
            errors[f"{match.group(1)}: {match.group(2)[:150]}"] += 1
        match = CODE_LINE.search(line)
        if match:
            places[f"{match.group(1)}:{match.group(2)} {match.group(3)}"] += 1
    if not errors and not places:
        return
    print(f"\n--- {path.name}：异常（次数）")
    for text, count in errors.most_common(8):
        print(f"{count:5}  {text}")
    print(f"--- {path.name}：出错时经过的项目代码（次数）")
    for text, count in places.most_common(10):
        print(f"{count:5}  {text}")


def main(argv: list[str]) -> int:
    workdir = Path(argv[0]) if argv else latest_dir()
    print(f"现场目录：{workdir}")
    show_db(workdir / "e2e.db")
    for log in sorted(workdir.glob("*.log")):
        show_log(log)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
