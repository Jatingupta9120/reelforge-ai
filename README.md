# ReelForge AI

**An AI pipeline that turns one long talking-head video into a week of Shorts, Reels and posts.**
Record once. It transcribes, cleans, cuts, picks the best moments, renders captioned vertical clips, writes
platform-specific copy, plans a posting calendar and uploads YouTube drafts. You approve twice; nothing goes
public without your click.

Runs locally. Built for Hinglish (Hindi + English) creators, works for English too.

**Who it is for:** solo creators, educators and small teams who record talking-head videos and want daily
short-form content without hiring an editor. Bring your own channel name, colours, photo and posting times;
nothing in the code is tied to one creator.

```mermaid
flowchart LR
    V[Raw video] --> A[1 Inspect] --> B[2 Transcribe<br/>Whisper x2 + self-repair] --> C[3 Clean<br/>LLM, grounded]
    C --> D[4 Edit plan<br/>cut pauses and fillers] --> E[5 Render 16:9<br/>ffmpeg, -14 LUFS] --> F[6 Vertical frame]
    F --> G[7 Find clips<br/>LLM + hook variants] --> H{{8 You review clips}}
    H --> I[9 Shorts + captions] --> J[10 Covers] --> K[11 Copy per platform<br/>LLM, policy-checked]
    K --> L{{12 You review copy}} --> M[13 Calendar] --> N[14 Package] --> O[15 Report]
    N --> P[posting/platform/date/]
    N --> Q[publish: YouTube private draft]
```


## Demo: a real run

A 3-minute Hinglish talking-head recording (1080x608, recorded too loud) went in. Out came a cleaned long video,
3 captioned Shorts (plus shorter A/B versions), covers, a thumbnail and post text for six platforms, scheduled over
four days.

![Original frame on the left, finished Short on the right](docs/demo/before_after.jpg)

*Left: the raw recording. Right: the finished 9:16 Short, with brand frame, zoom and word-by-word captions.*

![Generated YouTube thumbnail](docs/demo/thumbnail.jpg)

| Measured on one run | |
|---|---|
| Input | 3:04 talking-head video |
| Output | 1 long video, 3 Shorts/Reels (+2 short versions), 4 covers, 1 thumbnail, copy for 6 platforms, 4-day calendar |
| Machine time | ~53 min on a laptop (Ryzen 7 5800HS, 7.6 GB RAM in WSL, no GPU): transcription ~41 min, editing and render ~10 min |
| Human time | ~5 min across two reviews |

## What makes it interesting

- **Two-model transcription with self-repair.** faster-whisper `medium` transcribes, then low-coverage regions
  are detected against the speech map and re-transcribed with `large-v3`; a second full pass settles unclear words.
  Models are loaded one at a time so it runs in ~8 GB of RAM.
- **Grounded LLM steps.** Transcript cleanup, clip selection and copywriting return JSON validated against a
  schema. Every caption must cite transcript sentences; numbers that are not in those sentences are rejected.
  Engagement bait, hashtag spam and near-duplicate copy across platforms are rejected too.
- **Backend fallback.** LLM calls go to Claude Code (`claude -p`), then Ollama, then rule-based logic, with
  retries, caching and usage logging.
- **Learns from your reviews.** Corrected words, chosen hooks, dropped clips and rewritten captions are logged and
  fed into the next video's prompts.
- **Measured, not guessed.** A golden-set evaluator reports WER (spelling-insensitive for Roman Hinglish) and clip
  precision/recall, logged per model and prompt version.
- **Incremental pipeline.** Each of the 15 stages fingerprints its inputs, settings and code; a re-run skips
  what has not changed and resumes after a crash.
- **Plugin platforms.** One file per platform (YouTube, Instagram, Facebook, Threads, X and LinkedIn included). A
  policy engine enforces daily caps and gaps so accounts are not flagged.
- **Resolution-aware rendering.** 4K input gives a 4K master and full-screen 9:16 Shorts; small input keeps a
  sharp window on a blurred background and is never upscaled.

