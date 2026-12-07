"""Slow motion: source audio muted and music swells in, smooth (interpolated) frames."""
from pathlib import Path

from clipharness.models import Segment
from clipharness.render import RenderSpec, build_command, build_filtergraph, slowmo_gain_expr

SEGS = (Segment(10.0, 30.0), Segment(30.0, 31.2, speed=0.5, zoom=1.15), Segment(31.2, 36.0))


def _spec(**kw):
    return RenderSpec(source=Path("s.mp4"), segments=SEGS, out_path=Path("o.mp4"), fps=30,
                      src_size=(1920, 1080), **kw)


def test_slowmo_windows_are_in_output_time():
    assert _spec().slowmo_windows() == [(20.0, 22.4)]


def test_with_music_the_slow_segment_has_no_source_audio():
    g = build_filtergraph(_spec(bgm_file=Path("m.m4a")))
    slow_audio = next(p for p in g.split(";") if p.startswith("[1:a]"))
    assert "volume=0" in slow_audio and "apad=whole_dur=2.400" in slow_audio
    assert "atempo" not in g  # nothing is time-stretched, so nothing sounds choppy


def test_game_audio_fades_into_and_out_of_the_slow_beat():
    g = build_filtergraph(_spec(bgm_file=Path("m.m4a")))
    before = next(p for p in g.split(";") if p.startswith("[0:a]"))
    after = next(p for p in g.split(";") if p.startswith("[2:a]"))
    assert "afade=t=out:st=19.750:d=0.250" in before
    assert "afade=t=in:st=0:d=0.250" in after


def test_music_swells_during_slowmo_and_starts_at_offset():
    g = build_filtergraph(_spec(bgm_file=Path("m.m4a"), bgm_offset=42.5, slowmo_boost_db=9.0))
    assert "[3:a]atrim=start=42.500,asetpts=PTS-STARTPTS" in g
    assert "[duck]volume=1+" in g and ":eval=frame[duckb]" in g
    assert "afade=t=out" in g


def test_gain_expr_escapes_commas_and_ramps():
    e = slowmo_gain_expr([(20.0, 22.4)], 9.0, ramp=0.3)
    assert e.startswith(r"1+1.8184*clip(min((t-19.700)/0.3\,(22.700-t)/0.3)\,0\,1)")
    assert slowmo_gain_expr([], 9.0) == "1"


def test_slow_segment_is_motion_interpolated():
    g = build_filtergraph(_spec(bgm_file=Path("m.m4a")))
    assert "minterpolate=fps=30:mi_mode=mci" in g
    assert "minterpolate" not in build_filtergraph(_spec(smooth_slowmo=False))


def test_music_input_is_looped():
    cmd = build_command(_spec(bgm_file=Path("m.m4a")))
    i = cmd.index("m.m4a")
    assert cmd[i - 3:i] == ["-stream_loop", "-1", "-i"]


def test_gain_expr_slowmo_at_time_zero_has_single_sign():
    e = slowmo_gain_expr([(0.0, 2.0)], 9.0, ramp=0.3)
    assert "(t+0.300)" in e and "--" not in e and "+-" not in e
