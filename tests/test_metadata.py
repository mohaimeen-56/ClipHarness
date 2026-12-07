from clipharness.config import MetadataConfig
from clipharness.metadata import build_metadata, hashtag, tags_length


def test_hashtag():
    assert hashtag("Call of Duty: Warzone") == "#CallOfDutyWarzone"
    assert hashtag("#shorts") == "#Shorts"
    assert hashtag("!!!") == ""


def test_title_and_hashtag_order():
    m = build_metadata(game="Valorant", genre_tag="FPS", hook_text="1v4 clutch with 3 HP",
                       source_title="Ranked grind", episode=7, cfg=MetadataConfig(series_name="Daily Clutch"))
    assert m.title.startswith("1v4 clutch with 3 HP")
    assert "Valorant" in m.title[:60]
    assert len(m.title) <= 100
    assert m.hashtags[:3] == ("#Valorant", "#FPS", "#Shorts")
    first_line = m.description.splitlines()[0]
    assert "Valorant" in first_line


def test_title_without_hook_is_not_invented():
    m = build_metadata(game="Valorant", genre_tag="FPS", hook_text=None, source_title="x",
                       episode=12, cfg=MetadataConfig(series_name="Daily Clutch"))
    assert m.title == "Valorant | Daily Clutch #12"
    m2 = build_metadata(game="Valorant", genre_tag="FPS", hook_text="", source_title="x",
                        episode=3, cfg=MetadataConfig())
    assert m2.title == "Valorant highlight #3"


def test_title_truncated_to_100():
    m = build_metadata(game="G", genre_tag="", hook_text="x" * 300, source_title="", episode=1, cfg=MetadataConfig())
    assert len(m.title) <= 100


def test_tags_limit_and_dedupe():
    cfg = MetadataConfig(extra_tags=tuple(f"tag number {i}" for i in range(80)) + ("Valorant",))
    m = build_metadata(game="Valorant", genre_tag="FPS", hook_text=None, source_title="", episode=1, cfg=cfg)
    assert tags_length(m.tags) <= 500
    assert [t.lower() for t in m.tags].count("valorant") == 1
    assert m.tags[0] == "Valorant"


def test_bgm_credit_in_description():
    m = build_metadata(game="G", genre_tag="", hook_text=None, source_title="", episode=1,
                       cfg=MetadataConfig(), bgm_credit="Music: Track by Artist (CC BY 4.0)")
    assert "Music: Track by Artist (CC BY 4.0)" in m.description


def test_gta6_seo_title_tags_hashtags():
    cfg = MetadataConfig(game_first_title=True, series_name="GTA 6 Daily")
    m = build_metadata(game="GTA 6", genre_tag="OpenWorld", hook_text="Bridge jump escape",
                       source_title="stream", episode=4, cfg=cfg, title_hint="Police chase ends off a bridge",
                       summary="Car flies off a bridge during a police chase", source_time=3725.0,
                       bgm_credit="Song: A - B [NCS Release]\nMusic provided by NoCopyrightSounds\nFree Download/Stream: https://ncs.io/b")
    assert m.title == "GTA 6: Police chase ends off a bridge"
    assert m.hashtags[:3] == ("#GTA6", "#GTAVI", "#Shorts")
    assert m.tags[:2] == ("GTA 6", "GTA VI") and "Grand Theft Auto VI" in m.tags
    assert tags_length(m.tags) <= 500
    lines = m.description.splitlines()
    assert lines[0] == "GTA 6: Police chase ends off a bridge"
    assert lines[1].startswith("Car flies off a bridge") and "Grand Theft Auto VI" in lines[1]
    assert not any(l.startswith("Moment at") for l in lines)
    assert "Music provided by NoCopyrightSounds" in lines


def test_title_keeps_game_when_hint_names_it():
    m = build_metadata(game="GTA 6", genre_tag="", hook_text=None, source_title="", episode=1,
                       cfg=MetadataConfig(game_first_title=True), title_hint="GTA 6 heist goes wrong")
    assert m.title == "GTA 6 heist goes wrong"


def test_title_falls_back_to_what_was_seen():
    m = build_metadata(game="GTA 6", genre_tag="", hook_text="", source_title="", episode=9,
                       cfg=MetadataConfig(game_first_title=True, series_name="GTA 6 Daily Clips"),
                       title_hint="", summary="Player escapes police on a jet ski.")
    assert m.title == "GTA 6: Player escapes police on a jet ski"
