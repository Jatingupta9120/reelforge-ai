from conftest import make_words

from autopilot import timeline
from autopilot.romanize import casual_roman, has_devanagari
from autopilot.stages.clean import apply, batches, make_check


def test_casual_roman_fallback():
    out = casual_roman("मैंने")
    assert not has_devanagari(out) and out
    assert casual_roman("GitHub") == "GitHub"
    assert casual_roman("है।").endswith(".")


def _words():
    return make_words([("बाई", 0, .3), ("गिटहब", .4, .8), ("सीखो.", .9, 1.2), ("उम", 2.5, 2.7), ("चलो.", 2.8, 3.1)])


def test_check_requires_same_word_count_and_roman():
    words = _words()
    sents = timeline.sentences(words)
    check = make_check(sents, words, "roman")
    ok = {"sentences": [{"s": 0, "words": ["bhai", "GitHub", "seekho."]}, {"s": 1, "words": ["", "chalo."]}]}
    assert check(ok) == []
    bad = {"sentences": [{"s": 0, "words": ["bhai GitHub seekho."]}, {"s": 1, "words": ["", "चलो."]}]}
    errs = check(bad)
    assert any("expected exactly 3" in e for e in errs) and any("Devanagari" in e for e in errs)


def test_apply_keeps_timestamps_drops_noise_marks_uncertain():
    words = _words()
    sents = timeline.sentences(words)
    out = apply(words, {0: ["bhai", "GitHub", "seekho."], 1: ["", "chalo."]}, sents, {(1, 1)}, 0.3)
    assert [w["w"] for w in out] == ["bhai", "GitHub", "seekho.", "chalo."]
    assert out[1]["start"] == 0.4 and out[1]["raw"] == "गिटहब"
    assert out[-1]["review"] is True and out[0]["review"] is False


def test_batches_split_long_transcripts():
    words = make_words([(f"w{i}.", i, i + .5) for i in range(50)])
    parts = list(batches(timeline.sentences(words), max_words=20))
    assert len(parts) == 3 and sum(len(p) for p in parts) == 50
