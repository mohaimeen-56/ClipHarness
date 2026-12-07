import pytest

from clipharness.config import DiscoveryConfig, MetadataConfig
from clipharness.discover import check_full_info, is_creative_commons, pick_entries, search_url, to_source_video
from clipharness.games import CATALOG, decide_made_for_kids, select_games
from clipharness.metadata import build_metadata

GTA = next(g for g in CATALOG if g.name == "GTA 5")
D = DiscoveryConfig(enabled=True, min_source_seconds=240, max_source_seconds=3600, min_height=720)
CC = "Creative Commons Attribution license (reuse allowed)"


def test_game_alias_matching_is_word_bounded():
    assert GTA.matches("GTA 5 - Let's Go Buy a New Car") == "gta 5"
    assert GTA.matches("Grand Theft Auto V heist") == "grand theft auto v"
    assert GTA.matches("GTA 50 cent mod") is None
    assert GTA.matches("Minecraft survival") is None


def test_select_games():
    assert select_games("all") == CATALOG
    assert [g.name for g in select_games(["pubg", "Fortnite"])] == ["PUBG", "Fortnite"]
    with pytest.raises(ValueError, match="unknown"):
        select_games(["Not A Game"])


def test_made_for_kids_decisions():
    assert decide_made_for_kids(True, "GTA 5", "M", 0) == (True, "set explicitly in config")
    kids, why = decide_made_for_kids("auto", "GTA 5", "M", 0)
    assert kids is False and "rated M" in why
    assert decide_made_for_kids("auto", "Fortnite", "T", 0)[0] is False
    assert decide_made_for_kids("auto", "Minecraft", None, 0)[0] is True
    assert "age-restricted" in decide_made_for_kids("auto", "X", None, 18)[1]


def test_search_url_uses_cc_filter():
    assert search_url("gta 5 gameplay") == \
        "https://www.youtube.com/results?search_query=gta+5+gameplay&sp=EgIwAQ%253D%253D"


def test_pick_entries_filters_cheaply():
    entries = [
        {"id": "a", "title": "GTA 5 heist", "duration": 900},
        {"id": "b", "title": "GTA 5 short", "duration": 30},          # too short
        {"id": "c", "title": "Minecraft", "duration": 900},           # wrong game
        {"id": "d", "title": "GTA 5 live", "duration": 900, "live_status": "is_live"},
        {"id": "e", "title": "GTA V seen", "duration": 900},          # already used
        {"id": "f", "title": "GTA V long", "duration": None},
        None,
    ]
    picked = pick_entries(entries, GTA, D, seen=lambda k: k == "youtube:e")
    assert [e["id"] for e in picked] == ["a"]


def _info(**kw):
    base = {"id": "a", "title": "GTA 5 heist", "license": CC, "height": 1080, "age_limit": 0,
            "channel": "Some Creator", "webpage_url": "https://www.youtube.com/watch?v=a",
            "categories": ["Gaming"], "tags": []}
    base.update(kw)
    return base


def test_check_full_info_requires_cc_and_quality():
    assert check_full_info(_info(), GTA, D) is None
    assert "not Creative Commons" in check_full_info(_info(license=None), GTA, D)
    assert "resolution" in check_full_info(_info(height=480), GTA, D)
    assert "age-restricted" in check_full_info(_info(age_limit=18), GTA, D)
    assert "do not name" in check_full_info(_info(title="random video"), GTA, D)
    assert check_full_info(_info(title="heist", tags=["gta v"]), GTA, D) is None
    assert is_creative_commons(CC) and not is_creative_commons("Standard YouTube License")


def test_source_video_carries_credit_and_evidence():
    v = to_source_video(_info(), GTA, D)
    assert v.key == "youtube:a" and v.source.rights == "cc-by" and v.source.rating == "M"
    assert "Some Creator" in v.credit and "Creative Commons" in v.credit
    assert "gta 5" in v.game_evidence
    m = build_metadata(v.source.game, v.source.genre_tag, None, v.title, 1, MetadataConfig(),
                       source_credit=v.credit)
    assert "Original footage" in m.description.splitlines()[1]


def test_studio_check_outcome():
    from clipharness.uploaders.youtube_studio import check_outcome
    assert check_outcome("Checking 16% ... 5 minutes left") is None
    assert check_outcome("Upload complete ... Processing will begin shortly") is None
    assert check_outcome("Checks complete. No issues found.") == "ok"
    assert check_outcome("Checks complete. Copyright-protected content found.") == "flagged"
    assert check_outcome("") is None
