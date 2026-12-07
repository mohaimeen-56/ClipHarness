# MUpunk (@mupunk) channel audit, 2026-12-07

Baseline numbers: `docs/AUDIT_LATEST.md` (re-run: `python scripts/channel_audit.py --channel @mupunk --out docs/AUDIT_LATEST.md`).

## 1. Where the channel stands

| Metric | Value |
|---|---|
| Subscribers | 47 |
| Shorts with public views | 57; 17,940 views total |
| Median views per Short | 34 (mean 315: a few hits carry everything) |
| Shorts at 1k+ views | 10 |
| Shorts under 20 views | 23 |
| Long videos | 27 (Far Cry 5, CoD, Watch Dogs 2, GTA V, cinematic edits), mostly 2-80 views |

What already works, by ClipHarness format (public counts):

| Format | Shorts | Median views | Best |
|---|---|---|---|
| what_if ("What happens if...") | 2 | 1,200 | 1,200 |
| mission (ending) | 5 | 237 | 512 |
| location ("where is the X car") | 10 | 125 | 1,200 |
| secret | 6 | 20 | 1,600 |
| how_to | 9 | **14** | 975 |
| old loudness clips | 7 | 11 | 1,000 |

YouTube *tests* most Shorts on a few hundred to ~1,000 people. A Short stops at 1,000 when those viewers
swipe away. The fix is the first 2 seconds and the promise in the title, not upload volume.

## 2. Competitors checked (GTA 6 Shorts, Dec 2026)

| Channel | Example Short (views) | What they do that we did not |
|---|---|---|
| Caspahz | "FREE Bugatti in GTA 6! Most Expensive Car, No Tracker" (1.7M) | Full-screen 9:16 gameplay; own voice; first frame = the value ("IT HAS NO TRACKER" over the car stats); word-by-word captions mid-screen; 43 s |
| YTLukeyy | "This Truck Pulls Out ATMs & Can drive Under Water" (32K) | Full-screen; a cut every ~5 s; shows the map + shop price as proof |
| xGarbett | "Scary Ghost Jumpscare in GTA 6!" (32K) | Title bar stays on screen the whole Short; handle watermark; one shocking payoff |
| Muaxh03 (Helldivers 2) | "Can't believe you can just do this" (919K) | White top bar with a question; gameplay fills ~70 %; 19 s; "tap for full tutorial" at the end |
| CARL JOHNSON | "Did Jason Just Clip Through Lucia?" (43K) | 5-20 s single beat; question title |

Common pattern: **one concrete payoff (free car, hidden thing, "what happens if") + gameplay filling the phone +
a human voice + under 45 s.**

## 3. What was wrong (found by watching the renders and reading the data)

**Critical: these block growth or monetization**
1. **Every Short is someone else's footage.** YouTube's *reused content* rule applies to Creative Commons
   footage too, and the whole channel is judged. Template TTS lines don't make it original. The *inauthentic
   content* rule (mass-produced, template-based uploads, renamed July 2025) targets 4 near-identical Shorts a day.
   Expect a YPP rejection at 1,000 subs as things stand. Real fix: your own GTA 6 gameplay and your own voice (section 5).
2. **IShowSpeed clips** ("Speed Locks In on GTA 6", 8 Shorts) are not Creative Commons. Copyright-strike risk:
   make them Private.
3. **No niche identity.** The name "MUpunk" says nothing. The long videos are Far Cry 5 walkthroughs, CS2, Valorant, PUBG.
   Shorts viewers who tap the channel see no reason to subscribe to "GTA 6 tips".

**Pipeline bugs (fixed in code today)**
4. Gameplay filled only ~1/3 of the phone screen (blur-fill zoom 1.12); the rest was blur.
5. The title text vanished after 3 s. Competitors keep it up the whole Short.
6. The voice read hashtags aloud: "...At The Airport **number gta6 number rockstargames number gaming**".
7. The mission voice said "the Alien UFO **Mission Guide mission** ends".
8. **Duplicates:** the same Toretto-car footage was queued again as a "secret" after it was posted as a
   "location". The Boeing 747 "what if" was queued twice, and the second copy showed a swamp, not the airport.
9. Cinematic black bars inside source cutscenes shrank the band further (UFO mission Short).
10. Titles were labels ("GTA 6 Guide: Cash Stash", "... (Ending)"), not promises.
11. Descriptions opened with the vision model's raw caption ("Car driving on a hill, following a vehicle.").
    Tags said "stream highlights" on guide Shorts, and the CTA promised "best moments".
12. 47-50 s single-tip Shorts. Top tip Shorts run 20-45 s.
13. how_to format: median 14 views over 9 Shorts, still in the rotation.

## 4. What I changed (all tested: `python -m pytest -q` = 187 passed)

