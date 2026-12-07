"""Pure highlight-scoring logic.

Each candidate gets 0-10 scores on the Master Prompt criteria, estimated from
signals a machine can measure (loudness curve, scene cuts, transcript keywords).
They are heuristics: a loud, busy moment is not always a good one, which is why
the optional LLM pass and the human review queue exist.
"""
from __future__ import annotations

import re
from typing import Iterable, Mapping, Optional, Sequence

import numpy as np

from clipharness.config import ClipConfig
from clipharness.models import Candidate, Segment

# Weights from the Master Prompt, section 1C.
WEIGHTS: Mapping[str, float] = {
    "hook": 0.20,
    "visual": 0.15,
    "stakes": 0.15,
    "surprise": 0.15,
    "clarity": 0.10,
    "audio": 0.10,
    "payoff": 0.10,
    "rewatch": 0.05,
}

HOOK_WINDOW_S = 2.0
SURPRISE_LOOKBACK_S = 5.0
PEAK_WINDOW_S = 1.0
NEUTRAL = 5.0


def _scale(value: float, lo: float, hi: float) -> float:
    return float(np.clip((value - lo) / (hi - lo) * 10.0, 0.0, 10.0))


def smooth(x: np.ndarray, n: int) -> np.ndarray:
    """Moving average that keeps edge values unbiased."""
    if n <= 1 or x.size == 0:
        return x.astype(float)
    kernel = np.ones(n)
    num = np.convolve(x, kernel, mode="same")
    den = np.convolve(np.ones_like(x, dtype=float), kernel, mode="same")
    return num / den


def robust_z(x: np.ndarray, ref: Optional[np.ndarray] = None) -> np.ndarray:
    ref = x if ref is None else ref
    med = float(np.median(ref))
    mad = float(np.median(np.abs(ref - med))) * 1.4826
    return (x - med) / max(mad, 1e-6)


def find_peaks(
    energy_db: np.ndarray,
    hop: float,
    min_distance_s: float,
    top_k: int,
    min_z: float = 1.5,
    min_prominence_db: float = 6.0,
) -> list[float]:
    """Times (s) of the loudest distinct moments, strongest first."""
    if energy_db.size == 0:
        return []
    sm = smooth(energy_db, max(1, int(round(PEAK_WINDOW_S / hop))))
    z = robust_z(sm, ref=energy_db)
    prominence = sm - float(np.median(energy_db))
    min_dist = max(1, int(round(min_distance_s / hop)))
    picked: list[int] = []
    for idx in np.argsort(-z, kind="stable"):
        if len(picked) >= top_k or z[idx] < min_z:
            break
        if prominence[idx] < min_prominence_db:
            continue
        if all(abs(int(idx) - p) >= min_dist for p in picked):
            picked.append(int(idx))
    return [round(p * hop, 3) for p in picked]


def hero_extra(cfg: ClipConfig) -> float:
    """Seconds the hero slow motion adds to the Short."""
    if not cfg.hero_slowmo:
        return 0.0
    return (cfg.hero_before + cfg.hero_after) * (1.0 / cfg.hero_speed - 1.0)


def build_segment(peak: float, total: float, cfg: ClipConfig) -> Segment:
    """Setup before the peak and a short reaction after it, within length limits."""
    tease = cfg.tease_seconds if cfg.cold_open_tease else 0.0
    budget = cfg.max_seconds - tease - hero_extra(cfg)
    min_len = min(max(cfg.min_seconds - tease - hero_extra(cfg), 1.0), budget)
    start = max(0.0, peak - cfg.pre_roll)
    end = min(total, peak + cfg.post_roll)
    if end - start > budget:
        start = end - budget
    if end - start < min_len:
        start = max(0.0, start - (min_len - (end - start)))
        if end - start < min_len:
            end = min(total, start + min_len)
    return Segment(round(start, 3), round(end, 3))


MIN_PART = 0.05


def tease_segment(main: Segment, peak: float, cfg: ClipConfig) -> Segment:
    t = min(cfg.tease_seconds, main.duration)
    start = min(max(peak - 0.4 * t, main.start), main.end - t)
    return Segment(round(start, 3), round(start + t, 3))


def moment_segments(main: Segment, peak: float, cfg: ClipConfig) -> tuple:
    """The moment itself, with the peak slowed down and punched in when hero_slowmo is on."""
    if not cfg.hero_slowmo:
        return (main,)
    hs = round(max(main.start, peak - cfg.hero_before), 3)
    he = round(min(main.end, peak + cfg.hero_after), 3)
    parts = []
    if hs - main.start > MIN_PART:
        parts.append(Segment(main.start, hs))
    parts.append(Segment(hs, he, speed=cfg.hero_speed, zoom=cfg.hero_zoom))
    if main.end - he > MIN_PART:
        parts.append(Segment(he, main.end))
    return tuple(parts)


