"""Long streams (hours long): find the best moments over the WHOLE stream, download only those.

1. Download the audio track only (small, even for a 10-hour VOD) and, when available, the
   live-chat replay. Loud reactions and chat spikes mark the moments viewers cared about.
2. Pick the strongest distinct peaks (skipping "starting soon" and end screens).
3. Download a short video section around each peak and turn it into a scored Candidate in
   that section's own timeline. The pipeline then transcribes, vision-reviews and renders them.
"""
from __future__ import annotations

import copy
import json
import logging
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from clipharness.config import Config, LongStreamConfig
from clipharness.download import DownloadError, SourceVideo, _ydl
from clipharness.ffmpeg_utils import duration, probe, stream, video_fps
from clipharness.models import Candidate, Segment
from clipharness.scoring import build_segment, extract_features, robust_z, smooth, weighted_score
from clipharness.signals import audio_energy_db, scene_changes

log = logging.getLogger(__name__)
HOP_S = 0.5
AUDIO_SMOOTH_S = 2.0
CHAT_SMOOTH_S = 10.0
CHAT_LAG_S = 6.0            # chat reacts a few seconds after the moment
CHAT_TIMEOUT_S = 900        # chat replay of a 10 h stream can be slow; skip it past this
STAKES_BONUS_Z = 6.0
SECTION_PAUSE_S = 4.0       # between section downloads: one stream, many ranges, stay polite
SECTION_RETRY_WAIT_S = (60.0, 180.0)
CHAT_MIN_SPREAD = 0.5       # messages/hop: floor for chat's spread, so a sparse chat cannot explode z
CHAT_Z_CAP = 8.0


@dataclass(frozen=True)
class Section:
    """A downloaded slice of the stream and the candidate found in it (section-local times)."""

    path: Path
    offset: float           # where the section starts in the stream (approximate: peak re-location corrects
                            # keyframe slop, to within peak_search seconds)
    candidate: Candidate
    info: dict              # duration / fps / size of the section file


def target_clips(total_s: float, ls: LongStreamConfig) -> int:
    """5-10 Shorts per long stream by default, scaled with its length."""
    return int(min(ls.max_clips, max(ls.min_clips, round(total_s / 60.0 / ls.minutes_per_clip))))


def is_long(video: SourceVideo, ls: LongStreamConfig) -> bool:
    return (ls.enabled and video.local_path is None and video.duration is not None
            and float(video.duration) >= ls.min_source_seconds)


def _video_id(video: SourceVideo) -> str:
    return video.key.split(":", 1)[-1]


def _check_license(video: SourceVideo, info: dict) -> None:
    if video.source.rights == "cc-by" and "creative commons" not in str(info.get("license") or "").lower():
        raise DownloadError(f"{video.url} is not Creative Commons licensed ({info.get('license')}); not used")


@dataclass(frozen=True)
class StreamSession:
    """The watch page, read once, plus the cookies YouTube set while serving it."""

    info: dict            # UNPROCESSED (process=False): each download picks its own format
    cookies: tuple


def stream_info(video: SourceVideo) -> StreamSession:
    """Read the watch page ONCE; every later download reuses it (repeated page hits trigger
    the YouTube bot check). Format URLs stay valid for hours."""
    with _ydl({"skip_download": True}) as ydl:
        info = ydl.extract_info(video.url, download=False, process=False)
        cookies = tuple(ydl.cookiejar)
    if not info:
        raise DownloadError(f"no video information for {video.url}")
    _check_license(video, info)
    return StreamSession(info, cookies)


def _download(session: StreamSession, opts: dict) -> dict:
    """Run one download from the saved page, in a fresh downloader carrying the session cookies."""
    with _ydl(opts) as ydl:
        for c in session.cookies:
            ydl.cookiejar.set_cookie(c)
        return ydl.process_ie_result(copy.deepcopy(session.info), download=True)


def download_audio(video: SourceVideo, session: StreamSession, dest: Path) -> Path:
    """Smallest audio-only format of the whole stream (enough for a loudness curve)."""
    dest.mkdir(parents=True, exist_ok=True)
    opts = {"format": "worstaudio[acodec=opus]/worstaudio/bestaudio", "paths": {"home": str(dest), "temp": str(dest)},
            "outtmpl": "%(id)s.audio.%(ext)s", "retries": 5, "fragment_retries": 5}
    info = _download(session, opts)
    files = [Path(d["filepath"]) for d in (info.get("requested_downloads") or []) if d.get("filepath")]
    if not files or not files[0].exists():
        raise DownloadError(f"audio download of {video.url} produced no file")
    return files[0]


