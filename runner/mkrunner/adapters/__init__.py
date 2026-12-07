"""按子包自动发现 ADAPTER。某个适配器导入失败不影响其他适配器。"""

from __future__ import annotations

import importlib
import logging
import pkgutil

log = logging.getLogger("mkrunner.adapters")

_registry: dict | None = None


def get_registry(*, reload: bool = False) -> dict:
    global _registry
    if _registry is not None and not reload:
        return _registry
    import mkrunner.adapters as pkg

    found: dict = {}
    for info in pkgutil.iter_modules(pkg.__path__):
        if not info.ispkg or info.name.startswith("_"):
            continue
        module_name = f"mkrunner.adapters.{info.name}"
        try:
            module = importlib.import_module(module_name)
        except Exception:
            log.exception("适配器 %s 导入失败，已跳过", info.name)
            continue
        adapter = getattr(module, "ADAPTER", None)
        if adapter is None:
            log.warning("适配器包 %s 没有导出 ADAPTER", info.name)
            continue
        found[adapter.platform] = adapter
        log.info("已加载适配器 %s，能力 %s", adapter.platform, ",".join(sorted(adapter.capabilities)))
    _registry = found
    return found
