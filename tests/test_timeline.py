from conftest import make_words

from autopilot import timeline as tl


def test_long_pause_is_cut_and_short_kept():
    words = make_words([("hello", 1.0, 1.4), ("there.", 1.5, 1.9), ("next", 3.0, 3.4), ("one", 3.45, 3.8)])
    segs = tl.keep_segments(words, 5.0, cut_pause_min=0.45, keep_pause=0.2)
    assert segs[0][0] == 0.92                       # leading silence trimmed
    assert len(segs) == 2                           # 1.1 s pause cut, 0.1 s gap kept
    assert abs(segs[0][1] - 2.0) < 1e-6 and abs(segs[1][0] - 2.9) < 1e-6   # 0.1 s pad on each side = 0.2 kept
    assert abs(tl.edited_duration(segs) - (2.0 - 0.92 + 3.9 - 2.9)) < 1e-6


def test_fillers_and_stutters_removed():
    words = make_words([("I", 0, .2), ("I", .25, .4), ("um", .5, .7), ("think", .8, 1.1)])
    drop = tl.filler_indices(words, ["um"])
    assert drop == {0, 2}


def test_map_time_and_remap():
    segs = [(1.0, 2.0), (3.0, 4.0)]
    assert tl.map_time(1.5, segs) == 0.5
    assert tl.map_time(3.5, segs) == 1.5
    assert tl.map_time(2.5, segs) is None
    words = make_words([("a", 1.2, 1.4), ("b", 3.1, 3.3)])
    assert [w["start"] for w in tl.remap_words(words, segs)] == [0.2, 1.1]


def test_cut_silences_splits_segment():
    segs = tl.cut_silences([(0.0, 10.0)], [[4.0, 6.0]], cut_min=0.45, keep=0.2)
    assert segs == [(0.0, 4.1), (5.9, 10.0)]


def _talk(n_sent=20, words_per=8, wdur=0.4, gap=0.8):
    spec, t = [], 0.0
    for s in range(n_sent):
        for k in range(words_per):
            w = f"w{s}_{k}" + ("." if k == words_per - 1 else "")
            spec.append((w, round(t, 2), round(t + wdur, 2)))
            t += wdur + 0.05
        t += gap
    return make_words(spec)


def test_snap_to_sentence_boundaries():
    words = _talk()
    sents = tl.sentences(words)
    s, e = tl.snap_clip(words, sents, 10, 70, min_s=20, max_s=45)
    assert s in [x.first for x in sents] and e in [x.last for x in sents]
    assert words[e]["w"].endswith(".")
    assert 20 <= words[e]["end"] - words[s]["start"] <= 45


def test_snap_rejects_impossible_length():
    words = _talk(n_sent=3)
    assert tl.snap_clip(words, tl.sentences(words), 0, 5, min_s=60, max_s=90) is None


def test_no_overlap_keeps_best():
    a = tl.Clip(0, 10, score=9, start=0, end=30)
    b = tl.Clip(5, 15, score=8, start=20, end=50)      # overlaps a
    c = tl.Clip(20, 30, score=5, start=60, end=90)
    kept = tl.pick_non_overlapping([b, c, a], limit=5)
    assert kept == [a, c]
    for x in kept:
        for y in kept:
            assert x is y or not tl.overlaps(x, y)


def test_fallback_clips_do_not_overlap():
    words = _talk(n_sent=40)
    clips = tl.fallback_clips(words, tl.sentences(words), min_s=25, max_s=45, count=6)
    assert clips
    for i, x in enumerate(clips):
        assert 25 <= x.duration <= 50
        for y in clips[i + 1:]:
            assert not tl.overlaps(x, y)


def test_zoom_points_prefer_pauses():
    pts = tl.zoom_points(40, [8.0, 9.5, 21.0, 30.5], 7, 13)
    assert pts[0] == 0 and pts[-1] == 40
    assert 9.5 in pts or 8.0 in pts
    assert all(7 <= b - a <= 13 for a, b in zip(pts[:-2], pts[1:-1]))
