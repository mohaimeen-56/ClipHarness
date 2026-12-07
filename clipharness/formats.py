"""Named, repeatable Short formats ("series"): every Short follows one pattern.

Instead of clipping whatever is loudest, each harvest picks one format (rotating), searches
for source videos built around that pattern, and cuts one Short per *item* the uploader
labelled: a chapter titled "The broken glider" in a secrets video, a video titled "What
Happens If You Go On The Cruise Ship", a mission walkthrough. The label is the uploader's
own words, so titles and on-screen hooks stay grounded in what the footage shows.

The formats come from what performs for GTA 6 short-form right now (see docs/FORMATS.md):
"What happens if...?" experiments, secrets / easter eggs, item locations, how-to guides
and mission endings.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Optional, Sequence

TITLE_LIMIT = 100
HOOK_LIMIT = 60
CHAPTER_HEAD_TRIM_S = 1.0     # chapter title cards / transition at a chapter's start
CHAPTER_TAIL_TRIM_S = 0.5
WHOLE_HEAD_MAX_S = 8.0        # whole-video items: skip a short intro...
WHOLE_HEAD_FRACTION = 0.05
WHOLE_TAIL_MAX_S = 20.0       # ...and the end card
WHOLE_TAIL_FRACTION = 0.08


@dataclass(frozen=True)
class Format:
    key: str
    name: str
    series: str              # "{game} Secrets": series name in the description, numbered per format
    queries: tuple           # YouTube searches, "{game}" is replaced by the game name
    title_cue: str           # regex: a source title that announces this format
    chapter_cue: Optional[str]  # regex every item chapter must match; None = any non-generic chapter
    whole_max: float         # a whole video up to this long can be ONE item (0 = never)
    anchor: str              # where the Short sits inside a long item: start | center | end
    narrated: bool           # guide-style voice-over: no slow motion, music lower
    min_action: float        # vision "how strong on a phone" floor for this format
    description: str


FORMATS: tuple = (
    Format("what_if", "What Happens If", "{game}: What Happens If",
           ("{game} what happens if", "{game} what happens when", "{game} can you"),
           r"\bwhat (happens|would happen) (if|when)\b|\bwhat if\b|\bcan you\b|\bto see (what|if|where|how)\b",
           r"\bwhat (happens|would happen) (if|when)\b|\bwhat if\b|\bcan you\b",
           300, "end", False, 3.0,
           "A question on screen, then the experiment and its outcome."),
    Format("secret", "Secret", "{game} Secrets",
           ("{game} easter eggs", "{game} secrets", "{game} hidden details"),
           r"easter ?eggs?|\bsecrets?\b|\bhidden\b|myster|\bcreepy\b|\bdetails?\b",
           None, 300, "end", True, 1.5,
           "One hidden thing per Short, named on screen, shown in full."),
    Format("location", "Location", "{game} Locations",
           ("{game} location", "{game} where to find", "{game} all locations"),
           r"\blocations?\b|where to find|\bspawns?\b|wish ?list|\bhow to get\b|\bwhere is\b",
           None, 300, "end", True, 1.0,
           "Where to find one car, weapon or place, ending on arrival."),
    Format("how_to", "How To", "{game} Guides",
           ("{game} how to", "{game} guide", "{game} tips"),
           r"\bhow to\b|\bguide\b|\btips?\b|\btutorial\b",
           None, 300, "center", True, 1.0,
           "One task explained: the steps and the result."),
    Format("mission", "Mission", "{game} Missions",
           ("{game} mission walkthrough", "{game} mission", "{game} heist"),
           r"\bmission\b|\bheist\b|walkthrough",
           r"\bmission\b|\bheist\b",
           2400, "end", False, 2.0,
           "How one named mission ends: the final push and the payoff."),
)
FORMAT_KEYS = tuple(f.key for f in FORMATS)


@dataclass(frozen=True)
class Item:
    """One thing a Short is about, in source-video seconds."""

    format: str
    label: str
    start: float
    end: float
    evidence: str            # where the label came from (chapter title / video title)

    @property
    def duration(self) -> float:
        return self.end - self.start


def get_format(key: str) -> Format:
    for f in FORMATS:
        if f.key == key:
            return f
    raise KeyError(f"unknown format '{key}'; choose from {list(FORMAT_KEYS)}")


def next_format(order: Sequence[str], last: Optional[str]) -> str:
    """The format after `last` in the rotation (the first one if `last` is unknown)."""
    if last in order:
        return order[(list(order).index(last) + 1) % len(order)]
    return order[0]


# --- labels ---------------------------------------------------------------

_KEEP_PUNCT = set(" '&-:?!.,/+$#%()[]")
_SEP = r"\s*[-–—:|]\s*"
GENERIC = re.compile(r"\b(intro|introduction|outro|conclusion|overview|summary|recap|final thoughts|credits|"
                     r"subscribe|thanks for watching|sponsor(ed)?|end ?screen|disclaimer)\b", re.IGNORECASE)
# Short all-caps words that are ordinary words, not acronyms ("BEST CAR" -> "Best Car", "SOS" stays).
_COMMON_SHORT = {"car", "the", "and", "for", "you", "all", "get", "top", "new", "how", "why", "who", "big", "one",
                 "two", "six", "red", "old", "man", "his", "her", "not", "can", "out", "day", "way", "gun", "war",
                 "is", "it", "in", "on", "to", "of", "at", "my", "do", "go", "if"}


# Links, handles and promotion never become a title or on-screen hook.
PROMO_LABEL = re.compile(r"https?:|www\.|\b[a-z0-9-]+\.(com|gg|ly|net|org|io|tv|me)\b|@\w|\b(discord|patreon|"
                         r"merch|giveaway|link in|follow me|join (my|the|us)|use code|promo code|sponsor)\b",
                         re.IGNORECASE)
# "Easter Egg 1", "Location 3": numbered placeholders, not a nameable subject.
PLACEHOLDER = re.compile(r"^(easter egg|secret|location|part|step|chapter|mission|tip|detail|clip|scene)s?\s*#?\d*$",
                         re.IGNORECASE)
ACRONYMS = {"GTA", "FBI", "IAA", "LSPD", "LAPD", "VCPD", "SWAT", "NOOSE", "UFO", "SOS", "NPC", "NPCS", "ATM",
            "RPG", "SUV", "DLC", "PS5", "PC", "USA", "CIA", "DEA", "HQ"}


def is_generic_chapter(title: str) -> bool:
    return bool(GENERIC.search(title or ""))


def usable_label(label: str, game=None) -> bool:
    """A label worth a Short: names something, carries no link/promo, is not just the game's name."""
    if not label or len(label) < 3 or PROMO_LABEL.search(label) or PLACEHOLDER.match(label):
        return False
    alias = _alias_pattern(game) if game is not None else ""
    return not (alias and re.fullmatch(rf"(?:{alias})", label, re.IGNORECASE))


