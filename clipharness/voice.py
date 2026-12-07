"""Guide voice-over for format Shorts: "In GTA 6, if you want to ...", "What happens if ...?".

Speech is generated locally and free with Piper (neural TTS, voice model in assets/voices).
If Piper or its model is missing, Windows' built-in speech engine (SAPI) is used instead.

Each Short gets an intro line that states the format's promise in words (the same promise
the on-screen hook shows) and a short outro line asking viewers to follow the series. The
game audio dips under the voice (see render.py) so it stays clear.
"""
from __future__ import annotations

import functools
import logging
import os
import re
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)
LEAD_S = 0.2              # intro starts just after the first frame
TAIL_S = 0.4              # outro ends this long before the Short does
MIN_GAP_S = 1.0           # intro and outro never touch
SAPI_TIMEOUT_S = 60
SERIES_NOUN = {"what_if": "what ifs", "secret": "secrets", "location": "locations", "how_to": "guides",
               "mission": "missions"}
QUESTION = re.compile(r"^(what|can|how|why|is|are|does|do|will|would|should|where|who|which)\b", re.IGNORECASE)


class VoiceUnavailable(RuntimeError):
    """Neither Piper nor the Windows speech engine could speak a line."""


@dataclass(frozen=True)
class VoiceLine:
    path: Path
    duration: float
    text: str
    position: str            # start | end


def speakable(text: str) -> str:
    """Symbols a speech engine reads badly, as words."""
    s = (text or "").replace("&", " and ").replace("#", " number ").replace("/", " or ").replace("%", " percent")
    return " ".join(s.split())


def _no_leading_the(label: str) -> str:
    return re.sub(r"^the\s+", "", label, flags=re.IGNORECASE)


def guide_script(fmt, label: str, game: str) -> tuple[str, str]:
    """(intro, outro) spoken lines for one Short, built only from the item's label."""
    lab = speakable(label).rstrip(" ?.!")
    outro = f"Follow for more {game} {SERIES_NOUN.get(fmt.key, 'clips')}."
    if fmt.key == "what_if":
        intro = (f"{lab} in {game}? Let's find out." if QUESTION.match(lab)
                 else f"In {game}: {lab}. Watch what happens.")
    elif fmt.key == "secret":
        intro = f"In {game}, there's a secret most players never find: {lab}."
    elif fmt.key == "location":
        intro = (f"In {game}, here are the {_no_leading_the(lab)}." if re.search(r"\blocations?\b", lab, re.I)
                 else f"In {game}, if you want to find the {_no_leading_the(lab)}, here's exactly where to go.")
    elif fmt.key == "how_to":
        m = re.match(r"how to\s+(.+)", lab, re.IGNORECASE)
        intro = (f"In {game}, if you want to {m.group(1)}, here's how." if m
                 else f"In {game}, here's a quick guide: {lab}.")
    elif fmt.key == "mission":
        from clipharness.formats import mission_core   # formats imports nothing from voice; no cycle
        core = speakable(mission_core(label)).rstrip(" ?.!")   # before speakable: "100%" is guide noise
        intro = f"In {game}, here's how the {_no_leading_the(core)} mission ends."
    else:
        intro = f"In {game}: {lab}."
    return intro, outro


def place_lines(lines, total: float) -> list[tuple]:
    """[(path, start, end)] in output seconds: intro at the top, outro just before the end."""
    placed: list[tuple] = []
    intro_end = 0.0
    for line in lines:
        if line.position == "start":
            if LEAD_S + line.duration <= total:
                placed.append((line.path, LEAD_S, LEAD_S + line.duration))
                intro_end = LEAD_S + line.duration
    for line in lines:
        if line.position == "end":
            start = total - TAIL_S - line.duration
            if start >= intro_end + MIN_GAP_S:
                placed.append((line.path, start, start + line.duration))
    return placed


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


@functools.lru_cache(maxsize=2)
def _piper_voice(model: str):
    from piper import PiperVoice
    return PiperVoice.load(model)


def _speak_piper(text: str, out: Path, model: Path, length_scale: float) -> None:
    from piper import SynthesisConfig
    voice = _piper_voice(str(model))
    with wave.open(str(out), "wb") as w:
        voice.synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=length_scale))


# The text is passed through an environment variable, never pasted into the script (labels are untrusted).
_SAPI_SCRIPT = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$s.Rate = 1; $s.SetOutputToWaveFile($env:CLIPHARNESS_TTS_OUT); $s.Speak($env:CLIPHARNESS_TTS_TEXT); "
                "$s.Dispose()")


def _speak_sapi(text: str, out: Path) -> None:
    env = {**os.environ, "CLIPHARNESS_TTS_TEXT": text, "CLIPHARNESS_TTS_OUT": str(out)}
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SAPI_SCRIPT], env=env,
                   check=True, capture_output=True, timeout=SAPI_TIMEOUT_S)


def synthesize(text: str, out: Path, model: Optional[Path], length_scale: float = 0.92) -> float:
    """Speak `text` into a WAV file; returns its duration in seconds."""
    out.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    if model is not None and model.is_file():
        try:
            _speak_piper(text, out, model, length_scale)
            return wav_duration(out)
        except Exception as exc:  # broken install / model: fall back to Windows speech
            errors.append(f"piper: {exc}")
    else:
        errors.append(f"piper voice model not found: {model}")
    if os.name == "nt":
        try:
            _speak_sapi(text, out)
            return wav_duration(out)
        except (OSError, subprocess.SubprocessError, wave.Error, EOFError) as exc:
            errors.append(f"sapi: {exc}")
    raise VoiceUnavailable("; ".join(errors))


def guide_lines(fmt, label: str, game: str, work: Path, model: Optional[Path], tag: str,
                outro: bool = True, length_scale: float = 0.92) -> tuple:
    """Speak the intro (and outro) for one Short into `work`; returns VoiceLines."""
    intro_text, outro_text = guide_script(fmt, label, game)
    texts = [(intro_text, "start")] + ([(outro_text, "end")] if outro else [])
    lines = []
    for i, (text, position) in enumerate(texts):
        path = work / f"voice_{tag}_{i}.wav"
        lines.append(VoiceLine(path, synthesize(text, path, model, length_scale), text, position))
        log.info("voice-over (%s, %.1fs): %s", position, lines[-1].duration, text)
    return tuple(lines)
