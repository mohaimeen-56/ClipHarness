import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from clipharness import posting
from clipharness.cli import LockedError, pid_alive, run_lock
from clipharness.config import ConfigError, QCConfig, parse_config
from clipharness.metadata import hashtag
from clipharness.qc import next_loudness
from clipharness.scheduling import quota_day
from clipharness.state import State
from clipharness.uploaders import UploadError

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)


def _cfg(tmp_path):
    data = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    data["state_db"] = str(tmp_path / "s.db")
    data["publish"]["youtube"]["method"] = "api"  # quota accounting applies to the API path
    return parse_config(data, tmp_path)


def test_next_loudness_gain_correction():
    qc = QCConfig(target_lufs=-14, max_true_peak=-1.0)
    assert next_loudness(0.0, -1.5, -17.7, -1.6, qc) == (3.7, -1.5)       # too quiet: add gain
    assert next_loudness(3.7, -1.5, -15.0, -0.2, qc) == (4.7, -2.0)       # still quiet and peaky
    assert next_loudness(0.0, -1.5, -40.0, -9.0, qc) == (12.0, -1.5)      # gain is capped
    assert next_loudness(0.0, -1.5, -14.1, -1.5, qc) is None              # nothing worth changing
    assert next_loudness(0.0, -1.5, float("-inf"), None, qc) is None
    assert next_loudness(0.0, -1.5, None, None, qc) is None


def test_gain_adds_true_peak_limiter():
    from clipharness.models import Segment
    from clipharness.render import RenderSpec, build_filtergraph
    g = build_filtergraph(RenderSpec(source=Path("s.mp4"), segments=(Segment(0, 10),), out_path=Path("o.mp4"),
                                     gain_db=3.7))
    assert "acompressor" in g and "volume=3.7dB,alimiter=limit=0.8414" in g and "level=disabled" in g


def test_hashtag_keeps_unicode_letters():
    assert hashtag("Pokémon Scarlet") == "#PokémonScarlet"
    assert hashtag("snake_case game") == "#SnakeCaseGame"


def test_min_seconds_below_qc_floor_rejected():
    data = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    data["clip"]["min_seconds"] = 3
    with pytest.raises(ConfigError, match="min_seconds"):
        parse_config(data, ROOT)


def test_failed_credentials_do_not_burn_quota_and_cool_down(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    st = State(tmp_path / "s.db")
    st.add_clip("k", tmp_path / "a.mp4", {"title": "A", "description": "D", "tags": []}, {}, "ready")

    def fail_before_api(cfg, clip, charge):
        raise UploadError("no token")

    monkeypatch.setitem(posting._UPLOADERS, "youtube", fail_before_api)
    assert "failed" in posting.post_one(cfg, st, "youtube", NOW)
    assert st.quota_used("youtube", quota_day(NOW)) == 0
    assert "cooling down" in posting.post_one(cfg, st, "youtube", NOW + timedelta(minutes=30))


def test_quota_charged_when_api_reached(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    st = State(tmp_path / "s.db")
    st.add_clip("k", tmp_path / "a.mp4", {"title": "A", "description": "D", "tags": []}, {}, "ready")

    def ok_upload(cfg, clip, charge):
        charge()
        return "vid123"

    monkeypatch.setitem(posting._UPLOADERS, "youtube", ok_upload)
    assert "uploaded clip 1 as vid123 (private)" in posting.post_one(cfg, st, "youtube", NOW)
    assert st.quota_used("youtube", quota_day(NOW)) == cfg.publish.youtube.upload_cost


def test_pid_alive():
    assert pid_alive(os.getpid())
    assert not pid_alive(0)


def test_lock_held_by_live_pid_blocks_and_dead_pid_is_broken(tmp_path):
    lock = tmp_path / "run.lock"
    lock.write_text(str(os.getpid()), encoding="utf-8")
    with pytest.raises(LockedError):
        with run_lock(lock):
            pass
    lock.write_text("999999999", encoding="utf-8")  # no such process
    with run_lock(lock):
        assert lock.exists()
    assert not lock.exists()


def test_hopeless_skips_only_when_bar_unreachable(tmp_path):
    from dataclasses import replace

    from clipharness.models import Candidate, Segment
    from clipharness.pipeline import _hopeless, max_transcript_gain

    cfg = _cfg(tmp_path)
    cfg = replace(cfg, llm=replace(cfg.llm, provider="none"), clip=replace(cfg.clip, min_score=6.0))
    assert abs(max_transcript_gain() - 0.25) < 1e-9
    low = [Candidate(10.0, Segment(0, 15), {}, 4.84)]
    near = [Candidate(10.0, Segment(0, 15), {}, 5.9)]
    assert _hopeless(cfg, low)
    assert not _hopeless(cfg, near)
    assert _hopeless(cfg, [])
