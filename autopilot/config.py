"""Configuration: config.example.yaml holds every default; config.yaml overrides it.

Non-secret settings only. Secrets live in .env (see env.py).
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from . import ROOT

EXAMPLE = ROOT / "config.example.yaml"
USER = ROOT / "config.yaml"


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class Config:
    def __init__(self, data: dict):
        self.data = data

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        base = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8")) or {}
        path = Path(path) if path else USER
        over = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
        return cls(_merge(base, over or {}))

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def section(self, name: str) -> dict:
        return dict(self.data.get(name) or {})

    def path(self, dotted: str) -> Path | None:
        val = self.get(dotted)
        if not val:
            return None
        p = Path(val)
        return p if p.is_absolute() else ROOT / p
