"""Stages 1-3: inspect the source, transcribe it, build the edit decision list."""
from __future__ import annotations


from .. import ff, health, learning, timeline
from ..util import human_s
from .base import Ctx, Stage



class Inspect(Stage):
    name = "inspect"
    outputs = ("inspect.json",)
    config_keys = ("edit.silence_db", "edit.silence_min")

    def run(self, ctx: Ctx) -> None:
        info = ff.probe(ctx.video)
        v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
        a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
        if not v or not a:
            raise RuntimeError("the file needs both a video and an audio track")
        num, den = (v.get("avg_frame_rate") or "30/1").split("/")
        fps = round(float(num) / float(den or 1), 2) if float(den or 1) else 30.0
        dur = float(info["format"]["duration"])
        bitrate = int(info["format"].get("bit_rate") or 0)
        w, h = int(v["width"]), int(v["height"])
        rot = int((v.get("tags") or {}).get("rotate", 0) or 0)
        for sd in v.get("side_data_list", []) or []:
            rot = int(sd.get("rotation", rot) or rot)
        if abs(rot) in (90, 270):
            w, h = h, w
        audio = ff.analyse_audio(ctx.video, ctx.cfg.get("edit.silence_db"), ctx.cfg.get("edit.silence_min"))
        data = {"width": w, "height": h, "fps": fps, "duration": dur, "bitrate": bitrate,
                "size_mb": round(int(info["format"]["size"]) / 1e6, 1), "vcodec": v["codec_name"],
                "acodec": a["codec_name"], **audio}
        warn = []
        if min(w, h) < 720:
            warn.append(f"Source is only {w}x{h} (under 720p): output will look soft.")
        if (abs(w - 848) <= 8 and abs(h - 478) <= 8) or (abs(w - 478) <= 8 and abs(h - 848) <= 8) or \
                (bitrate and bitrate < 1_500_000 and dur > 20):
            warn.append("This looks like a WhatsApp-compressed copy (low bitrate / ~848x478). Record 1080p with "
                        "the BACK camera and send the original by cable or Telegram 'as file', not WhatsApp.")
        if h > w:
            warn.append(f"Source is vertical ({w}x{h}). The pipeline expects a horizontal 16:9 recording "
                        "(phone sideways); vertical input ends up small inside the frame.")
        if audio["mean_db"] is not None and audio["mean_db"] < -35:
            warn.append(f"Audio is very quiet (mean {audio['mean_db']} dB): use a mic closer to your mouth.")
        if audio["max_db"] is not None and audio["max_db"] >= -0.1:
            warn.append("Audio clips (peaks at 0 dB): some distortion cannot be repaired.")
        data["warnings"] = warn
        for w_ in warn:
            ctx.warn(w_)
        ctx.save("inspect.json", data)
        self.log.info("%dx%d %.2ffps %s, mean %s dB, %d silences", w, h, fps, human_s(dur),
                      audio["mean_db"], len(audio["silences"]))