## What you get per video

| Output | Details |
|---|---|
| Long video | 16:9 master: pauses and fillers cut, de-clipped, de-noised, loudness-normalised |
| 5 to 8 Shorts/Reels | Two lengths each (A/B), word-by-word highlighted captions, gentle zooms, brand frame |
| Covers + thumbnail | From your photo and brand colours |
| Copy | Title, description, tags, captions, hashtags and pinned comment for each platform |
| Calendar | One Short a day, long video on your chosen day, inside the posting limits |
| Upload folders | `posting/youtube_long/<date>/`, `youtube_shorts/`, `instagram_reels/`, `facebook/` |

## Quick start

Needs Python 3.12, ffmpeg, and [Claude Code](https://claude.com/claude-code) signed in (or Ollama, or neither:
the rule-based fallback still works, with weaker copy). Linux, macOS, WSL, or Git Bash on Windows.

```bash
git clone https://github.com/Jatingupta9120/reelforge-ai && cd reelforge-ai
python3 -m venv .venv && source .venv/bin/activate     # Git Bash on Windows: source .venv/Scripts/activate
pip install -r requirements.txt                         # whisper models download on first use (~1.5 GB + ~3 GB)
python setup.py                                         # checks tools, asks about you and your brand, writes config.yaml
./run.sh inbox/my_video.mp4                             # process; stops twice for your approval
```

Continue a video that is waiting for you: `./run.sh review out/my_video`. Optional browser review page:
`pip install streamlit`.

Useful flags: `--dry-run` (list stages), `--from-stage N` (re-run from a stage), `--daily` (never wait at the
review gates; used by the nightly job), `--watch` (process anything new in `inbox/`).

## Configuration

`config.example.yaml` holds every default with comments; your own `config.yaml` overrides only what you change
(it is git-ignored). Set your channel name, niche, language, links, brand colours, font, posting times and
editing taste there. Put a sharp photo of yourself at `assets/me.jpg` for covers.

Secrets never go in config: they live in `.env` (git-ignored). Tokens obtained at runtime go to `.secrets/`.

```bash
python run.py env                 # which platforms are on and which keys are missing
python run.py auth youtube        # one-time Google sign-in (stores a refresh token locally)
python run.py publish --dry-run   # what would be uploaded, and how
```

## Publishing modes

| `publishing.mode` | YouTube | Facebook | Instagram, Threads, X, LinkedIn |
|---|---|---|---|
| `manual` (default) | you upload from the folder | you upload | you post |
| `draft` | uploaded **private**, you publish | uploaded as draft | manual (their APIs can only post instantly) |
| `scheduled` | private + publish time, editable in Studio | scheduled | manual |

`allow_instant` is off and should stay off. Note that Google keeps videos uploaded by an unaudited Cloud project
private until it passes the YouTube API audit, which fits draft mode.

## Nightly run

```bash
./scripts/register_task.sh          # Windows Task Scheduler, at schedule.daily_job_time
```

It processes new videos up to the review gates overnight; you review in the morning.

## Add a platform

Create `autopilot/platforms/<name>.py` with a `Platform` (fields, caption) and optionally a `Publisher`
(`required_env`, supported modes, `publish()`), decorate it with `@register`, add it to `platforms.enabled`, run
`python run.py env --template` and put its keys in `.env`. Copy generation, policy checks, review, calendar,
packaging and publishing pick it up from the registry.

## Learning and evaluation

```bash
python run.py learn                 # what it has learned from your reviews
python run.py eval add out/my_video # turn a reviewed video into a golden reference (proofread it)
python run.py eval                  # WER per model and run, clip precision/recall, review metrics
python run.py report analytics.csv  # weekly report from a YouTube Studio export
```

## Project layout

