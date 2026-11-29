"""Account-safety rules (keep the channel and Meta/X/LinkedIn accounts healthy).

  * copy rules   — no engagement bait, hashtag caps, no identical text across platforms
  * posting rules — daily caps, minimum gap between posts, never the same post twice
Official APIs only. No browser automation, no scraping, no follow/like/comment bots.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

HASHTAG = re.compile(r"#\w+")


def words(text: str) -> set[str]:
    return set(re.findall(r"\w{3,}", (text or "").lower()))


def similarity(a: str, b: str) -> float:
    wa, wb = words(a), words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


class Policy:
    def __init__(self, config):
        self.cfg = config.section("policy")

    # ------------------------------------------------------------- copy
    def copy_problems(self, platform: str, text: str, hashtags: list[str] | None = None) -> list[str]:
        problems = []
        low = (text or "").lower()
        for phrase in self.cfg.get("banned_phrases", []):
            if phrase.lower() in low:
                problems.append(f"{platform}: engagement-bait / risky phrase '{phrase}'")
        cap = (self.cfg.get("max_hashtags") or {}).get(platform)
        tags = {h.lower() for h in set(HASHTAG.findall(text or "")) | set(hashtags or [])} - {"#shorts"}
        n = len(tags)
        if cap is not None and n > cap:
            problems.append(f"{platform}: {n} hashtags > limit {cap}")
        return problems

    @staticmethod
    def duplicate_problems(texts: dict[str, str], max_sim: float = 0.7) -> list[str]:
        """Wording must differ across platforms."""
        keys, out = list(texts), []
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                s = similarity(texts[a], texts[b])
                if s > max_sim:
                    out.append(f"{a} and {b} copy are {s:.0%} identical: reword one")
        return out

    # ------------------------------------------------------------- posting
    def schedule_problems(self, platform: str, when: datetime, existing: list[datetime]) -> list[str]:
        problems = []
        cap = (self.cfg.get("max_posts_per_day") or {}).get(platform)
        same_day = [t for t in existing if t.date() == when.date()]
        if cap is not None and len(same_day) >= cap:
            problems.append(f"{platform}: already {len(same_day)} post(s) on {when:%d %b} (cap {cap})")
        gap = timedelta(minutes=int(self.cfg.get("min_gap_minutes", 120)))
        if any(abs(t - when) < gap for t in existing):
            problems.append(f"{platform}: another post within {gap} of {when:%d %b %H:%M}")
        return problems
