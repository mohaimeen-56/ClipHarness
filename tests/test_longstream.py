"""Long-stream mode: clip count, peak picking, chat parsing, peak re-location."""
import json

import numpy as np

from clipharness.config import LongStreamConfig
from clipharness.games import select_games
from clipharness.longstream import (chat_curve, interest_curve, locate_peak, parse_chat_offsets, pick_peaks,
                                    target_clips)


def test_long_stream_gets_5_to_10_clips():
    ls = LongStreamConfig()
    assert target_clips(40 * 60, ls) == 5
    assert target_clips(3 * 3600, ls) == 9
    assert target_clips(11 * 3600, ls) == 10


def test_pick_peaks_respects_distance_and_window():
    curve = np.zeros(2000)
    curve[[100, 110, 900, 1500, 1990]] = [5, 6, 4, 3, 9]  # 1990 is in the excluded tail
    peaks = pick_peaks(curve, 0.5, k=5, min_distance_s=30, lo_s=10, hi_s=980)
    assert peaks[:3] == [55.0, 450.0, 750.0]
    assert 995.0 not in peaks and 50.0 not in peaks  # 100 is within 30 s of 110


def test_chat_offsets_and_curve_lag():
    lines = [json.dumps({"replayChatItemAction": {"videoOffsetTimeMsec": "16000"}}), "not json", "{}"]
    assert parse_chat_offsets(lines) == [16.0]
    c = chat_curve([16.0] * 50, 100)
    assert c[20] == c.max() and c[40] == 0  # 16 s - 6 s lag = 10 s = index 20 at 0.5 s hops


def test_interest_curve_adds_chat():
    e = np.full(400, -30.0)
    chat = np.zeros(400)
    chat[200] = 50
    z = interest_curve(e, chat, 0.5)
    assert int(np.argmax(z)) == 200


def test_locate_peak_searches_near_expected():
    e = np.full(120, -40.0)
    e[90] = -5.0   # real peak at 45 s, expected 40 s
    e[10] = 0.0    # louder, but outside the search window
    assert abs(locate_peak(e, 40.0, 8.0) - 45.0) <= 0.5


def test_gta6_matching_excludes_reactions_and_gta5():
    g = select_games(["GTA 6"])[0]
    assert g.matches("GTA 6 LIVE on PS5: Launch Day First Hours") == "gta 6"
    assert g.matches("Grand Theft Auto 6 | Part 5: Welcome to Vice City")
    assert g.matches("WOKE GTA 6 is BROKEN - Asmongold, xQc on GTA 6 Gameplay") is None
    assert g.matches("GTA 5 - Luxury Private Security Taxi Job") is None
    assert g.matches("COUNTDOWN LIVE 24/7 to GTA VI Release") is None
    assert g.matches("GTA VI gameplay walkthrough part 1") == "gta vi"
    # tags may mention GTA 5; exclusion is applied to the title only
    assert g.matches("gta 6 gta 5 gta v", check_exclude=False) == "gta 6"


def test_sparse_chat_cannot_swamp_audio():
    from clipharness.longstream import chat_z
    chat = np.zeros(1000)
    chat[500] = 1.0  # one message in a silent chat: MAD is 0
    z = chat_z(chat)
    assert z.max() <= 8.0 and z[500] == z.max()


def test_captions_follow_rendered_segments_without_music():
    from clipharness.shorts import without_slowmo
    from clipharness.models import Segment
    segs = (Segment(0, 10), Segment(10, 11, speed=0.5), Segment(11, 20))
    assert [s.speed for s in without_slowmo(segs)] == [1.0, 1.0, 1.0]


def test_stream_features_use_whole_stream_context():
    """A peak that is loud relative to a quiet stream must score higher than inside its own loud slice."""
    from clipharness.config import load_config
    from clipharness.longstream import stream_features
    from clipharness.models import Segment
    from clipharness.scoring import weighted_score
    cfg = load_config("config.example.yaml")
    stream = np.full(4000, -40.0)          # 2000 s of quiet stream at 0.5 s hops
    stream[2040:2120] = -10.0              # loud 40 s around t = 1020-1060 s
    stream[2080] = 0.0                     # the peak at 1040 s
    section = stream[2000:2120].copy()     # 60 s slice starting at 1000 s
    seg = Segment(10.0, 50.0)
    local = locate_peak(section, 40.0, 8.0)
    with_ctx = stream_features(cfg, seg, local, 1000.0, [], section, stream)
    without = stream_features(cfg, seg, local, 1000.0, [], section, None)
    assert weighted_score(with_ctx) > weighted_score(without)
