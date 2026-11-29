"""Stages 12-14: content calendar, ready-to-post package per day, report."""
from __future__ import annotations

import csv
import os
import shutil
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ..platforms import LONG, SHORT, for_kind, get as get_platform
from ..policy import Policy
from ..util import human_s
from .base import Ctx, Stage

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def build_slots(start: date, n_clips: int, per_day: int, times: list[str], long_day: str, long_time: str,
                tz: ZoneInfo) -> tuple[list[datetime], datetime]:
    """One clip per slot from `start`, plus the long video on the next `long_day`."""
    def at(d: date, hm: str) -> datetime:
        h, m = map(int, hm.split(":"))
        return datetime.combine(d, time(h, m), tzinfo=tz)
    times = (times or ["19:30"])[:max(per_day, 1)]
    slots, d = [], start
    while len(slots) < n_clips:
        for hm in times:
            if len(slots) < n_clips:
                slots.append(at(d, hm))
        d += timedelta(days=1)
    target = DAYS.index(long_day.lower())
    long_d = start + timedelta(days=(target - start.weekday()) % 7)
    return slots, at(long_d, long_time)


def pick_version(mode: str, n: int, has_short: bool) -> str:
    """full | short | alternate (A/B by day: even days full, odd days short)."""
    if not has_short or mode == "full":
        return "full"
    if mode == "short":
        return "short"
    return "short" if n % 2 else "full"


class Calendar(Stage):
    name = "calendar"
    outputs = ("content_calendar.csv", "calendar.json")
    config_keys = ("schedule", "platforms", "policy")
    reads = ("copy.json", "clips.json")

    def run(self, ctx: Ctx) -> None:
        s = ctx.cfg.section("schedule")
        tz = ZoneInfo(s["timezone"])
        start = date.fromisoformat(s["start_date"]) if s.get("start_date") else datetime.now(tz).date() + timedelta(days=1)
        clips = sorted(ctx.json("clips.json")["clips"], key=lambda c: -c["score"])   # best clip first
        copy = ctx.json("copy.json")
        slots, long_at = build_slots(start, len(clips), int(s["shorts_per_day"]), s["shorts_times"],
                                     s["long_video_day"], s["long_video_time"], tz)
        rows = []
        mode = ctx.cfg.get("clips.post_version", "alternate")
        for n, (clip, when) in enumerate(zip(clips, slots)):
            version = pick_version(mode, n, bool(clip.get("short")))
            span = clip["short"] if version == "short" else clip
            fname = f"{clip['id']}_short" if version == "short" else clip["id"]
            for p in for_kind(ctx.cfg, SHORT):
                rows.append({"date": when.date().isoformat(), "time": when.strftime("%H:%M"), "at": when.isoformat(),
                             "platform": p.key, "kind": SHORT, "item": clip["id"], "file": f"shorts/{fname}.mp4",
                             "cover": f"covers/{clip['id']}.jpg", "hook": clip["hook_text"],
                             "hook_style": clip.get("hook_style", ""), "version": version,
                             "duration": round(span["end"] - span["start"], 1),
                             "caption": copy["clips"][clip["id"]]["captions"].get(p.key, "")[:120]})
        for p in for_kind(ctx.cfg, LONG):
            rows.append({"date": long_at.date().isoformat(), "time": long_at.strftime("%H:%M"), "at": long_at.isoformat(),
                         "platform": p.key, "kind": LONG, "item": "long", "file": "master_16x9.mp4",
                         "version": "long", "hook_style": "", "duration": None,
                         "cover": "covers/thumbnail.jpg", "hook": "",
                         "caption": copy["long"]["captions"].get(p.key, "")[:120]})
        rows.sort(key=lambda r: (r["at"], r["platform"]))
        policy, seen = Policy(ctx.cfg), {}
        for r in rows:
            when = datetime.fromisoformat(r["at"])
            for issue in policy.schedule_problems(r["platform"], when, seen.get(r["platform"], [])):
                ctx.warn(f"calendar: {issue}")
            seen.setdefault(r["platform"], []).append(when)
        for r in rows:
            r["caption"] = " / ".join(x.strip() for x in r["caption"].splitlines() if x.strip())
        with open(ctx.p("content_calendar.csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["date", "time", "platform", "kind", "item", "version", "file", "cover",
                                              "hook", "hook_style", "caption"],
                               extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        ctx.save("calendar.json", {"rows": rows})
        self.log.info("calendar: %d posts from %s, long video %s", len(rows), start, long_at.strftime("%a %d %b %H:%M"))


CONTENT_LOG = Path(__file__).resolve().parents[2] / "out" / "content_log.json"


def update_content_log(entries: dict[str, dict], path: Path = CONTENT_LOG) -> None:
    """Everything that was packaged, across all videos: the weekly report joins
    this with your analytics export to learn which hooks/lengths/times work."""
    from ..util import read_json, write_json
    data = read_json(path, {}) or {}
    data.update(entries)
    write_json(path, data)


EXPORT_FOLDERS = {("youtube", LONG): "youtube_long", ("youtube", SHORT): "youtube_shorts",
                  ("instagram", SHORT): "instagram_reels", ("facebook", SHORT): "facebook"}


def export_by_platform(ctx: Ctx, pkg: Path, days: dict[str, list[dict]]) -> Path:
    """Copy every packaged post into <root>/posting/<platform>/<date>/ for manual upload.

    That folder is your history across all videos: nothing in it is ever deleted. If a re-run
    moves a post to another date, the old copy is moved to posting/_replaced/ instead.
    """
    from .. import ROOT
    from ..util import read_json, write_json
    root = ROOT / ctx.cfg.get("publishing.export_dir", "posting")
    index_file = root / ".index" / f"{ctx.work.name}.json"
    before = set(read_json(index_file, {}).get("files", []) or [])
    now: set[str] = set()
    for day, jobs in days.items():
        for j in jobs:
            folder = EXPORT_FOLDERS.get((j["platform"], j["kind"]), j["platform"])
            dd = root / folder / day
            dd.mkdir(parents=True, exist_ok=True)
            base = f"{j['scheduled_at'][11:16].replace(':', '')}_{ctx.work.name}_{Path(j['video']).stem}"
            targets = {f"{base}.txt": None}
            if get_platform(j["platform"]).posts_video:
                targets[f"{base}{Path(j['video']).suffix}"] = pkg / day / j["video"]
                targets[f"{base}_cover.jpg"] = pkg / day / j["cover"]
            if j["kind"] == LONG and (pkg / day / "long_captions.srt").exists():
                targets[f"{base}_captions.srt"] = pkg / day / "long_captions.srt"
            for name, src in targets.items():
                if src is None:
                    (dd / name).write_text(f"Post at: {j['scheduled_at'][:16].replace('T', ' ')}\n\n"
                                           + j["caption"] + "\n", encoding="utf-8")
                elif src.exists():
                    _place(src, dd / name)
                else:
                    continue
                now.add(str((dd / name).relative_to(root)))
    stale = sorted(before - now)
    if stale:
        bin_ = root / "_replaced" / datetime.now().strftime("%Y-%m-%d_%H%M")
        for rel in stale:
            src = root / rel
            if src.exists():
                (bin_ / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), bin_ / rel)
        ctx.warn(f"{len(stale)} older file(s) from a previous run moved to {bin_} (not deleted)")
    write_json(index_file, {"video": ctx.work.name, "files": sorted(now)})
    return root


