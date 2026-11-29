"""Stage 6: find the strongest non-overlapping clips (brain, then rule fallback)."""
from __future__ import annotations

from .. import grounding, learning, prompts, timeline
from ..util import human_s
from .base import Ctx, Stage

HOOK_STYLES = ("question", "bold_claim", "mistake", "number", "story", "contrarian", "statement")
SCHEMA = {"type": "object", "required": ["clips"], "properties": {"clips": {
    "type": "array", "minItems": 1, "maxItems": 12, "items": {
        "type": "object", "required": ["start_word_index", "end_word_index", "hooks", "reason", "score"],
        "properties": {"start_word_index": {"type": "integer", "minimum": 0},
                       "end_word_index": {"type": "integer", "minimum": 0},
                       "hooks": {"type": "array", "minItems": 1, "maxItems": 5, "items": {
                           "type": "object", "required": ["text", "style"],
                           "properties": {"text": {"type": "string", "maxLength": 90},
                                          "style": {"type": "string", "enum": list(HOOK_STYLES)}}}},
                       "reason": {"type": "string"},
                       "score": {"type": "number", "minimum": 0, "maximum": 10}}}}}}

SHORTS_MAX = 179.0   # YouTube Shorts must stay under 3:00


def transcript_for_prompt(words, sents) -> str:
    return "\n".join(f"[s{s.idx} | w{s.first}-{s.last} | {human_s(s.start)}] {s.text}" for s in sents)


def sentences_in(sents, first_word: int, last_word: int):
    return [s for s in sents if s.last >= first_word and s.first <= last_word]


def grounded_hooks(hooks: list[dict], sents, c: timeline.Clip, want: int) -> list[dict]:
    """Keep only hooks traceable to the clip's own first sentences; top up with
    the creator's literal opening words so there is always at least one."""
    inside = sentences_in(sents, c.start_word, c.end_word)
    texts = [s.text for s in sents]
    spans = [s.idx for s in inside[:4]]
    out, seen = [], set()
    for h in hooks:
        text = " ".join(h.get("text", "").split())
        if text and text.lower() not in seen and not grounding.check(text, spans, texts, min_overlap=0.5):
            out.append({"text": text, "style": h.get("style", "statement")})
            seen.add(text.lower())
    for s in inside[:want]:
        if len(out) >= want:
            break
        literal = " ".join(s.text.split()[:9])
        if len(literal.split()) >= 3 and literal.lower() not in seen:
            out.append({"text": literal, "style": "statement"})
            seen.add(literal.lower())
    if not out:   # every opening sentence was a fragment: use the first 9 words of the clip
        first = " ".join(" ".join(s.text for s in inside).split()[:9])
        out.append({"text": first, "style": "statement"})
    return out[:want]


class ClipFinder(Stage):
    name = "clips"
    version = 2
    outputs = ("clips.json",)
    config_keys = ("clips", "creator")
    reads = ("transcript.json",)

    def run(self, ctx: Ctx) -> None:
        c = ctx.cfg.section("clips")
        words = ctx.json("transcript.json")["words"]
        sents = timeline.sentences(words)
        max_s = min(float(c["max_s"]), SHORTS_MAX)
        creator = ctx.cfg.section("creator")
        want = int(c.get("hook_variants", 3))
        prompt = prompts.load("clip_finder", hook_variants=want, rejected=learning.rejected_text(), language=creator["language"], channel=creator["channel_name"],
                              niche=creator["niche"], audience=creator["audience"],
                              never_cover=", ".join(creator.get("never_cover") or []) or "(none)",
                              count_min=c["count_min"], count_max=c["count_max"], min_s=c["min_s"], max_s=max_s,
                              transcript=transcript_for_prompt(words, sents))
        data = ctx.brain.ask(prompt, SCHEMA, task="clip_finder") if ctx.brain else None
        candidates = []
        for item in (data or {}).get("clips", []):
            snapped = timeline.snap_clip(words, sents, item["start_word_index"], item["end_word_index"],
                                         min_s=c["min_s"] - 3, max_s=max_s)
            if not snapped:
                self.log.info("rejected clip w%s-%s: cannot snap to %s-%ss", item["start_word_index"],
                              item["end_word_index"], c["min_s"], max_s)
                continue
            s, e = snapped
            cl = timeline.Clip(s, e, "", item["reason"], float(item["score"]), words[s]["start"], words[e]["end"])
            cl.hooks = item["hooks"]  # type: ignore[attr-defined]
            candidates.append(cl)
        clips = timeline.pick_non_overlapping(candidates, int(c["count_max"]))
        source = ctx.brain.last_backend if (ctx.brain and data) else "rules"
        if len(clips) < int(c["count_min"]):
            self.log.warning("only %d good clips from the brain: filling with the rule-based split", len(clips))
            extra = timeline.fallback_clips(words, sents, min_s=c["min_s"], max_s=max_s, count=int(c["count_max"]))
            clips = timeline.pick_non_overlapping(clips + extra, int(c["count_max"]))
            source = source if source == "rules" else source + "+rules"
        out = []
        for n, cl in enumerate(clips, 1):
            hooks = grounded_hooks(getattr(cl, "hooks", []), sents, cl, want)
            sc = timeline.short_cut(words, sents, cl.start_word, cl.end_word,
                                    min_s=float(c.get("short_min_s", 15)), max_s=float(c.get("short_max_s", 25)))
            short = ({"start_word": sc[0], "end_word": sc[1], "start": words[sc[0]]["start"],
                      "end": words[sc[1]]["end"], "duration": round(words[sc[1]]["end"] - words[sc[0]]["start"], 2)}
                     if sc else None)
            out.append({"id": f"clip_{n:02d}", "start_word": cl.start_word, "end_word": cl.end_word,
                        "start": cl.start, "end": cl.end, "duration": round(cl.duration, 2),
                        "hooks": hooks, "hook_choice": 0, "hook_text": hooks[0]["text"],
                        "hook_style": hooks[0]["style"], "short": short, "reason": cl.reason, "score": cl.score,
                        "text": " ".join(w["w"] for w in words[cl.start_word:cl.end_word + 1])})
        ctx.save("clips.json", {"backend": source, "clips": out})
        ctx.snapshot("clips.json")
        for cl in out:
            self.log.info("%s %s-%s (%ss%s) score %.1f  hooks: %s", cl["id"], human_s(cl["start"]),
                          human_s(cl["end"]), cl["duration"], f", short {cl['short']['duration']}s" if cl["short"] else "",
                          cl["score"], " | ".join(h["text"] for h in cl["hooks"]))
