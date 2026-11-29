"""Pillow drawing shared by covers, thumbnails and the vertical frame overlay."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import ROOT


def font(config, size: int) -> ImageFont.FreeTypeFont:
    path = config.path("brand.font") or ROOT / "assets/fonts/Poppins-Bold.ttf"
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        for fallback in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"):
            try:
                return ImageFont.truetype(fallback, size)
            except OSError:
                continue
        return ImageFont.load_default(size)


def hex_rgb(h: str, alpha: int | None = None):
    h = h.lstrip("#")
    rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    return (*rgb, alpha) if alpha is not None else rgb


def wrap_hook(text: str, *, min_words: int = 2, max_words: int = 4, max_lines: int = 3) -> list[str]:
    """2-4 words per line, at most 3 lines (extra words are dropped)."""
    words = text.replace("\n", " ").split()[: max_words * max_lines]
    if not words:
        return []
    n_lines = min(max_lines, max(1, -(-len(words) // 3)))   # aim for ~3 words per line: bigger text
    per = -(-len(words) // n_lines)
    per = max(min_words, min(max_words, per))
    lines = [" ".join(words[i:i + per]) for i in range(0, len(words), per)][:max_lines]
    if len(lines) > 1 and len(lines[-1].split()) < min_words:
        last = lines.pop()
        if len((lines[-1] + " " + last).split()) <= max_words:
            lines[-1] += " " + last
    return lines


def centered_text(draw: ImageDraw.ImageDraw, cx: int, y: int, text: str, fnt, fill, *, stroke: int = 0,
                  stroke_fill=None) -> int:
    box = draw.textbbox((0, 0), text, font=fnt, stroke_width=stroke)
    w, h = box[2] - box[0], box[3] - box[1]
    draw.text((cx - w // 2 - box[0], y - box[1]), text, font=fnt, fill=fill, stroke_width=stroke,
              stroke_fill=stroke_fill)
    return h


def fit_font(config, draw, lines: list[str], max_w: int, start: int, min_size: int = 40):
    size = start
    while size > min_size:
        f = font(config, size)
        if all(draw.textlength(l, font=f) <= max_w for l in lines):
            return f
        size -= 4
    return font(config, min_size)


def rounded_photo(path: Path, size: int, radius: int, border: int, border_rgb) -> Image.Image | None:
    if not path or not Path(path).exists():
        return None
    im = Image.open(path).convert("RGB")
    s = min(im.size)
    im = im.crop(((im.width - s) // 2, (im.height - s) // 4, (im.width - s) // 2 + s, (im.height - s) // 4 + s))
    im = im.resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius, fill=255)
    out = Image.new("RGBA", (size + 2 * border, size + 2 * border), (0, 0, 0, 0))
    ImageDraw.Draw(out).rounded_rectangle((0, 0, out.width - 1, out.height - 1), radius + border, fill=border_rgb)
    out.paste(im, (border, border), mask)
    return out


def glow(img: Image.Image, color, radius: int = 18) -> Image.Image:
    layer = Image.new("RGBA", img.size, color)
    layer.putalpha(img.split()[-1].filter(ImageFilter.GaussianBlur(radius)))
    return layer
