"""The AI brain. One entry point: ask(prompt, schema).

Backends are tried in order (config brain.backends): Claude Code CLI on your
Pro plan (`claude -p`, NO API key), then Ollama if installed, then None so the
caller falls back to rule-based logic. Results are cached by prompt hash.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from .. import ROOT
from ..log import get
from ..schema import validate
from ..util import read_json, sha, write_json
from .backends import BACKENDS, BackendUnavailable

log = get("brain")
CACHE = ROOT / "cache" / "brain"
USAGE = ROOT / "logs" / "brain_usage.jsonl"


def extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        a, b = text.find(opener), text.rfind(closer)
        if a != -1 and b > a:
            try:
                return json.loads(text[a:b + 1])
            except json.JSONDecodeError:
                continue
    return json.loads(text)


class Brain:
    def __init__(self, config, extra_check: Callable[[Any], list[str]] | None = None):
        self.cfg = config
        self.backends = [BACKENDS[name](config) for name in config.get("brain.backends", ["claude_cli"])
                         if name in BACKENDS]
        self.retries = int(config.get("brain.retries", 3))
        self.last_backend = "none"

    def ask(self, prompt: str, schema: dict, *, task: str = "task",
            check: Callable[[Any], list[str]] | None = None) -> Any | None:
        """Return validated JSON or None (caller then uses its rule-based fallback)."""
        key = sha(prompt, schema)
        cached = read_json(CACHE / f"{key}.json")
        if cached is not None:
            self.last_backend = "cache"
            log.info("[%s] brain: cache hit", task)
            return cached
        for backend in self.backends:
            if not backend.available():
                continue
            feedback = ""
            for attempt in range(1, self.retries + 1):
                full = prompt + _schema_hint(schema) + feedback
                try:
                    raw, usage = backend.complete(full)
                except BackendUnavailable as e:
                    log.warning("[%s] %s unavailable: %s", task, backend.name, e)
                    break
                self._log_usage(task, backend.name, attempt, usage, len(full))
                try:
                    data = extract_json(raw)
                except (json.JSONDecodeError, ValueError):
                    feedback = "\n\nYour last reply was not valid JSON. Reply with JSON only."
                    continue
                errs = validate(data, schema) + (check(data) if check else [])
                if not errs:
                    self.last_backend = backend.name
                    log.info("[%s] brain backend used: %s (attempt %d)", task, backend.name, attempt)
                    write_json(CACHE / f"{key}.json", data)
                    return data
                log.warning("[%s] %s attempt %d rejected: %s", task, backend.name, attempt, "; ".join(errs[:5]))
                feedback = ("\n\nYour last reply was rejected for these reasons. Fix them and reply with "
                            "the full JSON again:\n- " + "\n- ".join(errs[:15]))
        self.last_backend = "rules"
        log.warning("[%s] no AI backend succeeded -> rule-based fallback", task)
        return None

    @staticmethod
    def _log_usage(task, backend, attempt, usage, prompt_chars):
        USAGE.parent.mkdir(parents=True, exist_ok=True)
        with open(USAGE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"task": task, "backend": backend, "attempt": attempt,
                                "prompt_chars": prompt_chars, **(usage or {})}) + "\n")


def _schema_hint(schema: dict) -> str:
    return ("\n\nReply with ONLY a JSON value (no prose, no markdown) matching this JSON schema:\n"
            + json.dumps(schema, ensure_ascii=False))
