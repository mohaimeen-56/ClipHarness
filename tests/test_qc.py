from clipharness.config import QCConfig
from clipharness.qc import (
    check_spec,
    evaluate,
    parse_blackdetect,
    parse_freezedetect,
    parse_loudnorm,
    parse_silencedetect,
)

DETECT_LOG = """
[blackdetect @ 0x1] black_start:0 black_end:0.5 black_duration:0.5
[silencedetect @ 0x2] silence_start: 10.2
[silencedetect @ 0x2] silence_end: 14.0 | silence_duration: 3.8
[silencedetect @ 0x2] silence_start: 20
[freezedetect @ 0x3] lavfi.freezedetect.freeze_start: 5
[freezedetect @ 0x3] lavfi.freezedetect.freeze_duration: 3
[freezedetect @ 0x3] lavfi.freezedetect.freeze_end: 8
[Parsed_loudnorm_0 @ 0x4]
{
	"input_i" : "-14.40",
	"input_tp" : "-1.60",
	"input_lra" : "6.00",
	"input_thresh" : "-24.6"
}
"""

GOOD_PROBE = {
    "format": {"duration": "30.0"},
    "streams": [
        {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920,
         "pix_fmt": "yuv420p", "avg_frame_rate": "60/1"},
        {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2},
    ],
}


def test_parsers():
    assert parse_blackdetect(DETECT_LOG) == [(0.0, 0.5, 0.5)]
    assert parse_silencedetect(DETECT_LOG, total=22.0) == [(10.2, 14.0, 3.8), (20.0, 22.0, 2.0)]
    assert parse_freezedetect(DETECT_LOG, total=30.0) == [(5.0, 8.0, 3.0)]
    assert parse_loudnorm(DETECT_LOG) == {"input_i": -14.4, "input_tp": -1.6, "input_lra": 6.0, "input_thresh": -24.6}


def test_parse_loudnorm_missing():
    assert parse_loudnorm("nothing here") == {}


def test_check_spec_good():
    assert check_spec(GOOD_PROBE, QCConfig()) == []


def test_check_spec_bad():
    bad = {
        "format": {"duration": "75"},
        "streams": [{"codec_type": "video", "codec_name": "hevc", "width": 1920, "height": 1080,
                     "pix_fmt": "yuv420p10le", "avg_frame_rate": "24/1"}],
    }
    issues = check_spec(bad, QCConfig())
    text = " ".join(issues)
    for word in ("1080x1920", "h264", "yuv420p", "fps", "audio", "duration"):
        assert word in text


def test_evaluate_flags_black_dead_air_freeze():
    report = evaluate(GOOD_PROBE, DETECT_LOG, QCConfig())
    assert not report.passed
    joined = " ".join(report.issues)
    assert "black" in joined and "dead air" in joined and "frozen" in joined
    assert report.metrics["lufs"] == -14.4


def test_evaluate_passes_clean():
    clean = '{\n "input_i" : "-14.1",\n "input_tp" : "-1.5"\n}'
    report = evaluate(GOOD_PROBE, clean, QCConfig())
    assert report.passed, report.issues


def test_evaluate_loudness_out_of_range():
    loud = '{\n "input_i" : "-9.0",\n "input_tp" : "0.2"\n}'
    report = evaluate(GOOD_PROBE, loud, QCConfig())
    assert not report.passed
    assert any("loudness" in i for i in report.issues)
    assert any("true peak" in i for i in report.issues)