def _strip_symbols(text: str) -> str:
    text = (text or "").replace("’", "'").replace("‘", "'")
    kept = "".join(ch if ch in _KEEP_PUNCT or ch in "–—" or unicodedata.category(ch)[0] in "LN" else " "
                   for ch in text)
    return " ".join(kept.split())


def _alias_pattern(game) -> str:
    aliases = sorted({a for a in getattr(game, "aliases", ()) if a} | {getattr(game, "name", "").lower()},
                     key=len, reverse=True)
    return "|".join(re.escape(a).replace(r"\ ", r"\s*") for a in aliases if a)


def _title_word(w: str) -> str:
    """'JUMP?' -> 'Jump?', "DONNIE'S" -> "Donnie's"; acronyms and words with digits stay as they are."""
    core = w.strip("?!.,:;()[]\"")
    letters = re.sub(r"[^A-Za-z]", "", core)
    if not letters or any(ch.isdigit() for ch in core) or letters.upper() in ACRONYMS:
        return w
    i = w.find(core)
    return w[:i] + core[:1].upper() + core[1:].lower() + w[i + len(core):]


def _smart_case(text: str) -> str:
    words = text.split()
    if not any(any(c.islower() for c in w) for w in words):   # whole label in caps: title-case it all
        return " ".join(_title_word(w) for w in words)
    out = []
    for w in words:
        letters = re.sub(r"[^A-Za-z]", "", w)
        if letters.isupper() and (len(letters) >= 4 or letters.lower() in _COMMON_SHORT):
            w = _title_word(w)
        out.append(w)
    return " ".join(out)


