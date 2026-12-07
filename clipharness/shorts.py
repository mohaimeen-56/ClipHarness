"""Plan and build Shorts: one moment, or an escalating montage of 2-3 (Master Prompt section 2)."""
from __future__ import annotations

import functools
import json
import logging
import shutil
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Optional

from clipharness import progress
from clipharness.captions import CaptionEvent, build_ass, build_srt, words_to_events
from clipharness.config import Config, ConfigError
from clipharness.download import SourceVideo
from clipharness.games import decide_made_for_kids
from clipharness.metadata import build_metadata
from clipharness.models import Candidate
from clipharness.qc import QCReport, next_loudness, only_loudness_issues, run_qc
from clipharness.render import RenderSpec, choose_fps, render
from clipharness.report import cover_time, write_report
from clipharness.scoring import montage_segments, output_segments
from clipharness.voice import place_lines

log = logging.getLogger(__name__)
LOUDNESS_FIX_ATTEMPTS = 2
AUDIO_EXT = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".opus"}
MONTAGE_MARGIN_S = 1.0
DROP_SMOOTH_S = 4.0       # music energy is judged over a few seconds, not single beats
DROP_PERCENTILE = 85
DROP_MIN_START_S = 5.0


@dataclass(frozen=True)
class ShortPlan:
    moments: tuple    # Candidates in the order they appear in the Short
    segments: tuple   # Segments to render, in order
    hook_seconds: float = 2.0   # how long the hook text stays on screen
    voice: tuple = ()           # guide voice-over lines (voice.VoiceLine), placed when the length is known

    @property
    def lead(self) -> Candidate:
        return max(self.moments, key=lambda c: c.score)

    @property
    def kind(self) -> str:
        return "montage" if len(self.moments) > 1 else "single moment"


def plan_shorts(cfg: Config, picks: list[Candidate], total: float) -> list[ShortPlan]:
    """`structure: auto` turns 2-3 qualifying moments into one escalation-ladder montage."""
    progress.stage("plan", f"{len(picks)} moment(s) passed the bar")
    plans: list[ShortPlan] = []
    used: set = set()
    if cfg.clip.structure == "auto" and len(picks) >= 2:
        segs, ordered = montage_segments(picks, total, cfg.clip, cfg.qc.max_duration - MONTAGE_MARGIN_S)
        if len(ordered) >= 2:
            plans.append(ShortPlan(ordered, segs))
            used = {c.peak for c in ordered}
    for c in picks:
        if c.peak not in used:
            plans.append(ShortPlan((c,), output_segments(c.segment, c.peak, cfg.clip)))
    return plans


def pick_bgm(cfg: Config, seed: int) -> tuple[Optional[Path], Optional[str]]:
    folder = cfg.path(cfg.render.bgm_dir)
    if folder is None or not folder.is_dir():
        return None, None
    tracks = sorted(p for p in folder.iterdir() if p.suffix.lower() in AUDIO_EXT)
    if not tracks:
        return None, None
    track = tracks[seed % len(tracks)]
    credit_file = track.with_suffix(".txt")
    credit = credit_file.read_text(encoding="utf-8").strip()[:400] if credit_file.exists() else None
    return track, credit


def music_drop(track: Path) -> float:
    """Seconds into the track where it first gets loud and stays loud (the drop / chorus)."""
    return _music_drop(track, track.stat().st_mtime)


@functools.lru_cache(maxsize=32)
def _music_drop(track: Path, _mtime: float) -> float:
    from clipharness.scoring import smooth
    from clipharness.signals import audio_energy_db
    hop = 0.5
    try:
        energy = smooth(audio_energy_db(track, hop), int(DROP_SMOOTH_S / hop))
    except Exception as exc:  # unreadable track: start from the top
        log.warning("could not analyse %s for its drop: %s", track.name, exc)
        return 0.0
    import numpy as np
    first = int(DROP_MIN_START_S / hop)
    if energy.size <= first:
        return 0.0
    level = float(np.percentile(energy, DROP_PERCENTILE))
    hits = np.nonzero(energy[first:] >= level)[0]
    return round((first + int(hits[0])) * hop, 2) if hits.size else 0.0


def without_slowmo(segments: tuple) -> tuple:
    """No music to carry it: slowed game audio sounds choppy, so play the beat at full speed."""
    return tuple(replace(s, speed=1.0) for s in segments)


def bgm_offset(drop: float, segments: tuple) -> float:
    """Start the track so its drop lands on the first slow-motion beat (or the end of the setup)."""
    t, hit = 0.0, None
    for s in segments:
        if s.speed < 1.0:
            hit = t
            break
        t += s.out_duration
    if hit is None:
        return 0.0
    return round(max(0.0, drop - hit), 2)