def parse_chat_offsets(lines) -> list[float]:
    """Message times (s) from a yt-dlp live_chat.json (one JSON object per line)."""
    out = []
    for line in lines:
        try:
            ms = json.loads(line)["replayChatItemAction"]["videoOffsetTimeMsec"]
            out.append(int(ms) / 1000.0)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def download_chat(video: SourceVideo, dest: Path, timeout: float = CHAT_TIMEOUT_S) -> list[float]:
    """Live-chat replay message times; empty when there is none or it takes too long."""
    vid = _video_id(video)
    cmd = [sys.executable, "-m", "yt_dlp", "--quiet", "--no-warnings", "--skip-download", "--write-subs",
           "--sub-langs", "live_chat", "-P", str(dest), "-o", f"{vid}.%(ext)s", video.url]
    try:
        proc = subprocess.run(cmd, timeout=timeout, capture_output=True, check=False)
        if proc.returncode != 0:
            log.info("chat replay of %s: yt-dlp exited %d: %s", video.url, proc.returncode,
                     proc.stderr.decode("utf-8", "replace")[-300:])
    except subprocess.TimeoutExpired:
        log.info("chat replay of %s took over %.0fs; using audio only", video.url, timeout)
        return []
    path = dest / f"{vid}.live_chat.json"
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        return parse_chat_offsets(fh)


def chat_curve(offsets: list[float], n: int, hop: float = HOP_S) -> np.ndarray:
    """Chat messages per hop, smoothed and shifted back by the typical reaction lag."""
    counts = np.zeros(n)
    for t in offsets:
        i = int((t - CHAT_LAG_S) / hop)
        if 0 <= i < n:
            counts[i] += 1
    return smooth(counts, max(1, int(CHAT_SMOOTH_S / hop)))


def interest_curve(energy_db: np.ndarray, chat: Optional[np.ndarray], chat_weight: float,
                   hop: float = HOP_S) -> np.ndarray:
    """Robust z of loudness, plus weighted robust z of chat activity when there is chat."""
    z = robust_z(smooth(energy_db, max(1, int(AUDIO_SMOOTH_S / hop))), ref=energy_db)
    if chat is not None and chat.size == z.size and float(chat.max(initial=0.0)) > 0:
        z = z + chat_weight * chat_z(chat)
    return z


def chat_z(chat: np.ndarray) -> np.ndarray:
    """Robust z of chat activity with a floored spread (mostly-silent chat has MAD 0), capped."""
    med = float(np.median(chat))
    mad = float(np.median(np.abs(chat - med))) * 1.4826
    spread = max(mad, CHAT_MIN_SPREAD, 0.1 * float(np.std(chat)))
    return np.clip((chat - med) / spread, 0.0, CHAT_Z_CAP)


def pick_peaks(curve: np.ndarray, hop: float, k: int, min_distance_s: float, lo_s: float, hi_s: float) -> list[float]:
    """Times of the k strongest distinct peaks inside [lo_s, hi_s], strongest first."""
    lo, hi = max(0, int(lo_s / hop)), min(curve.size, int(hi_s / hop))
    if hi <= lo:
        return []
    min_dist = max(1, int(min_distance_s / hop))
    picked: list[int] = []
    for idx in np.argsort(-curve[lo:hi], kind="stable") + lo:
        if len(picked) >= k:
            break
        if all(abs(int(idx) - p) >= min_dist for p in picked):
            picked.append(int(idx))
    return [round(p * hop, 2) for p in picked]


def stream_peaks(cfg: Config, video: SourceVideo, session: StreamSession, work: Path, total: float,
                 want: int) -> tuple[list[float], dict]:
    ls = cfg.long_stream
    audio = download_audio(video, session, work)
    energy = audio_energy_db(audio, HOP_S)
    audio.unlink(missing_ok=True)
    chat = download_chat(video, work) if ls.use_chat else []
    curve = interest_curve(energy, chat_curve(chat, energy.size) if chat else None, ls.chat_weight)
    lo = ls.skip_intro_seconds + ls.section_before
    hi = total - ls.skip_outro_seconds - ls.section_after
    peaks = pick_peaks(curve, HOP_S, want, ls.peak_min_distance, lo, hi)
    log.info("%s: %.1f h stream, %d chat messages, %d peaks picked", video.title or video.key, total / 3600,
             len(chat), len(peaks))
    return peaks, {"chat_messages": len(chat), "energy": energy,
                   "z": {p: round(float(curve[int(p / HOP_S)]), 2) for p in peaks}}


