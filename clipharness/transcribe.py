"""Local speech-to-text with word timestamps (faster-whisper if installed, else openai-whisper)."""
from __future__ import annotations

import importlib.util
import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

from clipharness import progress
from clipharness.ffmpeg_utils import run
from clipharness.models import Segment, Word

log = logging.getLogger(__name__)


def available_backend() -> Optional[str]:
    for name in ("faster_whisper", "whisper"):
        if importlib.util.find_spec(name) is not None:
            return name
    return None


@lru_cache(maxsize=2)
def _model(backend: str, name: str):
    if backend == "faster_whisper":
        from faster_whisper import WhisperModel
        return WhisperModel(name, device="cpu", compute_type="int8")
    import whisper
    return whisper.load_model(name, device="cpu")


def _words(backend: str, model, wav: Path, language: Optional[str]) -> list[Word]:
    if backend == "faster_whisper":
        segments, _ = model.transcribe(str(wav), language=language, word_timestamps=True, vad_filter=True)
        return [Word(float(w.start), float(w.end), w.word.strip()) for s in segments for w in (s.words or [])]
    result = model.transcribe(str(wav), language=language, word_timestamps=True, fp16=False,
                              condition_on_previous_text=False)
    return [Word(float(w["start"]), float(w["end"]), str(w["word"]).strip())
            for s in result.get("segments", []) for w in s.get("words", [])]


def transcribe_segment(source: Path, seg: Segment, model_name: str, language: Optional[str],
                       workdir: Path) -> tuple:
    """Transcribe one window; returned word times are in source-video seconds."""
    progress.stage("transcribe", f"speech at {seg.start:.0f}s")
    backend = available_backend()
    if backend is None:
        return ()
    wav = workdir / f"asr_{int(seg.start * 1000)}.wav"
    run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-ss", f"{seg.start:.3f}", "-t", f"{seg.duration:.3f}",
         "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
    try:
        words = _words(backend, _model(backend, model_name), wav, language)
    finally:
        wav.unlink(missing_ok=True)
    return tuple(Word(round(w.start + seg.start, 3), round(w.end + seg.start, 3), w.text)
                 for w in words if w.text)
