from pathlib import Path

from clipharness.models import Segment
from clipharness.render import RenderSpec, build_command, build_filtergraph, choose_fps


def _spec(**kw):
    base = dict(
        source=Path("C:/v/src.mp4"),
        segments=(Segment(99.4, 100.9), Segment(91.0, 104.0)),
        out_path=Path("C:/o/short.mp4"),
        fps=60,
    )
    base.update(kw)
    return RenderSpec(**base)


def test_choose_fps():
    assert choose_fps("auto", 59.94) == 60
    assert choose_fps("auto", 29.97) == 30
    assert choose_fps("auto", 0) == 30
    assert choose_fps(30, 60) == 30


def test_filtergraph_concats_segments():
    g = build_filtergraph(_spec())
    assert "concat=n=2:v=1:a=1" in g
    assert "afade=t=in" in g and "afade=t=out" in g


def test_single_segment_has_no_concat():
    g = build_filtergraph(_spec(segments=(Segment(0, 20),)))
    assert "concat" not in g


def test_blurfill_layout_and_grade():
    g = build_filtergraph(_spec(layout="blurfill", zoom=1.1))
    assert "gblur" in g and "overlay" in g
    assert "scale=1188:-2" in g and "crop=1080:ih" in g
    assert "eq=contrast=" in g


def test_blurfill_band_sits_below_the_title_bar():
    # A 3-4 line title at the top must not cover the gameplay; captions may sit on the gameplay.
    g = build_filtergraph(_spec(layout="blurfill", zoom=1.6))
    assert "overlay=(W-w)/2:(H-h)/2+96" in g


def test_crop_layout():
    g = build_filtergraph(_spec(layout="crop"))
    assert "crop=1080:1920" in g and "gblur" not in g


def test_lut_replaces_eq_and_captions_added():
    g = build_filtergraph(_spec(lut_file="grade.cube", ass_file="subs.ass"))
    assert "lut3d=file=grade.cube" in g and "eq=contrast" not in g
    assert "ass=subs.ass" in g


def test_bgm_is_ducked_under_game_audio():
    g = build_filtergraph(_spec(bgm_file=Path("C:/m/song.mp3"), bgm_db=-20))
    assert "[2:a]" in g  # bgm is input after the 2 segment inputs
    assert "sidechaincompress" in g and "volume=-20" in g
    assert "loudnorm=I=-14" in g


def test_command_encoding_flags():
    cmd = build_command(_spec(bgm_file=Path("C:/m/song.mp3")))
    joined = " ".join(cmd)
    for flag in ("-c:v libx264", "-profile:v high", "-pix_fmt yuv420p", "-c:a aac", "-b:a 192k",
                 "-ar 48000", "-movflags +faststart", "-colorspace bt709", "-r 60"):
        assert flag in joined
    assert cmd.count("-i") == 3
    assert "-stream_loop" in cmd
    assert cmd[-1].endswith("short.mp4")
    t = float(cmd[cmd.index("-t", cmd.index("-filter_complex")) + 1])
    assert abs(t - (1.5 + 13.0)) < 1e-6
