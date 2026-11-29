"""Transcript health: find where whisper silently failed, and how much speech is covered.

Whisper's known long-audio failures (both seen on the first real video):
  * one word "stretched" over many seconds while the speech under it is lost
  * a repetition loop ("है।।।।।…", "hai hai hai hai")
  * speech with no words at all
Pure functions, unit tested. The transcribe stage re-transcribes the regions found here.
"""
from __future__ import annotations

import re

from .learning import canon

REPEAT_CHARS = re.compile(r"(.)\1{4,}")


def speech_intervals(silences: list[list[float]], duration: float) -> list[tuple[float, float]]:
    out, t = [], 0.0
    for a, b in sorted(silences):
        if a > t:
            out.append((round(t, 3), round(a, 3)))
        t = max(t, b)
    if t < duration:
        out.append((round(t, 3), round(duration, 3)))
    return [(a, b) for a, b in out if b - a > 0.05]


def _merge(regions: list[tuple[float, float]], margin: float, duration: float) -> list[tuple[float, float]]:
    regions = sorted((max(0.0, a - margin), min(duration, b + margin)) for a, b in regions)
    out: list[list[float]] = []
    for a, b in regions:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in out]


def bad_word(w: dict, max_word_s: float) -> bool:
    return (w["end"] - w["start"]) > max_word_s or bool(REPEAT_CHARS.search(w["w"]))


def broken_regions(words: list[dict], speech: list[tuple[float, float]], duration: float, *,
                   max_word_s: float = 1.5, min_gap: float = 2.0, margin: float = 1.0,
                   repeat_run: int = 4) -> list[tuple[float, float]]:
    found: list[tuple[float, float]] = []
    for w in words:                                            # stretched / garbage words
        if bad_word(w, max_word_s):
            found.append((w["start"], w["end"]))
    run = 1                                                    # repetition loops
    for i in range(1, len(words)):
        same = canon(words[i]["w"]) and canon(words[i]["w"]) == canon(words[i - 1]["w"])
        run = run + 1 if same else 1
        if run == repeat_run:
            found.append((words[i - repeat_run + 1]["start"], words[i]["end"]))
        elif run > repeat_run:
            found[-1] = (found[-1][0], words[i]["end"])
    good = [w for w in words if not bad_word(w, max_word_s)]   # speech with no (healthy) words
    for a, b in speech:
        t = a
        inside = sorted((max(a, w["start"]), min(b, w["end"])) for w in good if w["end"] > a and w["start"] < b)
        for s, e in inside + [(b, b)]:
            if s - t >= min_gap:
                found.append((t, s))
            t = max(t, e)
    return _merge(found, margin, duration)


def coverage(words: list[dict], speech: list[tuple[float, float]], *, max_word_s: float = 1.5,
             pad: float = 0.3) -> float:
    """Share of speech time that has a healthy word within `pad` seconds."""
    good = sorted((w["start"] - pad, w["end"] + pad) for w in words if not bad_word(w, max_word_s))
    total = sum(b - a for a, b in speech)
    if total <= 0:
        return 1.0
    covered = 0.0
    for a, b in speech:
        t = a
        for s, e in good:
            if e <= t or s >= b:
                continue
            s = max(s, t)
            e = min(e, b)
            if e > s:
                covered += e - s
                t = e
    return round(min(1.0, covered / total), 4)


def chunks(a: float, b: float, silences: list[list[float]], max_len: float = 20.0) -> list[tuple[float, float]]:
    """Split [a, b] into pieces <= max_len, cutting at silence midpoints when possible."""
    cuts = sorted((s + e) / 2 for s, e in silences if a < (s + e) / 2 < b)
    out, start = [], a
    while b - start > max_len:
        options = [c for c in cuts if start + 3 < c <= start + max_len]
        cut = options[-1] if options else start + max_len
        out.append((round(start, 3), round(cut, 3)))
        start = cut
    out.append((round(start, 3), round(b, 3)))
    return out


def splice(words: list[dict], region: tuple[float, float], new: list[dict]) -> list[dict]:
    """Replace the words overlapping `region` with `new` (kept in time order)."""
    a, b = region
    kept = [w for w in words if w["end"] <= a or w["start"] >= b]
    return sorted(kept + new, key=lambda w: w["start"])
