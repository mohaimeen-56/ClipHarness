"""Game catalog for auto-discovery, title-based game matching, and the made-for-kids decision."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional, Union


@dataclass(frozen=True)
class GameSpec:
    name: str            # official display name used in titles/hashtags
    genre_tag: str
    rating: str          # ESRB-style rating, used for the made-for-kids decision
    queries: tuple       # YouTube search phrases
    aliases: tuple       # lower-case phrases that must appear in the source title/tags
    exclude: tuple = ()  # lower-case phrases that disqualify a title (reactions, news, other games)
    seo_tags: tuple = ()      # extra search tags for this game
    seo_hashtags: tuple = ()  # hashtags shown above the title (first three count)
    long_name: str = ""       # full official name, used once in the description

    def excluded(self, text: str) -> Optional[str]:
        low = f" {(text or '').lower()} "
        for phrase in self.exclude:
            if re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", low):
                return phrase
        return None

    def matches(self, text: str, check_exclude: bool = True) -> Optional[str]:
        low = f" {(text or '').lower()} "
        if check_exclude and self.excluded(text):
            return None
        for alias in self.aliases:
            if re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", low):
                return alias
        return None


# Titles that are about the game but are not someone's own gameplay (or are another game).
GTA6_EXCLUDE = ("gta 5", "gta v", "gta online", "grand theft auto v", "grand theft auto 5", "countdown",
                "reaction", "reacts", "reacting", "asmongold", "xqc", "trailer", "concept", "conceptual",
                "leak", "leaked", "news", "rumor", "rumors", "fan made", "fanmade", "podcast", "backlash",
                "overhyped", "woke", "review", "thoughts", "settings", "explained", "theory", "theories",
                # Non-English commentary streams (the channel posts in English).
                "malayalam", "hindi", "tamil", "telugu", "ao vivo", "en vivo", "en español")

CATALOG: tuple = (
    GameSpec("GTA 6", "OpenWorld", "M",
             ("gta 6 stream", "gta 6 live gameplay", "grand theft auto vi gameplay", "gta 6 full gameplay",
              "gta 6 gameplay", "gta vi gameplay ps5"),
             ("gta 6", "gta vi", "gta6", "gtavi", "grand theft auto vi", "grand theft auto 6"),
             exclude=GTA6_EXCLUDE,
             seo_tags=("GTA 6", "GTA VI", "GTA 6 gameplay", "Grand Theft Auto VI", "Grand Theft Auto 6",
                       "GTA 6 secrets", "GTA 6 easter eggs", "GTA 6 tips", "GTA 6 car locations",
                       "GTA 6 shorts", "GTA 6 PS5", "Vice City", "Leonida", "Rockstar Games"),
             seo_hashtags=("#GTA6", "#GTAVI", "#Shorts", "#GrandTheftAutoVI", "#ViceCity"),
             long_name="Grand Theft Auto VI"),
    GameSpec("GTA 5", "OpenWorld", "M", ("gta 5 police chase", "gta 5 shootout gameplay", "gta online heist gameplay", "gta 5 gameplay"),
             ("gta 5", "gta v", "gta online", "grand theft auto v", "grand theft auto 5")),
    GameSpec("Red Dead Redemption 2", "OpenWorld", "M", ("red dead redemption 2 shootout", "rdr2 gunfight gameplay", "red dead redemption 2 gameplay"),
             ("red dead redemption 2", "rdr2", "rdr 2", "red dead online")),
    GameSpec("Call of Duty", "FPS", "M", ("warzone win gameplay", "call of duty multiplayer gameplay", "warzone gameplay"),
             ("call of duty", "warzone", "cod mw", "modern warfare", "black ops")),
    GameSpec("Rainbow Six Siege", "FPS", "M", ("rainbow six siege ace", "rainbow six siege clutch", "rainbow six siege gameplay"),
             ("rainbow six siege", "rainbow six", "r6 siege")),
    GameSpec("Ghost Recon", "TacticalShooter", "M", ("ghost recon breakpoint stealth gameplay", "ghost recon wildlands gameplay"),
             ("ghost recon", "breakpoint", "wildlands")),
    GameSpec("The Division 2", "TacticalShooter", "M", ("the division 2 firefight", "the division 2 gameplay"), ("division 2",)),
    GameSpec("PUBG", "BattleRoyale", "T", ("pubg chicken dinner", "pubg battlegrounds gameplay", "pubg gameplay"),
             ("pubg", "battlegrounds")),
    GameSpec("Standoff 2", "FPS", "T", ("standoff 2 ace", "standoff 2 gameplay"), ("standoff 2", "standoff2")),
    GameSpec("Fortnite", "BattleRoyale", "T", ("fortnite victory royale", "fortnite gameplay"), ("fortnite",)),
    GameSpec("Far Cry", "OpenWorld", "M", ("far cry outpost takedown", "far cry 6 gameplay", "far cry 5 gameplay"), ("far cry",)),
    GameSpec("Cyberpunk 2077", "OpenWorld", "M", ("cyberpunk 2077 combat gameplay", "cyberpunk 2077 gameplay"), ("cyberpunk 2077", "cyberpunk")),
    GameSpec("Elden Ring", "SoulsLike", "M", ("elden ring boss fight", "elden ring gameplay"), ("elden ring",)),
    GameSpec("Assassin's Creed", "ActionAdventure", "M", ("assassin's creed combat gameplay", "assassin's creed gameplay"),
             ("assassin's creed", "assassins creed")),
    GameSpec("Apex Legends", "BattleRoyale", "T", ("apex legends win", "apex legends gameplay"), ("apex legends", "apex")),
    GameSpec("Battlefield", "FPS", "M", ("battlefield conquest gameplay", "battlefield gameplay"), ("battlefield",)),
    GameSpec("Counter-Strike 2", "FPS", "M", ("cs2 gameplay", "counter strike 2 gameplay"),
             ("cs2", "counter-strike 2", "counter strike 2", "csgo", "cs:go")),
    GameSpec("Valorant", "FPS", "T", ("valorant ace", "valorant gameplay"), ("valorant",)),
    GameSpec("Watch Dogs", "OpenWorld", "M", ("watch dogs gameplay",), ("watch dogs",)),
    GameSpec("God of War", "ActionAdventure", "M", ("god of war gameplay",), ("god of war",)),
    GameSpec("Spider-Man", "ActionAdventure", "T", ("marvel's spider-man gameplay",),
             ("spider-man", "spiderman", "spider man")),
)

# Games whose audience is substantially children; clips of these are held as made-for-kids.
KIDS_DIRECTED = ("minecraft", "roblox", "pokemon", "pokémon", "animal crossing", "kirby", "peppa")


def select_games(names: Union[str, Iterable[str]]) -> tuple:
    if names == "all":
        return CATALOG
    wanted = {n.lower() for n in names}
    picked = tuple(g for g in CATALOG if g.name.lower() in wanted)
    unknown = wanted - {g.name.lower() for g in picked}
    if unknown:
        raise ValueError(f"unknown game(s) in discovery.games: {sorted(unknown)}; "
                         f"choose from {[g.name for g in CATALOG]}")
    return picked


def decide_made_for_kids(setting: Union[str, bool], game: str, rating: Optional[str],
                         age_limit: Optional[int]) -> tuple[bool, str]:
    """Answer YouTube's audience question per video and record why."""
    if isinstance(setting, bool):
        return setting, "set explicitly in config"
    low = (game or "").lower()
    if any(k in low for k in KIDS_DIRECTED):
        return True, f"{game} has a predominantly young audience"
    if age_limit and age_limit >= 18:
        return False, "source video is age-restricted (18+)"
    if rating in ("M", "AO"):
        return False, f"{game} is rated {rating} (17+); content is not directed at children"
    if rating == "T":
        return False, f"{game} is rated T (13+); gameplay highlight aimed at a general audience"
    return False, "general-audience gaming highlight; not directed at children"
