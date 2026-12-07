"""Source video -> scored moments -> rendered, QC-checked Shorts in the upload queue."""
from __future__ import annotations

import logging
import re
import shutil
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from clipharness import progress
from clipharness.config import Config
from clipharness.download import DownloadError, SourceVideo, download, list_new_videos
from clipharness.ffmpeg_utils import MediaError, duration, probe, stream, video_fps
from clipharness.llm import rank_with_llm
from clipharness.models import Candidate
from clipharness.review import review_candidates
from clipharness.longstream import fetch_sections, is_long, stream_info, stream_peaks, target_clips
from clipharness.scoring import (NEUTRAL, WEIGHTS, build_segment, extract_features, find_peaks, keyword_hits,
                                 output_segments, rewatch_score, select_top, weighted_score)
from clipharness.shorts import AUDIO_EXT, ShortPlan, make_short, plan_shorts  # noqa: F401  (AUDIO_EXT used by cli)
from clipharness.signals import audio_energy_db, scene_changes
from clipharness.state import State
from clipharness.transcribe import available_backend, transcribe_segment

log = logging.getLogger(__name__)
MAX_SOURCE_FAILURES = 3


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text)[:48]


def _by_score(cands) -> list[Candidate]:
    return sorted(cands, key=lambda c: c.score, reverse=True)


# --- analysis -------------------------------------------------------------

def usable_peaks(peaks: list[float], total: float, cfg: Config) -> list[float]:
    """Drop peaks whose clip would touch the source's intro or outro (subscribe screens, logos)."""
    a, c = cfg.analysis, cfg.clip
    lo = a.skip_intro_seconds + c.pre_roll
    hi = total - a.skip_outro_seconds - c.post_roll
    return [p for p in peaks if lo <= p <= hi]


def analyze(cfg: Config, path: Path) -> tuple[list[Candidate], dict]:
    progress.stage("analyze", path.name)
    info = probe(path)
    if stream(info, "audio") is None:
        raise MediaError(f"{path.name} has no audio track; highlight detection needs gameplay audio")
    total = duration(info)
    if total < cfg.clip.min_seconds:
        raise MediaError(f"{path.name} is shorter than clip.min_seconds")
    hop = cfg.analysis.hop_seconds
    energy = audio_energy_db(path, hop)
    n = max(cfg.clip.clips_per_video * 3, cfg.analysis.candidates_to_transcribe)
    peaks = usable_peaks(find_peaks(energy, hop, cfg.analysis.peak_min_distance, n * 2), total, cfg)[:n]
    if not peaks:  # heavily compressed game audio has small dynamics: relax, the quality bar still decides
        peaks = usable_peaks(find_peaks(energy, hop, cfg.analysis.peak_min_distance, n * 2,
                                        min_z=1.0, min_prominence_db=3.0), total, cfg)[:n]
    log.info("%s: %.0fs analysed, %d candidate peaks", path.name, total, len(peaks))
    cands = []
    for peak in peaks:
        seg = build_segment(peak, total, cfg.clip)
        scenes = scene_changes(path, seg, cfg.analysis.scene_threshold)
        feats = extract_features(seg, peak, energy, hop, scenes, None, cfg.clip.cold_open_tease)
        score = weighted_score(feats)
        cands.append(Candidate(peak, seg, feats, score, heuristic_score=score, scene_changes=len(scenes)))
    v = stream(info, "video") or {}
    size = (int(v["width"]), int(v["height"])) if v.get("width") and v.get("height") else None
    return _by_score(cands), {"duration": total, "fps": video_fps(info), "size": size}


def add_transcripts(cfg: Config, path: Path, cands: list[Candidate], work: Path) -> list[Candidate]:
    a = cfg.analysis
    if not a.transcribe:
        return cands
    if available_backend() is None:
        log.warning("no Whisper backend installed: captions and keyword scoring skipped")
        return cands
    out = []
    for i, c in enumerate(cands):
        if i >= a.candidates_to_transcribe:
            out.append(c)
            continue
        try:
            words = transcribe_segment(path, c.segment, a.whisper_model, a.language, work)
        except Exception as exc:  # one bad window must not sink the whole video
            log.warning("transcription failed at %.1fs, keeping candidate untranscribed: %s", c.peak, exc)
            out.append(c)
            continue
        text = " ".join(w.text for w in words)
        feats = {**c.features, "rewatch": rewatch_score(keyword_hits(text, a.keywords))}
        score = weighted_score(feats)
        out.append(replace(c, words=words, transcript=text, features=feats, score=score, heuristic_score=score))
    return _by_score(out)


