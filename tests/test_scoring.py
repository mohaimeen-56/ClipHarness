import numpy as np

from clipharness.config import ClipConfig
from clipharness.models import Candidate, Segment
from clipharness.scoring import (
    WEIGHTS,
    build_segment,
    extract_features,
    find_peaks,
    keyword_hits,
    output_segments,
    select_top,
    weighted_score,
)

HOP = 0.5


def _energy_with_spikes(n=1200, spikes=(200, 600, 900), base=-35.0, spike=-8.0):
    rng = np.random.default_rng(0)
    e = base + rng.normal(0, 1.0, n)
    for s in spikes:
        e[s : s + 4] = spike
    return e


def test_weights_sum_to_one():
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


def test_find_peaks_returns_injected_spikes_strongest_first():
    e = _energy_with_spikes()
    e[600:604] = -2.0  # strongest
    peaks = find_peaks(e, HOP, min_distance_s=10, top_k=5, min_z=2.0)
    assert len(peaks) == 3
    assert abs(peaks[0] - 600 * HOP) <= 2 * HOP
    assert {round(p / HOP / 100) for p in peaks} == {2, 6, 9}


def test_find_peaks_respects_min_distance():
    e = _energy_with_spikes(spikes=(200, 210))
    peaks = find_peaks(e, HOP, min_distance_s=20, top_k=5, min_z=2.0)
    assert len(peaks) == 1


def test_find_peaks_flat_signal_returns_nothing():
    assert find_peaks(np.full(500, -30.0), HOP, 10, 5, 2.0) == []


def test_build_segment_uses_pre_and_post_roll():
    cfg = ClipConfig(min_seconds=10, max_seconds=45, pre_roll=9, post_roll=4, cold_open_tease=False)
    seg = build_segment(100.0, 600.0, cfg)
    assert seg == Segment(91.0, 104.0)


def test_build_segment_clamps_to_video_bounds_and_min_length():
    cfg = ClipConfig(min_seconds=15, max_seconds=45, pre_roll=9, post_roll=4, cold_open_tease=False)
    seg = build_segment(3.0, 600.0, cfg)
    assert seg.start == 0.0
    assert seg.duration >= 15
    seg_end = build_segment(598.0, 600.0, cfg)
    assert seg_end.end == 600.0
    assert seg_end.duration >= 15


def test_build_segment_leaves_room_for_tease():
    cfg = ClipConfig(min_seconds=15, max_seconds=20, pre_roll=30, post_roll=4,
                     cold_open_tease=True, tease_seconds=1.5)
    seg = build_segment(100.0, 600.0, cfg)
    assert seg.duration <= 20 - 1.5 + 1e-9
    assert seg.end == 104.0


def test_output_segments_tease_first_inside_main():
    cfg = ClipConfig(cold_open_tease=True, tease_seconds=1.5)
    main = Segment(91.0, 104.0)
    segs = output_segments(main, 100.0, cfg)
    assert len(segs) == 2
    tease = segs[0]
    assert abs(tease.duration - 1.5) < 1e-9
    assert main.start <= tease.start < 100.0 < tease.end <= main.end
    assert segs[1] == main


def test_output_segments_without_tease():
    cfg = ClipConfig(cold_open_tease=False)
    main = Segment(10.0, 30.0)
    assert output_segments(main, 20.0, cfg) == (main,)


def test_extract_features_range_and_strong_beats_weak():
    e = _energy_with_spikes(spikes=(200,))
    strong = extract_features(Segment(91, 104), 100.0, e, HOP, scene_times=[95, 98, 100, 101], keyword_hits=2, tease=True)
    weak = extract_features(Segment(391, 404), 400.0, e, HOP, scene_times=[], keyword_hits=0, tease=True)
    assert set(strong) == set(WEIGHTS)
    assert all(0.0 <= v <= 10.0 for v in strong.values())
    assert weighted_score(strong) > weighted_score(weak)


def test_extract_features_no_transcript_is_neutral_rewatch():
    e = _energy_with_spikes(spikes=(200,))
    f = extract_features(Segment(91, 104), 100.0, e, HOP, scene_times=[], keyword_hits=None, tease=False)
    assert f["rewatch"] == 5.0


def test_weighted_score_bounds():
    assert weighted_score({k: 10.0 for k in WEIGHTS}) == 10.0
    assert weighted_score({k: 0.0 for k in WEIGHTS}) == 0.0


def _cand(peak, score):
    return Candidate(peak=peak, segment=Segment(peak - 9, peak + 4), features={}, score=score)


def test_select_top_threshold_overlap_and_order():
    cands = [_cand(100, 8.0), _cand(105, 9.0), _cand(300, 7.0), _cand(500, 5.0)]
    picked = select_top(cands, k=3, min_score=6.0, min_gap=20)
    assert [c.peak for c in picked] == [105, 300]


def test_keyword_hits_counts_phrases_case_insensitive():
    assert keyword_hits("NO WAY no way, let's go!", ["no way", "let's go", "ace"]) == 3
    assert keyword_hits("", ["no way"]) == 0
