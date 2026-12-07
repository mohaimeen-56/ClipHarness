"""Thin, checked wrappers around ffmpeg / ffprobe."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Sequence

REQUIRED_FILTERS = ("ass", "loudnorm", "sidechaincompress", "gblur", "lut3d", "blackdetect",
                    "freezedetect", "silencedetect", "scdet", "eq", "unsharp")


class MediaError(RuntimeError):
    """An ffmpeg/ffprobe call failed or a file is unusable."""


def run(cmd: Sequence[str], cwd: Optional[Path] = None, timeout: Optional[float] = None) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError as exc:
        raise MediaError(f"{cmd[0]} not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError(f"{cmd[0]} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-1500:]
        raise MediaError(f"{cmd[0]} exited {proc.returncode}:\n{tail}")
    return proc


def probe(path: Path) -> dict:
    out = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError as exc:
        raise MediaError(f"ffprobe returned invalid JSON for {path}") from exc


LETTERBOX_MIN_TRIM = 0.06     # bars must remove >= 6 % of the height (else: encoder edge, not letterbox)
LETTERBOX_MIN_KEEP = 0.6      # never crop away more than 40 %: a dark night scene reads as "black"
LETTERBOX_SAMPLE_S = 20.0


def parse_cropdetect(log: str, size: tuple) -> Optional[tuple]:
    """(w, h, x, y) of cinematic black bars to cut, from ffmpeg cropdetect output; None if there are none."""
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", log or "")
    if not found or not size:
        return None
    w, h, x, y = map(int, found[-1])
    src_w, src_h = size
    if w < src_w * 0.98:                       # pillars as well: not a letterbox, leave it
        return None
    if not src_h * LETTERBOX_MIN_KEEP <= h <= src_h * (1 - LETTERBOX_MIN_TRIM):
        return None
    return src_w, h, 0, y


def detect_letterbox(path: Path, start: float, size: tuple) -> Optional[tuple]:
    """Black bars burned into the source (cutscenes, cinematic captures), measured over the clip's window.

    reset=0 keeps the widest picture seen, so one dark frame cannot shrink the crop.
    """
    proc = run(["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{max(0.0, start):.3f}", "-t", f"{LETTERBOX_SAMPLE_S:g}",
                "-i", str(path), "-vf", "fps=2,cropdetect=limit=0.09:round=2:reset=0", "-an", "-f", "null", "-"],
               timeout=120)
    return parse_cropdetect(proc.stderr, size)


def stream(info: dict, kind: str) -> Optional[dict]:
    return next((s for s in info.get("streams", []) if s.get("codec_type") == kind), None)


def duration(info: dict) -> float:
    try:
        return float(info.get("format", {}).get("duration", 0.0))
    except (TypeError, ValueError):
        return 0.0


def parse_rate(rate: str) -> float:
    try:
        num, _, den = str(rate).partition("/")
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def video_fps(info: dict) -> float:
    v = stream(info, "video") or {}
    return parse_rate(v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1")


def missing_tools() -> list[str]:
    missing = [t for t in ("ffmpeg", "ffprobe") if shutil.which(t) is None]
    if missing:
        return missing
    filters = run(["ffmpeg", "-hide_banner", "-filters"]).stdout
    names = {line.split()[1] for line in filters.splitlines() if len(line.split()) > 2}
    return [f"ffmpeg filter '{f}'" for f in REQUIRED_FILTERS if f not in names]
