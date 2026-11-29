from conftest import make_words

from autopilot import health
from autopilot.stages.clean import alt_line


def test_speech_intervals():
    assert health.speech_intervals([[0, 1], [5, 6]], 10) == [(1, 5), (6, 10)]


def test_detects_stretched_word_repetition_and_gap():
    words = make_words([("a", 1, 1.3), ("hu", 1.4, 19.4), ("b", 20, 20.3),           # stretched 18 s
                        ("hai", 21, 21.2), ("hai", 21.3, 21.5), ("hai", 21.6, 21.8), ("hai", 21.9, 22.1),  # loop
                        ("c", 30, 30.3)])                                               # 22-30: no words
    regions = health.broken_regions(words, [(0, 31)], 31, margin=0.5)
    assert any(a <= 1.4 and b >= 19.4 for a, b in regions)
    assert any(a <= 21 and b >= 22.1 for a, b in regions)
    assert any(a <= 22.5 and b >= 29.5 for a, b in regions)


def test_repeat_chars_word_is_bad():
    assert health.bad_word({"w": "है।।।।।।।", "start": 0, "end": .5}, 1.5)
    assert not health.bad_word({"w": "hai", "start": 0, "end": .5}, 1.5)


def test_coverage_ignores_stretched_words():
    speech = [(0, 10)]
    good = make_words([(f"w{i}", i, i + .8) for i in range(10)])
    assert health.coverage(good, speech) == 1.0
    stretched = make_words([("w", 0, .8), ("long", 1, 9.5)])
    assert health.coverage(stretched, speech) < 0.2


def test_chunks_cut_at_pauses_and_respect_max():
    parts = health.chunks(0, 50, [[14, 15], [33, 34]], max_len=20)
    assert parts[0] == (0, 14.5) and all(b - a <= 20 for a, b in parts) and parts[-1][1] == 50


def test_splice_replaces_region():
    words = make_words([("a", 0, .5), ("bad", 1, 9), ("c", 10, 10.5)])
    out = health.splice(words, (0.9, 9.5), make_words([("x", 1, 1.5), ("y", 2, 2.5)]))
    assert [w["w"] for w in out] == ["a", "x", "y", "c"]


def test_alt_line_picks_same_time_window():
    alt = make_words([("GitHub", 1, 1.5), ("profile", 1.6, 2), ("later", 9, 9.5)])
    assert alt_line(alt, 0.8, 2.2) == "\n   alt: GitHub profile"
    assert alt_line(alt, 4, 5) == ""
