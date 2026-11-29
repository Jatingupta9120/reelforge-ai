"""Platform registry. Platforms register themselves with @register; every
module in this package is imported automatically, so adding a file is enough."""
from __future__ import annotations

import importlib
import pkgutil

from .base import Platform

_REGISTRY: dict[str, type[Platform]] = {}
_LOADED = False


def register(cls: type[Platform]) -> type[Platform]:
    if cls.key in _REGISTRY and _REGISTRY[cls.key] is not cls:
        raise ValueError(f"platform '{cls.key}' registered twice")
    _REGISTRY[cls.key] = cls
    return cls


def _discover() -> None:
    global _LOADED
    if _LOADED:
        return
    from . import __name__ as pkg, __path__ as path
    for mod in pkgutil.iter_modules(path):
        if not mod.name.startswith("_") and mod.name not in ("base", "registry"):
            importlib.import_module(f"{pkg}.{mod.name}")
    _LOADED = True


def all_platforms() -> dict[str, type[Platform]]:
    _discover()
    return dict(_REGISTRY)


def get(key: str) -> Platform:
    reg = all_platforms()
    if key not in reg:
        raise KeyError(f"unknown platform '{key}'. Known: {', '.join(sorted(reg))}")
    return reg[key]()


def enabled(config) -> list[Platform]:
    return [get(k) for k in config.get("platforms.enabled", [])]


def for_kind(config, kind: str) -> list[Platform]:
    return [p for p in enabled(config) if kind in p.kinds]