def _render_checked(spec: RenderSpec, cwd: Path, cfg: Config) -> QCReport:
    """Render, run QC, and re-render with corrected loudness if that is the only problem."""
    report = None
    for _ in range(1 + LOUDNESS_FIX_ATTEMPTS):
        render(spec, cwd)
        progress.stage("qc", spec.out_path.parent.name)
        report = run_qc(spec.out_path, cfg.qc)
        if report.passed or not only_loudness_issues(report):
            return report
        fix = next_loudness(spec.gain_db, spec.true_peak, report.metrics.get("lufs"),
                            report.metrics.get("true_peak"), cfg.qc)
        if fix is None:
            return report
        log.info("QC loudness fix: re-rendering with %+.1f dB gain, limiter at %.1f dBTP", *fix)
        spec = replace(spec, gain_db=fix[0], true_peak=fix[1])
    return report


def voice_captions(events: list, placed: list, texts: dict) -> list:
    """Source captions never cover the guide voice; the outro line is captioned itself.

    `placed`: [(path, start, end)]; `texts`: path -> spoken text. The intro is already on screen as the hook.
    """
    if not placed:
        return events
    kept = [e for e in events if all(e.end <= a or e.start >= b for _, a, b in placed)]
    outro = [CaptionEvent(round(a, 3), round(b, 3), texts.get(p, "")) for p, a, b in placed[1:] if texts.get(p)]
    return sorted(kept + outro, key=lambda e: e.start)


def _write_text_assets(clip_dir: Path, plan: ShortPlan, segments: tuple, cfg: Config,
                       placed: Optional[list] = None) -> Optional[str]:
    """Caption timing follows the segments actually rendered (slow-mo may have been dropped)."""
    words = tuple(w for m in plan.moments for w in m.words)
    events = words_to_events(words, segments) if cfg.render.captions else []
    events = voice_captions(events, placed or [], {v.path: v.text for v in plan.voice})
    if events:
        (clip_dir / "captions.srt").write_text(build_srt(events), encoding="utf-8")
    hook = plan.lead.hook_text
    if not events and not hook:
        return None
    (clip_dir / "captions.ass").write_text(build_ass(events, hook or None, plan.hook_seconds), encoding="utf-8")
    return "captions.ass"


def _copy_lut(clip_dir: Path, cfg: Config) -> Optional[str]:
    if not cfg.render.lut:
        return None
    lut = cfg.path(cfg.render.lut)
    if lut is None or not lut.exists():
        raise ConfigError(f"render.lut {cfg.render.lut} not found")
    shutil.copyfile(lut, clip_dir / "grade.cube")
    return "grade.cube"


def _spec(cfg: Config, src: Path, plan: ShortPlan, info: dict, clip_dir: Path, bgm: Optional[Path]) -> RenderSpec:
    r = cfg.render
    segments = plan.segments if bgm is not None else without_slowmo(plan.segments)
    offset = bgm_offset(music_drop(bgm), segments) if bgm is not None else 0.0
    placed = place_lines(plan.voice, sum(s.out_duration for s in segments))
    return RenderSpec(
        voice=tuple((p, a) for p, a, _ in placed),
        source=src, segments=segments, out_path=clip_dir / "short.mp4", fps=choose_fps(r.fps, info["fps"]),
        bgm_offset=offset, slowmo_boost_db=r.slowmo_boost_db, smooth_slowmo=r.smooth_slowmo,
        layout=r.layout, zoom=r.zoom, contrast=r.contrast, saturation=r.saturation, gamma=r.gamma,
        sharpen=r.sharpen, lut_file=_copy_lut(clip_dir, cfg),
        ass_file=_write_text_assets(clip_dir, plan, segments, cfg, placed),
        bgm_file=bgm, bgm_db=r.bgm_db, crf=r.crf, preset=r.preset, target_lufs=cfg.qc.target_lufs,
        src_size=info.get("size"), crop=_letterbox(src, segments, info))


def _letterbox(src: Path, segments, info: dict) -> Optional[tuple]:
    """Cinematic bars inside the source would shrink the gameplay band further: find them to cut them."""
    from clipharness.ffmpeg_utils import MediaError, detect_letterbox
    if not info.get("size") or not segments:
        return None
    try:
        crop = detect_letterbox(src, min(s.start for s in segments), info["size"])
    except MediaError as exc:   # detection is an improvement, never a reason to lose the Short
        log.warning("letterbox check failed, rendering uncropped: %s", exc)
        return None
    if crop:
        log.info("letterbox found in %s: cropping to %sx%s", src.name, crop[0], crop[1])
    return crop


