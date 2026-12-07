"""Pure posting-cadence rules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from clipharness.config import PublishConfig, YouTubeConfig

# YouTube quota resets at midnight Pacific time; fixed UTC-8 errs on the safe side in summer.
_PACIFIC = timedelta(hours=8)


def is_due(now: datetime, last: Optional[datetime], interval_hours: float) -> bool:
    return last is None or now - last >= timedelta(hours=interval_hours)


def can_post(now: datetime, last_post: Optional[datetime], posts_today: int, pub: PublishConfig) -> tuple[bool, str]:
    if posts_today >= pub.max_posts_per_day:
        return False, f"daily cap reached ({posts_today}/{pub.max_posts_per_day})"
    if not is_due(now, last_post, pub.post_interval_hours):
        return False, f"post interval not elapsed ({pub.post_interval_hours:g} h)"
    return True, "ok"


def quota_allows(units_used: int, yt: YouTubeConfig) -> bool:
    return units_used + yt.upload_cost <= yt.daily_quota


def quota_day(now: datetime) -> str:
    return (now.astimezone(timezone.utc) - _PACIFIC).date().isoformat()


def utc_day(now: datetime) -> str:
    return now.astimezone(timezone.utc).date().isoformat()


def privacy_for(pub: PublishConfig) -> str:
    return "public" if pub.public_approved else pub.youtube.privacy_if_not_approved
