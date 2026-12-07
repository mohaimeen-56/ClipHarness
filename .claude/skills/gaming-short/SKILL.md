---
name: gaming-short
description: Make, refine and publish a high-retention gaming YouTube Short with the ClipHarness pipeline, following the user's Universal Gaming Short Master Prompt (docs/MASTER_PROMPT.md). Use when the user asks for a gaming Short/clip/highlight from a link, file, or "find one yourself", asks to review or improve a rendered Short, or asks to upload the best clip.
---

# Gaming Short (Master Prompt + ClipHarness)

The user's full brief is `docs/MASTER_PROMPT.md`. Follow its workflow order:
Capability Check, then sections 0, 1, 2, 3-6, 10 (refinement loop), 7, 8, 9, then the Final Deliverables.
ClipHarness (this repo) does the measuring, editing, QC and upload. You add the judgment: watching frames, critiquing, re-cutting.

## Rules that override everything
- Footage must be the user's own, used with permission, or Creative Commons (reuse allowed) with credit.
  Never download or re-upload other creators' videos that are not CC, even if asked: say why and offer CC discovery.
- Publishing is public (`publish.public_approved: true` in config.yaml, the user's standing choice).
  Never click past YouTube's "still checking / publish anyway" warning; the uploader waits for checks.
- Never invent moments, timestamps, dialogue, kills or events. Hooks and titles must match what the frames show.
- Never claim an upload is live until `yt-dlp` sees it as `availability: public`.

## 1. Capability check (2-4 lines)
You can: analyze picture (frames via ffmpeg, then Read the PNGs) and audio (loudness, Whisper transcript);
edit and render (ClipHarness/FFmpeg); upload (YouTube Studio via Brave, `python -m clipharness upload`).
You cannot listen to audio directly: rely on transcripts, loudness and QC.

## 2. Get candidates
- Link or file from the user:
  `python -m clipharness process "<url-or-path>" --game "<Game>" --rights own|permission|cc-by --genre-tag <Tag>`
  (`cc-by` requires the video to be Creative Commons; the harness checks.)
- "Find one yourself": `python -m clipharness discover` lists verified CC gameplay; pick one, then `process` it with `--rights cc-by`.
- Channel focus (2026-11-23): **GTA 6 only**, English commentary, 30 s+ Shorts. Streams of 30+ min use long-stream mode
  (whole-stream audio + chat replay, only the best ~60 s sections downloaded, 5-10 Shorts per stream).
- Identify the game from every signal (title, tags, HUD in frames). State it with confidence and evidence.

The run writes `output/<folder>/short.mp4`, `report.md` (moment log, rejected moments, scores, strategy) and `meta.json`.
It already applies: loudness/scene peaks, Whisper keywords, local vision review (gemma3:4b via Ollama) that rejects
menus/outros, cold-open tease, hero slow-mo + punch-in, montage for 2-3 strong moments, 9:16 blur-fill, grade,
safe-zone captions, -14 LUFS, and QC (spec, black, freeze, dead air, loudness).

## 3. Watch it (Master Prompt 1A/1F and 10)
Extract frames and look at them; never judge from the report alone:
```
ffmpeg -v error -i output/<folder>/short.mp4 -vf "fps=2,scale=270:-1,tile=6x4" -frames:v 1 output/<folder>/contact.png
```
Read `contact.png`. Also look at the first frame alone (one-second test).
For the source, sample around a peak: `ffmpeg -v error -ss <t-6> -t 12 -i <src> -vf "fps=1,scale=320:-1,tile=4x3" -frames:v 1 peak.png`.

## 4. Refinement loop (mandatory, up to 3 cycles)
Act as a harsh critic. List the five weakest points (hook, pacing dips, clarity on a phone, audio/QC, text, ending/loop).
Fix them by writing an EDL (edit decision list) and rendering it:
```json
{"source": "<same url or path>", "game": "PUBG", "rights": "cc-by", "genre_tag": "BattleRoyale",
 "segments": [{"start": 99.4, "end": 100.9},
              {"start": 91.0, "end": 99.4},
              {"start": 99.4, "end": 100.6, "speed": 0.5, "zoom": 1.15},
              {"start": 100.6, "end": 104.0}],
 "peak": 100.0, "hook": "2-5 true words", "title": "specific, under 70 chars", "summary": "what visibly happens"}
```
`python -m clipharness edl work/edit.json` renders and QCs it into status `review` (prints the clip id). The scheduler never posts `review` clips, so watch the render first.
EDL limits: speed 0.5-1.0, zoom 1.0-1.5, total 30-60 s (qc.min_duration 30).
Slow segments need a music track: the game audio is muted under them and the music swells; never keep slowed game audio. Cut in late, out soon after the payoff, end on a peak.
Re-check with frames after each render. Stop when the sound-off, one-second, dead-air, loop and safety tests pass.

## 5. Publish (Master Prompt 9)
- `python -m clipharness upload <clip_id>`: waits for YouTube's checks, then publishes. It respects the daily cap.
- Verify: `python -c "from yt_dlp import YoutubeDL as Y; i=Y({'quiet':1}).extract_info('<url>', download=False); print(i['availability'], i['title'])"`
  (set `PYTHONIOENCODING=utf-8` on Windows).
- If the user signs out or uploads say "not signed in": `python -m clipharness login youtube`, user signs in, closes the window.

## 6. Report (Final Deliverables, brief)
Game + confidence + evidence; duration; moments used with in/out timecodes and scores; title (+2 backups),
description, hashtags, tags; made-for-kids answer and why; upload status + link (only if public);
retention plan, pinned comment, 3 follow-up ideas, post-publish checklist (1 h / 24 h / 7 d);
limitations and rights/licensing flags (licensed in-game music and usernames are not auto-detected: say so).
Most of this is already in `report.md`: read it and pass on what matters.

## Automation
The Windows task `ClipHarness` runs `python -m clipharness tick` every 30 min (harvest every 6 h, post every 4 h,
max 4/day). `python -m clipharness status` shows the queue; logs are in `logs/clipharness.log`.
