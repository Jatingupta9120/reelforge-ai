"""Stage framework. A stage declares its outputs and which config sections and
input files affect it; the pipeline skips it when its fingerprint is unchanged."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from ..log import get
from ..util import read_json, sha, write_json


class StopPipeline(Exception):
    """Raised by a review gate that is waiting for the user."""


@dataclass
class Ctx:
    cfg: object
    source: Path            # the user's original (never modified)
    work: Path              # out/<video-name>/
    video: Path             # working copy of the source
    input_hash: str
    brain: object = None
    yes: bool = False
    no_wait: bool = False
    warnings: list[str] = field(default_factory=list)

    def p(self, *parts: str) -> Path:
        return self.work.joinpath(*parts)

    def json(self, name: str, default=None):
        return read_json(self.p(name), default)

    def save(self, name: str, data) -> Path:
        return write_json(self.p(name), data)

    def snapshot(self, name: str) -> None:
        """Keep what the AI proposed (<name>.proposed.json) so your review edits can be learned from."""
        import shutil
        src = self.p(name)
        if src.exists():
            shutil.copy2(src, src.with_name(src.stem + ".proposed.json"))

    def warn(self, msg: str) -> None:
        get("pipeline").warning(msg)
        self.warnings.append(msg)


class Stage(ABC):
    number: ClassVar[int] = 0        # set from the position in stages.STAGES
    name: ClassVar[str]
    version: ClassVar[int] = 1
    outputs: ClassVar[tuple[str, ...]] = ()
    config_keys: ClassVar[tuple[str, ...]] = ()
    reads: ClassVar[tuple[str, ...]] = ()      # files whose content changes force a re-run
    always: ClassVar[bool] = False

    def __init__(self):
        self.log = get(f"stage.{self.name}")

    def fingerprint(self, ctx: Ctx, upstream: str) -> str:
        files = []
        for name in self.reads:
            path = ctx.p(name)
            files.append(path.read_text(encoding="utf-8") if path.exists() and path.suffix in (".json", ".txt")
                         else (path.stat().st_size if path.exists() else None))
        cfg = {k: ctx.cfg.get(k) for k in self.config_keys}
        return sha(upstream, self.name, self.version, cfg, files, self.code_hash())

    @classmethod
    def code_hash(cls) -> str:
        """Hash of the stage's module source: editing a stage's code re-runs it automatically."""
        import inspect
        try:
            return sha(Path(inspect.getfile(cls)).read_text(encoding="utf-8"))
        except (OSError, TypeError):
            return ""

    def done(self, ctx: Ctx) -> bool:
        return all(ctx.p(o).exists() for o in self.outputs)

    @abstractmethod
    def run(self, ctx: Ctx) -> None:
        ...
