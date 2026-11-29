"""Secrets: read from .env (git-ignored) or the real environment.

Naming convention: every key starts with its platform's prefix, e.g.
  YOUTUBE_CLIENT_ID, INSTAGRAM_ACCESS_TOKEN, X_ACCESS_TOKEN ...
Each publisher declares the keys it needs, so `run.py env` can check them and
write .env.example. Refreshed OAuth tokens go to .secrets/tokens/<platform>.json.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import ROOT
from .util import read_json, write_json

ENV_FILE = ROOT / ".env"
TOKENS_DIR = ROOT / ".secrets" / "tokens"


def parse_dotenv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:]
        key, val = line.split("=", 1)
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()
        out[key.strip()] = val
    return out


class Secrets:
    """Read-only view of secrets. Real environment variables win over .env."""

    def __init__(self, values: dict[str, str] | None = None):
        if values is None:
            values = parse_dotenv(ENV_FILE.read_text(encoding="utf-8")) if ENV_FILE.exists() else {}
            values = {**values, **{k: v for k, v in os.environ.items() if k in values or "_" in k}}
        self._values = values

    def get(self, key: str, default: str = "") -> str:
        return self._values.get(key, "") or default

    def missing(self, keys: tuple[str, ...] | list[str]) -> list[str]:
        return [k for k in keys if not self.get(k)]


class TokenStore:
    """Per-platform token cache (access/refresh tokens obtained at runtime)."""

    def __init__(self, directory: Path = TOKENS_DIR):
        self.dir = Path(directory)

    def load(self, platform: str) -> dict:
        return read_json(self.dir / f"{platform}.json", {}) or {}

    def save(self, platform: str, data: dict) -> None:
        path = write_json(self.dir / f"{platform}.json", data)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
