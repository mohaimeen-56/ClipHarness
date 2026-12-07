"""Automated final checks (Master Prompt section 10) on a rendered Short."""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from clipharness.config import MIN_SHORT_SECONDS, QCConfig
from clipharness.ffmpeg_utils import duration, parse_rate, probe, run, stream

_BLACK = re.compile(r"black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)\s+black_duration:\s*([\d.]+)")
_SIL_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SIL_END = re.compile(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)")
_FRZ_START = re.compile(r"freeze_start:\s*([\d.]+)")
_FRZ_END = re.compile(r"freeze_end:\s*([\d.]+)")
_LOUDNORM = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)
FREEZE_NOISE = 0.001
BLACK_MIN = 0.1


@dataclass(frozen=True)
class QCReport:
    passed: bool
    issues: tuple = ()
    metrics: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"passed": self.passed, "issues": list(self.issues), "metrics": self.metrics}


def parse_blackdetect(text: str) -> list[tuple]:
    return [(float(a), float(b), float(c)) for a, b, c in _BLACK.findall(text)]


def _intervals(text: str, start_re: re.Pattern, end_re: re.Pattern, total: float) -> list[tuple]:
    out, open_at = [], None
    for line in text.splitlines():
        m = start_re.search(line)
        if m:
            open_at = max(0.0, float(m.group(1)))
            continue
        m = end_re.search(line)
        if m and open_at is not None:
            end = float(m.group(1))
            out.append((open_at, end, round(end - open_at, 3)))
            open_at = None
    if open_at is not None and total > open_at:
        out.append((open_at, total, round(total - open_at, 3)))
    return out


def parse_silencedetect(text: str, total: float) -> list[tuple]:
    return _intervals(text, _SIL_START, _SIL_END, total)


def parse_freezedetect(text: str, total: float) -> list[tuple]:
    return _intervals(text, _FRZ_START, _FRZ_END, total)


def parse_loudnorm(text: str) -> dict:
    blocks = _LOUDNORM.findall(text)
    if not blocks:
        return {}
    try:
        data = json.loads(blocks[-1])
    except json.JSONDecodeError:
        return {}
    out = {}
    for key, value in data.items():
        if key.startswith("input_"):
            try:
                out[key] = float(value)
            except (TypeError, ValueError):
                continue
    return out


def check_spec(info: dict, qc: QCConfig) -> list[str]:
    issues = []
    v = stream(info, "video")
    if v is None:
        return ["no video stream"]
    if (v.get("width"), v.get("height")) != (1080, 1920):
        issues.append(f"resolution {v.get('width')}x{v.get('height')}, expected 1080x1920")
    if v.get("codec_name") != "h264":
        issues.append(f"video codec {v.get('codec_name')}, expected h264")
    if v.get("pix_fmt") != "yuv420p":
        issues.append(f"pixel format {v.get('pix_fmt')}, expected yuv420p")
    fps = parse_rate(v.get("avg_frame_rate", "0/1"))
    if not (abs(fps - 30) < 0.5 or abs(fps - 60) < 0.5):
        issues.append(f"fps {fps:.2f}, expected 30 or 60")
    a = stream(info, "audio")
    if a is None:
        issues.append("no audio stream")
    else:
        if a.get("codec_name") != "aac":
            issues.append(f"audio codec {a.get('codec_name')}, expected aac")
        if str(a.get("sample_rate")) != "48000":
            issues.append(f"audio sample rate {a.get('sample_rate')}, expected 48000")
    d = duration(info)
    if d > qc.max_duration:
        issues.append(f"duration {d:.1f}s exceeds {qc.max_duration:g}s")
    if d < max(MIN_SHORT_SECONDS, qc.min_duration - 0.5):
        issues.append(f"duration {d:.1f}s is too short (minimum {qc.min_duration:g}s)")
    return issues


def evaluate(info: dict, detect_log: str, qc: QCConfig) -> QCReport:
    total = duration(info)
    issues = check_spec(info, qc)
    blacks = [b for b in parse_blackdetect(detect_log) if b[2] > qc.max_black_seconds]
    issues += [f"black frames {s:.1f}-{e:.1f}s" for s, e, _ in blacks]
    silences = [s for s in parse_silencedetect(detect_log, total) if s[2] >= qc.dead_air_seconds]
    issues += [f"dead air (silence) {s:.1f}-{e:.1f}s" for s, e, _ in silences]
    freezes = [f for f in parse_freezedetect(detect_log, total) if f[2] >= qc.freeze_seconds]
    issues += [f"frozen picture {s:.1f}-{e:.1f}s" for s, e, _ in freezes]

    loud = parse_loudnorm(detect_log)
    lufs, tp = loud.get("input_i"), loud.get("input_tp")
    if lufs is None:
        issues.append("loudness not measured")
    elif abs(lufs - qc.target_lufs) > qc.lufs_tolerance:
        issues.append(f"loudness {lufs:.1f} LUFS, target {qc.target_lufs:g}±{qc.lufs_tolerance:g}")
    if tp is not None and tp > qc.max_true_peak:
        issues.append(f"true peak {tp:.1f} dBTP above {qc.max_true_peak:g}")

    metrics = {"duration": round(total, 2), "lufs": lufs, "true_peak": tp,
               "black": blacks, "silence": silences, "freeze": freezes}
    return QCReport(passed=not issues, issues=tuple(issues), metrics=metrics)


MAX_GAIN_DB = 12.0
MIN_GAIN_STEP_DB = 0.3
LOUDNORM_TP_RANGE = (-9.0, 0.0)


def next_loudness(gain_db: float, true_peak: float, measured_lufs, measured_tp, qc: QCConfig):
    """Gain correction (dB, applied after loudnorm under a limiter) and true-peak ceiling for a re-render.

    Returns None when the measurement is unusable (missing, silent or infinite) or nothing would change.
    """
    if measured_lufs is None or not math.isfinite(measured_lufs):
        return None
    delta = qc.target_lufs - measured_lufs
    new_gain = min(max(gain_db + delta, -MAX_GAIN_DB), MAX_GAIN_DB)
    new_tp = true_peak
    if measured_tp is not None and math.isfinite(measured_tp) and measured_tp > qc.max_true_peak:
        new_tp = min(max(true_peak - 0.5, LOUDNORM_TP_RANGE[0]), LOUDNORM_TP_RANGE[1])
    if abs(new_gain - gain_db) < MIN_GAIN_STEP_DB and new_tp == true_peak:
        return None
    return round(new_gain, 1), round(new_tp, 1)


def only_loudness_issues(report: QCReport) -> bool:
    return bool(report.issues) and all(i.startswith(("loudness", "true peak")) for i in report.issues)


def run_qc(path: Path, qc: QCConfig) -> QCReport:
    info = probe(path)
    detect = run([
        "ffmpeg", "-hide_banner", "-nostdin", "-i", str(path),
        "-vf", f"blackdetect=d={BLACK_MIN}:pix_th=0.10,freezedetect=n={FREEZE_NOISE}:d={qc.freeze_seconds:g}",
        "-af", f"silencedetect=n=-45dB:d={qc.dead_air_seconds:g},"
               f"loudnorm=I={qc.target_lufs:g}:TP=-1.5:print_format=json",
        "-f", "null", "-",
    ])
    return evaluate(info, detect.stderr, qc)
