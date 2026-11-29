"""Grounding check: every claim must trace back to the transcript.

Each generated item carries `spans` (sentence indices). The item fails if:
  * a span index does not exist,
  * it has no spans at all,
  * it contains a number (digits, %, ₹, 'lakh', 'LPA'...) that does not appear in its spans,
  * almost none of its content words appear in its spans (it is talking about something else).
"""
from __future__ import annotations

import re

NUM = re.compile(r"(?<![\w#@])(?:₹|\$|rs\.?\s?)?\d[\d,.]*\s?(?:%|k|lpa|lakh|lakhs|cr|crore|x)?", re.I)
WORD = re.compile(r"[a-zA-Zऀ-ॿ]{4,}")
STOP = {"this", "that", "with", "your", "you're", "have", "from", "they", "will", "what", "when", "which",
        "about", "there", "their", "would", "should", "could", "into", "more", "most", "just", "like",
        "also", "very", "here", "follow", "comment", "share", "video", "watch", "full", "link", "bio",
        "drop", "below", "save", "agar", "kaise", "kyun", "aapko", "hain", "nahi", "kuch", "sabse"}


def numbers(text: str) -> set[str]:
    out = set()
    for m in NUM.finditer(text or ""):
        digits = re.sub(r"[^\d]", "", m.group(0))
        if digits:
            out.add(digits.lstrip("0") or "0")
    return out


def content_words(text: str) -> set[str]:
    return {w.lower() for w in WORD.findall(text or "") if w.lower() not in STOP}


def check(text: str, spans: list[int], sentence_texts: list[str], *, min_overlap: float = 0.15) -> list[str]:
    """Return a list of problems (empty = grounded)."""
    problems: list[str] = []
    if not spans:
        return ["no transcript spans cited"]
    bad = [s for s in spans if not isinstance(s, int) or not 0 <= s < len(sentence_texts)]
    if bad:
        problems.append(f"span index out of range: {bad}")
    source = " ".join(sentence_texts[s] for s in spans if isinstance(s, int) and 0 <= s < len(sentence_texts))
    missing = numbers(text) - numbers(source)
    if missing:
        problems.append(f"number(s) not in transcript: {sorted(missing)}")
    words = content_words(text)
    if len(words) >= 5:
        overlap = len(words & content_words(source)) / len(words)
        if overlap < min_overlap:
            problems.append(f"only {overlap:.0%} of content words appear in the cited spans")
    return problems
