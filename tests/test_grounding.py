from autopilot import grounding

SENTS = ["Maine 3 saal me 40 companies ko apply kiya.", "Remote job ke liye GitHub profile strong hona chahiye.",
         "LinkedIn pe recruiters ko directly message karo."]


def test_grounded_text_passes():
    assert grounding.check("40 companies ko apply kiya, 3 saal me", [0], SENTS) == []


def test_invented_number_fails():
    probs = grounding.check("Get a 50 LPA remote job with a strong GitHub profile", [1], SENTS)
    assert any("50" in p for p in probs)


def test_bad_span_and_missing_spans_fail():
    assert grounding.check("anything", [], SENTS) == ["no transcript spans cited"]
    assert any("out of range" in p for p in grounding.check("GitHub profile", [9], SENTS))


def test_off_topic_text_fails():
    probs = grounding.check("Kubernetes clusters autoscaling explained deeply with terraform modules", [2], SENTS)
    assert any("content words" in p for p in probs)
