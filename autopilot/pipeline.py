"""Runs the stages for one video, with a manifest so re-runs skip finished work."""
from __future__ import annotations

import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from . import ROOT, ff
from .brain import Brain
from .log import get
from .stages import STAGES
from .stages.base import Ctx, StopPipeline
from .util import file_hash, read_json, write_json

log = get("pipeline")
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".m4v", ".webm"}


def slug(name: str) -> str:
    return re.sub(r"[^\w.-]+", "_", name).strip("_")[:60] or "video"


def prepare(source: Path, cfg, *, yes=False, no_wait=False) -> Ctx:
    source = Path(source).resolve()
    if not source.exists():
        raise FileNotFoundError(source)
    h = file_hash(source)
    work = ROOT / "out" / slug(source.stem)
    man = read_json(work / "manifest.json", {}) or {}
    if man.get("input_hash") not in (None, h):
        work = ROOT / "out" / f"{slug(source.stem)}_{h[:6]}"   # same name, different video: never mix them
    (work / "source").mkdir(parents=True, exist_ok=True)
    copy = work / "source" / f"original{source.suffix.lower()}"
    if not copy.exists():
        log.info("copying the original to %s (your file is never modified)", copy)
        shutil.copy2(source, copy)
    return Ctx(cfg=cfg, source=source, work=work, video=copy, input_hash=h, brain=Brain(cfg), yes=yes, no_wait=no_wait)


def run(source: Path, cfg, *, dry_run=False, from_stage: int | None = None, yes=False, no_wait=False) -> bool:
    """Returns True when the package is finished, False when waiting for review."""
    ff.require()
    ctx = prepare(source, cfg, yes=yes, no_wait=no_wait)
    man_path = ctx.p("manifest.json")
    man = read_json(man_path, {}) or {}
    man.update({"input_hash": ctx.input_hash, "source": str(ctx.source)})
    man.setdefault("stages", {})
    ctx.warnings = man.get("warnings", [])
    log.info("video: %s -> %s", ctx.source.name, ctx.work)
    upstream = ctx.input_hash
    for cls in STAGES:
        stage = cls()
        fp = stage.fingerprint(ctx, upstream)
        prev = man["stages"].get(stage.name, {})
        forced = from_stage is not None and stage.number >= from_stage
        fresh = prev.get("fp") == fp and stage.done(ctx) and not forced
        if fresh and not stage.always:
            log.info("[%2d] %-14s skip (up to date)", stage.number, stage.name)
            upstream = fp
            continue
        if dry_run:
            log.info("[%2d] %-14s WOULD RUN", stage.number, stage.name)
            upstream = fp
            continue
        log.info("[%2d] %-14s running...", stage.number, stage.name)
        t0 = time.time()
        try:
            stage.run(ctx)
        except StopPipeline as e:
            log.warning("paused: %s", e)
            _save(man_path, man, ctx)
            return False
        man["stages"][stage.name] = {"fp": fp, "done": datetime.now().isoformat(timespec="seconds"),
                                     "seconds": round(time.time() - t0, 1)}
        _save(man_path, man, ctx)
        upstream = fp
    log.info("DONE. Package: %s", ctx.p("package"))
    return True


def _save(path: Path, man: dict, ctx: Ctx) -> None:
    man["warnings"] = list(dict.fromkeys(ctx.warnings))
    write_json(path, man)


def pending_inbox() -> list[Path]:
    inbox = ROOT / "inbox"
    state = read_json(ROOT / "out" / ".processed.json", {}) or {}
    out = []
    for p in sorted(inbox.glob("*")):
        if p.suffix.lower() in VIDEO_EXT and p.is_file() and state.get(str(p.name)) != file_hash(p):
            out.append(p)
    return out


def mark_processed(p: Path) -> None:
    path = ROOT / "out" / ".processed.json"
    state = read_json(path, {}) or {}
    state[p.name] = file_hash(p)
    write_json(path, state)


def stable(p: Path, wait: float = 5) -> bool:
    """True once a file has stopped growing (still being copied otherwise)."""
    a = p.stat().st_size
    time.sleep(wait)
    return p.stat().st_size == a