| Area | Change | File |
|---|---|---|
| Video | Gameplay band zoom 1.12 -> 1.6 (≈ 2x screen area), band 96 px lower so the title never covers it | `config.yaml`, `render.py` |
| Video | Cinematic letterbox auto-detected (cropdetect) and cut, band keeps full height | `ffmpeg_utils.py`, `render.py`, `shorts.py` |
| Text | Title stays on screen the whole Short (`formats.hook_seconds: 60`) | `config.yaml` |
| Text | Captions highlight the word being spoken (yellow), like the big channels | `captions.py` |
| Titles | "Where to Find X in GTA 6", "X in GTA 6 (Most Players Miss This)", "How the X Mission Ends in GTA 6", "X in GTA 6 (Quick Guide)" | `formats.py` |
| Voice | Hashtags stripped from labels; mission line uses the mission's name only | `formats.py`, `voice.py` |
| SEO | Description opens with the title, timecode line removed, tags = secrets / easter eggs / tips / car locations, CTA matches the content | `metadata.py`, `games.py`, `config.yaml` |
| Cuts | Max Short length 50 -> 40 s (min stays 30 s, your rule) | `config.yaml` |
| Strategy | Rotation `what_if, location, mission, secret` (how_to dropped on data) | `config.yaml` |
| Quality | One subject is made once across all formats (no more duplicate cars) | `formats.py`, `discover.py` |
| Queue | Rejected 3 bad queued clips (2 duplicates, 1 off-topic duplicate); re-titled the 3 left | `state/state.db` (backup: `state/state.before_audit_20261207.db`) |
| Tools | `scripts/channel_audit.py`: views by format and title pattern, any time | new |
| Skill | `.claude/skills/channel-growth`: measure, compare, watch, fix loop | new |

Config backup: `state/config.before_audit_20261207.yaml`.

## 5. What only you can do (in order of impact)

1. **Record your own GTA 6 gameplay** (PS5: Create button -> 60 s clips; PC: OBS). Add a voice, even a quiet
   one-take phone-mic line. Put recordings in a folder and add it as a `sources:` entry in `config.yaml` with
   `rights: own`. ClipHarness then cuts *your* footage. That is the only path to monetization and a loyal audience.
2. **Rebrand around the niche.** Name/handle such as "MUpunk | GTA 6 Secrets". Banner: "New GTA 6 secret every day".
   Avatar readable at 40 px. About text with the keywords GTA 6, secrets, locations, tips.
3. **Make the IShowSpeed Shorts Private.** Move off-niche long videos into playlists. Don't delete them; they still
   bring a few views.
4. **Playlists per series**: "GTA 6 Car Locations", "GTA 6 What Happens If", "GTA 6 Mission Endings", "GTA 6 Secrets".
   Studio -> each Short -> "Related video" = the best Short of the same series.
5. **Pin a comment** on each new Short with a question ("Did you find it before?"). Reply to every comment in the
   first hour.
6. **Posting**: 2-3 a day beats 4 a day of near-identical Shorts (inauthentic-content risk).
   Set `publish.max_posts_per_day: 3` if you agree.

## 6. Free tools

| Need | Tool | Why |
|---|---|---|
| Record gameplay | OBS Studio (obsproject.com), PS5 built-in capture | Own footage = monetizable |
| Better AI voice | **Kokoro-82M** (github.com/hexgrad/kokoro, ONNX build github.com/thewh1teagle/kokoro-onnx), Apache-2.0, CPU-fast | Far more natural than Piper (needs your OK to download ~340 MB) |
| Current voice | Piper (github.com/rhasspy/piper) | Already used |
| Word-timed captions | faster-whisper / WhisperX (github.com/SYSTRAN/faster-whisper, github.com/m-bain/whisperX) | Tighter word timing for the highlight |
| Cut dead air | auto-editor (github.com/WyattBlue/auto-editor) | Removes silent / static stretches |
| Manual polish | DaVinci Resolve (free), Shotcut, LosslessCut (github.com/mifi/lossless-cut) | Pro edits, fast trims |
| Audio cleanup | Audacity, Adobe Podcast Enhance (free tier) | Clean your mic voice |
| Thumbnails, banner, avatar | Photopea, GIMP, Krita, Canva free, rembg (github.com/danielgatis/rembg) | Branding |
| Upscale 720p sources | Upscayl / Real-ESRGAN (github.com/xinntao/Real-ESRGAN) | Sharper picture |
| Keywords and trends | YouTube search autocomplete, Google Trends, vidIQ / TubeBuddy free tiers | Find what people search |
| Analytics | YouTube Studio (Viewed vs swiped away, avg % viewed), `scripts/channel_audit.py` | Decide on data |
| Download, process | yt-dlp, FFmpeg, Ollama | Already used |

## 7. Send me these to go further

1. Studio screenshots for the 3 best and 3 worst Shorts: *Viewed vs swiped away*, *Average percentage viewed*,
   retention graph, traffic sources.
2. Whether you own GTA 6 (PS5 or PC) and have any mic (phone is fine).
3. The channel name, banner text and look you want (I can design banner and avatar files).
4. OK to download Kokoro voice files (~340 MB, github.com/thewh1teagle/kokoro-onnx releases).
5. Whether the GitHub repo should be private or public.

## Sources
- YouTube reused content (YPP): https://support.google.com/youtube/answer/1311392
- Reused content guide 2026: https://vidiq.com/blog/post/youtube-reused-content-policy-guide/
- Inauthentic content rename (July 2025): https://www.socialmediatoday.com/news/youtube-clarifies-monetization-update-inauthentic-repeated-content/752892/
- AI slop / inauthentic categories (2026): https://techcrunch.com/2026/07/20/youtube-clarifies-policies-around-ai-slop-and-upsetting-videos/
- Shorts algorithm signals: https://vidiq.com/blog/post/youtube-shorts-algorithm/
- Shorts length study (Adobe, 2026): https://www.adobe.com/express/learn/blog/youtube-shorts-length-study
