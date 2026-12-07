"""Upload through YouTube Studio in a real browser (no API key, no Google Cloud project).

You sign in once yourself (`python -m clipharness login youtube`); the session is kept in a
local browser profile under secrets/. Studio's page structure changes from time to time:
all selectors live in SEL, and every failure saves a screenshot to logs/ for diagnosis.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from clipharness.uploaders import UploadError

log = logging.getLogger(__name__)
STUDIO = "https://studio.youtube.com"
UPLOAD_URL = "https://www.youtube.com/upload"
LOGIN_TIMEOUT_S = 1800
UPLOAD_TIMEOUT_S = 1200
STEP_TIMEOUT_MS = 60_000

SEL = {
    "file": "input[type='file']",
    "title": "#title-textarea #textbox",
    "description": "#description-textarea #textbox",
    "kids_yes": "tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_MFK']",
    "kids_no": "tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']",
    "show_more": "#toggle-button",
    "tags": "#tags-container input#text-input, ytcp-free-text-chip-bar input#text-input",
    "next": "#next-button",
    "visibility": "tp-yt-paper-radio-button[name='{v}']",
    "progress": "ytcp-video-upload-progress .progress-label, .progress-label",
    "link": "span.video-url-fadeable a, a.ytcp-video-info",
    "done": "#done-button",
    "share_dialog": "ytcp-video-share-dialog",
    "uploads_dialog": "ytcp-uploads-dialog",
    "publish_anyway_dialog": "text=still checking your content",
}
LIMIT_WORDS = ("daily upload limit", "upload limit reached")
CHECK_TIMEOUT_S = 1200
CHECK_FLAG_WORDS = ("copyright", "restriction", "issue found", "issues found", "limited")


def _require_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise UploadError("Playwright missing: pip install playwright") from exc
    return sync_playwright


PLAYWRIGHT_CHANNELS = {"msedge", "chrome", "chrome-beta", "msedge-beta"}
BRAVE_PATHS = (
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/usr/bin/brave-browser",
)


def browser_target(channel: str) -> dict:
    """Playwright launch kwargs: a named channel (msedge/chrome), 'brave', or a path to any Chromium exe."""
    if channel in PLAYWRIGHT_CHANNELS:
        return {"channel": channel}
    if channel.lower() == "brave":
        for path in BRAVE_PATHS:
            if Path(path).is_file():
                return {"executable_path": path}
        raise UploadError("Brave not found; set publish.youtube.browser_channel to brave.exe's full path")
    if Path(channel).is_file():
        return {"executable_path": channel}
    raise UploadError(f"unknown browser {channel!r}: use msedge, chrome, brave or a browser .exe path")


def _launch(p, profile: Path, channel: str, headless: bool):
    """Start the browser on the saved profile.

    True headless mode advertises "HeadlessChrome" and Studio answers with an
    "unsupported browser" page, so `headless` instead opens a normal window off-screen.
    """
    profile.mkdir(parents=True, exist_ok=True)
    target = browser_target(channel)
    args = ["--disable-blink-features=AutomationControlled"]
    if headless:
        args.append("--window-position=-32000,-32000")
    try:
        return p.chromium.launch_persistent_context(
            user_data_dir=str(profile), headless=False, **target,
            viewport={"width": 1400, "height": 900},
            ignore_default_args=["--enable-automation"], args=args)
    except Exception as exc:
        raise UploadError(f"could not start {channel}: {str(exc)[:300]}") from exc


def _is_signed_in(url: str) -> bool:
    return url.startswith(STUDIO) and "accounts.google.com" not in url


EXE_PATHS = {
    "brave": BRAVE_PATHS,
    "msedge": (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
               r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    "chrome": (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")),
}
DEBUG_PORT = 9333


def browser_exe(channel: str) -> str:
    if Path(channel).is_file():
        return channel
    for path in EXE_PATHS.get(channel.lower(), ()):
        if Path(path).is_file():
            return path
    raise UploadError(f"cannot find the {channel} executable; set browser_channel to its full path")


def _connect(p, port: int):
    last = None
    for _ in range(30):
        try:
            return p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        except Exception as exc:  # browser still starting
            last = exc
            time.sleep(1)
    raise UploadError(f"could not attach to the browser on port {port}: {last}")


def _signed_in_url(browser) -> Optional[str]:
    for ctx in browser.contexts:
        for pg in ctx.pages:
            if _is_signed_in(pg.url) and "/channel/" in pg.url:
                return pg.url
    return None


def profile_in_use(profile: Path) -> bool:
    """Chromium keeps `lockfile` open exclusively while a browser uses the profile (Windows)."""
    lock = profile / "lockfile"
    if not lock.exists():
        return False
    try:
        lock.unlink()  # succeeds only when the lock is stale
        return False
    except PermissionError:
        return True
    except OSError:
        return True


def login(profile: Path, channel: str) -> bool:
    """Open a normal (non-automated) browser window; the user signs in and closes it.

    No automation is attached while the user signs in, so Google sees an ordinary browser.
    This also survives the browser re-launching itself (the launcher process may exit early):
    we wait until nothing holds the profile, then verify the saved session headlessly.
    """
    profile.mkdir(parents=True, exist_ok=True)
    subprocess.Popen([browser_exe(channel), f"--user-data-dir={profile}", "--no-first-run",
                      "--no-default-browser-check", STUDIO])
    deadline = time.time() + LOGIN_TIMEOUT_S
    time.sleep(5)
    while time.time() < deadline and profile_in_use(profile):
        time.sleep(3)
    if profile_in_use(profile):
        raise UploadError(f"browser still open after {LOGIN_TIMEOUT_S // 60} minutes; close it and run login again")
    time.sleep(2)
    return check_session(profile, channel, headless=True)


def check_session(profile: Path, channel: str, headless: bool = True) -> bool:
    with _require_playwright()() as p:
        ctx = _launch(p, profile, channel, headless=headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(STUDIO, wait_until="domcontentloaded")
            for _ in range(15):  # a real session redirects to /channel/<id>
                if _is_signed_in(page.url) and "/channel/" in page.url:
                    return True
                page.wait_for_timeout(1000)
            return False
        finally:
            ctx.close()


def _replace_text(page, locator, text: str) -> None:
    locator.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Delete")
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line:
            page.keyboard.insert_text(line)
        if i < len(lines) - 1:
            page.keyboard.press("Enter")


def _set_tags(page, tags) -> None:
    if not tags:
        return
    try:
        page.locator(SEL["show_more"]).first.click(timeout=10_000)
        page.locator(SEL["tags"]).first.click(timeout=10_000)
        page.keyboard.insert_text(",".join(tags) + ",")
    except Exception as exc:  # tags are optional; never fail an upload over them
        log.warning("could not set tags in Studio: %s", str(exc)[:200])


def _wait_uploaded(page, timeout_s: float) -> None:
    deadline = time.time() + timeout_s
    label = ""
    while time.time() < deadline:
        texts = page.locator(SEL["progress"]).all_inner_texts()
        label = " ".join(t.strip() for t in texts if t.strip())
        low = label.lower()
        if any(w in low for w in LIMIT_WORDS):
            raise UploadError(f"YouTube says: {label}")
        if label and "uploading" not in low:
            return
        page.wait_for_timeout(3000)
    raise UploadError(f"upload did not finish in {timeout_s:.0f}s (last status: {label or 'none'})")


def _progress_text(page) -> str:
    texts = page.locator(SEL["progress"]).all_inner_texts()
    return " ".join(t.strip() for t in texts if t.strip())


def check_outcome(label: str) -> Optional[str]:
    """'ok', 'flagged', or None while YouTube's copyright/ad-suitability checks are still running."""
    low = label.lower()
    if "no issues found" in low:
        return "ok"
    if any(w in low for w in CHECK_FLAG_WORDS):
        return "flagged"
    if "checks complete" in low:
        return "ok"
    return None


