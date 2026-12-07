"""Format harvest: one named pattern per harvest, from search to queued Short.

1. Pick the next format in `formats.rotation` (what_if -> secret -> location -> ...).
2. Find a Creative Commons video built around that format and its labelled items.
3. Cut each item to a 30-50 s window (where the format's payoff sits), transcribe it,
   and have the vision model confirm it is gameplay that shows the labelled subject.
4. Render with the format's on-screen hook, title pattern and numbered series name.

There is no fallback to "loudest moment" clips: no matching item means no Short.
"""
from __future__ import annotations

import logging
import re
import shutil
from dataclasses import replace
from typing import Callable, Optional

import numpy as np

from clipharness import progress
from clipharness.config import Config
from clipharness.discover import discover_format_videos
from clipharness.download import SourceVideo, download
from clipharness.ffmpeg_utils import MediaError, duration, probe, stream, video_fps
from clipharness.formats import (Format, format_hook, format_title, get_format, item_key, item_window, label_key,
                                 next_format, series_name)
from clipharness.models import Candidate, Segment
from clipharness.scoring import extract_features, hero_extra, output_segments, smooth, weighted_score
from clipharness.state import State

log = logging.getLogger(__name__)
PAYOFF_FROM = 0.4            # the payoff peak is looked for in the last 60 % of the window
PEAK_SMOOTH_S = 1.0
MISSION_BANNER = re.compile(r"mission\s+(passed|complete)", re.IGNORECASE)
BANNER_BONUS = 2.0


def format_cfg(cfg: Config, fmt: Format, game: str) -> Config:
    """The format's treatment, as a new Config (the original is left untouched)."""
    # Slow motion needs a music bed (slowed game audio is muted); without music it is always off.
    music = cfg.render.bgm_dir is not None
    clip = replace(cfg.clip, structure="single", hero_slowmo=cfg.clip.hero_slowmo and not fmt.narrated and music)
    render = replace(cfg.render, bgm_db=cfg.formats.narrated_bgm_db) if fmt.narrated else cfg.render
    metadata = replace(cfg.metadata, series_name=series_name(fmt, game))
    llm = replace(cfg.llm, review_top=max(cfg.llm.review_top, 2 * cfg.formats.clips_per_video))
    return replace(cfg, clip=clip, render=render, metadata=metadata, llm=llm)


def window_lengths(cfg: Config) -> tuple[float, float]:
    """Shortest and longest source window that renders to a clip.min..max_seconds Short."""
    c = cfg.clip
    fixed = (c.tease_seconds if c.cold_open_tease else 0.0) + hero_extra(c)
    return max(c.min_seconds - fixed, 1.0), c.max_seconds - fixed


def payoff_peak(energy: np.ndarray, hop: float, seg: Segment) -> float:
    """Loudest point late in the window: the reveal / outcome the tease and slow motion use."""
    sm = smooth(energy, max(1, int(round(PEAK_SMOOTH_S / hop))))
    i0 = int((seg.start + PAYOFF_FROM * seg.duration) / hop)
    i1 = max(i0 + 1, int(seg.end / hop))
    window = sm[max(0, i0): min(len(sm), i1)]
    if window.size == 0:
        return round(seg.start + seg.duration / 2, 3)
    peak = (max(0, i0) + int(np.argmax(window))) * hop
    return round(min(max(peak, seg.start), seg.end), 3)


def candidates_for_items(cfg: Config, fmt: Format, items: list, energy: np.ndarray, hop: float, total: float,
                         scenes: Callable[[Segment], list], game: str) -> list[Candidate]:
    min_len, max_len = window_lengths(cfg)
    out = []
    for item in items:
        win = item_window(item, fmt.anchor, min_len, max_len)
        if win is None or min(win[1], total) - win[0] < min_len:
            log.info("%s '%s': %.0fs of footage is too short for a %.0fs Short; skipped", fmt.name, item.label,
                     min(item.end, total) - item.start, cfg.clip.min_seconds)
            continue
        seg = Segment(win[0], round(min(win[1], total), 3))
        peak = payoff_peak(energy, hop, seg)
        cuts = scenes(seg)
        feats = extract_features(seg, peak, energy, hop, cuts, None, cfg.clip.cold_open_tease)
        score = weighted_score(feats)
        out.append(Candidate(peak, seg, feats, score, heuristic_score=score, scene_changes=len(cuts),
                             hook_text=format_hook(fmt, item.label), llm_title=format_title(fmt, item.label, game),
                             label=item.label))
    return sorted(out, key=lambda c: c.score, reverse=True)


