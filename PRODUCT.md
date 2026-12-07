# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

One solo creator running their own gaming YouTube Shorts channel from one Windows PC. They glance at the
dashboard in a browser tab on that PC now and then while doing other things. They are not watching the
pipeline continuously; they want the answer to "is it working, what is it doing, did anything go wrong"
in a second, and then to review the Shorts it made.

## Product Purpose

ClipHarness runs unattended on the creator's PC: it finds Creative Commons gameplay on YouTube, picks
the best moments, edits 9:16 Shorts, checks them, and publishes them to the creator's channel on a
schedule. The dashboard exists so the creator can trust it without opening a terminal: see what it is
doing right now, review what it made, spot problems fast, and take the few actions that unblock it.

## Positioning

Everything runs locally and free: no paid APIs, no cloud. The "editor's eye" is a local vision model
(gemma3:4b via Ollama); uploads go through YouTube Studio in a real browser (Brave) because the creator
has no API access. It follows the creator's own Master Prompt (docs/MASTER_PROMPT.md) and only uses
footage that is the creator's own, used with permission, or Creative Commons with credit.

## Operating Context

- Windows Task Scheduler runs `python -m clipharness tick` every 30 minutes: harvest every 6 h, post every
  4 h, max 4 public uploads a day. The dashboard auto-starts hidden at logon on http://127.0.0.1:8765
  and is reachable only from this PC.
- Pipeline stages: discover (CC search) -> download -> analyze (loudness, scene cuts) -> transcribe
  (Whisper) -> vision review (gemma3:4b) -> plan (single moment or montage) -> render (FFmpeg) -> QC ->
  queue -> publish (YouTube Studio via Brave).
- A harvest takes 10-60 minutes on this CPU-only laptop; a vision review takes ~2-3 minutes per moment.
- Claude Code is used occasionally by hand (the gaming-short skill) for hand-cut Shorts; it is not part
  of the automatic loop.

## Capabilities and Constraints

- Read: run state, schedule, queue, every Short (video, scores, QC, report, YouTube link), upload
  failures with screenshots, live log.
- Actions (local only, confirmed by the user): open the YouTube sign-in window, run a harvest now,
  publish a specific Short. Nothing else is changed from the dashboard.
- Clip statuses: ready, review (hand-cut, waiting for approval), qc_failed, rejected; uploaded when a
  YouTube link exists.
- Upload rules the dashboard must not bypass: daily cap, YouTube's own checks before publishing.

## Brand Commitments

- Name: ClipHarness.
- The creator asked for a sci-fi command-center look for the dashboard (binding visual constraint).

## Evidence on Hand

Real data only: clips, uploads and logs in state/state.db, output/, logs/. No invented metrics,
analytics or view counts (YouTube analytics are not available to the dashboard).

## Product Principles

1. Trust at a glance: state, next action and problems are readable in one second.
2. Truthful: show only what the harness actually knows; never fake activity or numbers.
3. Safe by default: the few actions are explicit, local-only, and never skip a quality gate.
4. The Shorts are the product: reviewing them must be quick and pleasant.

## Accessibility & Inclusion

Readable text contrast (WCAG AA) on a dark interface; motion must respect prefers-reduced-motion.
