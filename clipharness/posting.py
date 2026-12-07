"""Upload the next ready Short to each enabled platform when the schedule allows."""
from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Callable

from clipharness import progress
from clipharness.config import Config
from clipharness.scheduling import can_post, is_due, privacy_for, quota_allows, quota_day, utc_day
from clipharness.state import State
from clipharness.uploaders import UploadError

log = logging.getLogger(__name__)
FAILURE_COOLDOWN_HOURS = 1.0


def enabled_platforms(cfg: Config) -> list[str]:
    pub = cfg.publish
    return [name for name, on in (("youtube", pub.youtube.enabled), ("facebook", pub.facebook.enabled)) if on]


def _made_for_kids(cfg: Config, clip: dict) -> bool:
    """The per-video decision stored at render time; config value as a fallback."""
    value = clip["meta"].get("made_for_kids")
    if isinstance(value, bool):
        return value
    return cfg.publish.made_for_kids is True


def _upload_youtube(cfg: Config, clip: dict, charge: Callable[[], None]) -> str:
    yt, pub = cfg.publish.youtube, cfg.publish
    if yt.method == "browser":
        from clipharness.uploaders import youtube_studio
        return youtube_studio.upload(
            Path(clip["path"]), clip["meta"], _made_for_kids(cfg, clip), privacy_for(pub),
            cfg.path(yt.browser_profile), yt.browser_channel, yt.headless, cfg.base_dir / "logs")
    from clipharness.uploaders import youtube
    creds = youtube.load_credentials(cfg.path(yt.token))
    body = youtube.build_body(clip["meta"], privacy_for(pub), _made_for_kids(cfg, clip), yt.category_id,
                              cfg.metadata.language)
    charge()  # only now does the request reach the API and cost quota
    video_id = youtube.upload(Path(clip["path"]), body, creds)
    try:
        log.info("YouTube reports %s: %s", video_id, youtube.verify(video_id, creds))
    except Exception as exc:  # verification is best-effort; the upload itself succeeded
        log.warning("uploaded %s but could not read it back: %s", video_id, exc)
    return video_id


def _upload_facebook(cfg: Config, clip: dict, charge: Callable[[], None]) -> str:
    from clipharness.uploaders.facebook import upload_reel
    fb = cfg.publish.facebook
    token = os.environ.get(fb.token_env, "")
    if not token:
        raise UploadError(f"environment variable {fb.token_env} is not set")
    charge()
    return upload_reel(Path(clip["path"]), clip["meta"]["description"], fb.page_id, token,
                       fb.graph_version, publish=cfg.publish.public_approved)


_UPLOADERS = {"youtube": _upload_youtube, "facebook": _upload_facebook}


def post_one(cfg: Config, state: State, platform: str, now: datetime) -> str:
    ok, why = can_post(now, state.last_upload_at(platform), state.uploads_on_day(platform, utc_day(now)), cfg.publish)
    if not ok:
        return f"{platform}: waiting ({why})"
    if not is_due(now, state.last_upload_at(platform, status="failed"), FAILURE_COOLDOWN_HOURS):
        return f"{platform}: cooling down after a failed upload"
    yt = cfg.publish.youtube
    if platform == "youtube" and yt.method == "api" and not quota_allows(state.quota_used("youtube", quota_day(now)), yt):
        return "youtube: daily API quota would be exceeded"
    clip = state.next_ready_clip(platform)
    if clip is None:
        return f"{platform}: queue empty"

    def charge() -> None:
        if platform == "youtube" and yt.method == "api":
            state.add_quota("youtube", quota_day(now), yt.upload_cost)

    try:
        progress.stage("publish", str(clip["meta"].get("title", "")))
        remote = _UPLOADERS[platform](cfg, clip, charge)
    except Exception as exc:  # boundary: record every failure so it is retried or surfaced
        state.record_upload(clip["id"], platform, None, "failed", str(exc)[:500], now)
        log.error("%s upload of clip %s failed: %s", platform, clip["id"], exc)
        return f"{platform}: upload failed ({exc})"
    state.record_upload(clip["id"], platform, remote, "uploaded", None, now)
    return f"{platform}: uploaded clip {clip['id']} as {remote} ({privacy_for(cfg.publish)})"


def upload_clip_now(cfg: Config, state: State, clip_id: int, platform: str, now: datetime) -> str:
    """Publish one specific, reviewed clip immediately (still within the daily cap)."""
    if platform not in enabled_platforms(cfg) or platform not in _UPLOADERS:
        return f"{platform} is not enabled in config.yaml"
    clip = state.get_clip(clip_id)
    if clip is None:
        return f"clip {clip_id} not found"
    if clip["status"] not in ("ready", "review"):
        return f"clip {clip_id} is '{clip['status']}', not ready (QC failed or rejected)"
    if state.is_uploaded(clip_id, platform):
        return f"clip {clip_id} is already uploaded to {platform}"
    if state.uploads_on_day(platform, utc_day(now)) >= cfg.publish.max_posts_per_day:
        return f"{platform}: daily cap of {cfg.publish.max_posts_per_day} reached"
    yt = cfg.publish.youtube

    def charge() -> None:
        if platform == "youtube" and yt.method == "api":
            state.add_quota("youtube", quota_day(now), yt.upload_cost)

    try:
        progress.stage("publish", str(clip["meta"].get("title", "")))
        remote = _UPLOADERS[platform](cfg, clip, charge)
    except Exception as exc:  # boundary: record and surface the failure
        state.record_upload(clip_id, platform, None, "failed", str(exc)[:500], now)
        return f"{platform}: upload failed ({exc})"
    state.record_upload(clip_id, platform, remote, "uploaded", None, now)
    return f"{platform}: uploaded clip {clip_id} as {remote} ({privacy_for(cfg.publish)})"


def post_due(cfg: Config, state: State, now: datetime) -> list[str]:
    results = [post_one(cfg, state, p, now) for p in enabled_platforms(cfg)]
    for r in results:
        log.info(r)
    return results