def with_format_text(c: Candidate, fmt: Format, game: str) -> Candidate:
    """The vision review may suggest its own hook/title; a format Short keeps the series pattern."""
    return replace(c, hook_text=format_hook(fmt, c.label), llm_title=format_title(fmt, c.label, game))


def format_gate(c: Candidate, fmt: Format, vision: bool) -> Optional[str]:
    """Why this candidate may not become a format Short, or None when it may."""
    if c.rejected:
        return c.rejected
    if vision and not c.reviewed:
        return "not reviewed by the vision model (format Shorts fail closed)"
    if c.reviewed and (c.llm_score or 0.0) < fmt.min_action:
        return f"vision action {c.llm_score or 0.0:.1f} is below the {fmt.name} floor {fmt.min_action:g}"
    if c.reviewed and c.label and c.on_topic is not True:
        # Fail closed: the one check tying the footage to the label must say yes, not just "not no".
        seen = "do not show" if c.on_topic is False else "were not confirmed to show"
        return f"vision review: the frames {seen} '{c.label}'"
    return None


def rank(cands: list[Candidate], fmt: Format) -> list[Candidate]:
    def key(c: Candidate) -> float:
        bonus = BANNER_BONUS if fmt.key == "mission" and MISSION_BANNER.search(c.screen_text or "") else 0.0
        return c.score + bonus
    return sorted(cands, key=key, reverse=True)


def _media_info(info: dict, total: float) -> dict:
    v = stream(info, "video") or {}
    size = (int(v["width"]), int(v["height"])) if v.get("width") and v.get("height") else None
    return {"duration": total, "fps": video_fps(info), "size": size}


def _review(cfg: Config, fmt: Format, game: str, src, cands: list[Candidate], work) -> list[Candidate]:
    from clipharness.pipeline import add_transcripts
    from clipharness.review import review_candidates
    cands = add_transcripts(cfg, src, cands, work)
    if cfg.llm.vision and cfg.llm.provider != "none":
        cands = review_candidates(cfg, game, src, cands, work)
    gated = []
    for c in (with_format_text(c, fmt, game) for c in cands):
        why = format_gate(c, fmt, cfg.llm.vision and cfg.llm.provider != "none")
        if why:
            log.info("%s '%s' rejected: %s", fmt.name, c.label, why)
        gated.append(replace(c, rejected=why) if why else c)
    return gated


def _render(cfg: Config, state: State, video: SourceVideo, src, fmt: Format, picks: list, all_cands: list,
            media: dict, evidence: dict) -> list[int]:
    from clipharness.shorts import ShortPlan, make_short
    made = []
    for c in picks:
        lines = _voice(cfg, fmt, c, video.source.game, src.parent)
        intro = next((v.duration for v in lines if v.position == "start"), 0.0)
        plan = ShortPlan((c,), output_segments(c.segment, c.peak, cfg.clip),
                         hook_seconds=max(cfg.formats.hook_seconds, intro + 0.4), voice=lines)
        episode = state.format_count(fmt.key) + 1
        extra = {"format": fmt.key, "format_name": fmt.name, "series": f"{cfg.metadata.series_name} #{episode}",
                 "item_label": c.label, "item_evidence": evidence.get(c.label, "")}
        try:
            clip_dir, record, report, status = make_short(cfg, video, src, plan, media, episode, all_cands,
                                                          extra=extra, folder_tag=fmt.key)
        except Exception:  # one failed render must not drop the other items
            log.exception("rendering %s '%s' from %s failed; continuing", fmt.name, c.label, video.url)
            continue
        clip_id = state.add_clip(video.key, clip_dir / "short.mp4", record, report.as_dict(), status)
        state.set_kv(label_key(fmt, c.label), str(clip_id))
        made.append(clip_id)
    return made


def remember_judged(state: State, video: SourceVideo, fmt: Format, items: list, cands: list, picks: list) -> int:
    """Mark items this visit settled (rejected after review, too short); return how many are still open.

    A guide video often has 8+ items but a harvest reviews only a few, so the rest stay
    available: the video is found again by a later harvest of this format.
    """
    picked = {c.label for c in picks}
    by_label = {c.label: c for c in cands}
    open_items = 0
    for item in items:
        c = by_label.get(item.label)
        if item.label in picked:
            continue
        if c is None or (c.rejected and c.reviewed) or (c.rejected and "reviewed" not in c.rejected):
            state.set_kv(item_key(fmt, video.key, item.label), c.rejected if c is not None else "too short")
        else:
            open_items += 1
    return open_items


