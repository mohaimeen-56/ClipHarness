# ClipHarness

Free, local, open-source auto-clipper for **your own** gaming footage. It watches your
YouTube / Twitch / Kick VODs (or a folder of recordings), finds the best moments, edits
them into 9:16 Shorts, checks them, and uploads on a schedule to YouTube (and optionally
Facebook Reels).

No paid APIs, no paid MCPs. Everything runs on your PC: FFmpeg, yt-dlp, Whisper,
optional Ollama, and the free YouTube Data API / Meta Graph API with your own credentials.

```
sources (YouTube / Twitch / Kick / folder)
  -> yt-dlp download
  -> loudness curve + scene cuts + Whisper transcript (+ optional local LLM)
  -> weighted 0-10 score per moment (Master Prompt criteria), quality bar
  -> FFmpeg edit: cold-open tease, 9:16 blur-fill or crop, grade/LUT, captions,
     hook text, ducked licensed music, -14 LUFS
  -> automatic QC (spec, black frames, freezes, dead air, loudness) + loudness auto-fix
  -> report.md + meta.json + captions.srt per Short
  -> SQLite queue -> upload every N hours, within daily caps and API quota
```

## Install (Windows)

1. Python 3.10+ and FFmpeg (full build, e.g. gyan.dev) on PATH.
2. In this folder:

```powershell
python -m pip install -r requirements.txt
```

```powershell
python -m clipharness init
```

3. Edit `config.yaml`: your `sources` (with `game` and `rights`), `publish.made_for_kids`.
4. Check everything:

```powershell
python -m clipharness doctor
```