def output_segments(main: Segment, peak: float, cfg: ClipConfig) -> tuple:
    """Cold-open tease (a slice of the payoff) followed by the full moment."""
    tease = (tease_segment(main, peak, cfg),) if cfg.cold_open_tease else ()
    return tease + moment_segments(main, peak, cfg)


def montage_segments(moments: list, total: float, cfg: ClipConfig, max_seconds: float) -> tuple:
    """Escalation ladder: moments weakest-to-strongest, with a cold-open tease from the strongest.

    `moments` are Candidates; the weakest are dropped until the Short fits `max_seconds`.
    """
    def main_of(c) -> Segment:
        # Stay inside the candidate's own (transcribed, intro/outro-safe) window.
        return Segment(round(max(0.0, c.segment.start, c.peak - cfg.montage_pre_roll), 3),
                       round(min(total, c.segment.end, c.peak + cfg.montage_post_roll), 3))

    chosen: list = []
    for c in sorted(moments, key=lambda c: c.score, reverse=True):
        if len(chosen) >= cfg.montage_max_moments:
            break
        if all(not main_of(c).overlaps(main_of(k)) for k in chosen):  # never replay the same footage
            chosen.append(c)
    while chosen:
        ordered = sorted(chosen, key=lambda c: c.score)
        mains = [main_of(c) for c in ordered]
        segs: tuple = ()
        if cfg.cold_open_tease:
            segs += (tease_segment(mains[-1], ordered[-1].peak, cfg),)
        for main, c in zip(mains, ordered):
            segs += moment_segments(main, c.peak, cfg)
        if sum(s.out_duration for s in segs) <= max_seconds:
            return segs, tuple(ordered)
        chosen = chosen[:-1]
    return (), ()


def rewatch_score(hits: Optional[int]) -> float:
    # Zero hits lands a little under neutral, so transcribed clips are not punished
    # relative to clips that were never transcribed.
    return NEUTRAL if hits is None else _scale(hits, -1.5, 3)


def extract_features(
    seg: Segment,
    peak: float,
    energy_db: np.ndarray,
    hop: float,
    scene_times: Sequence[float],
    keyword_hits: Optional[int],
    tease: bool,
) -> dict[str, float]:
    n = energy_db.size
    z = robust_z(energy_db)
    i0 = int(np.clip(seg.start / hop, 0, n - 1))
    i1 = int(np.clip(seg.end / hop, i0 + 1, n))
    ip = int(np.clip(peak / hop, 0, n - 1))
    w = max(1, int(PEAK_WINDOW_S / hop))
    seg_db = energy_db[i0:i1]

    stakes = _scale(float(np.max(z[max(0, ip - w): ip + w + 1])), 0.0, 6.0)
    hook_open = _scale(float(np.mean(z[i0: i0 + max(1, int(HOOK_WINDOW_S / hop))])), -0.5, 3.0)
    pre = energy_db[max(0, ip - int(SURPRISE_LOOKBACK_S / hop)): max(1, ip - w)]
    jump = float(energy_db[ip] - np.mean(pre)) if pre.size else 0.0
    tail_start = i0 + int((i1 - i0) * 0.6)
    n_scenes = sum(1 for t in scene_times if seg.start <= t <= seg.end)
    loud_floor = float(np.median(energy_db)) - 10.0

    return {
        "hook": max(hook_open, stakes) if tease else hook_open,
        "visual": _scale(n_scenes / max(seg.duration, 1e-6) * 10.0, 0.0, 5.0),
        "stakes": stakes,
        "surprise": _scale(jump, 0.0, 18.0),
        "clarity": _scale(float(np.mean(seg_db > loud_floor)), 0.5, 1.0),
        "audio": _scale(float(np.percentile(seg_db, 95) - np.percentile(seg_db, 10)), 3.0, 25.0),
        "payoff": _scale(float(np.max(z[tail_start:i1])) if i1 > tail_start else 0.0, 0.0, 5.0),
        "rewatch": rewatch_score(keyword_hits),
    }


def weighted_score(features: Mapping[str, float]) -> float:
    total = sum(WEIGHTS.values())
    return round(sum(WEIGHTS[k] * float(features.get(k, 0.0)) for k in WEIGHTS) / total, 3)


def select_top(cands: Iterable[Candidate], k: int, min_score: float, min_gap: float) -> list[Candidate]:
    """Best non-overlapping candidates at or above the quality bar, best first."""
    picked: list[Candidate] = []
    for c in sorted(cands, key=lambda c: c.score, reverse=True):
        if len(picked) >= k or c.score < min_score:
            break
        if all(abs(c.peak - p.peak) >= min_gap and not c.segment.overlaps(p.segment) for p in picked):
            picked.append(c)
    return picked


def keyword_hits(text: str, keywords: Iterable[str]) -> int:
    low = (text or "").lower()
    total = 0
    for kw in keywords:
        kw = kw.strip().lower()
        if kw:
            total += len(re.findall(r"(?<!\w)" + re.escape(kw) + r"(?!\w)", low))
    return total
