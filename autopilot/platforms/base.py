"""Platform abstractions.

  Platform   — WHAT to write for a platform (copy fields + limits) and how to turn
               that copy into the final caption text. Pure, no network.
  Publisher  — HOW to upload to that platform. Gets its dependencies injected
               (secrets, token store, http client, media host), so it is easy to
               test and to swap.

To add a platform: create autopilot/platforms/<name>.py with a Platform subclass
decorated with @register (and optionally a Publisher subclass set as
`publisher_cls`), add the name to config.yaml platforms.enabled, put its keys
in .env. The pipeline, review, packaging and `run.py publish` pick it up.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

LONG = "long"      # 16:9 full video
SHORT = "short"    # 9:16 clip


# ------------------------------------------------------------------ copy spec
@dataclass(frozen=True)
class Field:
    name: str
    desc: str
    max_chars: int | None = None
    is_list: bool = False
    min_items: int = 0
    max_items: int | None = None
    grounded: bool = True          # must be traceable to transcript spans

    def schema(self) -> dict:
        if self.is_list:
            s: dict = {"type": "array", "items": {"type": "string"}}
            if self.min_items:
                s["minItems"] = self.min_items
            if self.max_items:
                s["maxItems"] = self.max_items
            if self.max_chars:
                s["items"]["maxLength"] = self.max_chars
            return s
        s = {"type": "string"}
        if self.max_chars:
            s["maxLength"] = self.max_chars
        return s


@dataclass
class CopyContext:
    """Everything a platform needs to write or format copy for one post."""
    kind: str
    hook: str
    sentences: list[tuple[int, str]]          # (sentence index, text) for this video/clip
    creator: dict
    hashtags: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(t for _, t in self.sentences)


def clamp(text: str, n: int | None) -> str:
    text = " ".join((text or "").split())
    if not n or len(text) <= n:
        return text
    cut = text[: n - 1].rsplit(" ", 1)[0]
    return cut.rstrip(",;:-") + "…"


def tags_line(tags: list[str]) -> str:
    return " ".join(t if t.startswith("#") else f"#{t}" for t in tags)


class Platform(ABC):
    key: ClassVar[str]
    label: ClassVar[str]
    kinds: ClassVar[tuple[str, ...]] = (SHORT,)
    posts_video: ClassVar[bool] = True          # False = text post (Threads/X insights)
    publisher_cls: ClassVar[type["Publisher"] | None] = None

    # ---- copy spec
    @abstractmethod
    def fields(self, kind: str) -> list[Field]:
        ...

    def guidance(self, kind: str) -> str:
        """Extra one-line writing rule for the brain."""
        return ""

    def schema(self, kind: str) -> dict:
        fs = self.fields(kind)
        props = {f.name: f.schema() for f in fs}
        props["spans"] = {"type": "array", "items": {"type": "integer"}, "minItems": 1}
        return {"type": "object", "required": [f.name for f in fs] + ["spans"], "properties": props}

    def grounded_text(self, kind: str, copy: dict) -> str:
        parts = []
        for f in self.fields(kind):
            if f.grounded:
                v = copy.get(f.name, "")
                parts.append(" ".join(v) if isinstance(v, list) else str(v))
        return " ".join(parts)

    # ---- rule-based fallback (no AI available): built from the transcript only
    FALLBACK_QUESTION = "Is topic pe aapka kya experience hai?"

    def fallback_copy(self, ctx: CopyContext) -> dict:
        lead = ctx.sentences[:3]
        out: dict[str, Any] = {"spans": [i for i, _ in lead] or [0]}
        summary = " ".join(t for _, t in lead)
        tags = [t if t.startswith("#") else f"#{t}" for t in ctx.hashtags]
        for f in self.fields(ctx.kind):
            if f.name == "tags":
                out[f.name] = [t.lstrip("#") for t in tags][: f.max_items or 10]
            elif f.is_list and "hashtag" in f.name:
                out[f.name] = tags[: f.max_items or 5]
            elif f.is_list:   # e.g. a thread: one sentence per post
                n = max(f.min_items, 3)
                out[f.name] = [clamp(t, f.max_chars) for _, t in ctx.sentences[:n]] or [clamp(ctx.hook, f.max_chars)]
            elif f.name in ("title", "hook", "on_screen_hook"):
                out[f.name] = clamp(ctx.hook, f.max_chars)
            elif f.name == "playlist":
                out[f.name] = clamp((ctx.creator.get("niche") or "Videos").title(), f.max_chars)
            elif f.name == "pinned_comment":
                out[f.name] = self.FALLBACK_QUESTION
            else:
                out[f.name] = clamp(f"{summary}\n\n{self.FALLBACK_QUESTION}", min(f.max_chars or 600, 600))
        return self.postprocess(ctx.kind, out)

    def postprocess(self, kind: str, copy: dict) -> dict:
        """Deterministic fix-ups after the brain (e.g. add #Shorts)."""
        return copy

    # ---- final text
    @abstractmethod
    def caption(self, kind: str, copy: dict, creator: dict) -> str:
        """The exact text the user pastes / the publisher posts."""


# ------------------------------------------------------------------ publishing
@dataclass
class PostJob:
    id: str
    platform: str
    kind: str
    scheduled_at: datetime
    caption: str
    copy: dict
    video: Path | None = None
    cover: Path | None = None
    day_dir: Path | None = None


@dataclass
class PublishResult:
    ok: bool
    platform: str
    job_id: str
    remote_id: str = ""
    url: str = ""
    manual: bool = False
    message: str = ""


DRAFT, SCHEDULED, LIVE = "draft", "scheduled", "live"


class Publisher(ABC):
    """Uploads one PostJob. Subclasses declare the .env keys they need and the
    modes the platform API really supports:
      draft     - uploaded but not public (you press publish)
      scheduled - uploaded, goes public at job.scheduled_at (editable/cancellable)
      live      - public immediately (only used when publishing.allow_instant is true)
    """
    modes: ClassVar[frozenset[str]] = frozenset({LIVE})
    required_env: ClassVar[tuple[str, ...]] = ()
    optional_env: ClassVar[dict[str, str]] = {}
    env_help: ClassVar[str] = ""

    def __init__(self, platform: Platform, *, config, secrets, tokens, http, media_host):
        self.platform = platform
        self.cfg = config
        self.secrets = secrets
        self.tokens = tokens
        self.http = http
        self.media = media_host

    def missing_env(self) -> list[str]:
        return self.secrets.missing(self.required_env)

    def configured(self) -> bool:
        return not self.missing_env()

    def blocker(self, job: PostJob) -> str | None:
        """Why this job cannot be auto-published right now (None = ok)."""
        missing = self.missing_env()
        return f"missing .env keys: {', '.join(missing)}" if missing else None

    @abstractmethod
    def publish(self, job: PostJob, mode: str) -> PublishResult:
        ...

    def result(self, job: PostJob, **kw) -> PublishResult:
        return PublishResult(platform=self.platform.key, job_id=job.id, **{"ok": True, **kw})


class ManualPublisher(Publisher):
    """Fallback when a platform has no API publisher or is not configured:
    the post stays in the package folder for you to post by hand
    (or schedule in Meta Business Suite / YouTube Studio)."""

    modes = frozenset({DRAFT, SCHEDULED, LIVE})

    def blocker(self, job: PostJob) -> str | None:
        return None

    def publish(self, job: PostJob, mode: str = DRAFT) -> PublishResult:
        where = job.day_dir or "the package folder"
        return self.result(job, ok=False, manual=True,
                           message=f"post manually from {where} ({self.platform.label})")
