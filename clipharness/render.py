"""Build and run the FFmpeg edit: 9:16 reframe, grade, captions, ducked music, loudness."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

import logging

from clipharness.ffmpeg_utils import run

log = logging.getLogger(__name__)
OUT_W, OUT_H = 1080, 1920
ANTI_POP_FADE = 0.03
SLOWMO_EDGE_FADE = 0.25   # game audio fades out into (and back in after) a slow-motion beat
SLOWMO_RAMP = 0.3         # music swells up over this long when slow motion starts
INTERP_MAX_HEIGHT = 720   # motion interpolation runs at <= 720p (CPU), then scales back
FINAL_LIMIT_HEADROOM_DB = 2.0
# Blur-fill gameplay band sits this far below centre: a 3-4 line title bar at the top stays clear of it,
# and bottom captions land on the gameplay (as on the big GTA 6 Shorts channels).
FG_Y_SHIFT = 96
BGM_FADE_IN = 0.4
BGM_FADE_OUT = 1.2
# Motion-compensated interpolation: real in-between frames, so 0.5x does not stutter at 15 fps.
MINTERPOLATE = "minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
# Gentle bus compression: gunfire peaks otherwise pin loudnorm at the true-peak ceiling below -14 LUFS.
COMPRESSOR = "acompressor=threshold=-24dB:ratio=3:attack=5:release=120:makeup=3dB"
# Game audio (and the source narrator) dips about 15 dB while the guide voice speaks.
VOICE_DUCK = "sidechaincompress=threshold=0.015:ratio=12:attack=15:release=350"


@dataclass(frozen=True)
class RenderSpec:
    source: Path
    segments: tuple
    out_path: Path
    fps: int = 30
    layout: str = "blurfill"
    zoom: float = 1.12
    contrast: float = 1.05
    saturation: float = 1.08
    gamma: float = 1.0
    sharpen: float = 0.35
    lut_file: Optional[str] = None   # relative to the render cwd
    ass_file: Optional[str] = None   # relative to the render cwd
    bgm_file: Optional[Path] = None
    bgm_db: float = -20.0
    crf: int = 19
    preset: str = "medium"
    target_lufs: float = -14.0
    true_peak: float = -1.5
    src_size: Optional[tuple] = None  # (width, height) of the source, needed for punch-in zoom
    crop: Optional[tuple] = None      # (w, h, x, y): cinematic black bars cut off the source first
    gain_db: float = 0.0              # QC correction after loudnorm, followed by a true-peak limiter
    bgm_offset: float = 0.0           # seconds into the track where the music starts (drop alignment)
    slowmo_boost_db: float = 9.0      # music lift while the game audio is muted for slow motion
    smooth_slowmo: bool = True        # motion-interpolate slow segments
    voice: tuple = ()                 # guide voice-over: ((wav path, start second in the Short), ...)
    voice_gain_db: float = 2.0

    @property
    def mute_slowmo(self) -> bool:
        """Slow game audio sounds choppy: with music present, slow beats carry music only."""
        return self.bgm_file is not None

    def slowmo_windows(self) -> list:
        """(start, end) of each slow segment in OUTPUT time."""
        out, t = [], 0.0
        for seg in self.segments:
            if seg.speed < 1.0:
                out.append((round(t, 3), round(t + seg.out_duration, 3)))
            t += seg.out_duration
        return out

    @property
    def total(self) -> float:
        return sum(s.out_duration for s in self.segments)


def choose_fps(setting: Union[str, int], source_fps: float) -> int:
    if setting in (30, 60):
        return int(setting)
    return 60 if source_fps >= 50 else 30


def _even(x: float) -> int:
    return int(round(x / 2.0)) * 2


def _slow_steps(seg, spec: RenderSpec) -> list[str]:
    steps = [f"setpts=(PTS-STARTPTS)/{seg.speed:g}"]
    if not spec.smooth_slowmo:
        return steps
    if spec.src_size and spec.src_size[1] > INTERP_MAX_HEIGHT:
        w, h = spec.src_size
        return ([f"scale=-2:{INTERP_MAX_HEIGHT}"] + steps +
                [MINTERPOLATE.format(fps=spec.fps), f"scale={w}:{h}:flags=bicubic"])
    return steps + [MINTERPOLATE.format(fps=spec.fps)]


def _video_steps(seg, spec: RenderSpec) -> list[str]:
    steps = []
    size = spec.src_size
    if spec.crop:
        cw, ch, cx, cy = spec.crop
        steps.append(f"crop={cw}:{ch}:{cx}:{cy}")
        size = (cw, ch)
    if seg.zoom > 1.0 and not size:
        log.warning("punch-in skipped: source size unknown")
    if seg.zoom > 1.0 and size:
        w, h = size
        steps.append(f"scale={_even(w * seg.zoom)}:{_even(h * seg.zoom)},crop={w}:{h}")
    if seg.speed != 1.0:
        steps += _slow_steps(seg, spec)
    return steps + [f"fps={spec.fps}", "setsar=1", "format=yuv420p"]


def _edge_fades(spec: RenderSpec, i: int) -> tuple:
    """Longer fades next to a muted slow-motion beat, so the game audio breathes out, not clicks."""
    segs = spec.segments
    if not spec.mute_slowmo:
        return ANTI_POP_FADE, ANTI_POP_FADE
    fade_in = SLOWMO_EDGE_FADE if i > 0 and segs[i - 1].speed < 1.0 else ANTI_POP_FADE
    fade_out = SLOWMO_EDGE_FADE if i + 1 < len(segs) and segs[i + 1].speed < 1.0 else ANTI_POP_FADE
    half = segs[i].out_duration / 2
    return min(fade_in, half), min(fade_out, half)


def _segment_audio(spec: RenderSpec, i: int) -> str:
    seg = spec.segments[i]
    head = f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,"
    if seg.speed < 1.0 and spec.mute_slowmo:
        # Silence of the slowed length: the music bed carries the slow-motion beat.
        return (head + f"volume=0,apad=whole_dur={seg.out_duration:.3f},atrim=end={seg.out_duration:.3f},"
                f"asetpts=N/SR/TB[a{i}]")
    fade_in, fade_out = _edge_fades(spec, i)
    tempo = f"atempo={seg.speed:g}," if seg.speed != 1.0 else ""
    out_st = max(0.0, seg.out_duration - fade_out)
    return head + (f"{tempo}afade=t=in:st=0:d={fade_in:.3f},"
                   f"afade=t=out:st={out_st:.3f}:d={fade_out:.3f}[a{i}]")


def _segment_chains(spec: RenderSpec) -> list[str]:
    parts = []
    for i, seg in enumerate(spec.segments):
        parts.append(f"[{i}:v]{','.join(_video_steps(seg, spec))}[v{i}]")
        parts.append(_segment_audio(spec, i))
    n = len(spec.segments)
    if n > 1:
        parts.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[cv][ca]")
    else:
        parts.append("[v0]null[cv]")
        parts.append("[a0]anull[ca]")
    return parts


def _layout_chain(spec: RenderSpec) -> list[str]:
    if spec.layout == "crop":
        return [f"[cv]scale=-2:{OUT_H},crop={OUT_W}:{OUT_H}[base]"]
    fg_w = int(round(OUT_W * spec.zoom / 2.0) * 2)
    fg = f"scale={fg_w}:-2,crop={OUT_W}:ih" if fg_w > OUT_W else f"scale={OUT_W}:-2"
    if spec.crop:
        # Letterboxed picture is wider than 16:9: keep the band as tall as a 16:9 one would be.
        band_h = _even(fg_w * 9 / 16)
        fg = f"scale=-2:{band_h},crop={OUT_W}:ih"
    return [
        "[cv]split=2[bg][fg]",
        f"[bg]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},"
        "gblur=sigma=40,eq=brightness=-0.08:saturation=1.15[bgb]",
        f"[fg]{fg}[fgs]",
        f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2+{FG_Y_SHIFT}[base]",
    ]


def _finish_chain(spec: RenderSpec) -> str:
    steps = [f"lut3d=file={spec.lut_file}" if spec.lut_file
             else f"eq=contrast={spec.contrast:g}:saturation={spec.saturation:g}:gamma={spec.gamma:g}"]
    if spec.sharpen > 0:
        steps.append(f"unsharp=5:5:{spec.sharpen:g}")
    if spec.ass_file:
        steps.append(f"ass={spec.ass_file}")
    steps.append("format=yuv420p")
    return "[base]" + ",".join(steps) + "[vout]"


def _norm_chain(spec: RenderSpec) -> str:
    """Tame gunshot peaks, normalize to the target, then apply any QC gain under a true-peak limiter."""
    steps = [COMPRESSOR, f"loudnorm=I={spec.target_lufs:g}:TP={spec.true_peak:g}:LRA=11"]
    if spec.gain_db:
        limit = 10 ** (spec.true_peak / 20.0)
        steps.append(f"volume={spec.gain_db:g}dB,alimiter=limit={limit:.4f}:attack=2:release=50:level=disabled")
    # loudnorm works at 192 kHz; downsampling can overshoot. A final sample-peak limiter with extra
    # headroom keeps inter-sample (true) peaks under the ceiling.
    final = 10 ** ((spec.true_peak - FINAL_LIMIT_HEADROOM_DB) / 20.0)
    return ",".join(steps + ["aresample=48000",
                             f"alimiter=limit={final:.4f}:attack=1:release=60:level=disabled"])


def slowmo_gain_expr(windows: list, boost_db: float, ramp: float = SLOWMO_RAMP) -> str:
    """Per-frame music gain: 1 outside slow motion, ramping smoothly up to the boost inside it.

    Commas are escaped for the filtergraph.
    """
    if not windows or boost_db == 0:
        return "1"
    extra = 10 ** (boost_db / 20.0) - 1.0
    terms = [f"{extra:.4f}*clip(min((t{-(a - ramp):+.3f})/{ramp:g}\\,({b + ramp:.3f}-t)/{ramp:g})\\,0\\,1)"
             for a, b in windows]  # "+.3f" always writes one sign: t-19.700 or t+0.300, never t--
    return "1+" + "+".join(terms)


def _bgm_chain(spec: RenderSpec, n: int) -> str:
    fade_out_st = max(0.0, spec.total - BGM_FADE_OUT)
    trim = f"atrim=start={spec.bgm_offset:.3f},asetpts=PTS-STARTPTS," if spec.bgm_offset > 0 else ""
    return (f"[{n}:a]{trim}aresample=48000,aformat=channel_layouts=stereo,volume={spec.bgm_db:g}dB,"
            f"afade=t=in:st=0:d={BGM_FADE_IN},afade=t=out:st={fade_out_st:.3f}:d={BGM_FADE_OUT}[bgm]")


def _music_chain(spec: RenderSpec) -> list[str]:
    """Game audio + ducked music bed -> [music]."""
    n = len(spec.segments)
    gain = slowmo_gain_expr(spec.slowmo_windows() if spec.mute_slowmo else [], spec.slowmo_boost_db)
    return [
        "[ca]asplit=2[game][key]",
        _bgm_chain(spec, n),
        # Music ducks whenever game audio (shots, voice, explosions) is loud; during slow motion the
        # game is muted, so the music comes up to full and swells by slowmo_boost_db.
        "[bgm][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]",
        f"[duck]volume={gain}:eval=frame[duckb]",
        "[game][duckb]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[music]",
    ]


def _voice_first_input(spec: RenderSpec) -> int:
    return len(spec.segments) + (1 if spec.bgm_file is not None else 0)


def _voice_chain(spec: RenderSpec, mix: str) -> list[str]:
    """Guide voice lines placed at their times; everything under them dips while they speak -> [voiced]."""
    first = _voice_first_input(spec)
    parts, labels = [], []
    for k, (_, start) in enumerate(spec.voice):
        delay = int(round(max(0.0, start) * 1000))
        parts.append(f"[{first + k}:a]aresample=48000,aformat=channel_layouts=stereo,"
                     f"volume={spec.voice_gain_db:g}dB,adelay={delay}:all=1[vo{k}]")
        labels.append(f"[vo{k}]")
    if len(labels) > 1:
        parts.append("".join(labels) + f"amix=inputs={len(labels)}:duration=longest:dropout_transition=0:"
                     "normalize=0[vo]")
    else:
        parts.append(f"{labels[0]}anull[vo]")
    parts += ["[vo]asplit=2[vomix][vokey]",
              f"{mix}[vokey]{VOICE_DUCK}[under]",
              "[under][vomix]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[voiced]"]
    return parts


def _audio_chain(spec: RenderSpec) -> list[str]:
    parts: list[str] = []
    mix = "[ca]"
    if spec.bgm_file is not None:
        parts += _music_chain(spec)
        mix = "[music]"
    if spec.voice:
        parts += _voice_chain(spec, mix)
        mix = "[voiced]"
    return parts + [f"{mix}{_norm_chain(spec)}[aout]"]


def build_filtergraph(spec: RenderSpec) -> str:
    parts = _segment_chains(spec) + _layout_chain(spec) + [_finish_chain(spec)] + _audio_chain(spec)
    return ";".join(parts)


def build_command(spec: RenderSpec) -> list[str]:
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y"]
    for seg in spec.segments:
        cmd += ["-ss", f"{seg.start:.3f}", "-t", f"{seg.duration:.3f}", "-i", str(spec.source)]
    if spec.bgm_file is not None:
        cmd += ["-stream_loop", "-1", "-i", str(spec.bgm_file)]
    for path, _ in spec.voice:
        cmd += ["-i", str(path)]
    cmd += [
        "-filter_complex", build_filtergraph(spec),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-profile:v", "high", "-preset", spec.preset, "-crf", str(spec.crf),
        "-maxrate", "16M", "-bufsize", "32M", "-pix_fmt", "yuv420p",
        "-r", str(spec.fps), "-g", str(spec.fps * 2),
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-t", f"{spec.total:.3f}", str(spec.out_path),
    ]
    return cmd


def render(spec: RenderSpec, cwd: Path) -> Path:
    """Run the render with cwd set so relative ASS/LUT names need no path escaping."""
    run(build_command(spec), cwd=cwd)
    return spec.out_path
