"""Stages 7 and 11: review gates. Nothing becomes final until you approve.

Approval is stored as a digest of the reviewed files in approvals.json, so if a
file is regenerated or edited later, the gate asks again.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

from .. import ROOT
from ..util import human_s, read_json, sha, write_json
from .base import Ctx, Stage, StopPipeline


def digest(work: Path, files: tuple[str, ...]) -> str:
    return sha([(work / f).read_text(encoding="utf-8") if (work / f).exists() else None for f in files])


def approve(work: Path, key: str, files: tuple[str, ...]) -> None:
    path = work / "approvals.json"
    data = read_json(path, {}) or {}
    data[key] = digest(work, files)
    write_json(path, data)
    try:   # learning must never block an approval
        from .. import learning
        n = learning.capture(work, key)
        if n:
            print(f"  learned {n} signal(s) from your review (learning/feedback.jsonl)")
    except Exception as e:  # noqa: BLE001
        print(f"  (could not record review feedback: {e})")


def is_approved(work: Path, key: str, files: tuple[str, ...]) -> bool:
    return (read_json(work / "approvals.json", {}) or {}).get(key) == digest(work, files)


def choose_hook(clip: dict, n: int) -> None:
    """Pick hook variant n (1-based) for a clip."""
    h = clip["hooks"][n - 1]
    clip.update(hook_choice=n - 1, hook_text=h["text"], hook_style=h["style"])


def summary_clips(ctx: Ctx) -> str:
    data = ctx.json("clips.json")
    lines = [f"CLIPS ({len(data['clips'])}, chosen by: {data['backend']})"]
    for c in data["clips"]:
        short = f" | short version {c['short']['duration']}s" if c.get("short") else ""
        lines.append(f"\n  {c['id']}  {human_s(c['start'])}-{human_s(c['end'])}  {c['duration']}s{short}  "
                     f"score {c['score']}")
        lines.append(f"     {c['text'][:150]}{'…' if len(c['text']) > 150 else ''}")
        for i, h in enumerate(c.get("hooks", []), 1):
            mark = "*" if i - 1 == c.get("hook_choice", 0) else " "
            lines.append(f"    {mark}{i}. [{h['style']}] {h['text']}")
    raw = ctx.json("transcript_raw.json", {}) or {}
    if "coverage" in raw:
        fixed = sum(x["ok"] for x in raw.get("repairs", []))
        lines.append(f"\n  Transcript covers {raw['coverage']:.1%} of your speech ({fixed} broken region(s) repaired"
                     + (f", STILL UNCLEAR: {', '.join(f'{human_s(a)}-{human_s(b)}' for a, b in raw['unrepaired'])}"
                        if raw.get("unrepaired") else "") + ")")
    t = ctx.json("transcript.json")
    if t.get("uncertain"):
        lines.append(f"\n  {len(t['uncertain'])} uncertain word(s) are marked [?word?] in transcript.txt. "
                     f"Fix them in transcript.json before approving (captions are burned from it).")
    for w in ctx.json("inspect.json", {}).get("warnings", []):
        lines.append(f"  ! {w}")
    return "\n".join(lines)


def summary_copy(ctx: Ctx) -> str:
    data = ctx.json("copy.json")
    lines = ["SOUND-OFF TEST (first 3 s of each Short, captions only; previews in shorts/*_first3s_muted.mp4)"]
    for m in (ctx.json("shorts/manifest.json", {}) or {}).get("shorts", []):
        chk = m.get("muted_check", {})
        verdict = "ok " if chk.get("ok") else "FIX"
        lines.append(f"  {verdict} {m['id']:<16} \"{chk.get('text_in_3s', '')[:70]}\""
                     + (f"  <- {chk['problem']}" if chk.get("problem") else ""))
    lines.append(f"\nCOPY (backends: {json.dumps(data['backends'])})")
    for label, block in [("LONG VIDEO", data["long"])] + [(k.upper(), v) for k, v in data["clips"].items()]:
        lines.append(f"\n=== {label}")
        for plat, text in block["captions"].items():
            flag = "  ! " + "; ".join(block["grounding"].get(plat, [])) if block["grounding"].get(plat) else ""
            first = text.strip().splitlines()[0] if text.strip() else ""
            lines.append(f"  [{plat}] {first[:110]}{flag}")
    return "\n".join(lines)


class ReviewGate(Stage):
    key: str
    files: tuple[str, ...]
    summary = staticmethod(summary_clips)
    always = True

    def done(self, ctx: Ctx) -> bool:
        return is_approved(ctx.work, self.key, self.files)

    def run(self, ctx: Ctx) -> None:
        if is_approved(ctx.work, self.key, self.files):
            return
        print("\n" + "=" * 78 + "\n" + self.summary(ctx) + "\n" + "=" * 78)
        if ctx.yes:
            approve(ctx.work, self.key, self.files)
            self.log.info("--yes: auto-approved %s", self.key)
            return
        if ctx.no_wait:
            raise StopPipeline(f"waiting for your approval of {self.key}: run `python run.py review \"{ctx.work}\"`")
        ui = ctx.cfg.get("review.ui", "auto")
        if ui in ("auto", "streamlit") and importlib.util.find_spec("streamlit"):
            self._streamlit(ctx)
        else:
            self._terminal(ctx)

    def _streamlit(self, ctx: Ctx) -> None:
        print("Opening the review page in your browser (http://localhost:8501). Approve there; "
              "this terminal continues automatically.")
        proc = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(ROOT / "review_app.py"),
                                 "--server.headless", "false", "--", str(ctx.work), self.key])
        try:
            while not is_approved(ctx.work, self.key, self.files):
                if proc.poll() is not None:
                    raise StopPipeline("review page closed without approval")
                time.sleep(2)
        finally:
            proc.terminate()

    def _terminal(self, ctx: Ctx) -> None:
        print("You can edit these files in any editor, then approve:")
        for f in self.files:
            print(f"   {ctx.p(f)}")
        while True:
            ans = input("[a]pprove  [h]ook pick (e.g. h clip_01 2)  [r]eload after editing  [q]uit: ").strip().lower()
            if ans.startswith("h") and self.key == "clips":
                parts = ans.split()
                try:
                    data = ctx.json("clips.json")
                    clip = next(c for c in data["clips"] if c["id"] == parts[1])
                    choose_hook(clip, int(parts[2]))
                    ctx.save("clips.json", data)
                    print(f"  {clip['id']}: hook -> {clip['hook_text']}")
                except (IndexError, ValueError, StopIteration):
                    print("  usage: h clip_01 2")
                continue
            if ans == "a":
                approve(ctx.work, self.key, self.files)
                return
            if ans == "r":
                try:
                    print(self.summary(ctx))
                except (json.JSONDecodeError, KeyError) as e:
                    print(f"  that file is not valid any more: {e}")
            elif ans == "q":
                raise StopPipeline(f"stopped at the {self.key} review")


class ReviewClips(ReviewGate):
    name, key = "review_clips", "clips"
    files = ("clips.json", "transcript.json")
    summary = staticmethod(summary_clips)


class ReviewCopy(ReviewGate):
    name, key = "review_copy", "copy"
    files = ("copy.json",)
    summary = staticmethod(summary_copy)
