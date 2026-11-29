from conftest import make_words

from autopilot import timeline as tl
from autopilot.stages.captions import muted_check
from autopilot.stages.clips import grounded_hooks
from autopilot.stages.review import choose_hook
from autopilot.stages.schedule import pick_version
from autopilot.weekly import aggregate, join_log, norm_title, update_auto_examples


def _talk(n=10, per=6):
    spec, t = [], 0.0
    for s in range(n):
        for k in range(per):
            spec.append((f"w{s}_{k}" + ("." if k == per - 1 else ""), round(t, 2), round(t + .5, 2)))
            t += .6
        t += .5
    return make_words(spec)


# 1. hook variants -----------------------------------------------------------
def test_hooks_must_come_from_the_clip():
    words = make_words([("Naukri", 0, .4), ("pe", .5, .6), ("remote", .7, 1), ("jobs", 1.1, 1.4), ("kam", 1.5, 1.7),
                        ("ho", 1.8, 1.9), ("gayi.", 2, 2.3), ("Ab", 3, 3.2), ("kya", 3.3, 3.5), ("karein?", 3.6, 4)])
    sents = tl.sentences(words)
    clip = tl.Clip(0, 9, start=0, end=4)
    hooks = grounded_hooks([{"text": "Naukri pe remote jobs kam ho gayi", "style": "bold_claim"},
                            {"text": "Earn 50 LPA from home instantly guaranteed", "style": "number"}], sents, clip, 3)
    texts = [h["text"] for h in hooks]
    assert texts[0] == "Naukri pe remote jobs kam ho gayi"
    assert not any("50 LPA" in t for t in texts)                 # invented claim rejected
    assert 1 <= len(hooks) <= 3


def test_choose_hook():
    clip = {"hooks": [{"text": "a", "style": "question"}, {"text": "b", "style": "story"}], "hook_choice": 0}
    choose_hook(clip, 2)
    assert clip["hook_text"] == "b" and clip["hook_style"] == "story" and clip["hook_choice"] == 1


# 2. short version -----------------------------------------------------------
def test_short_cut_keeps_hook_and_ends_on_sentence():
    words = _talk()
    sents = tl.sentences(words)
    s, e = tl.short_cut(words, sents, 0, len(words) - 1, min_s=15, max_s=25)
    assert s == 0 and words[e]["w"].endswith(".")
    assert 15 <= words[e]["end"] - words[s]["start"] <= 25


def test_no_short_cut_for_already_short_clip():
    words = _talk(n=3)
    assert tl.short_cut(words, tl.sentences(words), 0, len(words) - 1, min_s=15, max_s=25) is None


def test_pick_version_alternates():
    assert [pick_version("alternate", n, True) for n in range(4)] == ["full", "short", "full", "short"]
    assert pick_version("alternate", 1, False) == "full"
    assert pick_version("short", 0, True) == "short"


# 3. sound-off check ---------------------------------------------------------
def test_muted_check():
    good = make_words([("Bhai", .05, .3), ("remote", .35, .7), ("jobs", .75, 1), ("khatam?", 1.1, 1.6)])
    assert muted_check(good)["ok"]
    late = make_words([("Bhai", 1.5, 1.8), ("sun", 1.9, 2.2), ("lo", 2.3, 2.5), ("yaar", 2.6, 2.9)])
    assert "first caption" in muted_check(late)["problem"]
    sparse = make_words([("Hmm", .1, .5), ("okay", 2.0, 2.4)])
    assert "only 2 words" in muted_check(sparse)["problem"]


# 4. feedback loop -----------------------------------------------------------
LOG = {
    "v:clip_01:youtube": {"platform": "youtube", "title": "Remote jobs khatam? #Shorts", "hook": "Remote jobs khatam?",
                          "hook_style": "question", "version": "full", "duration": 38, "scheduled_at": "2026-12-01T19:30:00+05:30"},
    "v:clip_02:youtube": {"platform": "youtube", "title": "Naukri pe data dekho #Shorts", "hook": "Naukri pe data dekho",
                          "hook_style": "bold_claim", "version": "short", "duration": 21, "scheduled_at": "2026-12-02T19:30:00+05:30"},
}


def test_feedback_loop_joins_and_learns(tmp_path):
    rows = [{"title": "Remote jobs khatam?", "views": 900, "avg_view_pct": 71.0},
            {"title": "Naukri pe data dekho", "views": 300, "avg_view_pct": 48.0},
            {"title": "Some old video", "views": 5000, "avg_view_pct": 30.0}]
    matched = join_log(rows, LOG)
    assert len(matched) == 2 and norm_title("A #Shorts") == "a"
    agg = aggregate(matched, "avg_view_pct")
    assert agg["hook style"][0][0] == "question" and agg["version"][0][0] == "full"
    out = tmp_path / "hooks_auto.md"
    assert update_auto_examples(matched, "avg_view_pct", out) == 2
    assert out.read_text().index("Remote jobs khatam?") < out.read_text().index("Naukri pe data dekho")