def _wait_checks(page, timeout_s: float) -> None:
    """Publishing before checks finish risks a strike, so wait for YouTube's verdict."""
    deadline = time.time() + timeout_s
    label = ""
    while time.time() < deadline:
        label = _progress_text(page)
        outcome = check_outcome(label)
        if outcome == "ok":
            return
        if outcome == "flagged":
            raise UploadError(f"YouTube checks flagged this Short ({label}); left as a private draft")
        page.wait_for_timeout(5000)
    raise UploadError(f"YouTube checks still running after {timeout_s:.0f}s ({label}); left as a private draft")


PUBLISH_CONFIRM_TIMEOUT_S = 180
_PUBLISHED = re.compile(r"\b(video|short)\s+(published|scheduled)\b", re.I)
_LINK = re.compile(r"https://(?:www\.)?(?:youtube\.com/shorts/|youtu\.be/)[\w-]{11}")


def _visible(page, selector: str) -> bool:
    loc = page.locator(selector)
    return loc.count() > 0 and loc.first.is_visible()


def _wait_published(page) -> None:
    """Closing the browser before Studio confirms leaves the video as a Draft, so wait for proof."""
    deadline = time.time() + PUBLISH_CONFIRM_TIMEOUT_S
    while time.time() < deadline:
        if _visible(page, SEL["publish_anyway_dialog"]):
            raise UploadError("Studio still wants to check the content; not publishing over a strike warning")
        if _visible(page, SEL["share_dialog"]):
            return
        confirm = page.get_by_text(_PUBLISHED)
        if confirm.count() and confirm.first.is_visible():
            return
        page.wait_for_timeout(1000)
    raise UploadError("Studio did not confirm publishing; the video may be a Draft in YouTube Studio")


