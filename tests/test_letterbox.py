from pathlib import Path

from clipharness.ffmpeg_utils import parse_cropdetect
from clipharness.models import Segment
from clipharness.render import RenderSpec, build_filtergraph

LOG = ("[Parsed_cropdetect_0 @ 0] x1:0 x2:1919 y1:138 y2:941 w:1920 h:800 x:0 y:140 crop=1920:800:0:140\n"
       "[Parsed_cropdetect_0 @ 0] x1:0 x2:1919 y1:138 y2:941 w:1920 h:800 x:0 y:140 crop=1920:800:0:140\n")


def test_cinematic_bars_are_found():
    assert parse_cropdetect(LOG, (1920, 1080)) == (1920, 800, 0, 140)


def test_full_frame_or_tiny_bars_are_ignored():
    assert parse_cropdetect("crop=1920:1080:0:0", (1920, 1080)) is None
    assert parse_cropdetect("crop=1920:1056:0:12", (1920, 1080)) is None   # < 6 % trimmed: encoder edge


def test_dark_scene_false_positive_is_ignored():
    # A night scene can read as almost all "black": never crop away most of the picture.
    assert parse_cropdetect("crop=1920:320:0:380", (1920, 1080)) is None
    assert parse_cropdetect("crop=1200:800:360:140", (1920, 1080)) is None   # side pillars too: not letterbox
    assert parse_cropdetect("no crop lines", (1920, 1080)) is None


def _spec(**kw):
    base = dict(source=Path("s.mp4"), segments=(Segment(0, 20),), out_path=Path("o.mp4"), src_size=(1920, 1080))
    base.update(kw)
    return RenderSpec(**base)


def test_letterbox_is_cut_before_the_layout_and_the_band_keeps_its_height():
    g = build_filtergraph(_spec(crop=(1920, 800, 0, 140), zoom=1.6))
    assert "crop=1920:800:0:140" in g.split("[v0]")[0]
    assert "scale=-2:972,crop=1080:ih" in g


def test_no_crop_keeps_the_old_graph():
    assert "crop=1920:800" not in build_filtergraph(_spec(zoom=1.6))
