"""Learning from your reviews (implicit feedback).

Each stage that proposes something saves a snapshot (<file>.proposed.json).
When you approve a review gate, `capture()` diffs proposed vs approved and
appends what you changed to learning/feedback.jsonl:

  word_fix    you corrected a transcript word      -> personal vocabulary + correction list
  hook_pick   you chose hook variant N             -> hook-style preferences + examples
  clip_drop   you removed a clip                   -> "creator rejected" examples
  copy_edit   you rewrote a caption field          -> before/after style examples

`derive()` turns the log into files the prompts read (vocabulary, corrections,
examples/learned_*.md). Everything stays local.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from . import ROOT
from .util import read_json, write_json

DIR = ROOT / "learning"
FEEDBACK = DIR / "feedback.jsonl"
EXAMPLES = ROOT / "examples"


# ------------------------------------------------------------------ normalising
def canon(word: str) -> str:
    """Spelling-insensitive form of a Roman Hinglish word ("nahin" == "nahi", "mujhe" == "mujhey")."""
    w = re.sub(r"[^\w%]", "", (word or "").lower())
    for a, b in (("ee", "i"), ("oo", "u"), ("aa", "a"), ("w", "v"), ("q", "k"), ("ph", "f"), ("z", "j")):
        w = w.replace(a, b)
    w = re.sub(r"(.)\1+", r"\1", w)            # collapse repeats: "bahuttt" -> "bahut"
    w = re.sub(r"(?<=[aeiou])[hn]$", "", w)    # nahin -> nahi, hain -> hai
    w = re.sub(r"(?<=[a-z])ey$", "e", w)       # mujhey -> mujhe
    return w


def edit_ratio(a: str, b: str) -> float:
    """0 = identical, 1 = completely rewritten."""
    return round(1 - SequenceMatcher(None, a or "", b or "").ratio(), 3)


# ------------------------------------------------------------------ diffs (pure)
def word_fixes(proposed: list[dict], approved: list[dict]) -> list[dict]:
    """Word replacements between two word lists (aligned by sequence matching)."""
    a = [w["w"] for w in proposed]
    b = [w["w"] for w in approved]
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "replace" and (i2 - i1) == (j2 - j1):
            for k in range(i2 - i1):
                before, after = a[i1 + k], b[j1 + k]
                if canon(before) != canon(after):          # ignore pure spelling variants
                    ctx = " ".join(b[max(0, j1 + k - 3):j1 + k + 4])
                    out.append({"type": "word_fix", "before": before, "after": after,
                                "raw": proposed[i1 + k].get("raw", before), "context": ctx})
    return out


def clip_feedback(proposed: list[dict], approved: list[dict]) -> list[dict]:
    kept = {c["id"]: c for c in approved}
    out = []
    for c in proposed:
        if c["id"] not in kept:
            out.append({"type": "clip_drop", "hook": c.get("hook_text", ""), "text": c.get("text", "")[:300],
                        "reason_ai": c.get("reason", ""), "score_ai": c.get("score")})
            continue
        a = kept[c["id"]]
        hooks = a.get("hooks") or []
        if hooks:
            out.append({"type": "hook_pick", "choice": a.get("hook_choice", 0), "style": a.get("hook_style", ""),
                        "hook": a.get("hook_text", ""), "options": [h["text"] for h in hooks],
                        "styles": [h["style"] for h in hooks]})
    return out


def copy_feedback(proposed: dict, approved: dict) -> list[dict]:
    out = []
    blocks = [("long", proposed.get("long") or {}, approved.get("long") or {})]
    blocks += [(cid, blk, (approved.get("clips") or {}).get(cid, {})) for cid, blk in (proposed.get("clips") or {}).items()]
    for label, pb, ab in blocks:
        for plat, pc in (pb.get("platforms") or {}).items():
            ac = (ab.get("platforms") or {}).get(plat, {})
            for field, before in pc.items():
                if field == "spans":
                    continue
                after = ac.get(field)
                if isinstance(before, list):
                    before, after = "\n".join(before), "\n".join(after or [])
                if isinstance(before, str) and isinstance(after, str) and before.strip() != after.strip():
                    out.append({"type": "copy_edit", "item": label, "platform": plat, "field": field,
                                "before": before, "after": after, "edit_ratio": edit_ratio(before, after)})
                elif isinstance(before, str):
                    out.append({"type": "copy_keep", "item": label, "platform": plat, "field": field})
    return out


# ------------------------------------------------------------------ store
def record(events: list[dict], video: str, path: Path = FEEDBACK) -> int:
    if not events:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().isoformat(timespec="seconds")
    with open(path, "a", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps({**e, "video": video, "at": stamp}, ensure_ascii=False) + "\n")
    return len(events)


def load(path: Path = FEEDBACK) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def capture(work: Path, key: str) -> int:
    """Called when a review gate is approved: log what you changed."""
    work = Path(work)
    events: list[dict] = []
    if key == "clips":
        pt, at = read_json(work / "transcript.proposed.json"), read_json(work / "transcript.json")
        if pt and at:
            events += word_fixes(pt["words"], at["words"])
        pc, ac = read_json(work / "clips.proposed.json"), read_json(work / "clips.json")
        if pc and ac:
            events += clip_feedback(pc["clips"], ac["clips"])
    elif key == "copy":
        pc, ac = read_json(work / "copy.proposed.json"), read_json(work / "copy.json")
        if pc and ac:
            events += copy_feedback(pc, ac)
    n = record(events, work.name)
    if n:
        derive()
    return n


# ------------------------------------------------------------------ derive
def derive(events: list[dict] | None = None, out_dir: Path = DIR, examples_dir: Path = EXAMPLES,
           max_examples: int = 5) -> dict:
    """Turn the feedback log into vocabulary, corrections and example files."""
    events = load() if events is None else events
    fixes = [e for e in events if e["type"] == "word_fix"]
    corrections = Counter((canon(e["raw"] or e["before"]), e["after"]) for e in fixes)
    corr_map: dict[str, str] = {}
    for (src, dst), _n in corrections.most_common():
        corr_map.setdefault(src, dst)
    vocab = sorted({e["after"].strip(".,?!") for e in fixes
                    if re.search(r"[A-Z0-9]", e["after"]) and len(e["after"].strip(".,?!")) > 1})
    write_json(out_dir / "corrections.json", corr_map)
    (out_dir / "vocabulary.txt").write_text("\n".join(vocab) + ("\n" if vocab else ""), encoding="utf-8")

    picks = [e for e in events if e["type"] == "hook_pick"]
    drops = [e for e in events if e["type"] == "clip_drop"]
    edits = [e for e in events if e["type"] == "copy_edit" and e["edit_ratio"] > 0.1]
    note = "<!-- auto-generated from your review choices by autopilot/learning.py; do not edit -->"
    if picks:
        styles = Counter(e["style"] for e in picks)
        lines = [note, "Hook styles this creator picks most: " + ", ".join(f"{s} ({n})" for s, n in styles.most_common()),
                 "Hooks the creator chose:"] + [f"- [{e['style']}] {e['hook']}" for e in picks[-max_examples:]]
        (examples_dir / "learned_hooks.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if edits:
        lines = [note, "Caption edits the creator made (write like the AFTER version):"]
        for e in edits[-max_examples:]:
            lines += [f"- {e['platform']}.{e['field']} BEFORE: {e['before'][:200]}",
                      f"  AFTER: {e['after'][:200]}"]
        (examples_dir / "learned_copy.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rejected = [f"- hook \"{e['hook']}\": {e['text'][:140]}" for e in drops[-max_examples:]]
    (out_dir / "rejected_clips.md").write_text("\n".join(rejected) + ("\n" if rejected else ""), encoding="utf-8")
    return {"corrections": len(corr_map), "vocabulary": len(vocab), "hook_picks": len(picks),
            "clip_drops": len(drops), "copy_edits": len(edits)}


# ------------------------------------------------------------------ prompt inputs
def vocabulary() -> list[str]:
    path = DIR / "vocabulary.txt"
    return [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


def corrections_text(limit: int = 40) -> str:
    corr = read_json(DIR / "corrections.json", {}) or {}
    pairs = list(corr.items())[:limit]
    return ", ".join(f"{a} -> {b}" for a, b in pairs) if pairs else "(none yet)"


def rejected_text() -> str:
    path = DIR / "rejected_clips.md"
    text = path.read_text(encoding="utf-8").strip() if path.exists() else ""
    return text or "(none yet)"
