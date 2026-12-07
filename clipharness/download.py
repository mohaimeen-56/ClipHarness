"""Find new videos at a source and fetch them (yt-dlp for YouTube/Twitch/Kick/etc., or local files)."""
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from clipharness import progress
from clipharness.config import SourceConfig
from clipharness.state import State

log = logging.getLogger(__name__)
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".webm", ".flv", ".ts", ".m4v"}
SKIP_LIVE = {"is_live", "is_upcoming", "post_live"}
SETTLE_SECONDS = 120


class DownloadError(RuntimeError):
    pass


@dataclass(frozen=True)
class SourceVideo:
    key: str
    url: str
    title: str
    source: SourceConfig
    local_path: Optional[Path] = None
    credit: Optional[str] = None          # attribution line for the description (CC sources)
    age_limit: Optional[int] = None
    game_evidence: str = "set in config, not detected"
    duration: Optional[float] = None      # seconds, when known before download (long-stream mode)


def _local_key(p: Path) -> str:
    stat = p.stat()
    digest = hashlib.sha1(f"{p.resolve()}|{stat.st_size}|{int(stat.st_mtime)}".encode()).hexdigest()[:16]
    return f"file:{digest}"


def _settled(f: Path) -> bool:
    """False while a recorder (e.g. OBS) may still be writing the file."""
    return time.time() - f.stat().st_mtime >= SETTLE_SECONDS


def _local_videos(src: SourceConfig) -> list[SourceVideo]:
    p = Path(src.url).expanduser()
    files = [p] if p.is_file() else sorted(
        (f for f in p.iterdir() if f.suffix.lower() in VIDEO_EXT), key=lambda f: f.stat().st_mtime, reverse=True)
    files = [f for f in files if _settled(f)]
    return [SourceVideo(_local_key(f), str(f), f.stem, src, f.resolve()) for f in files]


def _is_local(url: str) -> bool:
    return "://" not in url and Path(url).expanduser().exists()


def _ydl(opts: dict):
    try:
        from yt_dlp import YoutubeDL
    except ImportError as exc:
        raise DownloadError("yt-dlp is not installed: pip install yt-dlp") from exc
    return YoutubeDL({"quiet": True, "no_warnings": True, "noprogress": True, **opts})


def _flatten(info: dict) -> list[dict]:
    entries = info.get("entries")
    if entries is None:
        return [info]
    out = []
    for e in entries:
        if isinstance(e, dict):
            out.extend(_flatten(e) if e.get("entries") is not None else [e])
    return out


def _remote_videos(src: SourceConfig) -> list[SourceVideo]:
    opts = {"extract_flat": "in_playlist", "skip_download": True, "playlistend": max(1, src.max_new_videos * 5)}
    with _ydl(opts) as ydl:
        info = ydl.extract_info(src.url, download=False)
    videos = []
    for e in _flatten(info or {}):
        if e.get("live_status") in SKIP_LIVE or not e.get("id"):
            continue
        url = e.get("webpage_url") or e.get("url") or src.url
        ie = e.get("ie_key") or e.get("extractor_key") or info.get("extractor_key") or "web"
        videos.append(SourceVideo(f"{ie.lower()}:{e['id']}", url, e.get("title") or "", src))
    return videos


def resolve_local(src: SourceConfig, base_dir: Optional[Path]) -> SourceConfig:
    """Relative local paths in config.yaml are relative to the config file, not the cwd."""
    if "://" in src.url or base_dir is None or Path(src.url).expanduser().is_absolute():
        return src
    return SourceConfig(**{**src.__dict__, "url": str((base_dir / src.url).resolve())})


def list_new_videos(src: SourceConfig, state: State, base_dir: Optional[Path] = None) -> list[SourceVideo]:
    """Newest unprocessed videos at a source, at most `max_new_videos`."""
    src = resolve_local(src, base_dir)
    found = _local_videos(src) if _is_local(src.url) else _remote_videos(src)
    return [v for v in found if not state.seen(v.key)][: src.max_new_videos]


def single_video(url: str, src: SourceConfig) -> SourceVideo:
    if _is_local(url):
        p = Path(url).expanduser()
        if not p.is_file():
            raise DownloadError(f"{p} is a folder, not a video file")
        return SourceVideo(_local_key(p), str(p), p.stem, src, p.resolve())
    with _ydl({"skip_download": True, "noplaylist": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise DownloadError(f"no video information for {url}")
    if info.get("entries") is not None:
        raise DownloadError(f"{url} is a playlist or channel; give one video URL")
    if info.get("live_status") in SKIP_LIVE:
        raise DownloadError(f"{url} is a live or upcoming stream")
    ie = (info.get("extractor_key") or "web").lower()
    page = info.get("webpage_url") or url
    title = info.get("title") or ""
    credit = None
    if src.rights == "cc-by":
        if "creative commons" not in str(info.get("license") or "").lower():
            raise DownloadError(f"{page} is not Creative Commons licensed ({info.get('license')}); not used")
        channel = info.get("channel") or info.get("uploader") or "unknown channel"
        credit = f'Original footage: "{title}" by {channel} ({page}), {info.get("license")}.'
    return SourceVideo(f"{ie}:{info.get('id')}", page, title, src, credit=credit, age_limit=info.get("age_limit"),
                       duration=info.get("duration"))


def download(video: SourceVideo, dest: Path) -> Path:
    progress.stage("download", video.title or video.url)
    if video.local_path is not None:
        return video.local_path
    dest.mkdir(parents=True, exist_ok=True)
    h = video.source.max_height
    opts = {
        "format": f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b",
        "merge_output_format": "mp4",
        # Folder via `paths` so a '%' in the work path is not read as template syntax.
        "paths": {"home": str(dest), "temp": str(dest)},
        "outtmpl": "%(id)s.%(ext)s",
        "retries": 5,
        "fragment_retries": 5,
    }
    with _ydl(opts) as ydl:
        info = ydl.extract_info(video.url, download=False)
        if video.source.rights == "cc-by" and "creative commons" not in str(info.get("license") or "").lower():
            raise DownloadError(f"{video.url} is not Creative Commons licensed ({info.get('license')}); not used")
        info = ydl.process_ie_result(info, download=True)
    files = [Path(d["filepath"]) for d in (info.get("requested_downloads") or []) if d.get("filepath")]
    path = files[0] if files else Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    if not path.exists():
        raise DownloadError(f"download finished but {path} is missing")
    return path
