---
name: channel-growth
description: Audit the user's YouTube channel (MUpunk, @mupunk, GTA 6 Shorts) against competitors and turn the numbers into pipeline changes. Use when the user asks how the channel is doing, why views are low, what to change, to compare with other GTA 6 Shorts channels, or to review titles, thumbnails, voice, captions, cuts or quality.
---

# Channel growth loop

Free tools only (yt-dlp, FFmpeg, ClipHarness). No API keys, never the user's browser cookies.

## 1. Measure (public data)
```
python scripts/channel_audit.py --channel @mupunk --out docs/AUDIT_LATEST.md
```
Read `docs/AUDIT_LATEST.md`: median views by ClipHarness format and by title pattern, top and bottom 8.
Act only on groups with 5+ Shorts. Public counts are rounded and lag; ask the user for Studio numbers
("Viewed vs swiped away", average % viewed, traffic source) for the top 3 and bottom 3 before big changes.

## 2. Compare with competitors
Find current GTA 6 Shorts that work (filter: under 4 minutes):
```
python -m yt_dlp --flat-playlist --playlist-items 1-40 --print "%(view_count)s|%(channel)s|%(duration)s|%(id)s|%(title)s" "https://www.youtube.com/results?search_query=gta+6+secrets&sp=EgIYAQ%253D%253D"
```
Download 2-4 winners video-only to the scratchpad (`--js-runtimes node -f 135/134`), make a strip
(`ffmpeg -i x.mp4 -vf "fps=6/<dur>,scale=200:-1,tile=6x1" -frames:v 1 strip.png`) and Read it next to a strip of
one of ours. Compare: how much of the screen is gameplay, text on screen, first frame, captions, length, cut rate.
Never re-upload competitor footage: analysis only, files stay in the scratchpad.

## 3. Watch our own renders
For each new `output/<folder>/short.mp4`: contact sheet `fps=1/2.5,scale=180:-1,tile=8x2`, Read it, and check:
- the footage shows what the title promises (2026-12-07: a "Boeing 747" Short showed a swamp)
- voice line in `report.md` reads naturally (no "number gta6", no "Mission Guide mission")
- no long dark/black stretches, no letterbox bars inside the band
- not a duplicate of a posted Short (same source + same label under another format)
Reject bad queued clips: set `clips.status='rejected'` and record why in `meta_json.rejected_reason`
(back up `state/state.db` first). Titles changed after posting never reach YouTube.

## 4. Change the pipeline, with tests
Titles: `clipharness/formats.py::format_title`. Description and tags: `metadata.py`, `games.py`.
Look: `render.py` (zoom, band position, letterbox), `captions.py` (active-word highlight).
Rotation and lengths: `config.yaml` (`formats.rotation`, `clip.max_seconds`). Write the failing test first, run
`python -m pytest -q`, then render a sample and look at it before calling it done.

## 5. Report
Lead with the numbers, then what changed, then what only the user can do (Studio, branding, own gameplay).
Full baseline: `docs/CHANNEL_AUDIT.md` (2026-12-07).