```
autopilot/
  stages/       the 15 pipeline stages (analyse, clean, clips, render, captions, covers, copywriter, review, schedule)
  brain/        LLM backends: claude_cli -> ollama -> rules
  platforms/    one file per platform + registry
  policy.py     posting caps, gaps, banned patterns
  publish.py    uploads due posts in the configured mode
prompts/        versioned prompts (highest version wins)
examples/       style references for hooks and captions
tests/          pytest suite
```

## Troubleshooting

| Problem | Fix |
|---|---|
| Process killed while loading `large-v3` | Out of memory: close other apps or give WSL more RAM (`.wslconfig`), or set `transcribe.second_opinion: ""` |
| Slow transcription or render | Raise `transcribe.cpu_threads` and `render.threads` to your core count; keep the laptop plugged in |
| `ffmpeg not found` | Install ffmpeg (Windows: `winget install Gyan.FFmpeg`) and reopen the shell |
| Wrong words in captions | Fix them in the review, then `./run.sh <video> --from-stage 9` |
| Claude unavailable or limit reached | It falls back automatically; re-run later with `--from-stage 3` for AI copy |
| Soft-looking output | Record 1080p or 4K, phone sideways; never send the file through WhatsApp |

Run the tests with `python -m pytest -q`.

## Status

Early and opinionated: built for one creator's workflow and published as it grows. Expect rough edges, and
open an issue if something breaks.

## Engineering highlights

For reviewers and hiring managers, the decisions worth a look:

| Problem | Approach | Where |
|---|---|---|
| Whisper drops or garbles noisy, code-switched speech | Detect low-coverage regions against a silence map, re-transcribe only those chunks with a stronger model, splice the result back | `autopilot/stages/analyse.py`, `autopilot/health.py` |
| LLMs invent facts in captions | JSON schema validation plus a grounding check: copy must cite transcript sentences, unseen numbers are rejected | `autopilot/grounding.py`, `autopilot/schema.py` |
| One LLM provider is a single point of failure | Strategy-pattern backends with retries, caching and usage logs: Claude Code, Ollama, rules | `autopilot/brain/` |
| Re-running a 1-hour job after a small change | Each stage hashes its inputs, settings and own source; unchanged stages are skipped | `autopilot/stages/base.py` |
| An 8 GB machine running two speech models | One model in memory at a time, explicit unload and garbage collection between passes | `autopilot/stages/analyse.py` |
| Getting accounts flagged by automation | Policy engine: daily caps, minimum gaps, banned engagement-bait patterns, drafts only | `autopilot/policy.py` |
| Knowing whether a change helped | Golden-set evals: WER and clip precision/recall, logged per model and prompt version | `autopilot/evals.py` |

Stack: Python, faster-whisper (CTranslate2), ffmpeg filter graphs, Pillow, YouTube Data API v3 with OAuth
loopback flow, Claude Code headless, Ollama, pytest.

## About the author

I'm **Jatin Gupta**, a software engineer building AI products: LLM pipelines, agents and automation that ship.
I built this to run my own channel, [Codes with Jatin](https://www.youtube.com/@CodesWithJatin), where I help
developers land remote tech jobs.

**Open to:** full-stack, backend, AI engineer, forward-deployed and founding-engineer roles, on-site in India or
remote worldwide, as full-time, part-time or freelance (LLM apps, AI agents, content and workflow automation). If
you are a founder with a problem like this one, reach out.

- Email: [jatin.gupta.engineer@gmail.com](mailto:jatin.gupta.engineer@gmail.com)
- LinkedIn: [jatin-gupta9120](https://www.linkedin.com/in/jatin-gupta9120/)
- GitHub: [@Jatingupta9120](https://github.com/Jatingupta9120)
- X: [@jatingupta9905](https://x.com/jatingupta9905)

If this project helped you, a star helps others find it.

## Credits

Designed and developed by Jatin Gupta with Claude Code. Uses faster-whisper, ffmpeg, Pillow and the Poppins font
(SIL Open Font License).

## License

MIT, see [LICENSE](LICENSE).