def clean_label(text: str, game) -> str:
    """The uploader's chapter/video title without numbering, brackets, emoji or the game name."""
    s = _strip_symbols(text)
    s = re.sub(r"(?:\s+#[^\W\d_][\w]*)+\s*$", "", s)   # trailing "#gta6 #gaming" (not "#2 - x" numbering)
    prev = None
    while prev != s:   # trailing "(Chapter 1) [Full Walkthrough - PS5 4K]" groups
        prev = s
        s = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]\s*$", "", s)
    alias = _alias_pattern(game)
    if alias:
        s = re.sub(rf"^(?:{alias})(?![a-z0-9])(?:'s)?(?:{_SEP}|\s+)", "", s, flags=re.IGNORECASE)
        s = re.sub(rf"(?:{_SEP}|\s+)(?:(?:in|on|for|from)\s+)?(?:{alias})\s*$", "", s, flags=re.IGNORECASE)
    s = re.sub(rf"^(?:mission|heist)\s*#?\s*\d*{_SEP}", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^#?\d{1,3}(?:[.)]\s+|\s*[-–—:]\s+)", "", s)   # "3. x", "#2 - x"; not "7-Eleven"
    s = s.strip(" -–—|:,!.")
    return _smart_case(" ".join(s.split()))


def title_matches(fmt: Format, title: str) -> bool:
    return bool(re.search(fmt.title_cue, title or "", re.IGNORECASE))


# --- items ----------------------------------------------------------------

def _chapter_items(info: dict, fmt: Format, game, title_ok: bool) -> list[Item]:
    total = float(info.get("duration") or 0)
    items = []
    for ch in info.get("chapters") or []:
        raw = str(ch.get("title") or "")
        if not raw or is_generic_chapter(raw):
            continue
        if fmt.chapter_cue is None and not title_ok:
            continue
        if fmt.chapter_cue is not None and not re.search(fmt.chapter_cue, raw, re.IGNORECASE):
            continue
        label = clean_label(raw, game)
        if not usable_label(label, game):
            continue
        start = float(ch.get("start_time") or 0) + CHAPTER_HEAD_TRIM_S
        end = min(float(ch.get("end_time") or 0), total or float("inf")) - CHAPTER_TAIL_TRIM_S
        if end > start:
            items.append(Item(fmt.key, label, round(start, 3), round(end, 3), f"chapter title '{raw}'"))
    return items


REGION = re.compile(r"\b(county|city|district|beach|island|keys|airport|bay|harbou?r|port|downtown|swamp|glades|"
                    r"mountains?|north|south|east|west|leonida|ambrosia|grassrivers)\b", re.IGNORECASE)
TOPIC = re.compile(r"^(?:all\s+)?(?:\d+\s+)?(?:the\s+)?(?P<topic>.+?)\s+(?:spawn\s+)?locations?\b", re.IGNORECASE)


def _with_location_topic(items: list, title: str, game) -> list:
    """'Mariana County' in '15 Helicopter & Plane Spawn Locations' -> 'Helicopter & Plane Locations in Mariana County'.

    A region chapter alone says where, not what; the video title says what.
    """
    m = TOPIC.match(clean_label(title, game))
    topic = m.group("topic").strip(" -–—:,") if m else ""
    if not topic or REGION.search(topic):
        return items
    return [replace(i, label=f"{topic} Locations in {i.label}") if REGION.search(i.label) else i for i in items]


def extract_items(info: dict, fmt: Format, game) -> list[Item]:
    """Items of `fmt` in a video, from its chapters, or the whole (short) video when its title is the item."""
    title = str(info.get("title") or "")
    title_ok = title_matches(fmt, title)
    items = _chapter_items(info, fmt, game, title_ok)
    if fmt.key == "location":
        items = _with_location_topic(items, title, game)
    total = float(info.get("duration") or 0)
    if not items and title_ok and 0 < total <= fmt.whole_max:
        label = clean_label(title, game)
        start = min(WHOLE_HEAD_MAX_S, WHOLE_HEAD_FRACTION * total)
        end = total - min(WHOLE_TAIL_MAX_S, WHOLE_TAIL_FRACTION * total)
        if usable_label(label, game) and end > start:
            items.append(Item(fmt.key, label, round(start, 3), round(end, 3), f"video title '{title}'"))
    unique: dict = {}
    for item in items:   # two chapters with the same label would make two identical Shorts
        unique.setdefault(label_key(fmt, item.label), item)
    return list(unique.values())


def item_window(item: Item, anchor: str, min_len: float, max_len: float) -> Optional[tuple]:
    """The part of an item the Short shows (source seconds), or None when the item is too short."""
    length = item.duration
    if length < min_len:
        return None
    if length <= max_len:
        return round(item.start, 3), round(item.end, 3)
    if anchor == "start":
        start = item.start
    elif anchor == "center":
        start = item.start + (length - max_len) / 2
    else:
        start = item.end - max_len
    return round(start, 3), round(start + max_len, 3)


# --- text -----------------------------------------------------------------

def _limit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,:;-")
    return cut + "…"


def _question(label: str) -> str:
    return label.rstrip(" ?.!") + "?"


def _has(label: str, word: str) -> bool:
    return bool(re.search(rf"\b{word}\b", label, re.IGNORECASE))


# Guide words that say how the uploader filmed a mission, not which mission it is.
MISSION_NOISE = re.compile(r"\b(100\s*%?\s*stealth|mission|guide|walkthrough|full|easy|ending)\b|[()]", re.IGNORECASE)
SUPERLATIVE = re.compile(r"(best|rarest|fastest|most|cheapest|strongest)\b", re.IGNORECASE)
HOW_TO = re.compile(r"how to\b", re.IGNORECASE)


def mission_core(label: str) -> str:
    """'Cartel Heist Guide – Perfect Run, Save Nicole' -> 'Cartel Heist': the mission's own name."""
    head = re.split(r"\s+[–—-]\s+|,|:", label, maxsplit=1)[0]
    return " ".join(MISSION_NOISE.sub(" ", head).split()) or label


# Title patterns (2026-12-07 channel audit): the Shorts that reached 1k+ views named one concrete thing
# (a car, a place, "what happens if"); label-style titles ("GTA 6 Guide: Cash Stash", "... (Ending)")
# stalled under 30 views. Big GTA 6 Shorts channels lead with the payoff ("Where to Find X in GTA 6").
def format_title(fmt: Format, label: str, game: str) -> str:
    label = " ".join((label or "").split())
    if fmt.key == "what_if":
        title = f"{game}: {_question(label)}"
    elif fmt.key == "secret":
        title = f"{label} in {game} (Most Players Miss This)"
    elif fmt.key == "location":
        if _has(label, "locations?"):
            title = f"{label} in {game}"
        else:
            thing = f"the {label}" if SUPERLATIVE.match(label) else label
            title = f"Where to Find {thing} in {game}"
    elif fmt.key == "how_to":
        title = f"{label} in {game}" if HOW_TO.match(label) else f"{label} in {game} (Quick Guide)"
    elif fmt.key == "mission":
        core = mission_core(label)
        title = f"{core} in {game}" if HOW_TO.match(core) else f"How the {core} Mission Ends in {game}"
    else:
        title = f"{game}: {label}"
    return _limit(title, TITLE_LIMIT)


def format_hook(fmt: Format, label: str) -> str:
    """On-screen text for the first seconds: the format's promise, in the uploader's words."""
    label = " ".join((label or "").split())
    if fmt.key == "what_if":
        hook = _question(label)
    elif fmt.key == "secret":
        hook = f"Secret: {label}"
    elif fmt.key == "location":
        hook = label if _has(label, "locations?") else f"Where to find: {label}"
    elif fmt.key == "how_to":
        hook = label if re.match(r"how to\b", label, re.IGNORECASE) else f"How to: {label}"
    elif fmt.key == "mission":
        hook = f"Mission: {label}"
    else:
        hook = label
    return _limit(hook, HOOK_LIMIT)


def series_name(fmt: Format, game: str) -> str:
    return fmt.series.format(game=game)


def label_key(fmt: Format, label: str) -> str:
    """Normalised label, so the same item is never made twice (from this or another video)."""
    return f"fmt_label:{fmt.key}:{_norm(label)}"


def used_label_keys(label: str) -> tuple:
    """The label's key under every format: one subject is made once, whatever format it was found under."""
    return tuple(f"fmt_label:{key}:{_norm(label)}" for key in FORMAT_KEYS)


def item_key(fmt: Format, video_key: str, label: str) -> str:
    """One item of one video already judged (rejected or too short): a re-visit skips it."""
    return f"fmt_item:{fmt.key}:{video_key}:{_norm(label)}"


def _norm(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
