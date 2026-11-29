"""Stage 4 (16:9 master) and 5 (vertical layout), plus the graph builders that
stage 8 reuses for every Short. All renders start from the ORIGINAL source and
the edit list, so each output is encoded exactly once."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from .. import ff, timeline
from ..graphics import centered_text, font, hex_rgb
from .base import Ctx, Stage

W, H = 1080, 1920                     # vertical canvas
WIN_W, WIN_H = 1080, 608              # 16:9 window inside it
WIN_Y = (H - WIN_H) // 2 - 120        # a little above centre: leaves the lower-middle for captions
CLARITY = "hqdn3d=2:1.5:4:3,unsharp=5:5:0.8:5:5:0.0,eq=contrast=1.06:saturation=1.1:gamma=1.04"


# ----------------------------------------------------------------- graph parts
def concat_part(segs: list[tuple[float, float]], fade: float) -> tuple[list[str], str, str]:
    """trim/atrim every kept segment, fade the audio at each join, concat."""
    lines, pads = [], []
    for i, (a, b) in enumerate(segs):
        d = b - a
        f = min(fade, d / 3)
        lines.append(f"[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{i}]")
        lines.append(f"[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:st=0:d={f:.3f},afade=t=out:st={d - f:.3f}:d={f:.3f}[a{i}]")
        pads.append(f"[v{i}][a{i}]")
    lines.append(f"{''.join(pads)}concat=n={len(segs)}:v=1:a=1[vc][ac]")
    return lines, "vc", "ac"


def audio_chain() -> str:
    # adeclip first: rebuilds peaks flattened by recording too loud (0 dB) before any other filter
    return ("adeclip,highpass=f=80,afftdn=nr=12:nf=-30,equalizer=f=3000:t=q:w=1:g=2,"
            "acompressor=threshold=-26dB:ratio=3:attack=5:release=120,"
            "loudnorm=I=-14:TP=-1.5:LRA=9,aresample=48000")


def audio_part(ain: str, music_input: int | None, music_db: float) -> list[str]:
    if music_input is None:
        return [f"[{ain}]{audio_chain()}[aout]"]
    return [f"[{ain}]{audio_chain()},asplit=2[voice][key]",
            f"[{music_input}:a]volume={music_db}dB,aresample=48000[bgm]",
            "[bgm][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]",
            "[voice][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"]


def source_height(ctx: Ctx) -> int:
    return int((ctx.json("inspect.json", {}) or {}).get("height") or 1080)


def master_size(ctx: Ctx) -> tuple[int, int]:
    """16:9 master size. auto = keep 4K/1440p sources at that size (YouTube serves sharper
    streams for 4K uploads), never upscale a smaller source."""
    want = str(ctx.cfg.get("render.long_resolution", "auto")).lower().rstrip("p")
    h = source_height(ctx) if want == "auto" else int(want)
    h = 2160 if h >= 2160 else 1440 if h >= 1440 else 1080
    return h * 16 // 9, h


def vertical_mode(ctx: Ctx) -> str:
    """auto = full-screen crop when the source is sharp enough (1440p+), else the blur window."""
    mode = ctx.cfg.get("vertical.mode", "auto")
    if mode == "auto":
        return "crop" if source_height(ctx) >= 1440 else "blur_window"
    return "blur_window" if mode == "face_track" else mode


def landscape(vin: str, fps: int, out: str, w: int = 1920, h: int = 1080) -> str:
    return (f"[{vin}]{CLARITY},scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={fps}[{out}]")


def zoom_expr(points: list[float], amount: float) -> str:
    """Piecewise zoom factor of time t: even pieces push in, odd pieces pull out."""
    expr = "1"
    for i in range(len(points) - 2, -1, -1):
        a, b = points[i], points[i + 1]
        frac = f"(t-{a})/{max(b - a, 0.01):.3f}"
        piece = f"1+{amount}*{frac}" if i % 2 == 0 else f"1+{amount}*(1-{frac})"
        expr = f"if(lt(t,{b}),{piece},{expr})"
    return expr


def vertical_part(vin: str, overlay_input: int, points: list[float], amount: float, out: str) -> list[str]:
    z = zoom_expr(points, amount)
    return [
        f"[{vin}]split=2[bgsrc][fgsrc]",
        # cheap blur: shrink, blur, grow back
        f"[bgsrc]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=8:2,"
        f"scale={W}:{H}:flags=bicubic,eq=brightness=-0.22:saturation=0.75[bg]",
        f"[fgsrc]scale=w='trunc({WIN_W}*({z})/2)*2':h=-2:eval=frame:flags=lanczos,"
        f"crop={WIN_W}:{WIN_H}:(iw-{WIN_W})/2:(ih-{WIN_H})/2,setsar=1[fg]",
        f"[bg][fg]overlay=0:{WIN_Y}[base]",
        f"[base][{overlay_input}:v]overlay=0:0:shortest=1,format=yuv420p[{out}]",
    ]


def crop_part(vin: str, overlay_input: int, points: list[float], amount: float, crop_x: float,
              fps: int, out: str) -> list[str]:
    """Full-screen 9:16: cut a vertical strip from the (4K) source, then zoom. Cropping first
    keeps the work small; a 4K source gives a strip of ~1215x2160, so no upscaling."""
    z = zoom_expr(points, amount)
    cx = min(max(float(crop_x), 0.0), 1.0)
    return [
        f"[{vin}]crop=trunc(ih*9/16/2)*2:ih:(iw-trunc(ih*9/16/2)*2)*{cx:.3f}:0,{CLARITY},"
        f"scale=w='trunc({W}*({z})/2)*2':h=-2:eval=frame:flags=lanczos,"
        f"crop={W}:{H}:(iw-{W})/2:(ih-{H})/2,setsar=1,fps={fps}[base]",
        f"[base][{overlay_input}:v]overlay=0:0:shortest=1,format=yuv420p[{out}]",
    ]


def encode_tail(cfg, out: Path, vlabel: str = "vout", alabel: str = "aout") -> list[str]:
    r = cfg.section("render")
    return ["-map", f"[{vlabel}]", "-map", f"[{alabel}]", "-c:v", "libx264", "-preset", r["preset"],
            "-crf", str(r["crf"]), "-pix_fmt", "yuv420p", "-r", str(r["fps"]), "-c:a", "aac",
            "-b:a", r["audio_bitrate"], "-ar", "48000", "-movflags", "+faststart",
            "-threads", str(r.get("threads", 6)), str(out)]


def music_inputs(cfg) -> tuple[list[str], list[list[str]], float]:
    path = cfg.path("render.music_path")
    if path and path.exists():
        return [str(path)], [["-stream_loop", "-1"]], float(cfg.get("render.music_db", -22))
    return [], [], 0.0


# ----------------------------------------------------------------- stages
class RenderMaster(Stage):
    name = "render_master"
    outputs = ("master_16x9.mp4",)
    config_keys = ("render",)
    reads = ("edl.json", "inspect.json")

    def run(self, ctx: Ctx) -> None:
        edl = ctx.json("edl.json")
        lines, vc, ac = concat_part([tuple(s) for s in edl["segments"]], edl["fade"])
        extra, pre, mdb = music_inputs(ctx.cfg)
        mw, mh = master_size(ctx)
        lines.append(landscape(vc, ctx.cfg.get("render.fps"), "vout", mw, mh))
        lines += audio_part(ac, 1 if extra else None, mdb)
        self.log.info("rendering 16:9 master %dx%d (%d segments). Long CPU job: keep the laptop plugged in.",
                      mw, mh, len(edl["segments"]))
        ff.run_graph([str(ctx.video), *extra], ";\n".join(lines), encode_tail(ctx.cfg, ctx.p("master_16x9.mp4")),
                     pre=[[], *pre])


class Vertical(Stage):
    """Draws the 9:16 frame overlay (header, footer, mint lines). Each Short is
    rendered in stage 8 with this overlay, its own zoom plan and its captions."""
    name = "vertical"
    outputs = ("frame_overlay.png",)
    config_keys = ("brand", "vertical")
    reads = ("inspect.json",)

    def run(self, ctx: Ctx) -> None:
        mode = vertical_mode(ctx)
        draw_overlay(ctx.cfg, ctx.p("frame_overlay.png"), full_frame=(mode == "crop"))
        self.log.info("vertical style: %s", "full-screen crop" if mode == "crop" else "blur window")
        if ctx.cfg.get("vertical.mode") == "face_track":
            ctx.warn("vertical.mode face_track is not built yet: using auto.")
        if ctx.cfg.get("vertical.render_full"):
            edl = ctx.json("edl.json")
            segs = [tuple(s) for s in edl["segments"]]
            render_vertical(ctx, segs, ctx.p("vertical_full.mp4"), ass=None)


def draw_overlay(cfg, path: Path, full_frame: bool = False) -> None:
    b = cfg.section("brand")
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    mint, white = hex_rgb(b["mint"]), hex_rgb(b["white"])
    if full_frame:
        # video fills the screen: soft dark bands top and bottom keep the brand text readable
        for i in range(340):
            a = int(150 * (1 - i / 340) ** 1.6)
            d.line((0, i, W, i), fill=(0, 0, 0, a))
            d.line((0, H - 1 - i, W, H - 1 - i), fill=(0, 0, 0, a))
        y = 70
    else:
        d.rectangle((0, WIN_Y - 6, W, WIN_Y - 1), fill=mint)
        d.rectangle((0, WIN_Y + WIN_H, W, WIN_Y + WIN_H + 5), fill=mint)
        y = WIN_Y - 250
    head = b.get("header_lines", [])
    for i, line in enumerate(head[:2]):
        y += centered_text(d, W // 2, y, line, font(cfg, 76 if i == 0 else 48), white if i == 0 else mint,
                           stroke=3, stroke_fill=(0, 0, 0)) + 22
    foot = b.get("footer_lines", [])
    y = H - 260
    for i, line in enumerate(foot[:2]):
        y += centered_text(d, W // 2, y, line, font(cfg, 56 if i == 0 else 40), mint if i == 0 else white,
                           stroke=3, stroke_fill=(0, 0, 0)) + 16
    img.save(path)


def render_vertical(ctx: Ctx, segs: list[tuple[float, float]], out: Path, ass: Path | None) -> None:
    """Source + segments -> 1080x1920 with blur background, zooms, overlay, captions."""
    v = ctx.cfg.section("vertical")
    edl = ctx.json("edl.json")
    lines, vc, ac = concat_part(segs, edl["fade"])
    dur = timeline.edited_duration(segs)
    points = timeline.zoom_points(dur, timeline.join_times(segs), v["zoom_min_s"], v["zoom_max_s"])
    if vertical_mode(ctx) == "crop":
        lines += crop_part(vc, 1, points, float(v["zoom_amount"]), v.get("crop_x", 0.5),
                           ctx.cfg.get("render.fps"), "vert")
    else:
        lines.append(f"[{vc}]{CLARITY},scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,"
                     f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={ctx.cfg.get('render.fps')}[land]")
        lines += vertical_part("land", 1, points, float(v["zoom_amount"]), "vert")
    if ass:
        rel = ass.resolve().relative_to(ctx.work.resolve()).as_posix()
        lines.append(f"[vert]subtitles=filename='{rel}':fontsdir='fonts'[vout]")
    else:
        lines.append("[vert]null[vout]")
    extra, pre, mdb = music_inputs(ctx.cfg)
    lines += audio_part(ac, 2 if extra else None, mdb)
    overlay = ctx.p("frame_overlay.png")
    ff.run_graph([str(ctx.video.resolve()), str(overlay.resolve()), *extra], ";\n".join(lines),
                 encode_tail(ctx.cfg, out.resolve()), cwd=ctx.work,
                 pre=[[], ["-loop", "1", "-framerate", str(ctx.cfg.get("render.fps"))], *pre])