def _place(src: Path, dst: Path) -> None:
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)          # hard link: no extra disk space
    except OSError:
        shutil.copy2(src, dst)


class Package(Stage):
    name = "package"
    version = 3
    outputs = ("package/post_checklist.md",)
    config_keys = ("creator", "platforms", "publishing")
    reads = ("calendar.json", "copy.json")

    def run(self, ctx: Ctx) -> None:
        creator = ctx.cfg.section("creator")
        copy = ctx.json("copy.json")
        rows = ctx.json("calendar.json")["rows"]
        pkg = ctx.p("package")
        if pkg.exists():
            shutil.rmtree(pkg)
        days: dict[str, list[dict]] = {}
        for r in rows:
            days.setdefault(r["date"], []).append(r)
        log_entries: dict[str, dict] = {}
        day_jobs: dict[str, list[dict]] = {}
        checklist = ["# Post checklist", "",
                     f"Mode: **{ctx.cfg.get('publishing.mode', 'manual')}**. Nothing is posted automatically.",
                     "Tick each box when it is scheduled or posted.", ""]
        for day, items in sorted(days.items()):
            dd = pkg / day
            dd.mkdir(parents=True)
            jobs, tags = [], set()
            checklist.append(f"## {datetime.fromisoformat(items[0]['at']):%A %d %B %Y}  ({day}/)")
            for r in items:
                p = get_platform(r["platform"])
                block = copy["long"] if r["kind"] == LONG else copy["clips"][r["item"]]
                pc = block["platforms"].get(r["platform"], {})
                caption = p.caption(r["kind"], pc, creator)   # rebuilt from fields, so your edits flow through
                vid_name = f"{r['item']}{Path(r['file']).suffix}"
                cov_name = f"{r['item']}_cover.jpg"
                if not (dd / vid_name).exists() and ctx.p(r["file"]).exists():
                    _place(ctx.p(r["file"]), dd / vid_name)
                if not (dd / cov_name).exists() and ctx.p(r["cover"]).exists():
                    _place(ctx.p(r["cover"]), dd / cov_name)
                cap_file = f"{r['platform']}_{r['item']}.txt"
                (dd / cap_file).write_text(caption + "\n", encoding="utf-8")
                tags.update(pc.get("hashtags", []))
                job_id = f"{ctx.work.name}:{r['item']}:{r['platform']}"
                jobs.append({"id": job_id, "platform": r["platform"], "kind": r["kind"], "scheduled_at": r["at"],
                             "caption": caption, "copy": pc, "video": vid_name, "cover": cov_name})
                log_entries[job_id] = {
                    "video": ctx.work.name, "item": r["item"], "platform": r["platform"], "kind": r["kind"],
                    "version": r.get("version"), "duration": r.get("duration"), "scheduled_at": r["at"],
                    "hook": r.get("hook", ""), "hook_style": r.get("hook_style", ""),
                    "title": p.title(r["kind"], pc) if hasattr(p, "title") else pc.get("title", ""),
                    "first_line": caption.strip().splitlines()[0][:120] if caption.strip() else ""}
                hook = f' | on-screen hook: "{pc["on_screen_hook"]}"' if pc.get("on_screen_hook") else ""
                media = (f"video `{vid_name}`, cover `{cov_name}`, " if p.posts_video
                         else "text post (attaching the clip is optional), ")
                checklist.append(f"- [ ] {r['time']} **{p.label}** ({r['kind']}) - {media}text `{cap_file}`{hook}")
            if (ctx.p("captions.srt")).exists() and any(r["kind"] == LONG for r in items):
                shutil.copy2(ctx.p("captions.srt"), dd / "long_captions.srt")
                checklist.append("- [ ] YouTube: upload `long_captions.srt` as subtitles; set the thumbnail")
            (dd / "hashtags.txt").write_text(" ".join(sorted(tags)) + "\n", encoding="utf-8")
            ctx.save(f"package/{day}/post.json", {"date": day, "jobs": jobs})
            day_jobs[day] = jobs
            checklist.append("")
        checklist += ["## Every post", "- YouTube: Audience = *No, not made for kids*; Category = *Education*; "
                      "Altered or synthetic content = *No* (only cleanup and cuts).",
                      "- Instagram/Facebook: add the location tag "
                      f"({', '.join(x for x in (creator.get('city'), creator.get('country')) if x)}); "
                      "schedule in Meta Business Suite.",
                      "- Reply to the first comments in the first hour.", ""]
        (pkg / "post_checklist.md").write_text("\n".join(checklist), encoding="utf-8")
        update_content_log(log_entries)
        self.log.info("package ready: %s (%d days)", pkg, len(days))
        export_root = export_by_platform(ctx, pkg, day_jobs)
        self.log.info("upload folders by platform and date: %s", export_root)


