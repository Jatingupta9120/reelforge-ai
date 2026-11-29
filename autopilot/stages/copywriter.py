"""Stage 10: platform copy for each Short and for the long video.

The platforms enabled in config decide which fields are requested (each
Platform declares its own fields and limits), so adding a platform needs no
change here. Every piece is checked against the transcript (grounding) and the
account-safety policy; failures go back to the brain, then to rule-based copy.
"""
from __future__ import annotations

from .. import grounding, prompts, timeline
from ..platforms import LONG, SHORT, CopyContext, for_kind
from ..policy import Policy
from .base import Ctx, Stage


def platform_block(platforms, kind: str) -> str:
    out = []
    for p in platforms:
        fields = "; ".join(f"{f.name}: {f.desc}" + (f" (max {f.max_chars} chars)" if f.max_chars and not f.is_list else "")
                           for f in p.fields(kind))
        out.append(f"- {p.key} ({p.label}): {fields}. {p.guidance(kind)}".strip())
    return "\n".join(out)


def make_check(platforms, kind: str, sent_texts: list[str], policy: Policy, creator: dict):
    def check(data: dict) -> list[str]:
        errs = []
        mains = {}
        for p in platforms:
            copy = data.get(p.key) or {}
            text = p.grounded_text(kind, copy)
            errs += [f"{p.key}: {e}" for e in grounding.check(text, copy.get("spans", []), sent_texts)]
            errs += policy.copy_problems(p.key, p.caption(kind, copy, {}), copy.get("hashtags"))
            mains[p.key] = text
        errs += policy.duplicate_problems(mains)
        return errs
    return check


class CopyWriter(Stage):
    name = "copy"
    version = 3
    outputs = ("copy.json",)
    config_keys = ("creator", "platforms", "policy")
    reads = ("clips.json", "transcript.json")

    def run(self, ctx: Ctx) -> None:
        cfg = ctx.cfg
        creator = cfg.section("creator")
        words = ctx.json("transcript.json")["words"]
        sents = timeline.sentences(words)
        texts = [s.text for s in sents]
        clips = ctx.json("clips.json")["clips"]
        result = {"clips": {}, "long": None, "backends": {}}
        best_hook = max(clips, key=lambda c: c["score"])["hook_text"] if clips else ""
        for clip in clips:
            inside = [(s.idx, s.text) for s in sents if s.last >= clip["start_word"] and s.first <= clip["end_word"]]
            result["clips"][clip["id"]] = self._write(ctx, SHORT, inside, texts, clip["hook_text"], creator,
                                                      result["backends"], clip["id"])
        result["long"] = self._write(ctx, LONG, [(s.idx, s.text) for s in sents], texts, best_hook, creator,
                                     result["backends"], "long")
        ctx.save("copy.json", result)
        ctx.snapshot("copy.json")

    def _write(self, ctx, kind, sentences, texts, hook, creator, backends, label) -> dict:
        platforms = for_kind(ctx.cfg, kind)
        if not platforms:
            return {"platforms": {}, "captions": {}}
        policy = Policy(ctx.cfg)
        prompt = prompts.load(
            "copy", name=creator["name"], channel=creator["channel_name"], niche=creator["niche"],
            audience=creator["audience"], goal=creator["goal"], language=creator["language"],
            script={"roman": "Roman script Hinglish", "devanagari": "Devanagari", "english": "English"}
            .get(creator.get("caption_script"), "Roman script"),
            never_cover=", ".join(creator.get("never_cover") or []) or "(none)",
            kind_label="short vertical clip" if kind == SHORT else "full long video",
            platforms=platform_block(platforms, kind), hook=hook,
            transcript="\n".join(f"[s{i}] {t}" for i, t in sentences))
        schema = {"type": "object", "required": [p.key for p in platforms],
                  "properties": {p.key: p.schema(kind) for p in platforms}}
        check = make_check(platforms, kind, texts, policy, creator)
        data = ctx.brain.ask(prompt, schema, task=f"copy:{label}", check=check) if ctx.brain else None
        backends[label] = ctx.brain.last_backend if (ctx.brain and data) else "rules"
        out = {"platforms": {}, "captions": {}, "grounding": {}}
        cctx = CopyContext(kind=kind, hook=hook, sentences=sentences, creator=creator,
                           hashtags=creator.get("default_hashtags", []))
        for p in platforms:
            copy = (data or {}).get(p.key) or p.fallback_copy(cctx)
            copy = p.postprocess(kind, copy)
            out["platforms"][p.key] = copy
            out["captions"][p.key] = p.caption(kind, copy, creator)
            problems = grounding.check(p.grounded_text(kind, copy), copy.get("spans", []), texts)
            problems += policy.copy_problems(p.key, out["captions"][p.key], copy.get("hashtags"))
            out["grounding"][p.key] = problems   # shown in the review gate
            if problems:
                ctx.warn(f"{label}/{p.key}: check copy by hand: {'; '.join(problems)}")
        return out
