import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def make_words(spec):
    """spec: list of (word, start, end)"""
    return [{"w": w, "start": s, "end": e, "p": 0.9} for w, s, e in spec]
