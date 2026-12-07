import os
import time
from pathlib import Path

from clipharness.retention import old_output_folders, prune_output, prune_work, unposted_folders

DAY = 86400.0


def _folder(root: Path, name: str, age_days: float) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "short.mp4").write_bytes(b"v")
    t = time.time() - age_days * DAY
    os.utime(d / "short.mp4", (t, t))
    os.utime(d, (t, t))
    return d


def test_keeps_newest_n_and_every_unposted_clip(tmp_path):
    folders = [_folder(tmp_path, f"202612{i:02d}_youtube_x_{i}_e{i}", 30 - i) for i in range(1, 16)]
    queued = folders[0]                      # oldest, but still waiting to post
    old = old_output_folders(tmp_path, keep=10, protected={queued.resolve()})
    names = {p.name for p in old}
    assert len(old) == 4                     # 15 folders - 10 newest - 1 protected
    assert queued.name not in names
    assert all(f.name not in names for f in folders[-10:])


def test_only_pipeline_folders_are_considered(tmp_path):
    _folder(tmp_path, "20261201_youtube_a_1_e1", 9)
    (tmp_path / "my_notes").mkdir()            # not a ClipHarness render folder
    (tmp_path / "keep.txt").write_text("x")
    assert old_output_folders(tmp_path, keep=0, protected=set()) == [tmp_path / "20261201_youtube_a_1_e1"]


def test_prune_output_deletes_and_reports(tmp_path):
    for i in range(1, 6):
        _folder(tmp_path, f"2026120{i}_youtube_x_{i}_e{i}", 10 - i)
    removed = prune_output(tmp_path, keep=2, protected=set())
    assert len(removed) == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == ["20261204_youtube_x_4_e4", "20261205_youtube_x_5_e5"]


def test_unposted_folders_protects_ready_and_review_clips_without_a_link(tmp_path):
    clips = [
        {"path": str(tmp_path / "a" / "short.mp4"), "status": "ready", "link": None},
        {"path": str(tmp_path / "b" / "short.mp4"), "status": "ready", "link": "https://youtube.com/shorts/x"},
        {"path": str(tmp_path / "c" / "short.mp4"), "status": "review", "link": None},
        {"path": str(tmp_path / "d" / "short.mp4"), "status": "qc_failed", "link": None},
    ]
    assert unposted_folders(clips) == {(tmp_path / "a").resolve(), (tmp_path / "c").resolve()}


def test_prune_work_removes_only_stale_entries(tmp_path):
    stale = tmp_path / "youtube_old"
    stale.mkdir()
    (stale / "src.mp4").write_bytes(b"x")
    fresh = tmp_path / "youtube_now"
    fresh.mkdir()
    old_file = tmp_path / "test.png"
    old_file.write_bytes(b"x")
    t = time.time() - 2 * DAY
    for p in (stale / "src.mp4", stale, old_file):
        os.utime(p, (t, t))
    removed = prune_work(tmp_path, max_age_hours=24, now=time.time())
    assert {p.name for p in removed} == {"youtube_old", "test.png"}
    assert fresh.exists()


def test_missing_folders_are_fine(tmp_path):
    assert prune_output(tmp_path / "none", keep=10, protected=set()) == []
    assert prune_work(tmp_path / "none", max_age_hours=24, now=time.time()) == []


def test_config_has_retention_defaults_and_validates(tmp_path):
    import pytest
    from clipharness.config import ConfigError, parse_config
    base = {"publish": {"made_for_kids": False}}
    cfg = parse_config(base, tmp_path)
    assert cfg.retention.keep_shorts == 10 and cfg.retention.work_max_age_hours == 24 and cfg.retention.enabled
    with pytest.raises(ConfigError):
        parse_config({**base, "retention": {"keep_shorts": 0}}, tmp_path)