def apply_llm(cfg: Config, game: str, cands: list[Candidate]) -> list[Candidate]:
    top = cands[: cfg.analysis.candidates_to_transcribe]
    picks = rank_with_llm(cfg.llm, game, top)
    if not picks:
        return cands
    w = cfg.llm.weight
    blended = [
        replace(c, score=round((1 - w) * (c.heuristic_score or c.score) + w * picks[i].score, 3),
                llm_score=picks[i].score, hook_text=picks[i].hook_text) if i in picks else c
        for i, c in enumerate(top)
    ]
    return _by_score(blended + cands[len(top):])


def max_transcript_gain() -> float:
    """Largest score increase a transcript can add (rewatch goes from neutral to 10)."""
    return WEIGHTS["rewatch"] * (10.0 - NEUTRAL) / sum(WEIGHTS.values())


def _hopeless(cfg: Config, cands: list[Candidate]) -> bool:
    """True when no candidate can pass the bar, so slow transcription/LLM work is skipped.

    With an LLM configured the ranking can change a lot, so it is never skipped then.
    """
    if cfg.llm.provider != "none":
        from clipharness.llm import OllamaClient
        if OllamaClient(cfg.llm.url, cfg.llm.model).available():
            return False
    best = cands[0].score if cands else 0.0
    return best + max_transcript_gain() < cfg.clip.min_score


# --- orchestration --------------------------------------------------------

def _score_sections(cfg: Config, game: str, sections: list, work: Path) -> list:
    """Transcribe and vision-review each section's candidate (each section is its own file)."""
    out = []
    for sec in sections:
        cands = add_transcripts(cfg, sec.path, [sec.candidate], work)
        if cfg.llm.vision:
            cands = review_candidates(cfg, game, sec.path, cands, work)
        out.append(replace(sec, candidate=cands[0]))
    return out


def best_sections(cfg: Config, sections: list, want: int) -> list:
    """Best-first sections that pass the bar; with the vision model on, only ones it looked at."""
    reviewed = any(s.candidate.reviewed for s in sections)
    pool = [s for s in sections if s.candidate.reviewed or not reviewed]
    good = [s for s in pool if s.candidate.score >= cfg.clip.min_score]
    return sorted(good, key=lambda s: s.candidate.score, reverse=True)[:want]


def process_long_stream(cfg: Config, state: State, video: SourceVideo, work: Path) -> list[int]:
    """Whole-stream analysis, then one Short per strong section (5-10 per long stream by default)."""
    ls = cfg.long_stream
    want = target_clips(float(video.duration), ls)
    session = stream_info(video)  # one page read for audio + every section
    progress.stage("analyze", f"whole-stream scan, {float(video.duration) / 3600:.1f} h, target {want} Shorts")
    peaks, extra = stream_peaks(cfg, video, session, work, float(video.duration),
                                max(want, round(want * ls.candidate_factor)))
    progress.stage("download", f"{len(peaks)} sections around the loudest moments")
    fetched = fetch_sections(cfg, video, session, work, peaks, extra)
    if peaks and not fetched:  # every download failed (network?): leave the stream for a retry
        raise DownloadError(f"no section of {video.url} could be downloaded")
    sections = _score_sections(cfg, video.source.game, fetched, work)
    picks = best_sections(cfg, sections, want)
    log.info("%s: %d sections scored, %d pass min_score %.1f (target %d Shorts)",
             video.title or video.key, len(sections), len(picks), cfg.clip.min_score, want)
    all_cands = [s.candidate for s in sections]
    made: list[int] = []
    for sec in picks:  # best first, so the queue (FIFO) posts the strongest Short first
        plan = ShortPlan((sec.candidate,), output_segments(sec.candidate.segment, sec.candidate.peak, cfg.clip))
        try:
            clip_dir, record, report, status = make_short(cfg, video, sec.path, plan, sec.info,
                                                          state.episode_count() + 1, all_cands,
                                                          source_offset=sec.offset)
        except Exception:  # one failed render must not drop the others
            log.exception("rendering section at %.0fs of %s failed; continuing", sec.offset, video.url)
            continue
        made.append(state.add_clip(video.key, clip_dir / "short.mp4", record, report.as_dict(), status))
    return made