Optional, better moment picking and hook text: install [Ollama](https://ollama.com), then
`ollama pull qwen2.5:7b`. Without it, heuristic scores are used and no hook text is added.

## Try it on one video (no upload)

```powershell
python -m clipharness process "D:\Recordings\match.mp4" --game "Valorant" --rights own
```

Each Short lands in `output/<date>_<source>_<time>/` with `short.mp4`, `report.md`
(moment log, rejected moments, treatment, QC, metadata, cover-frame time),
`meta.json` and `captions.srt`.

## YouTube setup (free, one time)

1. [Google Cloud Console](https://console.cloud.google.com/) -> new project -> enable **YouTube Data API v3**.
2. OAuth consent screen -> External -> add your Google account as a **test user**.
3. Credentials -> Create OAuth client ID -> **Desktop app** -> download JSON to `secrets/client_secret.json`.
4. Authorize once (opens your browser):

```powershell
python -m clipharness auth youtube
```

Limits you should know:

- New projects get **10,000 quota units/day**; an upload costs about 1,600, so about **6 uploads/day**.
  `max_posts_per_day` and the quota tracker keep you under it.
- Projects that have not passed Google's (free) API audit get uploads **locked to private**.
  Apply for the audit if you want automated public posting.
- Test-mode OAuth tokens can expire after 7 days; publish the consent screen (or re-run `auth`) if uploads start failing.

## Facebook Reels (optional)

Set `publish.facebook.enabled: true` and `page_id`, and put a **Page access token** with
`pages_manage_posts` / `pages_read_engagement` in the `FB_PAGE_TOKEN` environment variable.
Without `public_approved`, Reels are uploaded as drafts.

## Format-driven Shorts (series)

With `formats.enabled: true` every Short follows one named pattern instead of "the loudest moment":
*What Happens If…?*, *Secrets*, *Locations*, *How To* guides and *Mission endings*. Each harvest takes the
next format, finds a Creative Commons video built around it, and makes one Short per labelled item
(chapter or video title), with the format's on-screen hook, title pattern and numbered series name.
No matching item means no Short. Details and the research behind the formats: [docs/FORMATS.md](docs/FORMATS.md).

## Run it automatically

Either keep a window open:

```powershell
python -m clipharness daemon --minutes 30
```

Or register a Windows scheduled task (runs `tick` every 30 min, never two at once):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1
```

Each `tick` harvests new videos every `harvest_interval_hours` and uploads the next
QC-passed Short when `post_interval_hours` has passed and the daily cap allows.
`python -m clipharness status` shows the queue.

## Review vs. public

`publish.public_approved: false` (default) uploads to YouTube as **private** (or unlisted)
and to Facebook as **draft**, so you can review in YouTube Studio. Set it to `true` only
when you trust the output: that is the "PUBLIC APPROVED" switch.

## Music and LUTs

Put only tracks you are licensed to use in `assets/bgm/`. Add `<track>.txt` next to a track
with its attribution line; it is appended to the description. Same rules for `.cube` LUTs
in `assets/luts/` (set `render.lut`).

## What is automated vs. not (Master Prompt mapping)

| Master Prompt step | Here |
|---|---|
| Moment mining: audio energy, scene cuts, transcript, convergence | Yes (loudness peaks + scdet + Whisper keywords + optional LLM) |
| Weighted 0-10 scoring, quality bar, dedupe | Yes (`clip.min_score`, `min_gap_seconds`) |
| Cold-open tease, cut late / out soon | Yes |
| 9:16 blur fill (HUD safe) or crop, no black bars | Yes |
| Grade / LUT, sharpen | Yes |
| Captions in safe zones, .srt, hook text | Yes (hook text only from the LLM, grounded in transcript) |
| Ducked music, -14 LUFS, true peak, anti-pop fades | Yes |
| QC: spec, black, freeze, dead air, loudness; auto re-render | Yes |
| Title / description / hashtags / tags within limits | Yes, only from config + transcript (no invented facts) |
| Game identification | **No**: you set `game` per source (never guessed) |
| Licensed in-game music / toxic chat / usernames detection | **No**: check by hand (listed in each report) |
| Slow-mo (motion-interpolated, game audio muted, music swells; drop aligned to the slow beat) | Yes, needs a track in `assets/bgm` |
| Long streams (hours): whole-stream audio + chat replay peaks, only best sections downloaded, 5-10 Shorts | Yes (`long_stream`) |
| Speed ramps, tracked crop | Not yet |
| Shorts cover frame, pinned comment, analytics | Suggested in report; set by hand (the API can't set Shorts covers) |

## Dashboard

A local, read-only web page that shows what the harness is doing: idle or working, next harvest and
next post, posts today, the queue, the scheduler and vision-model status, every Short with a playable
preview, its YouTube link, QC result and full report, upload failure screenshots and the live log.

```powershell
python -m clipharness dashboard
```

It opens `http://127.0.0.1:8765` (only reachable from this PC). Or double-click `scripts\dashboard.cmd`.

To have it always running (hidden, started at every Windows logon), register it once:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_dashboard.ps1
```

Then just bookmark `http://127.0.0.1:8765`. Remove with
`Unregister-ScheduledTask -TaskName ClipHarnessDashboard -Confirm:$false`.

## Master Prompt mode (vision review, slow-mo, montage, Claude refinement)

Your brief lives in `docs/MASTER_PROMPT.md`. The automatic pipeline follows it as far as local tools allow:

- **Vision review** (Ollama + `gemma3:4b`, free, local): the top `llm.review_top` candidates are shown to a vision
  model as a 2x2 frame sheet. It describes what happens, rates the action 0-10, reads on-screen text, and suggests a
  hook and title. Menus, end cards and "like/subscribe" overlays (checked in code from the text it reads) and footage
  that is not the game are rejected. With the model running, only reviewed moments can be used.
- **Hero slow motion**: the peak plays at 0.5x with a 1.15x punch-in (`clip.hero_*`).
- **Montage** (`clip.structure: auto`): 2-3 qualifying moments become one Short, weakest to strongest, opened by a
  1.5 s tease of the best one.
- **Report** (`report.md`): moment log, rejected moments and why, treatment, QC, title + 2 backups, pinned comment,
  follow-up ideas, retention plan and a 1 h / 24 h / 7 d checklist.

Claude Code adds the "demanding refiner" on top (skill: `.claude/skills/gaming-short`). Ask Claude in this folder
for a Short and it watches the frames, critiques, re-cuts with an edit decision list and publishes:

```powershell
python -m clipharness edl work\edit.json
```

```powershell
python -m clipharness upload 7
```

Install the vision model once (about 3.4 GB):

```powershell
winget install --id Ollama.Ollama -e
```

```powershell
ollama pull gemma3:4b
```

## Rules

- Use only footage you own or have written permission to use (`rights: own | permission`).
- YouTube's "inauthentic content" and Meta's "unoriginal content" policies penalise
  mass-produced, barely edited reposts. Keep edits meaningful and review before going public.

## Tests

```powershell
python -m pytest -q
```
