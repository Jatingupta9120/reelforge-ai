"""Small shared helpers: hashing, JSON IO, environment detection."""
import hashlib
import json
import os
import platform
import shutil
from pathlib import Path
from typing import Any


def sha(*parts: Any) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(json.dumps(p, sort_keys=True, default=str).encode("utf-8"))
    return h.hexdigest()[:16]


def file_hash(path: Path, chunk: int = 8 * 1024 * 1024) -> str:
    """Fast content hash: size + first and last 8 MB (good enough for videos)."""
    path = Path(path)
    size = path.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(chunk))
        if size > chunk:
            f.seek(max(size - chunk, chunk))
            h.update(f.read(chunk))
    return h.hexdigest()[:16]


def read_json(path: Path, default: Any = None) -> Any:
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return path


def is_windows() -> bool:
    return platform.system() == "Windows"


def shell_problem() -> str | None:
    """Return a message if we are inside MSYS2/UCRT64 instead of Git Bash."""
    msystem = os.environ.get("MSYSTEM", "")
    if msystem in {"UCRT64", "MSYS", "CLANG64", "CLANG32", "CLANGARM64"}:
        return f"You are in an MSYS2 {msystem} shell. Close it and open **Git Bash** (Git for Windows) instead."
    if msystem == "MINGW64" and shutil.which("pacman"):
        return "This looks like MSYS2 MINGW64 (pacman found). Open **Git Bash** (Git for Windows) instead."
    return None


def human_s(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"
