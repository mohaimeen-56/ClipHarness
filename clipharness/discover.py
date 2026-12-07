"""Auto-discover gameplay on YouTube that its uploader licensed Creative Commons (reuse allowed).

Search uses YouTube's own Creative Commons filter; every pick is then re-checked
against the video page's license field before it is downloaded, and credited.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import Callable, Iterable, Optional
from urllib.parse import quote_plus

from clipharness import progress
from clipharness.config import DiscoveryConfig, FormatsConfig, SourceConfig
from clipharness.download import SKIP_LIVE, SourceVideo, _ydl
from clipharness.games import GameSpec, select_games
from clipharness.state import State

log = logging.getLogger(__name__)
CC_FILTER = "EgIwAQ%253D%253D"  # YouTube search filter: Creative Commons


def search_url(query: str) -> str:
    return f"https://www.youtube.com/results?search_query={quote_plus(query)}&sp={CC_FILTER}"


def is_creative_commons(license_text: Optional[str]) -> bool:
    return "creative commons" in (license_text or "").lower()


def video_key(video_id: str) -> str:
    return f"youtube:{video_id}"


def pick_entries(entries: Iterable[dict], game: GameSpec, d: DiscoveryConfig,
                 seen: Callable[[str], bool]) -> list[dict]:
    """Cheap filters on flat search results, before any per-video request."""
    out = []
    for e in entries:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        if e.get("live_status") in SKIP_LIVE:
            continue
        dur = e.get("duration")
        if dur is None or not d.min_source_seconds <= float(dur) <= d.max_source_seconds:
            continue
        if not game.matches(e.get("title") or ""):
            continue
        if seen(video_key(e["id"])):
            continue
        out.append(e)
    if d.prefer_streams:
        # Long past live streams first (most moments per download), then the most watched.
        out.sort(key=lambda e: (e.get("live_status") == "was_live", float(e.get("view_count") or 0)),
                 reverse=True)
    return out


def check_full_info(info: dict, game: GameSpec, d: DiscoveryConfig) -> Optional[str]:
    """Reason to reject a video after reading its page, or None if it is usable."""
    if not is_creative_commons(info.get("license")):
        return f"license is {info.get('license') or 'standard YouTube'}, not Creative Commons"
    if info.get("is_live") or info.get("live_status") in SKIP_LIVE:
        return "live stream"
    if (info.get("age_limit") or 0) >= 18:
        return "age-restricted"
    if (info.get("height") or 0) < d.min_height:
        return f"resolution {info.get('height')}p below {d.min_height}p"
    lang = str(info.get("language") or "").lower()
    if d.languages and lang and not any(lang.startswith(str(x).lower()) for x in d.languages):
        return f"spoken language '{lang}' not in {list(d.languages)}"
    excluded = game.excluded(info.get("title") or "")
    if excluded:
        return f"title mentions '{excluded}' (not own {game.name} gameplay)"
    text = " ".join([info.get("title") or "", " ".join(info.get("tags") or [])])
    if not game.matches(text, check_exclude=False):
        return f"title/tags do not name {game.name}"
    return None


def to_source_video(info: dict, game: GameSpec, d: DiscoveryConfig) -> SourceVideo:
    url = info.get("webpage_url") or f"https://www.youtube.com/watch?v={info['id']}"
    title = info.get("title") or ""
    channel = info.get("channel") or info.get("uploader") or "unknown channel"
    alias = game.matches(" ".join([title, " ".join(info.get("tags") or [])]), check_exclude=False)
    src = SourceConfig(url=url, game=game.name, rights="cc-by", genre_tag=game.genre_tag,
                       max_new_videos=1, max_height=d.max_height, rating=game.rating)
    credit = f'Original footage: "{title}" by {channel} ({url}), {info.get("license")}.'
    return SourceVideo(video_key(info["id"]), url, title, src, credit=credit,
                       age_limit=info.get("age_limit"), duration=info.get("duration"),
                       game_evidence=f"matched '{alias}' in the source title/tags (YouTube category: "
                                     f"{', '.join(info.get('categories') or ['unknown'])})")


def _search(query: str, limit: int) -> list[dict]:
    with _ydl({"extract_flat": "in_playlist", "skip_download": True, "playlistend": limit}) as ydl:
        info = ydl.extract_info(search_url(query), download=False) or {}
    return [e for e in info.get("entries") or [] if e]


def _verify(entry: dict, game: GameSpec, d: DiscoveryConfig, state: State) -> Optional[SourceVideo]:
    info = _verified_info(entry, game, d, state)
    return to_source_video(info, game, d) if info else None


def _verified_info(entry: dict, game: GameSpec, d: DiscoveryConfig, state: State) -> Optional[dict]:
    """The video page's info when it passes every check (CC license, language, game...), else None."""
    url = f"https://www.youtube.com/watch?v={entry['id']}"
    try:
        with _ydl({"skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False) or {}
    except Exception as exc:  # unavailable, region-locked, bot check...
        log.info("skip %s: %s", url, str(exc)[:200])
        state.mark_seen(video_key(entry["id"]), url, "rejected: unavailable")
        return None
    reason = check_full_info(info, game, d)
    if reason:
        log.info("skip %s (%s): %s", url, game.name, reason)
        state.mark_seen(video_key(entry["id"]), url, f"rejected: {reason}")
        return None
    return info


MAX_FORMAT_PAGE_OPENS = 8   # video pages read per format search (each read is a request YouTube may throttle)


def format_reject_key(fmt_key: str, key: str) -> str:
    """A video with no usable item for one format; it may still suit another format."""
    return f"fmt_reject:{fmt_key}:{key}"


def discover_format_videos(d: DiscoveryConfig, f: FormatsConfig, fmt, state: State,
                           want: int = 1) -> list[tuple]:
    """Verified CC videos built around `fmt`, each with its unused items: [(SourceVideo, [Item, ...])].

    Only videos whose title announces the format are opened; their chapters (or, for short
    videos, the title itself) name the items. Videos with nothing usable are remembered per
    format so the next search skips them without re-reading their page.
    """
    from clipharness.formats import extract_items, item_key, title_matches, used_label_keys
    dd = replace(d, min_source_seconds=f.min_source_seconds, max_source_seconds=f.max_source_seconds,
                 prefer_streams=False)
    found: list[tuple] = []
    keys: set = set()
    opens = 0
    for game in select_games(d.games):
        for template in fmt.queries:
            query = template.format(game=game.name)
            progress.stage("discover", f"{fmt.name}: searching '{query}'")
            try:
                entries = pick_entries(_search(query, f.candidates_per_query), game, dd, state.seen)
            except Exception as exc:
                log.warning("search '%s' failed: %s", query, str(exc)[:200])
                continue
            entries = [e for e in entries if title_matches(fmt, e.get("title") or "")
                       and video_key(e["id"]) not in keys
                       and not state.get_kv(format_reject_key(fmt.key, video_key(e["id"])))]
            entries.sort(key=lambda e: float(e.get("view_count") or 0), reverse=True)
            for entry in entries:
                if opens >= MAX_FORMAT_PAGE_OPENS:
                    return found
                opens += 1
                info = _verified_info(entry, game, dd, state)
                if not info:
                    continue
                vkey = video_key(entry["id"])
                items = [i for i in extract_items(info, fmt, game)
                         if not any(state.get_kv(k) for k in used_label_keys(i.label))
                         and not state.get_kv(item_key(fmt, vkey, i.label))]
                if not items:
                    log.info("skip %s for %s: no unused %s item", entry["id"], fmt.name, fmt.name)
                    state.set_kv(format_reject_key(fmt.key, video_key(entry["id"])), "no unused items")
                    continue
                video = to_source_video(info, game, dd)
                log.info("discovered %s for %s: %s (%d item(s))", game.name, fmt.name, video.title, len(items))
                found.append((video, items))
                keys.add(video.key)
                if len(found) >= want:
                    return found
    return found


def discover_videos(d: DiscoveryConfig, state: State) -> list[SourceVideo]:
    """Rotate through the catalog, returning up to `videos_per_harvest` verified CC videos."""
    games = select_games(d.games)
    start = int(state.get_kv("discover_index") or 0) % len(games)
    found: list[SourceVideo] = []
    steps = 0
    for steps in range(1, len(games) + 1):
        game = games[(start + steps - 1) % len(games)]
        progress.stage("discover", f"Searching YouTube for {game.name}")
        for query in game.queries:
            try:
                entries = pick_entries(_search(query, d.candidates_per_query), game, d, state.seen)
            except Exception as exc:
                log.warning("search '%s' failed: %s", query, str(exc)[:200])
                continue
            for entry in entries:
                video = _verify(entry, game, d, state)
                if video:
                    log.info("discovered %s: %s (%s)", game.name, video.title, video.url)
                    found.append(video)
                    break
            if found and len(found) >= d.videos_per_harvest:
                break
            if any(v.source.game == game.name for v in found):
                break
        if len(found) >= d.videos_per_harvest:
            break
    state.set_kv("discover_index", str((start + steps) % len(games)))
    return found
