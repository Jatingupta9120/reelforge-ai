"""Evaluation: measure accuracy instead of guessing.

Golden set: evals/golden/<name>/
  reference_transcript.txt   the CORRECT transcript (you proofread it; one sentence per line is fine)
  reference.json             {"source": "<out folder>", "clips": [[start, end], ...]}  clips YOU would post

  python run.py eval add out/<video>    create a golden item from a reviewed video
  python run.py eval                    score every transcript/clip set we have against the golden set

Offline metrics (vs your reference):
  WER         word error rate, spelling-insensitive for Roman Hinglish (nahi == nahin)
  WER-strict  exact spelling
  clip P / R  precision / recall of AI clips vs your clips (overlap >= 50%)
Online metrics (from learning/feedback.jsonl, i.e. your real review behaviour):
  hook acceptance, clip keep rate, word fixes, copy edit rate
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import ROOT, learning
from .util import read_json, write_json

GOLDEN = ROOT / "evals" / "golden"
RESULTS = ROOT / "evals" / "results.jsonl"


# ------------------------------------------------------------------ metrics (pure)
def tokens(text: str, *, strict: bool = False) -> list[str]:
    words = re.findall(r"[\w%]+", text or "")
    return [w.lower() for w in words] if strict else [c for c in (learning.canon(w) for w in words) if c]


def wer(ref: list[str], hyp: list[str]) -> float:
    """Levenshtein distance over words / reference length."""
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return round(prev[-1] / len(ref), 4)


def iou(a: tuple[float, float], b: tuple[float, float]) -> float:
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return inter / union if union > 0 else 0.0


def clip_agreement(pred: list[tuple[float, float]], ref: list[tuple[float, float]], thr: float = 0.5) -> dict:
    used, hits = set(), 0
    for p in pred:
        best = max(((iou(p, r), k) for k, r in enumerate(ref) if k not in used), default=(0, None))
        if best[1] is not None and best[0] >= thr:
            used.add(best[1])
            hits += 1
    return {"precision": round(hits / len(pred), 3) if pred else 0.0,
            "recall": round(hits / len(ref), 3) if ref else 0.0, "matched": hits}


def online_metrics(events: list[dict]) -> dict:
    picks = [e for e in events if e["type"] == "hook_pick"]
    drops = [e for e in events if e["type"] == "clip_drop"]
    edits = [e for e in events if e["type"] == "copy_edit"]
    keeps = [e for e in events if e["type"] == "copy_keep"]
    out: dict = {"word_fixes": sum(1 for e in events if e["type"] == "word_fix")}
    if picks:
        out["hook_acceptance"] = round(sum(e["choice"] == 0 for e in picks) / len(picks), 3)
    if picks or drops:
        out["clip_keep_rate"] = round(len(picks) / (len(picks) + len(drops)), 3)
    if edits or keeps:
        out["copy_edit_rate"] = round(len(edits) / (len(edits) + len(keeps)), 3)
        out["copy_avg_edit"] = round(sum(e["edit_ratio"] for e in edits) / len(edits), 3) if edits else 0.0
    return out


# ------------------------------------------------------------------ golden set
def add(work: Path, name: str | None = None) -> Path:
    work = Path(work)
    t = read_json(work / "transcript.json")
    if not t:
        raise SystemExit(f"no transcript.json in {work}")
    approvals = read_json(work / "approvals.json", {}) or {}
    clips = read_json(work / "clips.json", {}) or {}
    g = GOLDEN / (name or work.name)
    g.mkdir(parents=True, exist_ok=True)
    from .timeline import sentences
    text = "\n".join(s.text for s in sentences(t["words"]))
    ref_txt = g / "reference_transcript.txt"
    if not ref_txt.exists():
        ref_txt.write_text(text + "\n", encoding="utf-8")
    write_json(g / "reference.json", {
        "source": work.name, "created": datetime.now().isoformat(timespec="seconds"),
        "clips": [[c["start"], c["end"]] for c in clips.get("clips", [])] if approvals.get("clips") else [],
        "note": "Proofread reference_transcript.txt end to end: it is the answer key. Edit clips to the "
                "[start, end] seconds YOU would post."})
    return g


def candidates(source: str) -> list[tuple[str, Path]]:
    """Every transcript we have for a video: the pipeline's and any comparison runs."""
    base = ROOT / "out" / source
    out = []
    for p in [base, *sorted(base.glob("compare_*"))]:
        for name in ("transcript.json", "transcript_raw.json"):
            if (p / name).exists():
                label = f"{p.name if p != base else 'pipeline'}:{'clean' if name == 'transcript.json' else 'raw'}"
                out.append((label, p / name))
    return out


def versions(cfg) -> dict:
    prompts = {}
    for f in (ROOT / "prompts").glob("*.v*.md"):
        stem, v = f.stem.rsplit(".v", 1)
        prompts[stem] = max(prompts.get(stem, 0), int(v))
    return {"whisper": cfg.get("transcribe.model"), "prompts": prompts}


def run(cfg) -> list[dict]:
    rows = []
    for g in sorted(p for p in GOLDEN.glob("*") if p.is_dir()):
        ref = read_json(g / "reference.json", {}) or {}
        ref_text = (g / "reference_transcript.txt").read_text(encoding="utf-8")
        for label, path in candidates(ref.get("source", g.name)):
            hyp = " ".join(w["w"] for w in read_json(path)["words"])
            rows.append({"golden": g.name, "candidate": label,
                         "wer": wer(tokens(ref_text), tokens(hyp)),
                         "wer_strict": wer(tokens(ref_text, strict=True), tokens(hyp, strict=True))})
        clips = read_json(ROOT / "out" / ref.get("source", g.name) / "clips.proposed.json")
        if clips and ref.get("clips"):
            rows.append({"golden": g.name, "candidate": "clips (AI proposal)",
                         **clip_agreement([(c["start"], c["end"]) for c in clips["clips"]],
                                          [tuple(x) for x in ref["clips"]])})
    online = online_metrics(learning.load())
    record = {"at": datetime.now().isoformat(timespec="seconds"), "versions": versions(cfg),
              "offline": rows, "online": online}
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return [record]
