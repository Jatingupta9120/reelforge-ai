"""Clean transcript: fix misheard tech words and convert to the caption script
(Roman Hinglish by default) WITHOUT moving any timestamps: the brain returns
exactly one output word per input word. Raw whisper output stays in
transcript_raw.json; every word keeps its original as "raw"."""
from __future__ import annotations

from .. import learning, prompts, timeline
from ..romanize import casual_roman, has_devanagari
from .analyse import save_transcript
from .base import Ctx, Stage

SCRIPT_RULES = {
    "roman": "casual Roman-script Hinglish (Latin letters only, no Devanagari).",
    "devanagari": "Hindi words in correct Devanagari; English tech words in English spelling.",
    "english": "plain English words; transliterate any Hindi word to Roman letters (do NOT translate).",
}
SCHEMA = {"type": "object", "required": ["sentences"], "properties": {
    "sentences": {"type": "array", "items": {"type": "object", "required": ["s", "words"], "properties": {
        "s": {"type": "integer"}, "words": {"type": "array", "items": {"type": "string"}}}}},
    "uncertain": {"type": "array", "items": {"type": "object", "required": ["s", "k"], "properties": {
        "s": {"type": "integer"}, "k": {"type": "integer"}}}}}}


def alt_line(alt: list[dict], start: float, end: float, pad: float = 0.3) -> str:
    """The second-opinion model's words for the same stretch of audio."""
    got = [w["w"] for w in alt if start - pad <= (w["start"] + w["end"]) / 2 <= end + pad]
    return ("\n   alt: " + " ".join(got)) if got else ""


def batches(sents, max_words: int = 900):
    cur, n = [], 0
    for s in sents:
        size = s.last - s.first + 1
        if cur and n + size > max_words:
            yield cur
            cur, n = [], 0
        cur.append(s)
        n += size
    if cur:
        yield cur


def make_check(batch, words, script: str):
    def check(data: dict) -> list[str]:
        errs = []
        got = {x["s"]: x["words"] for x in data.get("sentences", [])}
        for s in batch:
            want = s.last - s.first + 1
            if s.idx not in got:
                errs.append(f"sentence s{s.idx} missing")
            elif len(got[s.idx]) != want:
                errs.append(f"s{s.idx}: returned {len(got[s.idx])} words, expected exactly {want}")
            elif script != "devanagari" and any(has_devanagari(w) for w in got[s.idx]):
                errs.append(f"s{s.idx}: still contains Devanagari")
        return errs
    return check


def apply(words: list[dict], fixed: dict[int, list[str]], sents, uncertain: set[tuple[int, int]],
          very_low: float = 0.3) -> list[dict]:
    """Merge corrected words back; drop "" (noise); flag a word for review when
    Claude was unsure about it or whisper's own confidence was very low."""
    out = []
    for s in sents:
        new = fixed.get(s.idx)
        for k, w in enumerate(words[s.first:s.last + 1]):
            text = new[k].strip() if new else casual_roman(w["w"])
            if not text:
                continue
            item = {**w, "w": text, "raw": w["w"]}
            item["review"] = (s.idx, k) in uncertain or w.get("p", 1.0) < very_low
            out.append(item)
    return out


class CleanTranscript(Stage):
    name = "clean_transcript"
    outputs = ("transcript.json", "transcript.txt")
    config_keys = ("creator.caption_script", "creator.language", "creator.niche", "transcribe.vocabulary",
                   "transcribe.very_low_confidence")
    reads = ("transcript_raw.json", "transcript_alt.json")

    def run(self, ctx: Ctx) -> None:
        raw = ctx.json("transcript_raw.json")
        words = raw["words"]
        alt = (ctx.json("transcript_alt.json", {}) or {}).get("words", [])
        script = ctx.cfg.get("creator.caption_script", "roman")
        sents = timeline.sentences(words)
        creator = ctx.cfg.section("creator")
        vocab = ", ".join(dict.fromkeys((ctx.cfg.get("transcribe.vocabulary") or []) + learning.vocabulary()))
        fixed: dict[int, list[str]] = {}
        uncertain: set[tuple[int, int]] = set()
        used = set()
        for batch in batches(sents):
            prompt = prompts.load(
                "clean_transcript", language=creator["language"], name=creator["name"], niche=creator["niche"],
                script_rule=SCRIPT_RULES.get(script, SCRIPT_RULES["roman"]), vocabulary=vocab or "(none)",
                corrections=learning.corrections_text(),
                sentences="\n".join(f"s{s.idx}: " + " | ".join(w["w"] for w in words[s.first:s.last + 1])
                                    + alt_line(alt, s.start, s.end) for s in batch))
            data = ctx.brain.ask(prompt, SCHEMA, task="clean_transcript",
                                 check=make_check(batch, words, script)) if ctx.brain else None
            if data:
                fixed.update({x["s"]: x["words"] for x in data["sentences"]})
                uncertain.update((u["s"], u["k"]) for u in data.get("uncertain", []))
                used.add(ctx.brain.last_backend)
            else:
                used.add("offline-transliteration")
        clean = apply(words, fixed, sents, uncertain, float(ctx.cfg.get("transcribe.very_low_confidence", 0.3)))
        if "offline-transliteration" in used:
            ctx.warn("Transcript cleaned offline only (Claude unavailable): Roman spelling is rough; check it in review.")
        if script == "roman" and any(has_devanagari(w["w"]) for w in clean):
            ctx.warn("Some words are still in Devanagari: fix them in the review before captions are burned.")
        changed = sum(1 for w in clean if w["w"] != w["raw"])
        save_transcript(ctx, clean, language=raw.get("language"), language_prob=raw.get("language_prob"),
                        cleaned_by=sorted(used))
        ctx.snapshot("transcript.json")
        self.log.info("cleaned %d words (%d changed, %d dropped as noise, %d flagged for review) via %s",
                      len(clean), changed, len(words) - len(clean), sum(w["review"] for w in clean),
                      ", ".join(sorted(used)))
