#!/usr/bin/env python
"""creator-autopilot command line.

  python run.py inbox/video.mp4            process one video (stops at the review gates)
  python run.py --watch                     process new videos dropped in inbox/
  python run.py --daily                     unattended: process inbox up to the review gates
  python run.py review out/<video>          continue a video that is waiting for approval
  python run.py publish [--due|--date D]    upload APPROVED posts (default mode: manual = nothing uploaded)
  python run.py env [--template]            which platform keys are set / write .env.example
  python run.py auth youtube                one-time YouTube sign-in
  python run.py report analytics.csv        weekly report from a YouTube Analytics export
  python run.py eval [add out/<video>]      accuracy vs your golden set (+ add a reviewed video to it)
  python run.py learn                       show what was learned from your reviews
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

from autopilot import ROOT, pipeline  # noqa: E402
from autopilot.config import Config  # noqa: E402
from autopilot.log import get  # noqa: E402
from autopilot.util import shell_problem  # noqa: E402

log = get("run")


def cmd_pipeline(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="run.py", description="Process a raw video into ready-to-post content.")
    ap.add_argument("video", nargs="?", help="path to the raw video (e.g. inbox/video.mp4)")
    ap.add_argument("--watch", action="store_true", help="watch inbox/ and process new videos")
    ap.add_argument("--daily", action="store_true", help="unattended run (never waits at review gates)")
    ap.add_argument("--dry-run", action="store_true", help="show what would run")
    ap.add_argument("--from-stage", type=int, help="re-run from this stage number (1-15)")
    ap.add_argument("--yes", action="store_true", help="skip the review gates (auto-approve)")
    ap.add_argument("--config", help="alternative config.yaml")
    a = ap.parse_args(argv)
    cfg = Config.load(Path(a.config) if a.config else None)
    kw = dict(dry_run=a.dry_run, from_stage=a.from_stage, yes=a.yes)
    if a.video:
        ok = pipeline.run(Path(a.video), cfg, no_wait=a.daily, **kw)
        return 0 if ok else 3
    if a.watch or a.daily:
        while True:
            for p in pipeline.pending_inbox():
                if not pipeline.stable(p):
                    log.info("%s is still being copied, waiting", p.name)
                    continue
                try:
                    if pipeline.run(p, cfg, no_wait=a.daily or a.watch, **kw):
                        pipeline.mark_processed(p)
                except Exception as e:   # keep watching other files
                    log.exception("failed on %s: %s", p.name, e)
            if a.daily:
                return 0
            time.sleep(30)
    ap.print_help()
    return 2


def cmd_review(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="run.py review")
    ap.add_argument("work", help="out/<video> folder")
    a = ap.parse_args(argv)
    from autopilot.util import read_json
    man = read_json(Path(a.work) / "manifest.json")
    if not man:
        print(f"no manifest in {a.work}")
        return 2
    return 0 if pipeline.run(Path(man["source"]), Config.load()) else 3


def cmd_publish(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="run.py publish")
    ap.add_argument("work", nargs="*", help="out/<video> folders (default: all)")
    ap.add_argument("--due", action="store_true", help="only posts due now (+ lead time)")
    ap.add_argument("--date", help="only posts on YYYY-MM-DD")
    ap.add_argument("--platform", action="append", help="only this platform (repeatable)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    a = ap.parse_args(argv)
    from autopilot.publish import PublishService
    svc = PublishService(Config.load())
    jobs = svc.select(svc.load_jobs([Path(w) for w in a.work] or None), due=a.due, date=a.date, platforms=a.platform)
    svc.run(jobs, dry_run=a.dry_run, yes=a.yes)
    return 0


def cmd_env(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="run.py env")
    ap.add_argument("--template", action="store_true", help="(re)write .env.example from the platform modules")
    a = ap.parse_args(argv)
    from autopilot.publish import PublishService
    if a.template:
        (ROOT / ".env.example").write_text(PublishService.env_template(), encoding="utf-8")
        print("wrote .env.example")
        return 0
    cfg = Config.load()
    print(f"publishing.mode = {cfg.get('publishing.mode')}   allow_instant = {cfg.get('publishing.allow_instant')}\n")
    for r in PublishService(cfg).env_status():
        state = "READY " if r["ready"] else ("manual" if not r["api"] else "keys missing")
        print(f"  {'on ' if r['enabled'] else 'off'} {r['platform']:<10} {state:<13} "
              f"{', '.join(r['missing'])}")
    print("\nEdit .env to add keys (see .env.example). Posts for platforms without keys stay manual.")
    return 0


def cmd_auth(argv: list[str]) -> int:
    from autopilot.auth import PROVIDERS
    if not argv or argv[0] not in PROVIDERS:
        print(f"usage: python run.py auth {{{'|'.join(PROVIDERS)}}}")
        return 2
    PROVIDERS[argv[0]]()
    return 0


def cmd_eval(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="run.py eval", description="Measure accuracy against your golden set.")
    ap.add_argument("action", nargs="?", choices=["run", "add"], default="run")
    ap.add_argument("work", nargs="?", help="out/<video> (for add)")
    a = ap.parse_args(argv)
    from autopilot import evals
    if a.action == "add":
        if not a.work:
            print("usage: python run.py eval add out/<video>")
            return 2
        g = evals.add(Path(a.work))
        print(f"golden item: {g}\n  1. proofread {g / 'reference_transcript.txt'} end to end (it is the answer key)\n"
              f"  2. optionally fix clip times in {g / 'reference.json'}")
        return 0
    rec = evals.run(Config.load())[0]
    print(f"versions: {rec['versions']}\n")
    if not rec["offline"]:
        print("No golden items yet: python run.py eval add out/<video>  (after reviewing it)")
    for r in rec["offline"]:
        if "wer" in r:
            print(f"  {r['golden']:<22} {r['candidate']:<28} WER {r['wer']:.1%}   (strict {r['wer_strict']:.1%})")
        else:
            print(f"  {r['golden']:<22} {r['candidate']:<28} precision {r['precision']:.0%}  recall {r['recall']:.0%}")
    print("\nfrom your reviews:", rec["online"] or "(no reviews recorded yet)")
    return 0


def cmd_learn(argv: list[str]) -> int:
    from autopilot import learning
    stats = learning.derive()
    print("re-derived from learning/feedback.jsonl:", stats)
    print("vocabulary:", ", ".join(learning.vocabulary()) or "(none)")
    print("corrections:", learning.corrections_text())
    return 0


def cmd_report(argv: list[str]) -> int:
    if not argv:
        print("usage: python run.py report path/to/youtube_analytics.csv")
        return 2
    from autopilot.weekly import report
    print(f"wrote {report(Path(argv[0]), Config.load())}")
    return 0


COMMANDS = {"eval": cmd_eval, "learn": cmd_learn, "review": cmd_review, "publish": cmd_publish, "env": cmd_env, "auth": cmd_auth, "report": cmd_report}


def main() -> int:
    if msg := shell_problem():
        print("STOP: " + msg)
        return 1
    argv = sys.argv[1:]
    if argv and argv[0] in COMMANDS:
        return COMMANDS[argv[0]](argv[1:])
    return cmd_pipeline(argv)


if __name__ == "__main__":
    sys.exit(main())
