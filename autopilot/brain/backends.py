"""Brain backends (Strategy pattern). Add one by subclassing Backend and
registering it in BACKENDS."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

import requests


class BackendUnavailable(RuntimeError):
    pass


class Backend:
    name = "base"

    def __init__(self, config):
        self.cfg = config

    def available(self) -> bool:
        raise NotImplementedError

    def complete(self, prompt: str) -> tuple[str, dict]:
        raise NotImplementedError


SYSTEM = ("You are a careful assistant for a video creator's content pipeline. Follow the user's rules exactly, "
          "never invent facts, numbers or claims, and reply with JSON only when asked for JSON.")


class ClaudeCLI(Backend):
    """Claude Code headless mode on the user's Pro plan. Never uses an API key."""
    name = "claude_cli"
    LIMIT_HINTS = ("usage limit", "rate limit", "limit reached", "credit balance", "quota", "not logged in", "login")

    def available(self) -> bool:
        return shutil.which("claude") is not None

    def complete(self, prompt: str) -> tuple[str, dict]:
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        # Minimal context = far fewer tokens per call (saves your plan limits):
        # own short system prompt, no tools, no MCP servers, no project settings.
        cmd = [shutil.which("claude") or "claude", "-p", "--output-format", "json",
               "--system-prompt", SYSTEM, "--tools", "", "--strict-mcp-config",
               "--no-session-persistence", "--setting-sources", "user"]
        if model := self.cfg.get("brain.claude_model"):
            cmd += ["--model", model]
        # run in an empty folder so no project files/CLAUDE.md get pulled into context
        with tempfile.TemporaryDirectory() as empty:
            try:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", timeout=int(self.cfg.get("brain.timeout_s", 240)),
                                      cwd=empty, env=env)
            except subprocess.TimeoutExpired as e:
                raise BackendUnavailable("claude -p timed out") from e
        out = proc.stdout.strip()
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            payload = {"result": out, "is_error": proc.returncode != 0}
        text = str(payload.get("result", ""))
        if proc.returncode != 0 or payload.get("is_error"):
            msg = (text or proc.stderr or "").strip()[:300]
            raise BackendUnavailable(msg or f"exit code {proc.returncode}")
        usage = {"usage": payload.get("usage"), "duration_ms": payload.get("duration_ms"),
                 "plan_equiv_cost_usd": payload.get("total_cost_usd")}
        return text, usage


class Ollama(Backend):
    name = "ollama"
    URL = "http://127.0.0.1:11434"

    def available(self) -> bool:
        try:
            return requests.get(f"{self.URL}/api/tags", timeout=2).ok
        except requests.RequestException:
            return False

    def complete(self, prompt: str) -> tuple[str, dict]:
        try:
            r = requests.post(f"{self.URL}/api/generate", timeout=600, json={
                "model": self.cfg.get("brain.ollama_model", "llama3.1:8b"),
                "prompt": prompt, "stream": False, "format": "json"})
            r.raise_for_status()
        except requests.RequestException as e:
            raise BackendUnavailable(str(e)) from e
        d = r.json()
        return d.get("response", ""), {"eval_count": d.get("eval_count")}


class Rules(Backend):
    """Marker backend: returning None from Brain.ask means 'use rule-based logic'."""
    name = "rules"

    def available(self) -> bool:
        return False


BACKENDS = {b.name: b for b in (ClaudeCLI, Ollama, Rules)}