def _voice(cfg: Config, fmt: Format, c: Candidate, game: str, work) -> tuple:
    """Spoken guide lines for one Short (empty when formats.voice is off)."""
    f = cfg.formats
    if not f.voice:
        return ()
    from clipharness.voice import guide_lines
    tag = re.sub(r"[^a-z0-9]+", "_", c.label.lower())[:40]
    return guide_lines(fmt, c.label, game, work, cfg.path(f.voice_model), tag, outro=f.voice_outro,
                       length_scale=f.voice_speed, voice_name=f.voice_name,
                       fallback_model=cfg.path(f.voice_fallback_model) if f.voice_fallback_model else None)


def process_format_video(cfg: Config, state: State, video: SourceVideo, fmt: Format, items: list) -> list[int]:
    from clipharness.pipeline import _safe, record_failure
    from clipharness.signals import audio_energy_db, scene_changes
    game = video.source.game
    fcfg = format_cfg(cfg, fmt, game)
    work = cfg.path(cfg.workdir) / _safe(video.key)
    work.mkdir(parents=True, exist_ok=True)
    progress.video(video.title or video.key, f"{game} · {fmt.name}")
    try:
        src = download(video, work)
        info = probe(src)
        if stream(info, "audio") is None:
            raise MediaError(f"{src.name} has no audio track")
        total = duration(info)
        hop = fcfg.analysis.hop_seconds
        progress.stage("analyze", f"{len(items)} {fmt.name} item(s)")
        energy = audio_energy_db(src, hop)
        cands = candidates_for_items(fcfg, fmt, items, energy, hop, total,
                                     lambda seg: scene_changes(src, seg, fcfg.analysis.scene_threshold), game)
        cands = _review(fcfg, fmt, game, src, cands, work) if cands else []
        picks = rank([c for c in cands if not c.rejected], fmt)[: cfg.formats.clips_per_video]
        if not picks:
            log.warning("%s: no %s item passed the checks; nothing rendered", video.title or video.key, fmt.name)
        evidence = {i.label: i.evidence for i in items}
        made = _render(fcfg, state, video, src, fmt, picks, cands, _media_info(info, total), evidence)
        if picks and not made:   # every render failed (ffmpeg?): count a failure and retry the source later
            raise MediaError(f"all {len(picks)} {fmt.name} render(s) of {video.url} failed")
        progress.stage("queue", f"{len(made)} {fmt.name} Short(s) added")
        left = remember_judged(state, video, fmt, items, cands, picks)
        if left and (made or any(c.reviewed for c in cands)):
            log.info("%s: %d %s item(s) left for a later harvest", video.title or video.key, left, fmt.name)
        else:   # nothing left, or no progress this visit (vision kept failing): done with this source
            state.mark_seen(video.key, video.url, video.title)
        return made
    except Exception:
        record_failure(state, video)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def harvest_formats(cfg: Config, state: State) -> tuple[int, int]:
    """Next format in the rotation; when it finds nothing, the one after it. Returns (made, listed)."""
    order = cfg.formats.rotation
    key = next_format(order, state.get_kv("format_last"))
    budget = max(1, cfg.discovery.max_attempts)   # source videos processed per harvest, over all formats
    made, listed = 0, 0
    for _ in range(len(order)):
        fmt = get_format(key)
        progress.stage("discover", f"format: {fmt.name}")
        while budget > 0 and not made:
            try:
                found = discover_format_videos(cfg.discovery, cfg.formats, fmt, state)
            except Exception as exc:  # search outage: same format again next tick
                log.error("discovery for %s failed: %s", fmt.name, exc)
                return made, listed
            listed = 1
            state.set_kv("format_last", key)   # rotation advances only once this format was searched
            if not found:
                log.info("no new %s source found", fmt.name)
                break
            for video, items in found:
                budget -= 1
                try:
                    made += len(process_format_video(cfg, state, video, fmt, items))
                except Exception:
                    log.exception("processing %s for %s failed", video.url, fmt.name)
        if made or budget <= 0:
            break
        key = next_format(order, key)
    return made, listed
