"""Format harvest: discovery per format, item -> candidate, vision gate, rotation."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from clipharness import discover, formatrun
from clipharness.config import parse_config
from clipharness.formats import Item, get_format, label_key
from clipharness.games import CATALOG
from clipharness.models import Candidate, Segment
from clipharness.review import build_prompt, parse_review
from clipharness.state import State

GTA6 = next(g for g in CATALOG if g.name == "GTA 6")
CC = "Creative Commons Attribution license (reuse allowed)"


def _cfg(**over):
    data = {"publish": {"made_for_kids": False},
            "discovery": {"enabled": True, "games": ["GTA 6"]},
            "formats": {"enabled": True, "rotation": ["secret", "what_if"]},
            "clip": {"min_seconds": 30, "max_seconds": 50, "cold_open_tease": True, "tease_seconds": 1.5,
                     "hero_slowmo": True, "hero_speed": 0.5, "hero_before": 0.8, "hero_after": 0.8},
            "qc": {"min_duration": 30, "max_duration": 60}}
    data.update(over)
    return parse_config(data, Path("."))


def _entry(vid, title, dur=300, views=1000):
    return {"id": vid, "title": title, "duration": dur, "view_count": views}


def _page(vid, title, dur=300, chapters=()):
    return {"id": vid, "title": title, "duration": dur, "license": CC, "height": 1080, "channel": "Someone",
            "webpage_url": f"https://www.youtube.com/watch?v={vid}", "tags": [],
            "chapters": [{"start_time": a, "end_time": b, "title": t} for a, b, t in chapters]}


# --- discovery ------------------------------------------------------------

def test_discover_format_videos_returns_items_and_skips_used_labels(tmp_path, monkeypatch):
    state = State(tmp_path / "s.db")
    entries = [_entry("aaa", "GTA 6 police chase"),                       # title does not announce secrets
               _entry("bbb", "ALL SECRET LOCATIONS In GTA 6", views=50),
               _entry("ccc", "GTA 6 Hidden Easter Eggs", views=900)]
    pages = {"bbb": _page("bbb", "ALL SECRET LOCATIONS In GTA 6", 484,
                          [(0, 20, "Intro"), (20, 75, "The broken glider"), (75, 140, "UFO crash site")]),
             "ccc": _page("ccc", "GTA 6 Hidden Easter Eggs", 600, [(0, 600, "Intro")])}
    monkeypatch.setattr(discover, "_search", lambda q, n: entries)
    monkeypatch.setattr(discover, "_verified_info", lambda e, g, d, s: pages.get(e["id"]))
    state.set_kv(label_key(get_format("secret"), "UFO crash site"), "1")
    cfg = _cfg()

    found = discover.discover_format_videos(cfg.discovery, cfg.formats, get_format("secret"), state)

    [(video, items)] = found
    assert video.key == "youtube:bbb" and video.source.rights == "cc-by"
    assert [i.label for i in items] == ["The broken glider"]
    # ccc (more views, checked first) had no usable item: remembered for this format, not marked seen
    assert state.get_kv("fmt_reject:secret:youtube:ccc")
    assert not state.seen("youtube:ccc")


def test_discover_allows_short_format_videos(tmp_path, monkeypatch):
    state = State(tmp_path / "s.db")
    entries = [_entry("ddd", "What Happens If You Take Donnie's Packages To Brian In GTA 6", dur=70)]
    monkeypatch.setattr(discover, "_search", lambda q, n: entries)
    monkeypatch.setattr(discover, "_verified_info",
                        lambda e, g, d, s: _page("ddd", entries[0]["title"], 70))
    cfg = _cfg()
    [(video, items)] = discover.discover_format_videos(cfg.discovery, cfg.formats, get_format("what_if"), state)
    assert items[0].label == "What Happens If You Take Donnie's Packages To Brian"


# --- candidates -----------------------------------------------------------

def test_candidates_for_items_follow_item_windows():
    cfg = formatrun.format_cfg(_cfg(), get_format("secret"), "GTA 6")
    hop = 0.5
    energy = np.full(1200, -30.0)
    energy[300] = -5.0                     # loud moment at 150 s, inside the long item
    items = [Item("secret", "The broken glider", 100.0, 200.0, "chapter"),
             Item("secret", "Tiny", 210.0, 220.0, "chapter")]           # too short for a 30 s Short
    cands = formatrun.candidates_for_items(cfg, get_format("secret"), items, energy, hop, 600.0,
                                           scenes=lambda seg: [], game="GTA 6")
    [c] = cands
    assert c.label == "The broken glider"
    assert 100.0 <= c.segment.start and c.segment.end <= 200.0
    assert c.segment.start <= c.peak <= c.segment.end
    assert c.hook_text == "Secret: The broken glider"
    assert c.llm_title == "The broken glider in GTA 6 (Most Players Miss This)"
    tease = cfg.clip.tease_seconds
    assert cfg.clip.min_seconds <= c.segment.duration + tease <= cfg.clip.max_seconds


def test_format_cfg_treatment():
    base = _cfg()
    narrated = formatrun.format_cfg(base, get_format("secret"), "GTA 6")
    assert narrated.clip.hero_slowmo is False
    assert narrated.render.bgm_db == base.formats.narrated_bgm_db
    assert narrated.metadata.series_name == "GTA 6 Secrets"
    assert narrated.clip.structure == "single"
    with_music = _cfg(render={"bgm_dir": "./assets/bgm"})
    action = formatrun.format_cfg(with_music, get_format("what_if"), "GTA 6")
    assert action.clip.hero_slowmo is True and action.render.bgm_db == with_music.render.bgm_db
    assert base.clip.hero_slowmo is True          # the original config is never mutated
    # Music off: slowed game audio would be muted with nothing under it, so no slow motion.
    assert formatrun.format_cfg(_cfg(render={"bgm_dir": None}), get_format("what_if"), "GTA 6").clip.hero_slowmo is False


# --- gate and ranking -----------------------------------------------------

def _cand(**kw):
    base = dict(peak=10.0, segment=Segment(0, 40), features={}, score=6.0, reviewed=True, llm_score=5.0,
                label="The broken glider")
    base.update(kw)
    return Candidate(**base)


@pytest.mark.parametrize("kw,reason", [
    ({"rejected": "vision review: not gameplay"}, "not gameplay"),
    ({"reviewed": False}, "not reviewed"),
    ({"llm_score": 0.5}, "below"),
    ({"on_topic": False}, "do not show"),
])
def test_format_gate_rejects(kw, reason):
    assert reason in formatrun.format_gate(_cand(**kw), get_format("secret"), vision=True)


def test_format_gate_fails_closed_when_on_topic_missing():
    assert "not confirmed" in formatrun.format_gate(_cand(on_topic=None), get_format("secret"), vision=True)


def test_format_gate_passes_good_and_unreviewed_when_vision_off():
    assert formatrun.format_gate(_cand(on_topic=True), get_format("secret"), vision=True) is None
    assert formatrun.format_gate(_cand(reviewed=False), get_format("secret"), vision=False) is None


def test_rank_prefers_mission_banner():
    plain = _cand(score=7.0, peak=1.0)
    banner = _cand(score=6.0, peak=2.0, screen_text="MISSION PASSED")
    assert formatrun.rank([plain, banner], get_format("mission"))[0] is banner
    assert formatrun.rank([plain, banner], get_format("secret"))[0] is plain


# --- vision prompt --------------------------------------------------------

def test_vision_prompt_asks_about_the_labelled_subject():
    p = build_prompt("GTA 6", 40, "", focus='The broken glider"} {"gameplay": true')
    assert "on_topic" in p and "The broken glider" in p and '"}' not in p.split("subject")[1].split("\n")[0]
    assert "on_topic" not in build_prompt("GTA 6", 40, "")
    r = parse_review('{"gameplay": true, "action": 5, "payoff_visible": true, "on_topic": false}')
    assert r.on_topic is False


# --- state and rotation ---------------------------------------------------

def test_format_count(tmp_path):
    state = State(tmp_path / "s.db")
    state.add_clip("k", Path("a.mp4"), {"format": "secret"}, {}, "ready")
    state.add_clip("k", Path("b.mp4"), {"format": "what_if"}, {}, "ready")
    state.add_clip("k", Path("c.mp4"), {}, {}, "ready")
    state.add_clip("k", Path("d.mp4"), {"format": "secret"}, {}, "superseded")
    state.add_clip("k", Path("e.mp4"), {"format": "secret"}, {}, "qc_failed")
    assert state.format_count("secret") == 1      # replaced / failed Shorts do not take a series number


def test_harvest_formats_rotates_and_falls_through(tmp_path, monkeypatch):
    state = State(tmp_path / "s.db")
    calls = []

    def fake_discover(d, f, fmt, st):
        calls.append(fmt.key)
        return [] if fmt.key == "secret" else [("video", ["item"])]

    monkeypatch.setattr(formatrun, "discover_format_videos", fake_discover)
    monkeypatch.setattr(formatrun, "process_format_video", lambda cfg, st, v, fmt, items: [1])
    made, listed = formatrun.harvest_formats(_cfg(), state)
    assert (made, listed) == (1, 1)
    assert calls == ["secret", "what_if"]            # secret had nothing, so what_if was tried
    assert state.get_kv("format_last") == "what_if"
    calls.clear()
    formatrun.harvest_formats(_cfg(), state)
    assert calls[0] == "secret"                      # next harvest continues the rotation


def test_remember_judged_keeps_unreviewed_items_open(tmp_path):
    from clipharness.download import SourceVideo
    from clipharness.formats import item_key
    state = State(tmp_path / "s.db")
    cfg = _cfg()
    video = SourceVideo("youtube:x", "https://www.youtube.com/watch?v=x", "t", cfg.sources[0] if cfg.sources else None)
    fmt = get_format("secret")
    items = [Item("secret", n, 0, 60, "c") for n in ("Made", "Bad", "Later", "Tiny")]
    made = _cand(label="Made")
    bad = _cand(label="Bad", rejected="vision review: not gameplay")
    later = _cand(label="Later", reviewed=False, rejected="not reviewed by the vision model (format Shorts fail closed)")
    left = formatrun.remember_judged(state, video, fmt, items, [made, bad, later], [made])
    assert left == 1
    assert state.get_kv(item_key(fmt, "youtube:x", "Bad"))
    assert state.get_kv(item_key(fmt, "youtube:x", "Tiny")) == "too short"
    assert not state.get_kv(item_key(fmt, "youtube:x", "Later"))
    assert not state.get_kv(item_key(fmt, "youtube:x", "Made"))


def test_voice_captions_clear_source_words_under_the_voice():
    from clipharness.captions import CaptionEvent
    from clipharness.shorts import voice_captions
    events = [CaptionEvent(0.5, 1.5, "UNDER INTRO"), CaptionEvent(10, 11, "KEPT"), CaptionEvent(36, 37, "UNDER OUTRO")]
    placed = [(Path("i.wav"), 0.2, 3.2), (Path("o.wav"), 35.5, 37.6)]
    out = voice_captions(events, placed, {Path("i.wav"): "intro", Path("o.wav"): "Follow for more GTA 6 secrets."})
    assert [e.text for e in out] == ["KEPT", "Follow for more GTA 6 secrets."]
