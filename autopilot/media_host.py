"""Where a video lives on the public internet (Instagram and Threads APIs can
only fetch a video from a public URL; they cannot take an upload).

StaticBaseUrl: you mirror out/ to your own static host (e.g. an rclone sync
to a bucket), and set publishing.public_base_url. NoHost: not set up, so those
posts fall back to manual posting.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from . import ROOT


class MediaHost:
    def public_url(self, path: Path) -> str | None:
        raise NotImplementedError


class NoHost(MediaHost):
    def public_url(self, path: Path) -> str | None:
        return None


class StaticBaseUrl(MediaHost):
    def __init__(self, base_url: str, root: Path = ROOT / "out"):
        self.base = base_url.rstrip("/")
        self.root = Path(root).resolve()

    def public_url(self, path: Path) -> str | None:
        try:
            rel = Path(path).resolve().relative_to(self.root)
        except ValueError:
            return None
        return f"{self.base}/{quote(rel.as_posix())}"


def from_config(config) -> MediaHost:
    base = config.get("publishing.public_base_url")
    return StaticBaseUrl(base) if base else NoHost()
