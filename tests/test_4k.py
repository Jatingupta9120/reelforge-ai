from pathlib import Path
from types import SimpleNamespace

from autopilot.config import Config
from autopilot.stages.render import master_size, vertical_mode


def _ctx(height, **over):
    c = Config.load(Path("/nonexistent"))
    for k, v in over.items():
        sec, key = k.split("__")
        c.data.setdefault(sec, {})[key] = v
    return SimpleNamespace(cfg=c, json=lambda name, default=None: {"height": height})


def test_4k_source_gets_4k_master_and_fullscreen_shorts():
    assert master_size(_ctx(2160)) == (3840, 2160)
    assert vertical_mode(_ctx(2160)) == "crop"


def test_small_source_is_never_upscaled_and_keeps_blur_window():
    assert master_size(_ctx(608)) == (1920, 1080)
    assert master_size(_ctx(1440)) == (2560, 1440)
    assert vertical_mode(_ctx(608)) == "blur_window"


def test_manual_overrides():
    assert master_size(_ctx(2160, render__long_resolution=1080)) == (1920, 1080)
    assert vertical_mode(_ctx(2160, vertical__mode="blur_window")) == "blur_window"
