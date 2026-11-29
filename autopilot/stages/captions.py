"""Stage 8: word-by-word ASS captions (current word in mint) burned into each
Short, plus SRT files (for YouTube CC on the long video and the Shorts)."""
from __future__ import annotations

import shutil

from .. import ff, timeline
from ..graphics import hex_rgb
from ..util import human_s
from .base import Ctx, Stage
from .render import H, W, render_vertical


def ass_color(hex_: str) -> str:
    r, g, b = hex_rgb(hex_)
    return f"&H00{b:02X}{g:02X}{r:02X}"


def ass_time(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def chunks(words: list[dict], size: int, max_gap: float = 0.6) -> list[list[dict]]:
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= size or w["start"] - cur[-1]["end"] > max_gap
                    or timeline.SENTENCE_END.search(cur[-1]["w"])):
            out.append(cur)
            cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def build_ass(words: list[dict], *, font_name: str, size: int, margin_v: int, mint: str, white: str,
              per_chunk: int = 3) -> str:
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font_name},{size},{ass_color(white)},{ass_color(white)},&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,6,2,2,80,80,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    hl = ass_color(mint)
    events = []
    for chunk in chunks(words, per_chunk):
        for i, w in enumerate(chunk):
            start = w["start"]
            end = chunk[i + 1]["start"] if i + 1 < len(chunk) else w["end"] + 0.15
            parts = []
            for j, x in enumerate(chunk):
                txt = x["w"].replace("{", "(").replace("}", ")").upper()
                parts.append(f"{{\\c{hl}\\fscx108\\fscy108}}{txt}{{\\r}}" if j == i else txt)
            pop = "{\\fad(40,0)}" if i == 0 else ""
            events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Cap,,0,0,0,,{pop}{' '.join(parts)}")
    return head + "\n".join(events) + "\n"


def srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(words: list[dict], per_line: int = 7) -> str:
    out = []
    for n, c in enumerate(chunks(words, per_line, max_gap=1.0), 1):
        out.append(f"{n}\n{srt_time(c[0]['start'])} --> {srt_time(c[-1]['end'])}\n{' '.join(w['w'] for w in c)}\n")
    return "\n".join(out)


def muted_check(words: list[dict], window: float = 3.0) -> dict:
    """Sound-off test of the first 3 seconds: does readable text start at once,
    and is there enough of it to understand the hook?"""
    first = words[0]["start"] if words else None
    in_window = [w for w in words if w["start"] < window]
    text = " ".join(w["w"] for w in in_window)
    problem = ""
    if first is None or first > 0.6:
        problem = f"first caption appears at {first if first is not None else '-'} s (should be < 0.6 s)"
    elif len(in_window) < 4:
        problem = f"only {len(in_window)} words in the first 3 s: the hook may not land without sound"
    return {"ok": not problem, "problem": problem, "first_word_at": first, "words_in_3s": len(in_window),
            "text_in_3s": text}


class Captions(Stage):
    name = "captions"
    version = 2
    outputs = ("captions.srt", "shorts/manifest.json")
    config_keys = ("captions", "brand", "vertical", "render")
    reads = ("clips.json", "transcript.json", "edl.json", "inspect.json")

    def run(self, ctx: Ctx) -> None:
        cfg = ctx.cfg
        words = ctx.json("transcript.json")["words"]
        edl = [tuple(s) for s in ctx.json("edl.json")["segments"]]
        clips = ctx.json("clips.json")["clips"]
        fonts = ctx.p("fonts")
        fonts.mkdir(exist_ok=True)
        if (fp := cfg.path("brand.font")) and fp.exists():
            shutil.copy2(fp, fonts / fp.name)
            font_name = "Poppins"
        else:
            ctx.warn("Poppins Bold not found (run setup.py): captions use a fallback font.")
            font_name = "DejaVu Sans"
        ctx.p("captions.srt").write_text(build_srt(timeline.remap_words(words, edl)), encoding="utf-8")
        c = cfg.section("captions")
        b = cfg.section("brand")
        shorts = ctx.p("shorts")
        shorts.mkdir(exist_ok=True)
        made = []
        for clip in clips:
            versions = [("", clip)] + ([("_short", clip["short"])] if clip.get("short") else [])
            for suffix, span in versions:
                cid = f"{clip['id']}{suffix}"
                segs = timeline.clip_segments(edl, span["start"], span["end"])
                cw = timeline.remap_words(words[span["start_word"]:span["end_word"] + 1], segs)
                ass = shorts / f"{cid}.ass"
                ass.write_text(build_ass(cw, font_name=font_name, size=c["font_size"], margin_v=c["margin_v"],
                                         mint=b["mint"], white=b["white"], per_chunk=c["words_per_chunk"]),
                               encoding="utf-8")
                (shorts / f"{cid}.srt").write_text(build_srt(cw), encoding="utf-8")
                out = shorts / f"{cid}.mp4"
                self.log.info("rendering %s (%s)", cid, human_s(timeline.edited_duration(segs)))
                render_vertical(ctx, segs, out, ass=ass)
                preview = shorts / f"{cid}_first3s_muted.mp4"
                ff.run(["-i", str(out), "-t", "3", "-an", "-c:v", "copy", str(preview)])
                check = muted_check(cw)
                if not check["ok"]:
                    ctx.warn(f"{cid}: first 3 s may not work muted: {check['problem']}")
                made.append({"id": cid, "clip": clip["id"], "version": "short" if suffix else "full",
                             "video": f"shorts/{cid}.mp4", "preview": f"shorts/{cid}_first3s_muted.mp4",
                             "duration": timeline.edited_duration(segs), "muted_check": check})
        ctx.save("shorts/manifest.json", {"shorts": made})
