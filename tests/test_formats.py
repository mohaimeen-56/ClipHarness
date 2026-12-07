"""Format-driven Shorts: every clip follows one named, repeatable pattern."""
from pathlib import Path

import pytest

from clipharness.config import ConfigError, parse_config
from clipharness.formats import (FORMATS, Item, clean_label, extract_items, format_hook, format_title, get_format,
                                 is_generic_chapter, item_window, label_key, next_format, series_name,
                                 title_matches)
from clipharness.games import CATALOG

GTA6 = next(g for g in CATALOG if g.name == "GTA 6")


def _info(title, duration, chapters=()):
    return {"title": title, "duration": duration,
            "chapters": [{"start_time": a, "end_time": b, "title": t} for a, b, t in chapters]}


# --- labels ---------------------------------------------------------------

def test_clean_label_strips_numbering_brackets_emoji_and_game_name():
    assert clean_label("3. The broken glider", GTA6) == "The broken glider"
    assert clean_label("#2 - Area 69 and Black Project", GTA6) == "Area 69 and Black Project"
    assert clean_label("GTA 6 - What Happens If You Go On The Cruise Ship", GTA6) == \
        "What Happens If You Go On The Cruise Ship"
    assert clean_label("What Happens If You Take DONNIE'S PACKAGES To BRIAN In GTA 6", GTA6) == \
        "What Happens If You Take Donnie's Packages To Brian"
    assert clean_label("GTA 6 Mission #5 - Just a Scratch (Chapter 1) [Full Walkthrough - PS5 4K]", GTA6) == \
        "Just a Scratch"
    assert clean_label("Mysterious SOS messages 😱‼️", GTA6) == "Mysterious SOS messages"


def test_generic_chapters_are_not_items():
    for t in ("Intro", "Introduction", "Intro & video Overview", "Conclusion and future hunting", "Outro",
              "Final Thoughts", "Thanks for watching", "Summary"):
        assert is_generic_chapter(t), t
    for t in ("The broken glider", "Bravado Banshee", "Mysterious SOS messages"):
        assert not is_generic_chapter(t), t


# --- item extraction ------------------------------------------------------

def test_secret_video_chapters_become_items():
    info = _info("ALL SECRET LOCATIONS In GTA 6 (EASTER EGG)", 484,
                 [(0, 20, "Introduction"), (20, 75, "The broken glider"), (75, 140, "Mysterious SOS messages"),
                  (140, 484, "Conclusion")])
    items = extract_items(info, get_format("secret"), GTA6)
    assert [i.label for i in items] == ["The broken glider", "Mysterious SOS messages"]
    assert items[0].start == pytest.approx(21.0) and items[0].end == pytest.approx(74.5)
    assert "chapter" in items[0].evidence


def test_location_video_needs_location_title():
    chapters = [(0, 15, "Intro"), (15, 70, "Bravado Banshee"), (70, 130, "Pfister Growler")]
    good = _info("GTA 6 – All Car Locations For RANDY'S WISH LIST (Quick Method No Police)", 584, chapters)
    assert [i.label for i in extract_items(good, get_format("location"), GTA6)] == \
        ["Bravado Banshee", "Pfister Growler"]
    bad = _info("GTA 6 funny moments compilation", 584, chapters)
    assert extract_items(bad, get_format("location"), GTA6) == []


def test_what_if_whole_short_video_is_one_item():
    info = _info("GTA 6 - What Happens If You Go On The Cruise Ship", 245)
    [item] = extract_items(info, get_format("what_if"), GTA6)
    assert item.label == "What Happens If You Go On The Cruise Ship"
    assert 0 < item.start <= 10 and 220 <= item.end < 245
    assert "title" in item.evidence


def test_what_if_long_video_without_question_chapters_has_no_items():
    info = _info("What Happens When You Get 6 Stars in GTA 6", 811)
    assert extract_items(info, get_format("what_if"), GTA6) == []


def test_what_if_question_chapters_in_any_video():
    info = _info("GTA 6 experiments", 900, [(0, 60, "Intro"), (60, 120, "What happens if you punch a cop?"),
                                            (120, 200, "Driving around")])
    [item] = extract_items(info, get_format("what_if"), GTA6)
    assert item.label == "What happens if you punch a cop?"


