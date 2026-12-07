"""Title, description, hashtags and tags, built only from known facts."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from clipharness.config import MetadataConfig

TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 5000
TAGS_LIMIT = 500
MAX_HASHTAGS = 5
SUMMARY_TITLE_MAX = 70          # YouTube shows the first three above the title; >15 ignores them all


def _game_spec(game: str):
    from clipharness.games import CATALOG
    return next((g for g in CATALOG if g.name.lower() == (game or "").lower()), None)


def timecode(seconds: float) -> str:
    s = int(max(0.0, seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


@dataclass(frozen=True)
class Metadata:
    title: str
    description: str
    hashtags: tuple
    tags: tuple

    def as_dict(self) -> dict:
        return {"title": self.title, "description": self.description,
                "hashtags": list(self.hashtags), "tags": list(self.tags)}


def hashtag(text: str) -> str:
    words = re.findall(r"[^\W_]+", text or "")  # Unicode letters/digits: "Pokémon" stays whole
    return "#" + "".join(w[:1].upper() + w[1:] for w in words) if words else ""


def _clean(text: str) -> str:
    return re.sub(r"[<>]", "", " ".join((text or "").split()))


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def tags_length(tags) -> int:
    """YouTube's count: quotes around tags with spaces, plus separating commas."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


def _tags(game: str, genre_tag: str, cfg: MetadataConfig) -> tuple:
    spec = _game_spec(game)
    wanted = [game, *(spec.seo_tags if spec else ()), f"{game} gameplay", f"{game} clips",
              f"{game} highlights", genre_tag, *cfg.extra_tags, "shorts"]
    out: list[str] = []
    seen: set[str] = set()
    for raw in wanted:
        tag = _clean(str(raw)).lstrip("#").strip(" ,")
        if not tag or tag.lower() in seen:
            continue
        if tags_length(out + [tag]) > TAGS_LIMIT:
            break
        out.append(tag)
        seen.add(tag.lower())
    return tuple(out)


def build_metadata(
    game: str,
    genre_tag: str,
    hook_text: Optional[str],
    source_title: str,
    episode: int,
    cfg: MetadataConfig,
    bgm_credit: Optional[str] = None,
    source_credit: Optional[str] = None,
    title_hint: Optional[str] = None,
    summary: Optional[str] = None,
    source_time: Optional[float] = None,
) -> Metadata:
    game = _clean(game)
    hook = _clean(hook_text or "")
    hint = _clean(title_hint or "")
    spec = _game_spec(game)
    seen = _clean(summary or "").rstrip(".")
    # No usable title idea: what the vision review saw happen is specific and true, if short enough.
    lead = hint or hook or (seen if 0 < len(seen) <= SUMMARY_TITLE_MAX else "")
    if lead and game.lower() in lead.lower():
        title = lead
    elif lead and cfg.game_first_title:
        title = f"{game}: {lead}"   # keyword first: search and the truncated Shorts feed both see it
    elif lead:
        title = f"{lead} | {game}"
    elif cfg.series_name:
        title = f"{game} | {_clean(cfg.series_name)} #{episode}"
    else:
        title = f"{game} highlight #{episode}"
    base_tags = (spec.seo_hashtags if spec and spec.seo_hashtags
                 else (hashtag(game), hashtag(genre_tag), "#Shorts"))
    hashtags = tuple(dict.fromkeys(h for h in base_tags if h))[:MAX_HASHTAGS]

    what = _clean(summary or "")
    named = f"{game} ({spec.long_name})" if spec and spec.long_name else game
    if what:
        first = f"{what.rstrip('.')}. {named} gameplay."
    else:
        first = f"{hook} | {named} gameplay" if hook else f"{named} gameplay highlight."
    # A real title idea is the searchable promise: it leads the description (the line search and the
    # Shorts "more" panel show); the vision model's literal caption follows as context.
    lines = [_clip(title, TITLE_LIMIT), first] if hint else [first]
    if cfg.series_name:
        lines.append(f"{_clean(cfg.series_name)} #{episode}")
    if source_credit:
        lines.append(_clean(source_credit))  # required attribution for CC BY footage
    elif source_title:
        lines.append(f"From: {_clean(source_title)}")
    # source_time is kept in the report, not the description: CC BY needs name, link and licence only.
    lines += ["", _clean(cfg.cta)]
    if bgm_credit:
        # Keep the provider's line breaks (NCS credit is three lines).
        lines += [""] + [_clean(l) for l in bgm_credit.splitlines() if l.strip()]
    lines += ["", " ".join(hashtags)]
    description = _clip("\n".join(lines).strip(), DESCRIPTION_LIMIT)

    return Metadata(title=_clip(title, TITLE_LIMIT), description=description,
                    hashtags=hashtags, tags=_tags(game, genre_tag, cfg))