def make_short(cfg: Config, video: SourceVideo, src: Path, plan: ShortPlan, info: dict, episode: int,
               all_cands: list[Candidate], source_offset: float = 0.0, extra: Optional[dict] = None,
               folder_tag: str = "") -> tuple[Path, dict, QCReport, str]:
    """`source_offset`: where `src` starts in the original video (long-stream sections), for the report.

    `extra`: format facts (format, item label, evidence) added to meta.json and the report's treatment.
    """
    lead = plan.lead
    extra = dict(extra or {})
    tag = f"_{_safe(folder_tag)}" if folder_tag else ""
    # Episode number makes the folder unique, so a re-run never overwrites an earlier Short.
    clip_dir = (cfg.path(cfg.output_dir) /
                f"{datetime.now():%Y%m%d}_{_safe(video.key)}_{int(source_offset + lead.peak)}{tag}_e{episode}")
    clip_dir.mkdir(parents=True, exist_ok=True)
    bgm, credit = pick_bgm(cfg, episode)
    progress.stage("render", f"{plan.kind}, {len(plan.segments)} segment(s)")
    spec = _spec(cfg, src, plan, info, clip_dir, bgm)
    report = _render_checked(spec, clip_dir, cfg)
    src_cfg = video.source
    meta = build_metadata(src_cfg.game, src_cfg.genre_tag, lead.hook_text, video.title, episode, cfg.metadata,
                          credit, source_credit=video.credit, title_hint=lead.llm_title, summary=lead.description,
                          source_time=source_offset + lead.peak if video.url.startswith("http") else None)
    kids, kids_reason = decide_made_for_kids(cfg.publish.made_for_kids, src_cfg.game, src_cfg.rating,
                                             video.age_limit)
    r = cfg.render
    treatment = {
        "structure": f"{plan.kind} ({len(plan.moments)} moment(s), weakest to strongest)",
        "made for kids": f"{'yes' if kids else 'no'} ({kids_reason})",
        "layout": r.layout, "cold open tease": cfg.clip.cold_open_tease,
        "hero slow motion": (f"{cfg.clip.hero_speed}x + {cfg.clip.hero_zoom}x punch-in, motion-interpolated, "
                             f"game audio muted under music (+{r.slowmo_boost_db:g} dB swell)"
                             if cfg.clip.hero_slowmo and bgm else
                             "off (no music track: slowed game audio would sound choppy)"
                             if cfg.clip.hero_slowmo else "off"),
        "fps": spec.fps, "grade": "LUT" if spec.lut_file else f"eq contrast {r.contrast} saturation {r.saturation}",
        "captions": bool(spec.ass_file), "hook text": lead.hook_text or "none",
        "music": f"{bgm.name} from {spec.bgm_offset:.1f}s (drop on the slow-mo)" if bgm else "none (game audio only)",
        "voice-over": " / ".join(f"{v.text} ({v.position})" for v in plan.voice) or "none",
        "loudness target": f"{spec.target_lufs} LUFS",
        "source offset": f"{source_offset:.1f}s (section of a long stream)" if source_offset else "0",
        **{k.replace("_", " "): v for k, v in extra.items()},
    }
    record = {**meta.as_dict(), "game": src_cfg.game, "source_url": video.url, "score": lead.score,
              "made_for_kids": kids, "kids_reason": kids_reason, "rights": src_cfg.rights,
              "structure": plan.kind, "segments": [[s.start, s.end, s.speed] for s in spec.segments],
              "source_offset": source_offset, "music": bgm.name if bgm else None,
              "voice_over": [v.text for v in plan.voice],
              "cover_time": cover_time(spec.segments, lead.peak), "qc": report.as_dict(), **extra}
    (clip_dir / "meta.json").write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    write_report(clip_dir / "report.md", game=src_cfg.game, game_evidence=video.game_evidence,
                 source_title=video.title, source_url=video.url, rights=src_cfg.rights, moments=plan.moments,
                 all_cands=all_cands, segments=spec.segments, treatment=treatment, qc=report, meta=meta,
                 bgm_name=bgm.name if bgm else None)
    status = "ready" if report.passed else "qc_failed"
    log.info("short %s: %s, score %.2f, %.1fs, QC %s %s", clip_dir.name, plan.kind, lead.score, spec.total,
             status, "; ".join(report.issues))
    return clip_dir, record, report, status


def _safe(text: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text)[:48]
