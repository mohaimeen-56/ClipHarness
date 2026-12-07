"""Facebook Page Reels via the Graph API (free; needs a Page access token in an env var)."""
from __future__ import annotations

from pathlib import Path

import requests

from clipharness.uploaders import UploadError

TIMEOUT = 60
UPLOAD_TIMEOUT = 900


def _check(resp: requests.Response, step: str) -> dict:
    if not resp.ok:
        raise UploadError(f"Facebook {step} failed ({resp.status_code}): {resp.text[:300]}")
    try:
        return resp.json()
    except ValueError as exc:
        raise UploadError(f"Facebook {step} returned non-JSON") from exc


def upload_reel(path: Path, description: str, page_id: str, token: str, graph_version: str, publish: bool) -> str:
    if not page_id or not token:
        raise UploadError("facebook.page_id and the page token env var are required")
    base = f"https://graph.facebook.com/{graph_version}/{page_id}/video_reels"
    start = _check(requests.post(base, data={"upload_phase": "start", "access_token": token}, timeout=TIMEOUT), "start")
    video_id = start.get("video_id")
    if not video_id:
        raise UploadError(f"Facebook start returned no video_id: {start}")
    with path.open("rb") as fh:
        _check(requests.post(
            f"https://rupload.facebook.com/video-upload/{graph_version}/{video_id}",
            headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(path.stat().st_size)},
            data=fh, timeout=UPLOAD_TIMEOUT), "upload")
    finish = _check(requests.post(base, timeout=TIMEOUT, data={
        "upload_phase": "finish", "video_id": video_id, "access_token": token,
        "video_state": "PUBLISHED" if publish else "DRAFT", "description": description,
    }), "finish")
    if finish.get("success") is not True:
        raise UploadError(f"Facebook finish did not report success: {finish}")
    return str(video_id)