def download_section(video: SourceVideo, session: StreamSession, start: float, end: float, dest: Path) -> Path:
    """One time range of the stream, from the already-read page info (no new page request)."""
    from yt_dlp.utils import download_range_func
    name = f"{_video_id(video)}.at{int(start)}"
    done = [f for f in dest.glob(f"{name}.*") if f.suffix == ".mp4"]
    if done:  # left by an interrupted run
        return done[0]
    h = video.source.max_height
    opts = {"format": f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b", "merge_output_format": "mp4",
            "download_ranges": download_range_func(None, [(start, end)]), "force_keyframes_at_cuts": False,
            "paths": {"home": str(dest), "temp": str(dest)}, "outtmpl": f"{name}.%(ext)s",
            "retries": 5, "fragment_retries": 5}
    result = _download(session, opts)
    files = [Path(d["filepath"]) for d in (result.get("requested_downloads") or []) if d.get("filepath")]
    if not files or not files[0].exists():
        raise DownloadError(f"section {start:.0f}-{end:.0f}s of {video.url} produced no file")
    return files[0]


def _download_section_retrying(video: SourceVideo, session: StreamSession, start: float, end: float,
                               dest: Path) -> Path:
    for wait in (*SECTION_RETRY_WAIT_S, None):
        try:
            return download_section(video, session, start, end, dest)
        except Exception as exc:
            if wait is None:
                raise
            log.info("section %.0fs: %s; retrying in %.0fs", start, str(exc)[:120], wait)
            time.sleep(wait)
    raise DownloadError("unreachable")


def locate_peak(energy_db: np.ndarray, expected: float, search: float, hop: float = HOP_S) -> float:
    """The loudest point within +-search of where the peak should be (sections start on keyframes)."""
    sm = smooth(energy_db, max(1, int(1.0 / hop)))
    lo = max(0, int((expected - search) / hop))
    hi = min(sm.size, int((expected + search) / hop) + 1)
    if hi <= lo:
        return round(min(max(expected, 0.0), (sm.size - 1) * hop), 2)
    return round((lo + int(np.argmax(sm[lo:hi]))) * hop, 2)


def _scale(value: float, lo: float, hi: float) -> float:
    return float(np.clip((value - lo) / (hi - lo) * 10.0, 0.0, 10.0))


def section_candidate(cfg: Config, path: Path, requested_start: float, stream_peak: float,
                      stream_z: float, stream_energy: Optional[np.ndarray] = None) -> Section:
    info = probe(path)
    if stream(info, "audio") is None:
        raise DownloadError(f"{path.name} has no audio")
    total = duration(info)
    energy = audio_energy_db(path, HOP_S)
    local = locate_peak(energy, stream_peak - requested_start, cfg.long_stream.peak_search)
    seg = build_segment(local, total, cfg.clip)
    scenes = scene_changes(path, seg, cfg.analysis.scene_threshold)
    offset = round(stream_peak - local, 2)
    feats = stream_features(cfg, seg, local, offset, scenes, energy, stream_energy)
    # How much the moment stood out across the whole stream (audio + chat) counts too.
    feats = {**feats, "stakes": max(feats["stakes"], _scale(stream_z, 0.0, STAKES_BONUS_Z))}
    score = weighted_score(feats)
    cand = Candidate(local, seg, feats, score, heuristic_score=score, scene_changes=len(scenes))
    v = stream(info, "video") or {}
    size = (int(v["width"]), int(v["height"])) if v.get("width") and v.get("height") else None
    return Section(path, offset, cand, {"duration": total, "fps": video_fps(info), "size": size})


def stream_features(cfg: Config, seg: Segment, local_peak: float, offset: float, scenes: list,
                    section_energy: np.ndarray, stream_energy: Optional[np.ndarray]) -> dict:
    """Score the moment against the WHOLE stream's loudness, not just its 60 s slice.

    Inside a slice cut around a peak everything is loud, so robust z-scores (stakes, surprise,
    hook, payoff) come out flat and good moments look average. Section times are shifted into
    stream time by `offset`.
    """
    tease = cfg.clip.cold_open_tease
    if stream_energy is None or stream_energy.size * HOP_S < seg.end + offset:
        return extract_features(seg, local_peak, section_energy, HOP_S, scenes, None, tease)
    g_seg = Segment(seg.start + offset, seg.end + offset)
    g_scenes = [t + offset for t in scenes]
    return extract_features(g_seg, local_peak + offset, stream_energy, HOP_S, g_scenes, None, tease)


def fetch_sections(cfg: Config, video: SourceVideo, session: StreamSession, work: Path, peaks: list[float],
                   extra: dict) -> list[Section]:
    ls = cfg.long_stream
    zs = extra.get("z", {})
    stream_energy = extra.get("energy")
    out = []
    for i, p in enumerate(peaks):
        if i:
            time.sleep(SECTION_PAUSE_S)
        start = max(0.0, p - ls.section_before)
        try:
            path = _download_section_retrying(video, session, start, p + ls.section_after, work)
            out.append(section_candidate(cfg, path, start, p, zs.get(p, 0.0), stream_energy))
        except Exception as exc:  # one bad section must not sink the stream
            log.warning("section at %.0fs of %s skipped: %s", p, video.url, str(exc)[:200])
    return out
