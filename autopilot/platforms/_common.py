"""Helpers shared by several platforms (kept here so platform files stay small)."""
from __future__ import annotations

import time
from typing import Callable

from .base import Field, clamp, tags_line


def hashtags_field(lo: int = 5, hi: int = 7) -> Field:
    return Field("hashtags", f"{lo}-{hi} relevant hashtags, each starting with #", is_list=True,
                 min_items=lo, max_items=hi, max_chars=40, grounded=False)


def location_line(creator: dict) -> str:
    place = ", ".join(x for x in (creator.get("city"), creator.get("country")) if x)
    return f"📍 {place}" if place else ""


def join_blocks(*blocks: str) -> str:
    return "\n\n".join(b.strip() for b in blocks if b and b.strip())


def links_block(creator: dict) -> str:
    links = creator.get("links", {}) or {}
    lines = [f"▶ YouTube: {links['youtube']}" if links.get("youtube") else "",
             f"📸 Instagram: {links['instagram']}" if links.get("instagram") else "",
             f"𝕏 X: {links['x']}" if links.get("x") else "",
             f"✉ Business: {creator['business_email']}" if creator.get("business_email") else ""]
    return "\n".join(l for l in lines if l)


def poll(fn: Callable[[], str], done: set[str], failed: set[str], *, every: float = 5, timeout: float = 600) -> str:
    """Poll a status function until it reports done/failed."""
    t0 = time.time()
    while True:
        status = fn()
        if status in done:
            return status
        if status in failed:
            raise RuntimeError(f"remote processing failed: {status}")
        if time.time() - t0 > timeout:
            raise TimeoutError(f"remote processing still '{status}' after {timeout}s")
        time.sleep(every)


__all__ = ["hashtags_field", "location_line", "join_blocks", "links_block", "poll", "clamp", "tags_line"]
