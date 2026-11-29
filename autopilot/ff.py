"""ffmpeg/ffprobe wrappers that survive Windows paths and long filter graphs."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .log import get

log = get("ffmpeg")


class FFmpegError(RuntimeError):
    pass


def require() -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise FFmpegError(
            "ffmpeg not found. Windows: run `winget install Gyan.FFmpeg`, then close and reopen Git Bash "
            "and check with `ffmpeg -version`."
        )


def run(args: list[str], *, quiet: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess:
    cmd = ["ffmpeg", "-hide_banner", "-y", *(["-loglevel", "error", "-stats"] if quiet else []), *map(str, args)]
    log.debug("ffmpeg %s", " ".join(map(str, args)))
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    if proc.returncode != 0:
        raise FFmpegError(f"ffmpeg failed ({proc.returncode}):\n{proc.stderr[-3000:]}")
    return proc


def run_graph(inputs: list[str], graph: str, tail: list[str], *, cwd: Path | None = None,
              pre: list[list[str]] | None = None) -> None:
    """Run ffmpeg with the filter graph in a script file (no Windows command-line limit)."""
    with tempfile.NamedTemporaryFile("w", suffix=".ffgraph", delete=False, encoding="utf-8") as f:
        f.write(graph)
        script = f.name
    try:
        args: list[str] = []
        for n, i in enumerate(inputs):
            args += [*((pre or [])[n] if pre and n < len(pre) else []), "-i", str(i)]
        run([*args, "-filter_complex_script", script, *tail], cwd=cwd)
    finally:
        Path(script).unlink(missing_ok=True)


def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if out.returncode != 0:
        raise FFmpegError(out.stderr)
    return json.loads(out.stdout)


def analyse_audio(path: Path, noise_db: float, min_d: float) -> dict:
    """volumedetect + silencedetect in one pass."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn",
         "-af", f"volumedetect,silencedetect=noise={noise_db}dB:d={min_d}", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    err = proc.stderr
    silences, start = [], None
    for line in err.splitlines():
        if m := re.search(r"silence_start: (-?[\d.]+)", line):
            start = max(0.0, float(m.group(1)))
        elif (m := re.search(r"silence_end: ([\d.]+)", line)) and start is not None:
            silences.append([round(start, 3), round(float(m.group(1)), 3)])
            start = None
    mean = re.search(r"mean_volume: (-?[\d.]+) dB", err)
    peak = re.search(r"max_volume: (-?[\d.]+) dB", err)
    return {
        "mean_db": float(mean.group(1)) if mean else None,
        "max_db": float(peak.group(1)) if peak else None,
        "silences": silences,
    }


def filter_path(path: Path) -> str:
    """Escape a path for use inside a filter argument (subtitles=, movie=).

    C:/Users/x y/a.ass  ->  'C\\:/Users/x y/a.ass'
    """
    p = str(Path(path).resolve()).replace("\\", "/")
    p = p.replace(":", r"\:").replace("'", r"\'")
    return f"'{p}'"


def grab_frame(video: Path, t: float, out: Path) -> Path | None:
    try:
        run(["-ss", f"{max(0.0, t):.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)])
        return out if Path(out).exists() else None
    except FFmpegError:
        return None


def decode_pcm16k(path: Path):
    """Audio as 16 kHz mono float32 numpy array (what whisper wants), decoded by ffmpeg.
    Avoids faster-whisper's PyAV decoder, which breaks between PyAV versions."""
    import numpy as np
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1",
                           "-ar", "16000", "-f", "f32le", "-"], capture_output=True)
    if proc.returncode != 0:
        raise FFmpegError(proc.stderr.decode("utf-8", "replace")[-2000:])
    return np.frombuffer(proc.stdout, dtype=np.float32)
