"""查「用到了却没定义、没导入的名字」。

    python tools/check_names.py api            # 查一个目录
    python tools/check_names.py api/flow/build.py

有问题时每个一行打印 `文件:行号: 名字 没有定义`，退出码 1；没有问题退出码 0。
`api/tests/test_p1_align.py` 里有一条用例对 `api/` 跑它，名字漏导入的问题在测试阶段就会被拦下。

做法：代码里的名字用标准库 symtable 看作用域（函数里读了一个既不是局部、也不在模块层和内置里的名字就算）；
类型标注在 `from __future__ import annotations` 下不会被求值，symtable 看不到，另用 ast 把标注里的名字单独查一遍
（pydantic 的模型、FastAPI 的参数会在运行时去解析这些标注）。
"""

from __future__ import annotations

import ast
import builtins
import symtable
import sys
from pathlib import Path

MODULE_NAMES = {"__file__", "__name__", "__doc__", "__package__", "__spec__", "__loader__", "__builtins__", "__path__", "__class__"}
KNOWN = set(dir(builtins)) | MODULE_NAMES
SKIP_DIRS = {"__pycache__", ".git", "node_modules", "migrations"}


def _tables(table: symtable.SymbolTable):
    yield table
    for child in table.get_children():
        yield from _tables(child)


def _line_of(tree: ast.AST, name: str) -> int:
    lines = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == name]
    return min(lines) if lines else 0


def _annotations(tree: ast.AST):
    """所有类型标注的表达式：参数、返回值、带标注的赋值。"""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            arguments = node.args
            for arg in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg):
                if arg is not None and arg.annotation is not None:
                    yield arg.annotation
            if node.returns is not None:
                yield node.returns
        elif isinstance(node, ast.AnnAssign):
            yield node.annotation


def _is_literal(node: ast.AST) -> bool:
    target = node.value if isinstance(node, ast.Subscript) else None
    return isinstance(target, ast.Name) and target.id == "Literal" or isinstance(target, ast.Attribute) and target.attr == "Literal"


def _annotation_names(annotation: ast.AST):
    if isinstance(annotation, ast.Name):
        yield annotation.id, annotation.lineno
        return
    if _is_literal(annotation):
        # Literal["a", "b"] 里的字符串是取值，不是名字
        yield from _annotation_names(annotation.value)
        return
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        # 写成字符串的标注：能当表达式解析的再看里面的名字
        try:
            inner = ast.parse(annotation.value, mode="eval")
        except SyntaxError:
            return
        for sub in ast.walk(inner):
            if isinstance(sub, ast.Name):
                yield sub.id, annotation.lineno
        return
    for child in ast.iter_child_nodes(annotation):
        yield from _annotation_names(child)


def _bound(symbol: symtable.Symbol) -> bool:
    return symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace()


def check_source(source: str, filename: str) -> list[tuple[int, str]]:
    """返回（行号，名字）的列表。有 `import *` 的文件没法静态判断，直接跳过。"""
    tree = ast.parse(source, filename)
    if any(isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names) for node in ast.walk(tree)):
        return []
    top = symtable.symtable(source, filename, "exec")
    tables = list(_tables(top))
    module_names = {symbol.get_name() for symbol in top.get_symbols() if _bound(symbol)}
    # 函数里用 global 声明后赋值的名字，也算模块层有
    for table in tables[1:]:
        module_names |= {symbol.get_name() for symbol in table.get_symbols() if symbol.is_declared_global() and symbol.is_assigned()}
    # 文件里任何地方绑定过的名字（局部的类、类型别名等），标注里用到时不报
    bound_anywhere = {symbol.get_name() for table in tables for symbol in table.get_symbols() if _bound(symbol) or symbol.is_parameter()}

    missing: dict[str, int] = {}
    for table in tables:
        for symbol in table.get_symbols():
            name = symbol.get_name()
            if not symbol.is_referenced() or name in KNOWN or name in module_names:
                continue
            # 模块层：读了却从没绑定过；函数和类里：按全局去找却找不到
            unresolved = not _bound(symbol) if table is top else symbol.is_global()
            if unresolved:
                missing.setdefault(name, _line_of(tree, name))
    for annotation in _annotations(tree):
        for name, line in _annotation_names(annotation):
            if name not in KNOWN and name not in module_names and name not in bound_anywhere:
                missing.setdefault(name, line)
    return sorted((line, name) for name, line in missing.items())


def iter_files(target: Path):
    if target.is_file():
        yield target
        return
    for path in sorted(target.rglob("*.py")):
        if not SKIP_DIRS & set(path.parts):
            yield path


def main(argv: list[str]) -> int:
    targets = [Path(item) for item in argv] or [Path("api")]
    found = 0
    for target in targets:
        for path in iter_files(target):
            try:
                problems = check_source(path.read_text(encoding="utf-8"), str(path))
            except SyntaxError as exc:
                print(f"{path}:{exc.lineno or 0}: 语法错误 {exc.msg}")
                found += 1
                continue
            for line, name in problems:
                print(f"{path}:{line}: {name} 没有定义")
                found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
