# Format-driven Shorts

Since 2026-11-26 the harness no longer clips "whatever is loudest". Every Short belongs to one
named, repeatable **format** (a series), and every Short in a format follows the same pattern:
the same kind of source, the same on-screen hook, the same title shape, a numbered series name.

Code: `clipharness/formats.py` (the formats, label cleaning, titles, hooks) and
`clipharness/formatrun.py` (search -> items -> windows -> vision gate -> render).
Config: the `formats:` section of `config.yaml`.

## Why these formats

Research on 2026-11-26, one week after GTA 6 launched:

- **Scraped YouTube** (yt-dlp, view-sorted, under 4 minutes, 12 GTA queries, 130 unique videos).
  Median views by title pattern: "What happens if…" about 433k, secrets / easter eggs about 242k,
  "vs / evolution" about 118k, all videos about 56k, police / chase about 33k, generic "mission"
  titles about 14k. Mission **guides** with a concrete objective still did well
  ("How To Fix Mandy's Sink | Pipework Mission", about 1.5M).
- **Creator write-ups** ([vidIQ GTA 6 guide](https://vidiq.com/blog/post/gta-6-youtube-channel/),
  [Eklipse GTA YouTubers](https://blog.eklipse.gg/creator/gta-youtubers.html),
  [Streams Charts launch data](https://streamscharts.com/news/gta-6s-most-viewed-youtube-streams)):
  the channels that grow repeat a fixed pattern (a rule-based challenge, an experiment series,
  "one hidden detail per Short", numbered discoveries). A Short must make sense on its own, and
  a question hook needs a real payoff.
- **What Creative Commons GTA 6 footage looks like.** Most CC uploads are structured guide videos
  with **chapters** that name each item ("The broken glider", "Bravado Banshee"), or short videos
  whose **title is the question** ("What Happens If You Go On The Cruise Ship"). Those labels are
  the uploader's own words, so titles and hooks built from them stay true to the footage.

## The formats

| key | Series | Source must look like | One item is | Short shows | Title | On-screen hook (3 s) |
|---|---|---|---|---|---|---|
| `what_if` | GTA 6: What Happens If | title or chapter asks "what happens if/when", "what if", "can you" | a question chapter, or the whole video when it is 5 min or shorter | the end of the experiment (the outcome), with slow motion on the payoff | `GTA 6: What Happens If You …?` | the question |
| `secret` | GTA 6 Secrets | title says easter egg, secret, hidden, mystery, details | one chapter | the end of the chapter (the reveal) | `GTA 6 Secret: <item>` | `Secret: <item>` |
| `location` | GTA 6 Locations | title says location(s), where to find, spawn, wish list | one chapter (a car, weapon, place) | the end of the chapter (arriving at it) | `GTA 6: <item> Location` | `Where to find: <item>` |
| `how_to` | GTA 6 Guides | title says how to, guide, tips, tutorial | one chapter (one step / task) | the middle of the chapter | `How To <task> in GTA 6` or `GTA 6 Guide: <item>` | `How to: <item>` |
| `mission` | GTA 6 Missions | title says mission, heist, walkthrough | a mission chapter, or a whole walkthrough up to 40 min | the mission's ending; a vision-read "MISSION PASSED" banner ranks it higher | `GTA 6 Mission: <name> (Ending)` | `Mission: <name>` |

Narrated formats (`secret`, `location`, `how_to`) keep the guide's voice clear: no slow motion
(it would mute the voice) and music at `formats.narrated_bgm_db`.

## Guide voice-over (no music)

Since 2026-11-27 music is off (`render.bgm_dir: null`) and every format Short carries a spoken guide line,
made locally with [Piper](https://github.com/OHF-Voice/piper1-gpl) (voice `assets/voices/en_US-ryan-high.onnx`;
Windows speech is the fallback). Code: `clipharness/voice.py`.

| Format | Intro (spoken over the first seconds) |
|---|---|
| what_if | "What happens if you go to the Vercetti Estate early in GTA 6? Let's find out." |
| secret | "In GTA 6, there's a secret most players never find: the broken glider." |
| location | "In GTA 6, if you want to find the Bravado Banshee, here's exactly where to go." |
| how_to | "In GTA 6, if you want to register and keep stolen cars, here's how." |
| mission | "In GTA 6, here's how the Just a Scratch mission ends." |

The outro says "Follow for more GTA 6 <series>." The game audio dips about 15 dB under the voice, the
on-screen hook stays up for as long as the intro is spoken, and the outro is captioned. Slow motion is off
without music (slowed game audio would be muted with nothing under it). Settings: `formats.voice`,
`voice_outro`, `voice_model`, `voice_speed`.

## How one harvest runs

1. Take the format after the last one used (`formats.rotation`, remembered in the state DB).
2. Search YouTube's Creative Commons filter with that format's queries; open only videos whose
   title announces the format; re-check the license, language, resolution and game as before.
3. Turn chapters (or a short video's title) into items. Intro/outro/summary chapters are skipped;
   an item already made into a Short (from any video) is skipped.
4. Cut each item to a 30-50 s window where the format's payoff sits. Items too short are skipped.
5. Transcribe (captions), then the vision model looks at each window. It must be gameplay, the
   right game, no end card, strong enough for the format (`min_action`), and must not say the
   frames are unrelated to the item's label. Anything else is rejected; there is no fallback.
6. Render up to `formats.clips_per_video` Shorts with the format's hook, title and
   `<Series> #<n>` line. `meta.json` and `report.md` record the format, the item label and
   where the label came from.
7. If a format finds no new source, the next format is tried in the same harvest.

## Tuning

- Change the order or drop formats: `formats.rotation`.
- Turn it off (back to loudest-moment clips): `formats.enabled: false`.
- Format rules (cues, windows, `min_action`): the `FORMATS` table in `clipharness/formats.py`.
