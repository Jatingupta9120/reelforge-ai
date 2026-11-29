#!/usr/bin/env python
"""One-time interactive setup:  python setup.py

1. checks the environment (shell, Python 3.12, ffmpeg, git, Claude Code) and prints exact fixes
2. asks only what config.yaml does not know yet, one question at a time
3. downloads Poppins Bold into assets/fonts/ and prepares folders, .env

(This is not a packaging script; `pip install .` is not used in this project.)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")

POPPINS = "https://github.com/google/fonts/raw/main/ofl/poppins/Poppins-Bold.ttf"
OK, BAD, WARN = "  [ok] ", "  [!!] ", "  [..] "


def sh(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def check_env() -> bool:
    from autopilot.util import is_windows, shell_problem
    print("\n== Environment ==")
    good = True
    if msg := shell_problem():
        print(BAD + msg)
        return False
    if is_windows():
        print(OK + f"Windows, shell MSYSTEM={os.environ.get('MSYSTEM', '?')} (Git Bash expected: MINGW64)")
    else:
        print(WARN + "not Windows: fine for testing; Task Scheduler steps do not apply here")
    v = sys.version_info
    if (v.major, v.minor) == (3, 12):
        print(OK + f"Python {v.major}.{v.minor}")
    else:
        print(WARN + f"Python {v.major}.{v.minor}. Recommended is 3.12. If `py -3.12` fails: install it from "
                     "https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run:\n"
                     "        py -3.12 -m venv .venv && source .venv/Scripts/activate && pip install -r requirements.txt")
    if sys.prefix == sys.base_prefix:
        print(WARN + "not inside .venv. Run:  source .venv/Scripts/activate   (Linux/WSL: source .venv/bin/activate)")
    for tool, fix in [("ffmpeg", "winget install Gyan.FFmpeg   then close and reopen Git Bash"),
                      ("git", "winget install Git.Git"),
                      ("claude", "npm install -g @anthropic-ai/claude-code   then run `claude` once and sign in (Pro plan)")]:
        if shutil.which(tool):
            code, out = sh([tool, "--version" if tool != "ffmpeg" else "-version"])
            print(OK + f"{tool}: {out.splitlines()[0][:70] if out else 'found'}")
        else:
            good = False
            print(BAD + f"{tool} not found. Fix:  {fix}")
    for mod, why in [("yaml", "pyyaml"), ("PIL", "pillow"), ("requests", "requests"), ("tzdata", "tzdata"),
                     ("faster_whisper", "faster-whisper (~100 MB, + model download on first run)")]:
        try:
            __import__(mod)
            print(OK + f"python package {why.split()[0]}")
        except ImportError:
            good = False
            print(BAD + f"missing python package {why}. Fix:  pip install -r requirements.txt")
    try:
        __import__("streamlit")
        print(OK + "streamlit (review page)")
    except ImportError:
        print(WARN + "streamlit not installed: the review gate uses the terminal. Optional: pip install streamlit")
    if shutil.which("claude") and ask_yn("Test Claude Code now with `claude -p \"reply OK\"`? (uses a tiny bit of your plan)", True):
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        p = subprocess.run(["claude", "-p", "reply OK"], capture_output=True, text=True, timeout=120, env=env)
        if "OK" in p.stdout:
            print(OK + "Claude Code answers (Pro plan, no API key)")
        else:
            print(BAD + f"Claude Code did not answer: {(p.stdout + p.stderr)[:200]}\n        Run `claude` once and sign in.")
    return good


# ------------------------------------------------------------------ questions
def ask(q: str, default: str = "") -> str:
    ans = input(f"\n{q}" + (f" [{default}]" if default else "") + ": ").strip()
    return ans or default


def ask_yn(q: str, default: bool) -> bool:
    ans = input(f"\n{q} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return default if not ans else ans.startswith("y")


def ask_list(q: str, default: list[str]) -> list[str]:
    ans = ask(q + " (comma separated)", ", ".join(default))
    return [x.strip() for x in ans.split(",") if x.strip()]


def questions(cfg_data: dict, user: dict) -> dict:
    """Ask only what config.yaml does not have yet."""
    import copy
    out = copy.deepcopy(user)
    c = out.setdefault("creator", {})
    known = lambda d, k: k in d  # noqa: E731
    base_c = cfg_data["creator"]
    print("\n== About you (Enter keeps the value in brackets) ==")
    if not known(c, "city"):
        c["city"] = ask("Your city, for location tags only (never an address)", base_c.get("city", ""))
        c["country"] = ask("Country", base_c.get("country", "India"))
    if not known(c, "caption_script"):
        c["language"] = ask("Main language: hinglish / hindi / english", base_c["language"])
        c["caption_script"] = ask("Caption script: roman (Roman Hinglish) / devanagari / english", base_c["caption_script"])
    if not known(c, "audience"):
        c["audience"] = ask("Audience", base_c["audience"])
    if not known(c, "goal"):
        c["goal"] = ask("Goal", base_c["goal"])
    if not known(c, "never_cover"):
        c["never_cover"] = ask_list("Topics you will NEVER cover", base_c.get("never_cover") or [])
    p = out.setdefault("platforms", {})
    if not known(p, "enabled"):
        p["enabled"] = ask_list("Platforms in use: youtube, instagram, facebook, threads, x, linkedin",
                                cfg_data["platforms"]["enabled"])
    if "instagram" in p["enabled"] and not known(p, "instagram_is_professional"):
        p["instagram_is_professional"] = ask_yn("Is your Instagram a Creator/Business account?", True)
        p["instagram_linked_to_page"] = ask_yn("Is it linked to a Facebook Page?", True)
    s = out.setdefault("schedule", {})
    if not known(s, "shorts_times"):
        n = int(ask("Reels/Shorts per day", "1") or 1)
        s["shorts_per_day"] = n
        s["shorts_times"] = ask_list(f"Posting time(s) for those {n} post(s), HH:MM", ["19:30"])[:n]
        s["long_video_day"] = ask("Long video day", "Sunday")
        s["long_video_time"] = ask("Long video time HH:MM", "10:30")
        s["daily_job_time"] = ask("Daily automatic processing time (laptop must be plugged in and awake)", "02:00")
    r = out.setdefault("render", {})
    if not known(r, "music_path"):
        r["music_path"] = ask("Royalty-free music file you own (path), or leave empty for none", "")
    if not known(c, "face_on_covers"):
        c["face_on_covers"] = ask_yn("Put your face on covers?", True)
        if c["face_on_covers"]:
            src = ask("Path to a sharp photo of you (jpg/png)", "")
            if src and Path(src).expanduser().exists():
                dst = ROOT / "assets" / f"me{Path(src).suffix.lower()}"
                shutil.copy2(Path(src).expanduser(), dst)
                c["photo_path"] = f"assets/{dst.name}"
                print(f"  copied to {dst}")
            elif src:
                print(f"  {src} not found: add it later and set creator.photo_path in config.yaml")
    pub = out.setdefault("publishing", {})
    if not known(pub, "mode"):
        print("\nPublishing modes: manual (nothing is uploaded, you post from the package; safest),\n"
              "draft (YouTube private / Facebook draft), scheduled (YouTube/Facebook scheduled).")
        pub["mode"] = ask("Publishing mode", "manual")
    return out


def download_font() -> None:
    dst = ROOT / "assets" / "fonts" / "Poppins-Bold.ttf"
    if dst.exists():
        print(OK + "Poppins Bold already in assets/fonts/")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(POPPINS, timeout=30) as r:
            data = r.read()
        if data[:4] not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
            raise ValueError("download is not a font file")
        dst.write_bytes(data)
        print(OK + f"downloaded Poppins Bold (SIL Open Font License) -> {dst.relative_to(ROOT)}")
    except Exception as e:  # noqa: BLE001
        print(BAD + f"could not download Poppins ({e}). Get Poppins-Bold.ttf from fonts.google.com/specimen/Poppins "
                    "and put it in assets/fonts/")


def main() -> None:
    import yaml
    from autopilot.config import EXAMPLE, USER
    print("creator-autopilot setup")
    env_ok = check_env()
    for d in ("inbox", "out", "assets/fonts", "examples", "logs", ".secrets/tokens"):
        (ROOT / d).mkdir(parents=True, exist_ok=True)
    print("\n== Assets ==")
    download_font()
    if not (ROOT / ".env").exists():
        shutil.copy2(ROOT / ".env.example", ROOT / ".env")
        print(OK + "created .env from .env.example (empty keys = manual posting; fill in later)")
    base = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    user = yaml.safe_load(USER.read_text(encoding="utf-8")) if USER.exists() else {}
    new = questions(base, user or {})
    USER.write_text("# Your settings. Anything missing falls back to config.example.yaml.\n"
                    + yaml.safe_dump(new, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"\nSaved {USER.name}.")
    print("\nNext:\n  1. drop a video in inbox/\n  2. ./run.sh inbox/<video>.mp4\n"
          "  3. optional: ./scripts/register_task.sh   (daily Task Scheduler job)")
    if not env_ok:
        print("\nSome checks failed above: fix them first (the exact commands are printed next to each).")


if __name__ == "__main__":
    main()