def _video_link(page) -> Optional[str]:
    """The Short's public URL from any link or text Studio shows (its markup changes often)."""
    for _ in range(10):
        hrefs = page.locator("a").evaluate_all("els => els.map(e => e.href || '')")
        for href in hrefs:
            m = _LINK.search(href)
            if m:
                return m.group(0)
        m = _LINK.search(page.content())
        if m:
            return m.group(0)
        page.wait_for_timeout(1000)
    return None


def _screenshot(page, shots_dir: Path) -> Optional[Path]:
    try:
        shots_dir.mkdir(parents=True, exist_ok=True)
        path = shots_dir / f"studio_fail_{datetime.now():%Y%m%d_%H%M%S}.png"
        page.screenshot(path=str(path), full_page=True)
        return path
    except Exception:
        return None


def _fill_details(page, path: Path, meta: dict, made_for_kids: bool) -> None:
    page.locator(SEL["file"]).first.set_input_files(str(path))
    title = page.locator(SEL["title"]).first
    title.wait_for(state="visible", timeout=STEP_TIMEOUT_MS)
    _replace_text(page, title, meta["title"])
    _replace_text(page, page.locator(SEL["description"]).first, meta["description"])
    page.locator(SEL["kids_yes" if made_for_kids else "kids_no"]).first.click(timeout=STEP_TIMEOUT_MS)
    _set_tags(page, meta.get("tags") or [])


def _finish(page, visibility: str, timeout_s: float) -> Optional[str]:
    for _ in range(3):
        page.locator(SEL["next"]).first.click(timeout=STEP_TIMEOUT_MS)
        page.wait_for_timeout(1500)
    page.locator(SEL["visibility"].format(v=visibility.upper())).first.click(timeout=STEP_TIMEOUT_MS)
    link = _video_link(page)
    _wait_uploaded(page, timeout_s)
    if visibility == "public":
        _wait_checks(page, CHECK_TIMEOUT_S)
    page.locator(SEL["done"]).first.click(timeout=STEP_TIMEOUT_MS)
    _wait_published(page)
    link = link or _video_link(page)
    page.wait_for_timeout(3000)  # let Studio finish its save calls before the browser closes
    return link


def upload(path: Path, meta: dict, made_for_kids: bool, visibility: str, profile: Path,
           channel: str = "msedge", headless: bool = False, shots_dir: Optional[Path] = None,
           timeout_s: float = UPLOAD_TIMEOUT_S) -> str:
    """Upload one Short via Studio. Returns its URL."""
    if visibility not in ("public", "private", "unlisted"):
        raise UploadError(f"invalid visibility {visibility!r}")
    with _require_playwright()() as p:
        ctx = _launch(p, profile, channel, headless)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(UPLOAD_URL, wait_until="domcontentloaded")
            page.wait_for_timeout(2000)
            if not _is_signed_in(page.url):
                raise UploadError("not signed in to YouTube Studio: run `python -m clipharness login youtube`")
            _fill_details(page, path, meta, made_for_kids)
            link = _finish(page, visibility, timeout_s)
            if not link:
                raise UploadError("Studio accepted the upload but showed no video link; check YouTube Studio")
            return link
        except UploadError:
            _screenshot(page, shots_dir or Path("logs"))
            raise
        except Exception as exc:
            shot = _screenshot(page, shots_dir or Path("logs"))
            raise UploadError(f"YouTube Studio step failed: {str(exc)[:300]} (screenshot: {shot})") from exc
        finally:
            ctx.close()
