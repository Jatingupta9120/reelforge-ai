"""One logger setup for the whole app (console + logs/autopilot.log)."""
import logging
import sys

from . import ROOT

_CONFIGURED = False


def get(name: str = "autopilot") -> logging.Logger:
    global _CONFIGURED
    if not _CONFIGURED:
        (ROOT / "logs").mkdir(exist_ok=True)
        fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
        root = logging.getLogger("autopilot")
        root.setLevel(logging.INFO)
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(fmt)
        logfile = logging.FileHandler(ROOT / "logs" / "autopilot.log", encoding="utf-8")
        logfile.setFormatter(fmt)
        root.addHandler(console)
        root.addHandler(logfile)
        _CONFIGURED = True
    return logging.getLogger(name if name.startswith("autopilot") else f"autopilot.{name}")