class Transcribe(Stage):
    """Whisper -> transcript_raw.json, with self-repair:

    1. full pass with the main model
    2. health check: stretched words, repetition loops, speech with no words
    3. each broken region is re-transcribed in short chunks (<=20 s, cut at pauses),
       first with the main model, then with the second-opinion model; healthy
       results are spliced back in
    4. optional second-opinion model transcribes everything -> transcript_alt.json
       (the clean stage shows it to Claude next to each sentence)
    """
    name = "transcribe"
    outputs = ("transcript_raw.json",)
    config_keys = ("transcribe", "creator.language")
    SR = 16000

    def run(self, ctx: Ctx) -> None:
        import os
        os.environ.setdefault("HF_HUB_DISABLE_XET", "1")   # the xet downloader can hang at 0 bytes
        try:
            import faster_whisper  # noqa: F401
        except ImportError as e:
            raise RuntimeError("faster-whisper is not installed: run `pip install faster-whisper` in the venv") from e
        t = ctx.cfg.section("transcribe")
        lang = t.get("language", "auto")
        if lang == "auto":
            lang = {"hindi": "hi", "english": "en"}.get(ctx.cfg.get("creator.language"), None)
        self.t, self.lang, self.models = t, lang, {}
        self.prompt = vocab_prompt(list(dict.fromkeys((t.get("vocabulary") or []) + learning.vocabulary())))
        insp = ctx.json("inspect.json")
        speech = health.speech_intervals(insp["silences"], insp["duration"])
        pcm = ff.decode_pcm16k(ctx.video)
        main, second = t["model"], (t.get("second_opinion") or "")
        order = [m for m in dict.fromkeys([main, second]) if m]

        words, info = self.pass_(main, pcm)
        words, repairs = self.repair(words, pcm, speech, insp, order)
        cov = health.coverage(words, speech)
        left = health.broken_regions(words, speech, insp["duration"])
        ctx.save("transcript_raw.json", {"language": info.language, "language_prob": round(info.language_probability, 3),
                                         "model": main, "coverage": cov, "repairs": repairs,
                                         "unrepaired": left, "words": words})
        self.log.info("main (%s): %d words, speech coverage %.1f%%, %d region(s) repaired, %d left",
                      main, len(words), cov * 100, sum(r["ok"] for r in repairs), len(left))
        if cov < 0.95 or left:
            ctx.warn(f"Transcript covers {cov:.0%} of your speech; still unclear at: "
                     + ", ".join(f"{human_s(a)}-{human_s(b)}" for a, b in left) + ". Check those parts in review.")
        if second and second != main:
            alt, _ = self.pass_(second, pcm)
            alt, alt_rep = self.repair(alt, pcm, speech, insp, [second, main])
            ctx.save("transcript_alt.json", {"model": second, "coverage": health.coverage(alt, speech),
                                             "repairs": alt_rep, "words": alt})
            self.log.info("second opinion (%s): %d words, coverage %.1f%%", second, len(alt),
                          health.coverage(alt, speech) * 100)

    # ------------------------------------------------------------------ helpers
    def model(self, name: str):
        if name not in self.models:
            from faster_whisper import WhisperModel
            # Keep only one model in memory: medium + large-v3 together exceed a ~8 GB WSL laptop
            # (the 2026-11-29 run was OOM-killed). Reloading costs time, not accuracy.
            if self.models:
                import gc
                self.log.info("unloading whisper %s to free memory", ", ".join(self.models))
                self.models.clear()
                gc.collect()
                # glibc keeps freed model memory in its heap; without trimming, each swap left
                # ~1-2 GB behind and the third load was OOM-killed. Measured: back to ~80 MB.
                try:
                    import ctypes
                    ctypes.CDLL("libc.so.6").malloc_trim(0)
                except (OSError, AttributeError):
                    pass   # not glibc (Windows/macOS): nothing to trim
            self.log.info("loading whisper '%s' (%s, %s); first use downloads it", name, self.t["device"],
                          self.t["compute_type"])
            self.models[name] = WhisperModel(name, device=self.t["device"], compute_type=self.t["compute_type"],
                                             cpu_threads=int(self.t.get("cpu_threads", 6)))
        return self.models[name]

    def pass_(self, name: str, pcm, offset: float = 0.0, *, short: bool = False):
        segments, info = self.model(name).transcribe(
            pcm, language=self.lang, word_timestamps=True, vad_filter=not short,
            vad_parameters={"min_silence_duration_ms": 300}, condition_on_previous_text=False,
            no_speech_threshold=0.6, log_prob_threshold=-1.0, compression_ratio_threshold=2.4, beam_size=5,
            initial_prompt=self.prompt)
        words = []
        for seg in segments:
            if seg.no_speech_prob > 0.8 and seg.avg_logprob < -1.0:
                continue   # hallucination on silence
            for w in seg.words or []:
                if w.word.strip():
                    words.append({"w": w.word.strip(), "start": round(w.start + offset, 3),
                                  "end": round(w.end + offset, 3), "p": round(w.probability, 3)})
            if not short:
                self.log.info("  %s  %s", human_s(seg.end + offset), seg.text.strip()[:80])
        return words, info

    def repair(self, words, pcm, speech, insp, order):
        repairs = []
        for region in health.broken_regions(words, speech, insp["duration"]):
            pieces = health.chunks(region[0], region[1], insp["silences"])
            log = {"region": list(region), "ok": False, "model": None, "before": sum(
                1 for w in words if w["start"] < region[1] and w["end"] > region[0])}
            for name in order:
                new = []
                for a, b in pieces:
                    got, _ = self.pass_(name, pcm[int(a * self.SR):int(b * self.SR)], offset=a, short=True)
                    new += [w for w in got if a - 0.05 <= w["start"] < b]
                local = [x for x in speech if x[1] > region[0] and x[0] < region[1]]
                local = [(max(a, region[0]), min(b, region[1])) for a, b in local]
                if new and health.coverage(new, local) >= 0.9 and not any(health.bad_word(w, 1.5) for w in new):
                    words = health.splice(words, region, new)
                    log.update(ok=True, model=name, after=len(new))
                    break
            self.log.info("repair %s-%s: %s", human_s(region[0]), human_s(region[1]),
                          f"fixed with {log['model']} ({log['before']} -> {log.get('after')} words)" if log["ok"]
                          else "could not repair (kept original)")
            repairs.append(log)
        return words, repairs


