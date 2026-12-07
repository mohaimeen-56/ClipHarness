"""Measured signals: loudness curve over the whole video, scene cuts per window."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from clipharness.ffmpeg_utils import MediaError, run
from clipharness.models import Segment

ANALYSIS_SR = 8000
_SCD_TIME = re.compile(r"lavfi\.scd\.time:\s*([\d.]+)")
_READ_HOPS = 2000


def audio_energy_db(path: Path, hop: float = 0.5, sr: int = ANALYSIS_SR) -> np.ndarray:
    """RMS loudness (dBFS) per `hop` seconds, streamed so multi-hour VODs fit in memory."""
    hop_n = max(1, int(sr * hop))
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
           "-f", "f32le", "-"]
    out: list[np.ndarray] = []
    leftover = np.empty(0, dtype=np.float32)
    # stderr goes to a temp file (not a pipe) so a chatty ffmpeg can never deadlock us.
    with tempfile.TemporaryFile() as errf:
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf)
        except FileNotFoundError as exc:
            raise MediaError("ffmpeg not found on PATH") from exc
        try:
            assert proc.stdout is not None
            while True:
                chunk = proc.stdout.read(hop_n * 4 * _READ_HOPS)
                if not chunk:
                    break
                samples = np.concatenate([leftover, np.frombuffer(chunk[: len(chunk) // 4 * 4], dtype=np.float32)])
                whole = samples.size // hop_n * hop_n
                if whole:
                    frames = samples[:whole].reshape(-1, hop_n)
                    out.append(20 * np.log10(np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1)) + 1e-9))
                leftover = samples[whole:]
            code = proc.wait(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if proc.stdout:
                proc.stdout.close()
        if code != 0:
            errf.seek(0)
            raise MediaError(f"audio analysis failed: {errf.read().decode('utf-8', 'replace')[-800:]}")
    if not out:
        raise MediaError(f"no audio decoded from {path}")
    return np.concatenate(out)


def parse_scdet(text: str) -> list[float]:
    return [float(t) for t in _SCD_TIME.findall(text)]


def scene_changes(path: Path, seg: Segment, threshold: float) -> list[float]:
    """Scene-cut times (source seconds) inside one window, at low resolution for speed."""
    proc = run(["ffmpeg", "-hide_banner", "-nostdin", "-ss", f"{seg.start:.3f}", "-t", f"{seg.duration:.3f}",
                "-i", str(path), "-an", "-vf", f"fps=6,scale=320:-2,scdet=threshold={threshold:g}",
                "-f", "null", "-"])
    return [round(seg.start + t, 3) for t in parse_scdet(proc.stderr)]