def test_mission_walkthrough_whole_video():
    info = _info("GTA 6 Mission #5 - Just a Scratch (Chapter 1) [Full Walkthrough - PS5 4K]", 1100)
    [item] = extract_items(info, get_format("mission"), GTA6)
    assert item.label == "Just a Scratch"


def test_how_to_chapters():
    info = _info("GTA 6 - How To KEEP STOLEN CARS! (Change Plates & Register Vehicles)", 316,
                 [(0, 30, "Intro & video Overview"), (30, 100, "Stealing Cars"),
                  (100, 200, "How To Register And Keep Stolen Cars")])
    labels = [i.label for i in extract_items(info, get_format("how_to"), GTA6)]
    assert labels == ["Stealing Cars", "How To Register And Keep Stolen Cars"]


def test_title_matches_uses_format_cue():
    assert title_matches(get_format("secret"), "4 GTA 6 Easter Eggs That Connect Vice City")
    assert not title_matches(get_format("secret"), "GTA 6 police chase")


# --- windows --------------------------------------------------------------

def test_item_window_anchors():
    item = Item("secret", "x", 100.0, 200.0, "chapter")
    assert item_window(item, "end", 28.0, 45.0) == (155.0, 200.0)
    assert item_window(item, "start", 28.0, 45.0) == (100.0, 145.0)
    assert item_window(item, "center", 28.0, 45.0) == (127.5, 172.5)


def test_item_window_short_item_used_whole_or_skipped():
    assert item_window(Item("secret", "x", 10.0, 40.0, "c"), "end", 28.0, 45.0) == (10.0, 40.0)
    assert item_window(Item("secret", "x", 10.0, 30.0, "c"), "end", 28.0, 45.0) is None


# --- titles, hooks, series ------------------------------------------------

def test_titles_follow_the_series_pattern():
    assert format_title(get_format("what_if"), "What Happens If You Go On The Cruise Ship", "GTA 6") ==         "GTA 6: What Happens If You Go On The Cruise Ship?"
    assert format_title(get_format("secret"), "The broken glider", "GTA 6") ==         "The broken glider in GTA 6 (Most Players Miss This)"
    assert format_title(get_format("location"), "Bravado Banshee", "GTA 6") == "Where to Find Bravado Banshee in GTA 6"
    assert format_title(get_format("location"), "Best Handguns", "GTA 6") == "Where to Find the Best Handguns in GTA 6"
    assert format_title(get_format("location"), "Fighter Jet Location", "GTA 6") == "Fighter Jet Location in GTA 6"
    assert format_title(get_format("how_to"), "How To Register Stolen Cars", "GTA 6") ==         "How To Register Stolen Cars in GTA 6"
    assert format_title(get_format("how_to"), "Stealing Cars", "GTA 6") == "Stealing Cars in GTA 6 (Quick Guide)"
    assert format_title(get_format("mission"), "Just a Scratch", "GTA 6") == "How the Just a Scratch Mission Ends in GTA 6"
    assert len(format_title(get_format("secret"), "word " * 40, "GTA 6")) <= 100


def test_mission_titles_drop_guide_words():
    t = lambda label: format_title(get_format("mission"), label, "GTA 6")
    assert t("Kingpin Bowling 100% Stealth Walkthrough") == "How the Kingpin Bowling Mission Ends in GTA 6"
    assert t("Party Hard Mission Guide") == "How the Party Hard Mission Ends in GTA 6"
    assert t("Cartel Heist Guide – Perfect Run, Save Nicole & Get $11 Million Max Money") ==         "How the Cartel Heist Mission Ends in GTA 6"
    assert t("How to Track Down and Kill Arnold") == "How to Track Down and Kill Arnold in GTA 6"


def test_hooks_are_short_and_on_pattern():
    assert format_hook(get_format("what_if"), "What Happens If You Go On The Cruise Ship") == \
        "What Happens If You Go On The Cruise Ship?"
    assert format_hook(get_format("location"), "Bravado Banshee") == "Where to find: Bravado Banshee"
    assert format_hook(get_format("mission"), "Just a Scratch") == "Mission: Just a Scratch"
    long = format_hook(get_format("secret"), "a very long chapter title that keeps going and going forever")
    assert len(long) <= 60 and long.endswith("…")


def test_series_name():
    assert series_name(get_format("secret"), "GTA 6") == "GTA 6 Secrets"
    assert series_name(get_format("what_if"), "GTA 6") == "GTA 6: What Happens If"