def vocab_prompt(vocab: list[str]) -> str | None:
    """Priming text so whisper spells the creator's tech words correctly."""
    return ("Remote tech jobs ke baare mein video. " + ", ".join(vocab) + ".") if vocab else None


def save_transcript(ctx: Ctx, words: list[dict], **meta) -> None:
    low = float(ctx.cfg.get("transcribe.low_confidence", 0.55))
    # cleaned words carry an explicit "review" flag; raw words fall back to whisper confidence
    uncertain = [i for i, w in enumerate(words) if w.get("review", w.get("p", 1) < low)]
    sents = timeline.sentences(words)
    ctx.save("transcript.json", {**meta, "words": words, "uncertain": uncertain})
    lines = [f"[s{s.idx} {human_s(s.start)}] " + " ".join(
        (f"[?{w['w']}?]" if (s.first + k) in uncertain else w["w"]) for k, w in enumerate(words[s.first:s.last + 1]))
        for s in sents]
    ctx.p("transcript.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    share = len(uncertain) / max(len(words), 1)
    if share > 0.15:
        ctx.warn(f"Low transcription confidence on {share:.0%} of words (marked [?word?] in transcript.txt). "
                 "Fix them in transcript.json before captions are burned.")


class EditPlan(Stage):
    name = "edit_plan"
    outputs = ("edl.json",)
    config_keys = ("edit",)
    reads = ("transcript.json",)

    def run(self, ctx: Ctx) -> None:
        e = ctx.cfg.section("edit")
        words = ctx.json("transcript.json")["words"]
        insp = ctx.json("inspect.json")
        drop = timeline.filler_indices(words, e.get("fillers", []))
        segs = timeline.keep_segments(words, insp["duration"], cut_pause_min=e["cut_pause_min"],
                                      keep_pause=e["keep_pause"], drop=drop)
        segs = timeline.cut_silences(segs, insp["silences"], cut_min=e["cut_pause_min"], keep=e["keep_pause"])
        out = timeline.edited_duration(segs)
        ctx.save("edl.json", {"segments": segs, "dropped_words": sorted(drop), "fade": e["fade"],
                              "source_duration": insp["duration"], "edited_duration": out})
        self.log.info("EDL: %d segments, %s -> %s (%d fillers removed)", len(segs), human_s(insp["duration"]),
                      human_s(out), len(drop))
