"""Pure timeline logic (no IO): words, sentences, pause cutting, time remapping,
clip snapping and overlap rules. Everything here is unit tested.

A word is a dict: {"w": str, "start": float, "end": float, "p": float}
A segment is a (start, end) tuple in SOURCE seconds that we KEEP.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SENTENCE_END = re.compile(r"[.?!।]$")


def norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower())


# ---------------------------------------------------------------- fillers
def filler_indices(words: list[dict], fillers: list[str]) -> set[int]:
    """Indices of filler words, repeated-word stutters and simple false starts."""
    drop: set[int] = set()
    singles = {norm(f) for f in fillers if " " not in f}
    phrases = [[norm(x) for x in f.split()] for f in fillers if " " in f]
    toks = [norm(w["w"]) for w in words]
    for i, t in enumerate(toks):
        if t and t in singles:
            drop.add(i)
        if i and t and t == toks[i - 1] and len(t) <= 3:  # "I I", "the the" (keeps "bahut bahut")
            drop.add(i - 1)
    for ph in phrases:
        n = len(ph)
        for i in range(len(toks) - n + 1):
            if toks[i:i + n] == ph:
                drop.update(range(i, i + n // 2 or 1))  # keep the second copy
    return drop


# ---------------------------------------------------------------- pause cutting
def keep_segments(words: list[dict], duration: float, *, cut_pause_min: float = 0.45,
                  keep_pause: float = 0.2, drop: set[int] | None = None,
                  lead: float = 0.08) -> list[tuple[float, float]]:
    """Segments to keep: speech, with long pauses shrunk to `keep_pause`.

    Leading silence is trimmed (starts `lead` s before the first word).
    """
    drop = drop or set()
    kept = [w for i, w in enumerate(words) if i not in drop]
    if not kept:
        return [(0.0, duration)] if duration > 0 else []
    pad = keep_pause / 2
    segs: list[list[float]] = [[max(0.0, kept[0]["start"] - lead), kept[0]["end"]]]
    for prev, cur in zip(kept, kept[1:]):
        gap = cur["start"] - prev["end"]
        if gap >= cut_pause_min or _dropped_between(words, prev, cur, drop):
            segs[-1][1] = min(prev["end"] + pad, cur["start"])
            segs.append([max(cur["start"] - pad, segs[-1][1]), cur["end"]])
        else:
            segs[-1][1] = cur["end"]
    segs[-1][1] = min(duration, segs[-1][1] + pad)
    return [(round(a, 3), round(b, 3)) for a, b in segs if b - a > 0.05]


def _dropped_between(words, prev, cur, drop) -> bool:
    if not drop:
        return False
    return any(i in drop and prev["end"] <= w["start"] < cur["start"] for i, w in enumerate(words))


def clip_segments(segs: list[tuple[float, float]], start: float, end: float) -> list[tuple[float, float]]:
    """The part of the edit list that falls inside [start, end]."""
    out = []
    for a, b in segs:
        a2, b2 = max(a, start), min(b, end)
        if b2 - a2 > 0.05:
            out.append((round(a2, 3), round(b2, 3)))
    return out


def edited_duration(segs) -> float:
    return round(sum(b - a for a, b in segs), 3)


def map_time(t: float, segs: list[tuple[float, float]]) -> float | None:
    """Source time -> edited-output time. None if `t` falls in a cut."""
    acc = 0.0
    for a, b in segs:
        if t < a:
            return None
        if t <= b:
            return round(acc + (t - a), 3)
        acc += b - a
    return None


def remap_words(words: list[dict], segs) -> list[dict]:
    """Words with times in the edited timeline (words that were cut are dropped)."""
    out = []
    for w in words:
        s = map_time(w["start"], segs)
        if s is None:
            mid = (w["start"] + w["end"]) / 2
            s = map_time(mid, segs)
            if s is None:
                continue
        e = map_time(w["end"], segs)
        if e is None or e <= s:
            e = s + max(0.08, min(0.6, w["end"] - w["start"]))
        out.append({**w, "start": s, "end": round(e, 3)})
    return out


# ---------------------------------------------------------------- sentences
@dataclass
class Sentence:
    idx: int
    first: int      # word index
    last: int       # word index (inclusive)
    start: float
    end: float
    text: str


def sentences(words: list[dict], gap: float = 0.7) -> list[Sentence]:
    out: list[Sentence] = []
    first = 0
    for i, w in enumerate(words):
        last_word = i == len(words) - 1
        nxt_gap = (words[i + 1]["start"] - w["end"]) if not last_word else 99
        if last_word or SENTENCE_END.search(w["w"].strip()) or nxt_gap >= gap:
            chunk = words[first:i + 1]
            out.append(Sentence(len(out), first, i, chunk[0]["start"], w["end"],
                                " ".join(x["w"].strip() for x in chunk)))
            first = i + 1
    return out


# ---------------------------------------------------------------- clips
@dataclass
class Clip:
    start_word: int
    end_word: int
    hook_text: str = ""
    reason: str = ""
    score: float = 0.0
    start: float = 0.0
    end: float = 0.0

    @property
    def duration(self) -> float:
        return self.end - self.start


def snap_clip(words: list[dict], sents: list[Sentence], start_word: int, end_word: int,
              *, min_s: float, max_s: float, window: float = 6.0) -> tuple[int, int] | None:
    """Snap a proposed clip to sentence boundaries.

    The start moves to the start of the sentence containing it (or the next one);
    the end extends to the end of its sentence. Picks, among nearby candidate
    ends, the one that keeps the clip inside [min_s, max_s] closest to the proposal.
    """
    n = len(words)
    if n == 0:
        return None
    start_word = max(0, min(start_word, n - 1))
    end_word = max(start_word, min(end_word, n - 1))
    starts = [s.first for s in sents]
    ends = [s.last for s in sents]

    s_cands = [i for i in starts if abs(words[i]["start"] - words[start_word]["start"]) <= window]
    if not s_cands:
        s_cands = [min(starts, key=lambda i: abs(i - start_word))]
    best = None
    for s in s_cands:
        for e in ends:
            if e < s:
                continue
            dur = words[e]["end"] - words[s]["start"]
            if not (min_s <= dur <= max_s):
                continue
            cost = abs(words[s]["start"] - words[start_word]["start"]) + abs(words[e]["end"] - words[end_word]["end"])
            if best is None or cost < best[0]:
                best = (cost, s, e)
    return (best[1], best[2]) if best else None


def overlaps(a: Clip, b: Clip) -> bool:
    return a.start < b.end and b.start < a.end


def pick_non_overlapping(clips: list[Clip], limit: int) -> list[Clip]:
    """Greedy by score: keep the best clips that do not overlap anything kept."""
    kept: list[Clip] = []
    for c in sorted(clips, key=lambda c: -c.score):
        if all(not overlaps(c, k) for k in kept):
            kept.append(c)
        if len(kept) >= limit:
            break
    return sorted(kept, key=lambda c: c.start)


def fallback_clips(words: list[dict], sents: list[Sentence], *, min_s: float, max_s: float,
                   count: int) -> list[Clip]:
    """No brain available: split the talk into equal parts at sentence ends."""
    if not sents:
        return []
    total = sents[-1].end - sents[0].start
    target = max(min_s, min(max_s, total / max(count, 1)))
    out: list[Clip] = []
    cur = sents[0]
    for s in sents:
        dur = s.end - cur.start
        if dur >= target or (dur >= min_s and s is sents[-1]):
            if dur <= max_s + 5:
                first_txt = " ".join(w["w"] for w in words[cur.first:cur.last + 1])
                out.append(Clip(cur.first, s.last, hook_text=first_txt[:80], reason="fallback split",
                                score=0.1, start=cur.start, end=s.end))
            nxt = s.idx + 1
            if nxt >= len(sents):
                break
            cur = sents[nxt]
    return out[:count]


def cut_silences(segs: list[tuple[float, float]], silences: list[list[float]], *, cut_min: float = 0.45,
                 keep: float = 0.2) -> list[tuple[float, float]]:
    """Also cut long silences (from silencedetect) that fall inside kept segments
    (whisper word times sometimes stretch over pauses)."""
    out = list(segs)
    pad = keep / 2
    for s0, s1 in silences:
        if s1 - s0 < cut_min:
            continue
        a, b = s0 + pad, s1 - pad
        nxt = []
        for x, y in out:
            if a > x + 0.05 and b < y - 0.05:
                nxt += [(x, round(a, 3)), (round(b, 3), y)]
            else:
                nxt.append((x, y))
        out = nxt
    return [(a, b) for a, b in out if b - a > 0.05]


def join_times(segs: list[tuple[float, float]]) -> list[float]:
    """Edited-timeline times where two kept segments meet (natural pauses)."""
    acc, out = 0.0, []
    for a, b in segs[:-1]:
        acc += b - a
        out.append(round(acc, 3))
    return out


def zoom_points(duration: float, joins: list[float], min_s: float = 7, max_s: float = 13) -> list[float]:
    """Change points for alternating push-in zooms: every min_s..max_s seconds,
    preferring a natural pause (join) inside that window."""
    pts, cur = [0.0], 0.0
    while duration - cur > max_s:
        window = [j for j in joins if cur + min_s <= j <= cur + max_s]
        cur = min(window, key=lambda j: abs(j - (cur + (min_s + max_s) / 2))) if window else cur + (min_s + max_s) / 2
        pts.append(round(cur, 3))
    pts.append(round(duration, 3))
    return pts


def short_cut(words: list[dict], sents: list[Sentence], start_word: int, end_word: int, *,
              min_s: float = 15, max_s: float = 25) -> tuple[int, int] | None:
    """A shorter version of a clip: same opening (keeps the hook), ends on the first
    sentence end that lands inside [min_s, max_s]. None if the clip has no such point
    or is already that short."""
    t0 = words[start_word]["start"]
    if words[end_word]["end"] - t0 <= max_s:
        return None
    for s in sents:
        if start_word <= s.last < end_word:
            dur = words[s.last]["end"] - t0
            if min_s <= dur <= max_s:
                return start_word, s.last
            if dur > max_s:
                break
    return None