def test_next_format_rotates_and_wraps():
    order = ("what_if", "secret")
    assert next_format(order, None) == "what_if"
    assert next_format(order, "what_if") == "secret"
    assert next_format(order, "secret") == "what_if"
    assert next_format(order, "gone") == "what_if"


def test_every_format_has_queries_and_cues():
    for f in FORMATS:
        assert f.queries and all("{game}" in q for q in f.queries)
        assert f.anchor in ("start", "center", "end")


# --- config ---------------------------------------------------------------

def _cfg(formats):
    return parse_config({"publish": {"made_for_kids": False}, "formats": formats}, base_dir=Path("."))


def test_formats_config_parses_and_validates():
    cfg = _cfg({"enabled": True, "rotation": ["secret", "what_if"]})
    assert cfg.formats.enabled and cfg.formats.rotation == ("secret", "what_if")
    with pytest.raises(ConfigError, match="formats.rotation"):
        _cfg({"enabled": True, "rotation": ["dance_battle"]})
    with pytest.raises(ConfigError, match="formats.rotation"):
        _cfg({"enabled": True, "rotation": []})


# --- review fixes ---------------------------------------------------------

def test_label_casing_keeps_acronyms_and_fixes_punctuated_caps():
    assert clean_label("WHAT HAPPENS IF YOU JUMP?", GTA6) == "What Happens If You Jump?"
    assert clean_label("FBI HIDEOUT", GTA6) == "FBI Hideout"
    assert clean_label("Escaping the LSPD", GTA6) == "Escaping the LSPD"


def test_leading_numbers_only_stripped_as_list_numbering():
    assert clean_label("7-Eleven parody store", GTA6) == "7-Eleven parody store"
    assert clean_label("1.5 Million dollar car", GTA6) == "1.5 Million dollar car"
    assert clean_label("4) Hidden bunker", GTA6) == "Hidden bunker"


def test_promo_placeholder_and_game_only_labels_are_dropped():
    info = _info("ALL SECRETS In GTA 6", 600,
                 [(0, 60, "Join my discord.gg/abc"), (60, 120, "Easter Egg 2"), (120, 180, "GTA 6"),
                  (180, 240, "Follow me @someone"), (240, 300, "The UFO crash")])
    assert [i.label for i in extract_items(info, get_format("secret"), GTA6)] == ["The UFO crash"]


def test_duplicate_labels_in_one_video_make_one_item():
    info = _info("GTA 6 easter eggs", 600, [(0, 60, "The UFO crash"), (60, 120, "the ufo crash!")])
    assert len(extract_items(info, get_format("secret"), GTA6)) == 1


def test_region_chapters_borrow_the_video_topic():
    info = _info("GTA 6 - 15 Helicopter & Plane Spawn Locations (All Airstrips & Helipads)", 385,
                 [(0, 20, "Intro"), (20, 110, "Mariana County"), (110, 200, "Bravado Banshee")])
    labels = [i.label for i in extract_items(info, get_format("location"), GTA6)]
    assert labels == ["Helicopter & Plane Locations in Mariana County", "Bravado Banshee"]
    fmt = get_format("location")
    assert format_title(fmt, labels[0], "GTA 6") == "Helicopter & Plane Locations in Mariana County in GTA 6"
    assert format_hook(fmt, labels[0]) == "Helicopter & Plane Locations in Mariana County"


def test_clean_label_drops_trailing_hashtags():
    # 2026-12-07: a video title's hashtags were read aloud ("number gta6") and broke the duplicate check.
    raw = "What Happens If You Try To Steal A Boeing 747 At The Airport #gta6 #rockstargames #gaming"
    assert clean_label(raw, GTA6) == "What Happens If You Try To Steal A Boeing 747 At The Airport"
    assert clean_label("#2 - Area 69 and Black Project", GTA6) == "Area 69 and Black Project"


def test_used_label_keys_cover_every_format():
    # 2026-12-07: the same car was queued as a "secret" after it was posted as a "location".
    from clipharness.formats import FORMAT_KEYS, used_label_keys
    keys = used_label_keys("Dominic Toretto's Dodge Charger Daytona")
    assert len(keys) == len(FORMAT_KEYS)
    assert label_key(get_format("location"), "Dominic Toretto's Dodge Charger Daytona") in keys
    assert label_key(get_format("secret"), "dominic toretto s dodge charger daytona") in keys
