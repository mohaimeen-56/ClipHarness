from datetime import datetime, timedelta, timezone

from clipharness.config import PublishConfig, YouTubeConfig
from clipharness.scheduling import can_post, is_due, quota_allows, quota_day
from clipharness.state import State

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
PUB = PublishConfig(made_for_kids=False, post_interval_hours=4, max_posts_per_day=3)


def test_is_due():
    assert is_due(NOW, None, 6)
    assert not is_due(NOW, NOW - timedelta(hours=5), 6)
    assert is_due(NOW, NOW - timedelta(hours=6), 6)


def test_can_post_interval_and_cap():
    assert can_post(NOW, None, 0, PUB)[0]
    ok, why = can_post(NOW, NOW - timedelta(hours=1), 0, PUB)
    assert not ok and "interval" in why
    ok, why = can_post(NOW, NOW - timedelta(hours=5), 3, PUB)
    assert not ok and "daily" in why


def test_quota():
    yt = YouTubeConfig(daily_quota=10000, upload_cost=1600)
    assert quota_allows(8000, yt)
    assert not quota_allows(8500, yt)


def test_quota_day_is_pacific_ish():
    assert quota_day(datetime(2026, 11, 21, 7, 0, tzinfo=timezone.utc)) == "2026-11-20"
    assert quota_day(datetime(2026, 11, 21, 9, 0, tzinfo=timezone.utc)) == "2026-11-21"


def test_state_roundtrip(tmp_path):
    st = State(tmp_path / "s.db")
    assert not st.seen("yt:abc")
    st.mark_seen("yt:abc", "https://x", "Title")
    assert st.seen("yt:abc")

    c1 = st.add_clip("yt:abc", tmp_path / "a.mp4", {"title": "A"}, {"passed": True}, "ready")
    c2 = st.add_clip("yt:abc", tmp_path / "b.mp4", {"title": "B"}, {"passed": True}, "ready")
    st.add_clip("yt:abc", tmp_path / "c.mp4", {"title": "C"}, {"passed": False}, "qc_failed")
    assert st.next_ready_clip("youtube")["id"] == c1

    st.record_upload(c1, "youtube", "vid1", "uploaded", None, NOW)
    assert st.next_ready_clip("youtube")["id"] == c2
    assert st.next_ready_clip("facebook")["id"] == c1
    assert st.uploads_on_day("youtube", NOW.date().isoformat()) == 1
    assert st.last_upload_at("youtube") == NOW

    st.record_upload(c2, "youtube", None, "failed", "boom", NOW)
    assert st.next_ready_clip("youtube")["id"] == c2  # failures are retried
    assert st.uploads_on_day("youtube", NOW.date().isoformat()) == 1

    st.add_quota("youtube", "2026-11-21", 1600)
    st.add_quota("youtube", "2026-11-21", 1600)
    assert st.quota_used("youtube", "2026-11-21") == 3200

    st.set_kv("last_harvest", NOW.isoformat())
    assert st.get_kv("last_harvest") == NOW.isoformat()
    assert st.episode_count() == 3