def process_video(cfg: Config, state: State, video: SourceVideo) -> list[int]:
    work = cfg.path(cfg.workdir) / _safe(video.key)
    work.mkdir(parents=True, exist_ok=True)
    made: list[int] = []
    progress.video(video.title or video.key, video.source.game)
    try:
        if is_long(video, cfg.long_stream):
            made = process_long_stream(cfg, state, video, work)
            state.mark_seen(video.key, video.url, video.title)
            return made
        src = download(video, work)
        cands, info = analyze(cfg, src)
        if _hopeless(cfg, cands):
            log.info("%s: best moment %.2f cannot reach min_score %.1f even with a transcript; skipping",
                     video.title or video.key, cands[0].score if cands else 0.0, cfg.clip.min_score)
        else:
            cands = add_transcripts(cfg, src, cands, work)
            cands = (review_candidates(cfg, video.source.game, src, cands, work) if cfg.llm.vision
                     else apply_llm(cfg, video.source.game, cands))
        # When the vision model ran, only moments it actually looked at may be used (fail closed).
        pool = [c for c in cands if c.reviewed] if any(c.reviewed for c in cands) else cands
        picks = select_top(pool, cfg.clip.clips_per_video * 3, cfg.clip.min_score, cfg.clip.min_gap_seconds)
        if not picks:
            best = pool[0].score if pool else 0.0
            log.warning("%s: no moment reached min_score %.1f (best %.2f); nothing rendered",
                        video.title or video.key, cfg.clip.min_score, best)
        ready = 0
        for plan in plan_shorts(cfg, picks, info["duration"]):
            if ready >= cfg.clip.clips_per_video:
                break
            try:
                clip_dir, record, report, status = make_short(
                    cfg, video, src, plan, info, state.episode_count() + 1, cands)
            except Exception:  # one failed render must not re-queue the Shorts already made
                log.exception("rendering a Short from %s failed; continuing", video.url)
                continue
            made.append(state.add_clip(video.key, clip_dir / "short.mp4", record, report.as_dict(), status))
            ready += status == "ready"
        progress.stage("queue", f"{len(made)} Short(s) added")
        state.mark_seen(video.key, video.url, video.title)
        return made
    except Exception:
        record_failure(state, video)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def record_failure(state: State, video: SourceVideo) -> None:
    """Count a failed attempt; after MAX_SOURCE_FAILURES the source is given up (marked seen)."""
    fails = int(state.get_kv(f"fail:{video.key}") or 0) + 1
    state.set_kv(f"fail:{video.key}", str(fails))
    if fails >= MAX_SOURCE_FAILURES:
        log.error("giving up on %s after %d failures", video.url, fails)
        state.mark_seen(video.key, video.url, video.title)


def _harvest_discovery(cfg: Config, state: State) -> tuple[int, int]:
    """Discover and process videos until one yields a Short or attempts run out."""
    from clipharness.discover import discover_videos
    made, listed = 0, 0
    for attempt in range(1, max(1, cfg.discovery.max_attempts) + 1):
        try:
            found = discover_videos(cfg.discovery, state)
            listed = 1
        except Exception as exc:  # search outages must not stop configured sources
            log.error("discovery failed: %s", exc)
            break
        if not found:
            break
        for video in found:
            try:
                made += len(process_video(cfg, state, video))
            except Exception:
                log.exception("processing %s failed", video.url)
        if made:
            break
        log.info("discovery attempt %d produced no Short; trying another video", attempt)
    return made, listed


def vision_ready(cfg: Config) -> bool:
    """With require_vision, a harvest only runs when the vision model is up (started if needed)."""
    llm = cfg.llm
    if not (llm.require_vision and llm.vision and llm.provider != "none"):
        return True
    from clipharness.llm import OllamaClient
    from clipharness.review import ensure_ollama
    return ensure_ollama(OllamaClient(llm.url, llm.model, timeout=llm.timeout))


def harvest(cfg: Config, state: State, now: datetime) -> int:
    if not vision_ready(cfg):
        log.error("harvest skipped: vision model %s is not available and llm.require_vision is on; "
                  "will retry next tick", cfg.llm.model)
        return 0  # last_harvest is not updated, so the next tick tries again
    made, listed = 0, 0
    if cfg.discovery.enabled and cfg.formats.enabled:
        # Format-driven: every Short follows one named pattern; no fallback to random loud moments.
        from clipharness.formatrun import harvest_formats
        made_d, ok = harvest_formats(cfg, state)
        made += made_d
        listed += ok
    elif cfg.discovery.enabled:
        made_d, ok = _harvest_discovery(cfg, state)
        made += made_d
        listed += ok
    for src in cfg.sources:
        try:
            videos = list_new_videos(src, state, cfg.base_dir)
        except Exception as exc:  # network / extractor errors must not stop other sources
            log.error("listing %s failed: %s", src.url, exc)
            continue
        listed += 1
        for video in videos:
            try:
                made += len(process_video(cfg, state, video))
            except Exception:
                log.exception("processing %s failed", video.url)
    if listed or not (cfg.sources or cfg.discovery.enabled):
        # If every source failed to list (offline, yt-dlp broken), retry next tick.
        state.set_kv("last_harvest", now.astimezone(timezone.utc).isoformat())
    return made
