"""YouTube Data API v3 upload (free; needs your own OAuth client from Google Cloud Console)."""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from clipharness.uploaders import UploadError

log = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly"]
RETRYABLE = {500, 502, 503, 504}
MAX_RETRIES = 5
CHUNK = 8 * 1024 * 1024


def _require_libs():
    try:
        import google.auth.transport.requests  # noqa: F401
        import google_auth_oauthlib.flow  # noqa: F401
        import googleapiclient.discovery  # noqa: F401
    except ImportError as exc:
        raise UploadError("YouTube libraries missing: pip install google-api-python-client "
                          "google-auth-oauthlib google-auth-httplib2") from exc


def _network_errors() -> tuple:
    """Transient transport errors worth retrying (connection resets, timeouts, TLS hiccups)."""
    errors: tuple = (OSError,)
    try:
        import httplib2
        errors += (httplib2.HttpLib2Error,)
    except ImportError:
        pass
    return errors


def authorize(client_secrets: Path, token_path: Path) -> None:
    """One-time interactive consent in your browser. Stores a refresh token locally."""
    _require_libs()
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not client_secrets.exists():
        raise UploadError(f"{client_secrets} not found. See README: 'YouTube setup'.")
    creds = InstalledAppFlow.from_client_secrets_file(str(client_secrets), SCOPES).run_local_server(port=0)
    _save_token(token_path, creds.to_json())


def _save_token(token_path: Path, data: str) -> None:
    """Write then rename, so a crash never leaves a half-written (useless) refresh token."""
    token_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = token_path.with_suffix(".tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, token_path)


def load_credentials(token_path: Path):
    _require_libs()
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    if not token_path.exists():
        raise UploadError("no YouTube token: run `python -m clipharness auth youtube` once")
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            _save_token(token_path, creds.to_json())
        else:
            raise UploadError("YouTube token invalid: run `python -m clipharness auth youtube` again")
    return creds


def build_body(meta: dict, privacy: str, made_for_kids: bool, category_id: str, language: str) -> dict:
    if privacy not in ("public", "private", "unlisted"):
        raise UploadError(f"invalid privacy {privacy!r}")
    return {
        "snippet": {
            "title": meta["title"],
            "description": meta["description"],
            "tags": list(meta.get("tags", [])),
            "categoryId": category_id,
            "defaultLanguage": language,
            "defaultAudioLanguage": language,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(made_for_kids),
            "embeddable": True,
        },
    }


def upload(path: Path, body: dict, creds) -> str:
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    service = build("youtube", "v3", credentials=creds, cache_discovery=False)
    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=CHUNK, resumable=True)
    request = service.videos().insert(part="snippet,status", body=body, media_body=media)
    response, retries = None, 0
    try:
        while response is None:
            try:
                _, response = request.next_chunk()
            except HttpError as exc:
                status = getattr(exc.resp, "status", 0)
                if status in RETRYABLE and retries < MAX_RETRIES:
                    retries += 1
                    time.sleep(2 ** retries)
                    continue
                raise UploadError(f"YouTube upload failed ({status}): {exc}") from exc
            except _network_errors() as exc:
                if retries < MAX_RETRIES:
                    retries += 1
                    time.sleep(2 ** retries)
                    continue
                raise UploadError(f"YouTube upload failed (network): {exc}") from exc
    finally:
        media.stream().close()  # release the file so Windows can move/delete it
    if "id" not in response:
        raise UploadError(f"YouTube returned no video id: {response}")
    return str(response["id"])


def verify(video_id: str, creds) -> dict:
    """Read back what YouTube stored, so the log reflects the platform's answer."""
    from googleapiclient.discovery import build
    service = build("youtube", "v3", credentials=creds, cache_discovery=False)
    items = service.videos().list(part="status,snippet", id=video_id).execute().get("items", [])
    if not items:
        raise UploadError(f"video {video_id} not found after upload")
    status = items[0]["status"]
    return {"uploadStatus": status.get("uploadStatus"), "privacyStatus": status.get("privacyStatus"),
            "madeForKids": status.get("madeForKids"), "title": items[0]["snippet"].get("title")}
