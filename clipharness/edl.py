"""Render a Short from an edit decision list (EDL) written by a human or by Claude.

This is the "demanding refiner" path of the Master Prompt: someone watches the frames, decides
exact in/out points, slow-mo, hook and title, and the harness renders it with the same QC,
metadata, made-for-kids decision and upload queue as the automatic path.

EDL JSON:
{
  "source": "https://www.youtube.com/watch?v=... or D:/clips/match.mp4",
  "game": "PUBG", "rights": "own|permission|cc-by", "genre_tag": "BattleRoyale",
  "segments": [{"start": 99.4, "end": 100.9}, {"start": 91.0, "end": 104.0},
               {"start": 99.4, "end": 100.6, "speed": 0.5, "zoom": 1.15}],
  "peak": 100.0, "hook": "2-5 words", "title": "specific title", "summary": "what happens",
  "captions": true
}
"""
from __future__ import annotations

import json
import logging
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Optional

from clipharness.config import RIGHTS, Config, ConfigError, SourceConfig
from clipharness.download import download, single_video
from clipharness.ffmpeg_utils import duration, probe, stream, video_fps
from clipharness.games import CATALOG
from clipharness.models import Candidate, Segment, Word
from clipharness.shorts import ShortPlan, make_short
from clipharness.state import State
from clipharness.transcribe import available_backend, transcribe_segment

log = logging.getLogger(__name__)
SPEED_RANGE = (0.5, 1.0)
ZOOM_RANGE = (1.0, 1.5)


def parse_segments(raw: list, max_seconds: float) -> tuple:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("EDL needs a non-empty 'segments' list")
    segs = []
    for i, s in enumerate(raw):
        try:
            seg = Segment(float(s["start"]), float(s["end"]), float(s.get("speed", 1.0)), float(s.get("zoom", 1.0)))
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"EDL segment {i}: needs numeric start/end ({exc})") from exc
        if not 0 <= seg.start < seg.end:
            raise ConfigError(f"EDL segment {i}: start must be >= 0 and before end")
        if not SPEED_RANGE[0] <= seg.speed <= SPEED_RANGE[1]:
            raise ConfigError(f"EDL segment {i}: speed must be {SPEED_RANGE[0]}-{SPEED_RANGE[1]}")
        if not ZOOM_RANGE[0] <= seg.zoom <= ZOOM_RANGE[1]:
            raise ConfigError(f"EDL segment {i}: zoom must be {ZOOM_RANGE[0]}-{ZOOM_RANGE[1]}")
        segs.append(seg)
    total = sum(s.out_duration for s in segs)
    if total > max_seconds:
        raise ConfigError(f"EDL renders {total:.1f}s, over qc.max_duration {max_seconds:g}s")
    return tuple(segs)


def load_edl(path: Path, cfg: Config) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read EDL {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("EDL must be a JSON object")
    for key in ("source", "game", "rights", "segments"):
        if not data.get(key):
            raise ConfigError(f"EDL missing '{key}'")
    if data["rights"] not in RIGHTS:
        raise ConfigError(f"EDL rights must be one of {RIGHTS}")
    segs = parse_segments(data["segments"], cfg.qc.max_duration)
    try:
        peak = float(data.get("peak", (segs[-1].start + segs[-1].end) / 2))
        score = float(data.get("score", 10.0))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"EDL peak/score must be numbers ({exc})") from exc
    if not any(s.start <= peak <= s.end for s in segs):
        raise ConfigError("EDL peak must fall inside one of the segments")
    return {**data, "segments": segs, "peak": peak, "score": score}


def edl_words(captions) -> Optional[tuple]:
    """Captions from the EDL: True = transcribe (None), False = no captions, list = approved lines.

    Approved lines use SOURCE timestamps: [{"start": 507.6, "end": 509.0, "text": "That's another one"}].
    """
    if captions is True:
        return None
    if not captions:
        return ()
    if not isinstance(captions, list):
        raise ConfigError("EDL captions must be true, false or a list of {start, end, text}")
    words = []
    for i, c in enumerate(captions):
        try:
            start, end, text = float(c["start"]), float(c["end"]), str(c["text"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"EDL caption {i}: needs start, end, text ({exc})") from exc
        if not text or end <= start:
            raise ConfigError(f"EDL caption {i}: empty text or end before start")
        words.append(Word(start, end, text))
    return tuple(words)


def _source_config(edl: dict) -> SourceConfig:
    spec = next((g for g in CATALOG if g.name.lower() == str(edl["game"]).lower()), None)
    return SourceConfig(url=edl["source"], game=edl["game"], rights=edl["rights"],
                        genre_tag=edl.get("genre_tag") or (spec.genre_tag if spec else "Gaming"),
                        rating=spec.rating if spec else None)


def render_edl(cfg: Config, state: State, path: Path) -> tuple[int, Path, str]:
    """Render, QC and queue one Short from an EDL. Returns (clip id, folder, status)."""
    edl = load_edl(path, cfg)
    video = single_video(edl["source"], _source_config(edl))
    work = cfg.path(cfg.workdir) / f"edl_{path.stem}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        src = download(video, work)
        info = probe(src)
        total = duration(info)
        segs = edl["segments"]
        if max(s.end for s in segs) > total + 0.05:
            raise ConfigError(f"EDL segment ends after the source ({total:.1f}s)")
        span = Segment(min(s.start for s in segs), max(s.end for s in segs))
        words = edl_words(edl.get("captions", True))
        if words is None:  # captions: true -> Whisper; a list -> reviewer-approved lines; false -> none
            words = (transcribe_segment(src, span, cfg.analysis.whisper_model, cfg.analysis.language, work)
                     if available_backend() else ())
        cand = Candidate(peak=edl["peak"], segment=span, features={}, score=edl["score"], reviewed=True,
                         words=words, transcript=" ".join(w.text for w in words),
                         hook_text=str(edl.get("hook") or ""), llm_title=str(edl.get("title") or ""),
                         description=str(edl.get("summary") or ""))
        v = stream(info, "video") or {}
        meta_info = {"duration": total, "fps": video_fps(info),
                     "size": (int(v["width"]), int(v["height"])) if v.get("width") and v.get("height") else None}
        video = replace(video, game_evidence="set in the EDL by the reviewer")
        clip_dir, record, report, status = make_short(cfg, video, src, ShortPlan((cand,), segs), meta_info,
                                                      state.episode_count() + 1, [cand])
        # Reviewer edits wait in 'review' (the scheduler only posts 'ready'), so nothing goes out
        # before the reviewer has watched the render and run `clipharness upload <id>`.
        status = "review" if status == "ready" else status
        clip_id = state.add_clip(video.key, clip_dir / "short.mp4", record, report.as_dict(), status)
        return clip_id, clip_dir, status
    finally:
        shutil.rmtree(work, ignore_errors=True)
