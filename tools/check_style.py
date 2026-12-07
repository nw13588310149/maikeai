"""代码书写规范检查（契约第 12.1 节）。

用法（在 marketing/ 下）::

    python tools/check_style.py                         # 检查 api、runner、tools
    python tools/check_style.py api/billing             # 只检查指定目录或文件
    python tools/check_style.py api --exclude api/ai    # 检查 api，但跳过 api/ai（--exclude 可以写多次）

检查项：
1. 一行只写一条语句（不用分号把语句连在一起）。
2. 复合语句（def / class / if / for / while / with / try）的语句体另起一行。
3. 缩进为 4 个空格的整数倍，不用制表符。
4. 行宽不超过 MAX_LINE 个字符。
5. 函数参数写类型注解（测试和迁移文件除外）：每个文件里没有注解的参数不超过 MAX_UNANNOTATED 个。

有问题时逐条列出并以退出码 1 结束。
"""

from __future__ import annotations

import ast
import pathlib
import sys

MAX_LINE = 140
MAX_UNANNOTATED = 3
NO_ANNOTATION_PARTS = {"tests", "migrations"}
ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_TARGETS = ("api", "runner", "tools")
SKIP_PARTS = {"__pycache__", "node_modules", "var", "build", "dist", ".venv", "venv"}

COMPOUND = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
)


def iter_files(targets: list[str], excludes: list[str]) -> list[pathlib.Path]:
    """列出要检查的文件：去重，跳过 excludes 指定的目录或文件。目标不存在时直接报错。"""
    skipped = [(ROOT / item).resolve() for item in excludes]
    files: dict[pathlib.Path, None] = {}
    for target in targets:
        path = (ROOT / target).resolve()
        if not path.exists():
            raise SystemExit(f"找不到要检查的目录或文件：{target}")
        candidates = [path] if path.is_file() else sorted(path.rglob("*.py"))
        for item in candidates:
            if SKIP_PARTS & set(item.parts):
                continue
            if any(item == skip or skip in item.parents for skip in skipped):
                continue
            files[item] = None
    return list(files)


def parse_args(argv: list[str]) -> tuple[list[str], list[str]]:
    """拆出检查目标和 --exclude 指定的排除项；不认识的选项直接报错。"""
    targets: list[str] = []
    excludes: list[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--exclude":
            if index + 1 >= len(argv):
                raise SystemExit("--exclude 后面要跟一个目录或文件")
            excludes.append(argv[index + 1])
            index += 2
            continue
        if arg.startswith("--exclude="):
            excludes.append(arg.split("=", 1)[1])
        elif arg.startswith("-"):
            raise SystemExit(f"不认识的选项：{arg}（只支持 --exclude）")
        else:
            targets.append(arg)
        index += 1
    return targets or list(DEFAULT_TARGETS), excludes


def statement_lists(tree: ast.AST):
    """逐个给出语法树里的语句列表（模块体、函数体、分支体等）。"""
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                yield node, field, block
        for handler in getattr(node, "handlers", []) or []:
            yield handler, "body", handler.body


def check_file(path: pathlib.Path) -> list[str]:
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    for number, line in enumerate(lines, start=1):
        if len(line) > MAX_LINE:
            problems.append(f"{number}: 行宽 {len(line)} 超过 {MAX_LINE}")
        if line.lstrip(" ").startswith("\t"):
            problems.append(f"{number}: 用了制表符缩进")

    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [f"{exc.lineno}: 语法错误 {exc.msg}"]

    for owner, field, block in statement_lists(tree):
        previous_line = None
        for statement in block:
            if previous_line is not None and statement.lineno == previous_line:
                problems.append(f"{statement.lineno}: 一行写了多条语句")
            previous_line = getattr(statement, "end_lineno", statement.lineno)
            if statement.col_offset % 4 != 0:
                problems.append(f"{statement.lineno}: 缩进不是 4 个空格的整数倍")
        first = block[0]
        owner_line = getattr(owner, "lineno", None)
        if field == "body" and isinstance(owner, COMPOUND + (ast.ExceptHandler,)) and owner_line == first.lineno:
            problems.append(f"{first.lineno}: 语句体没有另起一行")

    if not NO_ANNOTATION_PARTS & set(path.parts):
        problems.extend(unannotated(tree))

    return sorted(set(problems), key=lambda item: int(item.split(":", 1)[0]))


def unannotated(tree: ast.AST) -> list[str]:
    """函数参数没有类型注解的地方。数量在 MAX_UNANNOTATED 以内时放过。"""
    missing: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        names = [
            arg.arg
            for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            if arg.annotation is None and arg.arg not in ("self", "cls")
        ]
        if names:
            missing.append(f"{node.lineno}: 函数 {node.name} 的参数缺类型注解：{', '.join(names)}")
    count = sum(item.count(",") + 1 for item in missing)
    return missing if count > MAX_UNANNOTATED else []


def main(argv: list[str]) -> int:
    targets, excludes = parse_args(argv)
    files = iter_files(targets, excludes)
    bad_files = 0
    total = 0
    for path in files:
        problems = check_file(path)
        if not problems:
            continue
        bad_files += 1
        total += len(problems)
        relative = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        shown = problems[:8]
        for problem in shown:
            print(f"{relative}:{problem}")
        if len(problems) > len(shown):
            print(f"{relative}: 另有 {len(problems) - len(shown)} 处")
    print(f"检查 {len(files)} 个文件，{bad_files} 个文件有问题，共 {total} 处")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
