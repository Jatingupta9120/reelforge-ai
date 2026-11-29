"""Script helpers for Hinglish transcripts (pure functions, unit tested)."""
from __future__ import annotations

import re

DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI.search(text or ""))


def casual_roman(word: str) -> str:
    """Offline fallback: Devanagari -> rough casual Roman ("मैंने" -> "maine").
    Only used when the brain is unavailable; Claude does much better."""
    if not has_devanagari(word):
        return word
    try:
        from indic_transliteration import sanscript
        from indic_transliteration.sanscript import transliterate
    except ImportError:
        return word
    tail = re.findall(r"[.?!,।]+$", word)
    core = re.sub(r"[.?!,।]+$", "", word)
    r = transliterate(core, sanscript.DEVANAGARI, sanscript.ITRANS)
    r = r.replace("M", "n").replace(".N", "n").replace("~N", "n").replace("aa", "a").replace("A", "a")
    r = r.replace("I", "i").replace("U", "u").replace("RRi", "ri").replace(".", "").replace("^", "").lower()
    r = re.sub(r"(?<=[^aeiou])a$", "", r) if len(r) > 3 else r      # schwa deletion: "karta" stays, "kama" -> "kam"
    end = tail[0].replace("।", ".") if tail else ""
    return r + end
