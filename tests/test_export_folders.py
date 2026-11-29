from pathlib import Path
from types import SimpleNamespace

from autopilot.config import Config
from autopilot.platforms import LONG, SHORT
from autopilot.stages.schedule import export_by_platform


def _ctx(tmp_path, export):
    c = Config.load(Path("/nonexistent"))
    c.data.setdefault("publishing", {})["export_dir"] = str(export)
    warnings = []
    return SimpleNamespace(cfg=c, work=tmp_path / "myvid", warn=warnings.append, warnings=warnings)


def _job(platform, kind, item, at):
    return {"platform": platform, "kind": kind, "scheduled_at": at, "caption": f"cap {platform} {item}",
            "video": f"{item}.mp4", "cover": f"{item}_cover.jpg"}


def _pkg(tmp_path, day, items):
    d = tmp_path / "pkg" / day
    d.mkdir(parents=True, exist_ok=True)
    for i in items:
        (d / f"{i}.mp4").write_bytes(b"v")
        (d / f"{i}_cover.jpg").write_bytes(b"c")
    (d / "long_captions.srt").write_text("1\n")
    return tmp_path / "pkg"


def test_export_splits_by_platform_and_date(tmp_path):
    export = tmp_path / "posting"
    pkg = _pkg(tmp_path, "2026-12-01", ["clip_01", "long"])
    days = {"2026-12-01": [_job("youtube", SHORT, "clip_01", "2026-12-01T19:30:00+05:30"),
                           _job("instagram", SHORT, "clip_01", "2026-12-01T19:30:00+05:30"),
                           _job("facebook", SHORT, "clip_01", "2026-12-01T19:30:00+05:30"),
                           _job("youtube", LONG, "long", "2026-12-01T18:00:00+05:30")]}
    export_by_platform(_ctx(tmp_path, export), pkg, days)
    for folder in ("youtube_shorts", "instagram_reels", "facebook"):
        d = export / folder / "2026-12-01"
        assert (d / "1930_myvid_clip_01.mp4").exists() and (d / "1930_myvid_clip_01_cover.jpg").exists()
        assert "cap" in (d / "1930_myvid_clip_01.txt").read_text()
    long_dir = export / "youtube_long" / "2026-12-01"
    assert (long_dir / "1800_myvid_long.mp4").exists() and (long_dir / "1800_myvid_long_captions.srt").exists()


def test_rerun_moves_old_dates_aside_never_deletes(tmp_path):
    export = tmp_path / "posting"
    ctx = _ctx(tmp_path, export)
    export_by_platform(ctx, _pkg(tmp_path, "2026-12-01", ["clip_01"]),
                       {"2026-12-01": [_job("instagram", SHORT, "clip_01", "2026-12-01T19:30:00+05:30")]})
    export_by_platform(ctx, _pkg(tmp_path, "2026-12-02", ["clip_01"]),
                       {"2026-12-02": [_job("instagram", SHORT, "clip_01", "2026-12-02T19:30:00+05:30")]})
    assert (export / "instagram_reels" / "2026-12-02" / "1930_myvid_clip_01.mp4").exists()
    assert not (export / "instagram_reels" / "2026-12-01" / "1930_myvid_clip_01.mp4").exists()
    moved = list((export / "_replaced").rglob("1930_myvid_clip_01.mp4"))
    assert len(moved) == 1 and ctx.warnings
