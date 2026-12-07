import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "channel_audit", Path(__file__).resolve().parent.parent / "scripts" / "channel_audit.py")
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)


def test_title_patterns():
    assert audit.pattern_of("GTA 6: What Happens If You Go To The Vercetti Estate Early?") == "what happens if"
    assert audit.pattern_of("Where to Find the Best Handguns in GTA 6") == "where to find"
    assert audit.pattern_of("GTA 6: Helicopter & Plane Locations in Kelly County") == "where to find"
    assert audit.pattern_of("The broken glider in GTA 6 (Most Players Miss This)") == "most players miss"
    assert audit.pattern_of("Rob the Vault in GTA 6 (Quick Guide)") == "how to / guide"
    assert audit.pattern_of("Grenade throw, instant kill!") == "other"


def test_report_groups_by_format_and_skips_hidden_counts():
    shorts = [{"id": "a", "title": "Where to Find X in GTA 6", "views": 1200},
              {"id": "b", "title": "Cash Stash in GTA 6 (Quick Guide)", "views": 3},
              {"id": "c", "title": "Fresh upload", "views": None}]
    report = audit.build_report("@chan", shorts, {"a": "location", "b": "how_to"})
    assert "Shorts with public views: 2 (of 3 listed)" in report
    assert "| location | 1 | 1200 |" in report
    assert "| how_to | 1 | 3 |" in report
    assert "Shorts at 1k+: 1; under 20: 1" in report


def test_empty_channel():
    assert "No Shorts with public view counts" in audit.build_report("@x", [], {})


def test_formats_by_video_missing_db(tmp_path):
    assert audit.formats_by_video(tmp_path / "none.db") == {}
