"""Stage 9: YouTube thumbnail (1280x720) and a 1080x1920 cover per Short (Pillow).
Hook text always comes from the clip's own transcript (see clips.grounded_hook)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from .. import ff
from ..graphics import centered_text, fit_font, font, hex_rgb, rounded_photo, wrap_hook
from .base import Ctx, Stage


def _bg_from_frame(frame: Path | None, size: tuple[int, int], navy) -> Image.Image:
    base = Image.new("RGB", size, navy)
    if frame and frame.exists():
        im = Image.open(frame).convert("RGB")
        scale = max(size[0] / im.width, size[1] / im.height)
        im = im.resize((int(im.width * scale) + 1, int(im.height * scale) + 1), Image.LANCZOS)
        im = im.crop(((im.width - size[0]) // 2, (im.height - size[1]) // 2,
                      (im.width - size[0]) // 2 + size[0], (im.height - size[1]) // 2 + size[1]))
        im = ImageEnhance.Brightness(im.filter(ImageFilter.GaussianBlur(18))).enhance(0.35)
        base = Image.blend(im, base, 0.45)
    return base


def _face(ctx: Ctx, frame: Path | None) -> Path | None:
    photo = ctx.cfg.path("creator.photo_path")
    if ctx.cfg.get("creator.face_on_covers") and photo and photo.exists():
        return photo
    return frame


def draw_vertical_cover(cfg, hook: str, face: Path | None, frame: Path | None, out: Path) -> None:
    b = cfg.section("brand")
    navy, mint, white, yellow, red = (hex_rgb(b[k]) for k in ("navy", "mint", "white", "yellow", "red"))
    img = _bg_from_frame(frame, (1080, 1920), navy)
    d = ImageDraw.Draw(img)
    if face and (ph := rounded_photo(face, 420, 60, 10, mint)):
        img.paste(ph, ((1080 - ph.width) // 2, 250), ph)
    lines = wrap_hook(hook)
    fnt = fit_font(cfg, d, lines, 940, 128)
    y = 860
    for i, line in enumerate(lines):
        y += centered_text(d, 540, y, line.upper(), fnt, yellow if i == 0 else white, stroke=6,
                           stroke_fill=(0, 0, 0)) + 34
    d.rounded_rectangle((390, y + 10, 690, y + 22), 6, fill=red)
    centered_text(d, 540, y + 70, "@" + cfg.get("creator.handles.instagram", "").lstrip("@"), font(cfg, 54), mint,
                  stroke=3, stroke_fill=(0, 0, 0))
    img.save(out, quality=92)


def draw_thumbnail(cfg, hook: str, face: Path | None, frame: Path | None, out: Path) -> None:
    b = cfg.section("brand")
    navy, mint, white, yellow, red = (hex_rgb(b[k]) for k in ("navy", "mint", "white", "yellow", "red"))
    img = _bg_from_frame(frame, (1280, 720), navy)
    d = ImageDraw.Draw(img)
    if face and (ph := rounded_photo(face, 500, 50, 10, mint)):
        img.paste(ph, (1280 - ph.width - 40, (720 - ph.height) // 2), ph)
    lines = wrap_hook(hook)
    fnt = fit_font(cfg, d, lines, 640, 110, min_size=48)
    y = (720 - len(lines) * (fnt.size + 24)) // 2
    for i, line in enumerate(lines):
        txt = line.upper()
        w = d.textlength(txt, font=fnt)
        if i == 0:
            d.rounded_rectangle((40, y - 8, 40 + w + 36, y + fnt.size + 20), 14, fill=red)
        d.text((58, y), txt, font=fnt, fill=white if i == 0 else (yellow if i == 1 else white), stroke_width=4,
               stroke_fill=(0, 0, 0))
        y += fnt.size + 24
    d.text((58, 640), cfg.get("creator.handles.youtube", ""), font=font(cfg, 34), fill=mint)
    img.save(out, quality=92)


class Covers(Stage):
    name = "covers"
    outputs = ("covers/thumbnail.jpg",)
    config_keys = ("brand", "creator.photo_path", "creator.face_on_covers", "creator.handles")
    reads = ("clips.json",)

    def run(self, ctx: Ctx) -> None:
        clips = ctx.json("clips.json")["clips"]
        d = ctx.p("covers")
        d.mkdir(exist_ok=True)
        for c in clips:
            frame = ff.grab_frame(ctx.video, (c["start"] + c["end"]) / 2, d / f"{c['id']}_frame.jpg")
            draw_vertical_cover(ctx.cfg, c["hook_text"], _face(ctx, frame), frame, d / f"{c['id']}.jpg")
        best = max(clips, key=lambda c: c["score"]) if clips else {"hook_text": "", "start": 1, "end": 1}
        frame = ff.grab_frame(ctx.video, (best["start"] + best["end"]) / 2, d / "thumb_frame.jpg")
        draw_thumbnail(ctx.cfg, best["hook_text"], _face(ctx, frame), frame, d / "thumbnail.jpg")
        self.log.info("made %d covers + thumbnail", len(clips))
