"""Versioned prompt files in prompts/ + your few-shot examples in examples/."""
from __future__ import annotations

import re

from . import ROOT

PROMPTS = ROOT / "prompts"
EXAMPLES = ROOT / "examples"


def load(prompt_name: str, **values) -> str:
    """Load the newest version, e.g. prompts/clip_finder.v2.md beats .v1.md."""
    files = sorted(PROMPTS.glob(f"{prompt_name}.v*.md"), key=lambda p: int(p.stem.rsplit(".v", 1)[1]))
    if not files:
        raise FileNotFoundError(f"no prompt prompts/{prompt_name}.v*.md")
    text = files[-1].read_text(encoding="utf-8")
    values.setdefault("examples", examples())
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", str(v))
    return re.sub(r"\{\{\w+\}\}", "(none)", text)   # placeholders a caller did not fill


def examples(limit_chars: int = 2500) -> str:
    parts = []
    for p in sorted(EXAMPLES.glob("*.md")):
        body = p.read_text(encoding="utf-8").strip()
        body = "\n".join(l for l in body.splitlines() if not l.startswith("<!--")).strip()
        if body:
            parts.append(f"### {p.stem}\n{body}")
    joined = "\n\n".join(parts)
    return joined[:limit_chars] if joined else "(no examples yet)"
