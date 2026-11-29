from conftest import make_words

from autopilot import evals, learning


def test_canon_ignores_spelling_variants():
    assert learning.canon("nahin") == learning.canon("nahi")
    assert learning.canon("Mujhey") == learning.canon("mujhe")
    assert learning.canon("bahuttt") == learning.canon("bahut")
    assert learning.canon("saun") != learning.canon("samajh")


def test_word_fixes_ignore_spelling_only_changes():
    proposed = make_words([("mujhe", 0, .2), ("saun", .3, .5), ("nahin", .6, .8), ("aa", .9, 1)])
    approved = make_words([("mujhe", 0, .2), ("samajh", .3, .5), ("nahi", .6, .8), ("aa", .9, 1)])
    fixes = learning.word_fixes(proposed, approved)
    assert [(f["before"], f["after"]) for f in fixes] == [("saun", "samajh")]


def test_clip_and_copy_feedback():
    proposed = [{"id": "c1", "hook_text": "a", "text": "t1", "hooks": [{"text": "a", "style": "question"}]},
                {"id": "c2", "hook_text": "b", "text": "t2", "hooks": [{"text": "b", "style": "story"}]}]
    approved = [{"id": "c1", "hook_text": "a2", "hook_choice": 1, "hook_style": "number",
                 "hooks": [{"text": "a", "style": "question"}, {"text": "a2", "style": "number"}]}]
    ev = learning.clip_feedback(proposed, approved)
    assert {e["type"] for e in ev} == {"clip_drop", "hook_pick"}
    pick = next(e for e in ev if e["type"] == "hook_pick")
    assert pick["choice"] == 1 and pick["style"] == "number"
    pc = {"long": {"platforms": {"x": {"post": "old text here", "spans": [1]}}}, "clips": {}}
    ac = {"long": {"platforms": {"x": {"post": "completely new wording", "spans": [1]}}}, "clips": {}}
    edits = [e for e in learning.copy_feedback(pc, ac) if e["type"] == "copy_edit"]
    assert len(edits) == 1 and edits[0]["edit_ratio"] > 0.3


def test_derive_builds_vocabulary_corrections_examples(tmp_path):
    events = [{"type": "word_fix", "before": "gitub", "after": "GitHub", "raw": "गिटहब", "context": ""},
              {"type": "word_fix", "before": "saun", "after": "samajh", "raw": "saun", "context": ""},
              {"type": "hook_pick", "choice": 1, "style": "number", "hook": "33% drop", "options": [], "styles": []},
              {"type": "clip_drop", "hook": "meh", "text": "boring part", "reason_ai": "", "score_ai": 3}]
    stats = learning.derive(events, out_dir=tmp_path, examples_dir=tmp_path)
    assert stats["vocabulary"] == 1 and stats["corrections"] == 2
    assert (tmp_path / "vocabulary.txt").read_text().strip() == "GitHub"
    assert "number (1)" in (tmp_path / "learned_hooks.md").read_text()
    assert "boring part" in (tmp_path / "rejected_clips.md").read_text()


def test_wer_and_clip_agreement():
    ref = evals.tokens("Mujhe samajh nahi aa raha hai")
    assert evals.wer(ref, evals.tokens("mujhey samajh nahin aa raha hai")) == 0.0      # spelling only
    assert evals.wer(ref, evals.tokens("mujhe saun nahi aa raha hai")) == round(1 / 6, 4)
    assert evals.wer(evals.tokens("a b c", strict=True), evals.tokens("a c", strict=True)) == round(1 / 3, 4)
    agg = evals.clip_agreement([(0, 30), (40, 70), (100, 120)], [(2, 31), (200, 230)])
    assert agg == {"precision": 0.333, "recall": 0.5, "matched": 1}


def test_online_metrics():
    ev = [{"type": "hook_pick", "choice": 0}, {"type": "hook_pick", "choice": 2}, {"type": "clip_drop"},
          {"type": "copy_edit", "edit_ratio": 0.4}, {"type": "copy_keep"}, {"type": "word_fix"}]
    m = evals.online_metrics(ev)
    assert m == {"word_fixes": 1, "hook_acceptance": 0.5, "clip_keep_rate": 0.667, "copy_edit_rate": 0.5,
                 "copy_avg_edit": 0.4}
