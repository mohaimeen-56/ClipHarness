"""Disk retention: keep the newest Shorts on disk, drop stale downloads.

Runs after every tick (user, 2026-12-07: "keep the latest 10 shorts, delete the old videos continuously").
Only the local copies go: posted Shorts stay on YouTube, and the database keeps every clip's record.
A clip still waiting to post (or in review) is never deleted, however old.
Only folders the pipeline makes (output/<YYYYMMDD>_...) and entries inside work/ are ever touched.
"""
from __future__ import annotations

import logging
import re
import shutil
import time
from pathlib import Path
from typing import Iterable, Optional

log = logging.getLogger(__name__)

RENDER_FOLDER = re.compile(r"^\d{8}_")         # output/20261207_youtube_<id>_<sec>[_<format>]_e<n>
UNPOSTED_STATUSES = ("ready", "review")
HOUR = 3600.0


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return path.resolve() != root.resolve()
    except ValueError:
        return False


def _mtime(path: Path) -> float:
    short = path / "short.mp4"
    return (short if short.exists() else path).stat().st_mtime


def _remove(path: Path, root: Path) -> bool:
    if not _inside(path, root) or path.is_symlink():
        log.warning("retention: refusing to delete %s (outside %s or a link)", path, root)
        return False
    try:
        shutil.rmtree(path) if path.is_dir() else path.unlink()
        return True
    except OSError as exc:   # a file still open (preview, upload): try again next tick
        log.warning("retention: could not delete %s: %s", path, exc)
        return False


def unposted_folders(clips: Iterable[dict]) -> set:
    """Folders of clips that still have to be posted (or reviewed): never pruned."""
    return {Path(c["path"]).parent.resolve() for c in clips
            if c.get("status") in UNPOSTED_STATUSES and not c.get("link") and c.get("path")}


def old_output_folders(root: Path, keep: int, protected: set) -> list[Path]:
    """Render folders beyond the newest `keep`, minus protected ones; oldest last."""
    if not root.is_dir():
        return []
    folders = sorted((p for p in root.iterdir() if p.is_dir() and RENDER_FOLDER.match(p.name)),
                     key=_mtime, reverse=True)
    return [p for p in folders[max(keep, 0):] if p.resolve() not in protected]


def prune_output(root: Path, keep: int, protected: set) -> list[Path]:
    removed = [p for p in old_output_folders(root, keep, protected) if _remove(p, root)]
    if removed:
        log.info("retention: removed %d old Short folder(s) from %s", len(removed), root)
    return removed


def prune_work(root: Path, max_age_hours: float, now: Optional[float] = None) -> list[Path]:
    """Entries in the work folder untouched for `max_age_hours` (leftovers of crashed or old runs)."""
    if not root.is_dir():
        return []
    cutoff = (now if now is not None else time.time()) - max_age_hours * HOUR
    stale = [p for p in root.iterdir() if p.stat().st_mtime < cutoff]
    removed = [p for p in stale if _remove(p, root)]
    if removed:
        log.info("retention: removed %d stale item(s) from %s", len(removed), root)
    return removed


def run(cfg, state) -> None:
    """Apply the config's retention rules; a cleanup problem never stops posting."""
    r = cfg.retention
    if not r.enabled:
        return
    try:
        protected = unposted_folders(state.list_clips(limit=100000))
        prune_output(cfg.path(cfg.output_dir), r.keep_shorts, protected)
        prune_work(cfg.path(cfg.workdir), r.work_max_age_hours)
    except Exception:   # disk cleanup is housekeeping: log it, never fail the tick
        log.exception("retention failed; will retry next tick")