class Report(Stage):
    name = "report"
    outputs = ("report.md",)
    always = True

    def run(self, ctx: Ctx) -> None:
        insp, edl = ctx.json("inspect.json", {}), ctx.json("edl.json", {})
        t = ctx.json("transcript.json", {})
        clips = (ctx.json("clips.json", {}) or {}).get("clips", [])
        lines = [f"# Report: {ctx.source.name}", "",
                 f"- Source: {insp.get('width')}x{insp.get('height')} @ {insp.get('fps')} fps, "
                 f"{human_s(insp.get('duration', 0))}, {insp.get('size_mb')} MB, mean audio {insp.get('mean_db')} dB",
                 f"- Edited: {human_s(edl.get('source_duration', 0))} -> {human_s(edl.get('edited_duration', 0))} "
                 f"({len(edl.get('segments', []))} segments, {len(edl.get('dropped_words', []))} filler words removed)",
                 f"- Language detected: {t.get('language')} (p={t.get('language_prob')}); "
                 f"uncertain words: {len(t.get('uncertain', []))}",
                 f"- Clips: {len(clips)}"]
        raw = ctx.json("transcript_raw.json", {}) or {}
        if "coverage" in raw:
            lines.append(f"- Speech covered by the transcript: {raw['coverage']:.1%} (model {raw.get('model')})")
            for r in raw.get("repairs", []):
                a, b = r["region"]
                lines.append(f"  - {human_s(a)}-{human_s(b)}: whisper failed here; "
                             + (f"re-transcribed with {r['model']} ({r['before']} -> {r.get('after')} words)"
                                if r["ok"] else "COULD NOT REPAIR, check this part"))
        lines += ["", "## Honest limits / warnings", ""]
        warns = list(dict.fromkeys(insp.get("warnings", []) + ctx.warnings))
        lines += [f"- {w}" for w in warns] or ["- none"]
        if t.get("uncertain"):
            words = t["words"]
            lines += ["", "## Uncertain transcript words (fix in transcript.json, then re-run from stage 9)", ""]
            lines += [f"- {human_s(words[i]['start'])} `{words[i]['w']}` (p={words[i].get('p')})" for i in t["uncertain"][:80]]
        ctx.p("report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
