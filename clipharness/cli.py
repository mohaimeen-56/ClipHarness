"""Command line: init, doctor, auth, process, tick, daemon, status."""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterator

from clipharness import progress, retention
from clipharness.config import Config, ConfigError, SourceConfig, load_config
from clipharness.scheduling import is_due, quota_day

log = logging.getLogger("clipharness")
ROOT = Path(__file__).resolve().parents[1]
STALE_LOCK_HOURS = 6
INIT_DIRS = ("secrets", "assets/bgm", "assets/luts", "output", "work", "state", "logs")


class LockedError(RuntimeError):
    pass


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # POSIX: signal 0 only checks existence
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_is_stale(path: Path) -> bool:
    try:
        pid = int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return time.time() - path.stat().st_mtime > STALE_LOCK_HOURS * 3600
    return not pid_alive(pid)


@contextmanager
def run_lock(path: Path) -> Iterator[None]:
    """Stop two ticks (e.g. Task Scheduler + a manual run) from processing at once.

    A lock left by a crashed or killed run is broken as soon as its PID is gone.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and _lock_is_stale(path):
        path.unlink(missing_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise LockedError(f"another run holds {path}") from exc
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)
        progress.idle()


def _setup_logging(base: Path, verbose: bool) -> None:
    (base / "logs").mkdir(parents=True, exist_ok=True)
    handlers = [logging.StreamHandler(sys.stdout),
                RotatingFileHandler(base / "logs" / "clipharness.log", maxBytes=2_000_000, backupCount=3,
                                    encoding="utf-8")]
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _state(cfg: Config):
    from clipharness.state import State
    return State(cfg.path(cfg.state_db))


def cmd_init(config_path: Path) -> int:
    base = config_path.resolve().parent
    for d in INIT_DIRS:
        (base / d).mkdir(parents=True, exist_ok=True)
    if config_path.exists():
        print(f"{config_path} already exists; left unchanged.")
    else:
        shutil.copyfile(ROOT / "config.example.yaml", config_path)
        print(f"Created {config_path}. Edit `sources`, `publish.made_for_kids`, then run `doctor`.")
    return 0


def _check(ok: bool, label: str, hint: str = "") -> bool:
    print(f"[{'ok' if ok else '!!'}] {label}" + (f"  -> {hint}" if hint and not ok else ""))
    return ok


def cmd_doctor(cfg: Config) -> int:
    import importlib.util

    from clipharness.ffmpeg_utils import missing_tools
    from clipharness.llm import OllamaClient
    from clipharness.transcribe import available_backend

    missing = missing_tools()
    hard = _check(not missing, "ffmpeg/ffprobe with required filters", ", ".join(missing))
    hard &= _check(importlib.util.find_spec("yt_dlp") is not None, "yt-dlp", "pip install yt-dlp")
    _check(available_backend() is not None, f"transcription backend: {available_backend()}",
           "pip install openai-whisper (or faster-whisper); captions are skipped without it")
    if cfg.llm.provider != "none":
        _check(OllamaClient(cfg.llm.url, cfg.llm.model).available(), f"Ollama model {cfg.llm.model}",
               f"optional: install Ollama, then `ollama pull {cfg.llm.model}`")
    yt = cfg.publish.youtube
    if yt.enabled and yt.method == "browser":
        _check(importlib.util.find_spec("playwright") is not None, "Playwright", "pip install playwright")
        profile = cfg.path(yt.browser_profile)
        _check(profile.exists() and any(profile.iterdir()), f"Studio browser profile ({yt.browser_channel})",
               "python -m clipharness login youtube")
    elif yt.enabled:
        libs = all(importlib.util.find_spec(m) is not None for m in ("googleapiclient", "google_auth_oauthlib"))
        _check(libs, "YouTube API libraries", "pip install google-api-python-client google-auth-oauthlib")
        _check(cfg.path(yt.client_secrets).exists(), "YouTube OAuth client file", "see README 'YouTube setup'")
        _check(cfg.path(yt.token).exists(), "YouTube token", "python -m clipharness auth youtube")
    fb = cfg.publish.facebook
    if fb.enabled:
        _check(bool(fb.page_id), "facebook.page_id set")
        _check(bool(os.environ.get(fb.token_env)), f"env var {fb.token_env} present (value not shown)")
    bgm = cfg.path(cfg.render.bgm_dir)
    from clipharness.pipeline import AUDIO_EXT
    n_tracks = len([p for p in bgm.iterdir() if p.suffix.lower() in AUDIO_EXT]) if bgm and bgm.is_dir() else 0
    print(f"[--] music tracks: {n_tracks} (only use tracks you are licensed for)")
    hard &= _check(bool(cfg.sources) or cfg.discovery.enabled,
                   f"sources configured: {len(cfg.sources)}, discovery: {'on' if cfg.discovery.enabled else 'off'}",
                   "add sources or enable discovery in config.yaml")
    print(f"[--] made for kids: {cfg.publish.made_for_kids}")
    print(f"[--] publishing: {'PUBLIC APPROVED' if cfg.publish.public_approved else 'review mode (private/draft)'}")
    return 0 if hard else 1


def cmd_login(cfg: Config) -> int:
    from clipharness.uploaders.youtube_studio import login
    yt = cfg.publish.youtube
    print(f"A separate {yt.browser_channel} window (ClipHarness profile) is opening on YouTube Studio.\n"
          "1) Sign in there with your channel's Google account.\n"
          "2) When the Studio dashboard shows, CLOSE that window. Then the login is checked.")
    if login(cfg.path(yt.browser_profile), yt.browser_channel):
        print("Signed in: YouTube Studio session saved for uploads.")
        return 0
    print("Not signed in: the window closed without a YouTube Studio session. Run login again.")
    return 1


def cmd_auth(cfg: Config, platform: str) -> int:
    from clipharness.uploaders.youtube import authorize
    yt = cfg.publish.youtube
    authorize(cfg.path(yt.client_secrets), cfg.path(yt.token))
    print("YouTube authorized; token saved locally.")
    return 0


def _source_for(cfg: Config, args) -> SourceConfig:
    if args.game:
        if not args.rights:
            raise ConfigError("--rights own|permission|cc-by is required with --game")
        from clipharness.games import CATALOG
        spec = next((g for g in CATALOG if g.name.lower() == args.game.lower()), None)
        return SourceConfig(url=args.source, game=spec.name if spec else args.game, rights=args.rights,
                            genre_tag=args.genre_tag or (spec.genre_tag if spec else "Gaming"),
                            rating=spec.rating if spec else None)
    for src in cfg.sources:
        if src.url == args.source or args.source.startswith(src.url):
            return src
    if len(cfg.sources) == 1:
        return SourceConfig(**{**cfg.sources[0].__dict__, "url": args.source})
    raise ConfigError("pass --game and --rights for a source that is not in config.yaml")


def cmd_process(cfg: Config, args) -> int:
    from clipharness.download import single_video
    from clipharness.pipeline import process_video
    state = _state(cfg)
    video = single_video(args.source, _source_for(cfg, args))
    with run_lock(cfg.path(cfg.state_db).parent / "run.lock"):
        ids = process_video(cfg, state, video)
    print(f"{len(ids)} clip(s) rendered. See {cfg.path(cfg.output_dir)} (report.md in each folder).")
    return 0


def cmd_discover(cfg: Config) -> int:
    """Dry run of discovery: shows what would be clipped next, marks nothing as used."""
    from dataclasses import replace as dc_replace

    from clipharness.discover import discover_videos
    from clipharness.state import State
    scratch = State(cfg.path(cfg.workdir) / "discover_dryrun.db")
    d = dc_replace(cfg.discovery, videos_per_harvest=max(3, cfg.discovery.videos_per_harvest))
    real = _state(cfg)
    for v in discover_videos(d, _SeenProxy(scratch, real)):
        print(f"{v.source.game:<22} {v.url}  {v.title[:70]}")
        print(f"{'':<22} {v.credit}")
    return 0


class _SeenProxy:
    """State view for dry runs: reads 'seen' from the real DB, writes only to a scratch DB."""

    def __init__(self, scratch, real):
        self._scratch, self._real = scratch, real

    def seen(self, key: str) -> bool:
        return self._real.seen(key) or self._scratch.seen(key)

    def __getattr__(self, name):
        return getattr(self._scratch, name)


def cmd_edl(cfg: Config, path: Path) -> int:
    from clipharness.edl import render_edl
    with run_lock(cfg.path(cfg.state_db).parent / "run.lock"):
        clip_id, clip_dir, status = render_edl(cfg, _state(cfg), path)
    print(f"clip {clip_id}: {status}  {clip_dir}")
    if status == "review":
        print(f"Watch it, then publish with: python -m clipharness upload {clip_id}")
    return 0 if status == "review" else 1


def cmd_upload(cfg: Config, clip_id: int, platform: str) -> int:
    from clipharness.posting import upload_clip_now
    with run_lock(cfg.path(cfg.state_db).parent / "run.lock"):
        result = upload_clip_now(cfg, _state(cfg), clip_id, platform, datetime.now(timezone.utc))
    print(result)
    return 0 if "uploaded clip" in result else 1


def cmd_harvest(cfg: Config) -> int:
    """Harvest now, whatever the schedule says (the dashboard's 'Run harvest now')."""
    from clipharness.pipeline import harvest
    with run_lock(cfg.path(cfg.state_db).parent / "run.lock"):
        made = harvest(cfg, _state(cfg), datetime.now(timezone.utc))
    print(f"harvest: {made} new Short(s)")
    return 0


def tick(cfg: Config) -> list[str]:
    from clipharness.pipeline import harvest
    from clipharness.posting import post_due
    state = _state(cfg)
    now = datetime.now(timezone.utc)
    with run_lock(cfg.path(cfg.state_db).parent / "run.lock"):
        last = state.get_kv("last_harvest")
        if is_due(now, datetime.fromisoformat(last) if last else None, cfg.publish.harvest_interval_hours):
            log.info("harvest: %d new clip(s)", harvest(cfg, state, now))
        posted = post_due(cfg, state, datetime.now(timezone.utc))
        retention.run(cfg, state)   # inside the lock: no harvest is using work/ or output/ right now
        return posted


def cmd_daemon(cfg: Config, minutes: float) -> int:
    log.info("daemon: tick every %g min (Ctrl+C to stop)", minutes)
    try:
        while True:
            try:
                tick(cfg)
            except LockedError as exc:
                log.info("skipped tick: %s", exc)
            except Exception:
                log.exception("tick failed")
            time.sleep(minutes * 60)
    except KeyboardInterrupt:
        return 0


def cmd_status(cfg: Config) -> int:
    state = _state(cfg)
    now = datetime.now(timezone.utc)
    counts = state.status_counts()
    print(f"clips: {counts['clips'] or 'none'}")
    print(f"uploads: {counts['uploads'] or 'none'}")
    print(f"YouTube quota used today: {state.quota_used('youtube', quota_day(now))}/{cfg.publish.youtube.daily_quota}")
    print(f"last harvest: {state.get_kv('last_harvest') or 'never'}")
    nxt = state.next_ready_clip("youtube")
    print(f"next for YouTube: {nxt['meta'].get('title') if nxt else 'nothing ready'}")
    return 0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="clipharness", description=__doc__)
    p.add_argument("-c", "--config", default="config.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create config.yaml and folders")
    sub.add_parser("doctor", help="check tools, credentials and config")
    sub.add_parser("auth", help="one-time OAuth consent (API method)").add_argument("platform", choices=["youtube"])
    sub.add_parser("login", help="sign in to YouTube Studio once (browser method)").add_argument(
        "platform", choices=["youtube"])
    sub.add_parser("discover", help="list Creative Commons gameplay found now (no download)")
    sub.add_parser("edl", help="render, QC and queue a Short from an edit decision list (JSON)").add_argument("file")
    up = sub.add_parser("upload", help="publish one reviewed clip now")
    up.add_argument("clip_id", type=int)
    up.add_argument("--platform", default="youtube", choices=["youtube", "facebook"])
    pr = sub.add_parser("process", help="clip one video or file now (no upload)")
    pr.add_argument("source")
    pr.add_argument("--game")
    pr.add_argument("--rights", choices=["own", "permission", "cc-by"])  # cc-by is re-checked on the page
    pr.add_argument("--genre-tag")
    sub.add_parser("tick", help="harvest if due, then upload if due (for Task Scheduler)")
    sub.add_parser("harvest", help="harvest now, ignoring the schedule")
    sub.add_parser("daemon", help="run tick on a loop").add_argument("--minutes", type=float, default=30)
    sub.add_parser("status", help="queue and quota summary")
    dash = sub.add_parser("dashboard", help="local web dashboard (http://127.0.0.1:8765)")
    dash.add_argument("--port", type=int, default=8765)
    dash.add_argument("--no-browser", action="store_true")
    return p


def _utf8_console() -> None:
    """Windows consoles default to cp1252; video titles contain emoji/symbols that would crash prints."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv=None) -> int:
    _utf8_console()
    args = _parser().parse_args(argv)
    config_path = Path(args.config)
    if args.cmd == "init":
        return cmd_init(config_path)
    try:
        cfg = load_config(config_path)
        _setup_logging(cfg.base_dir, args.verbose)
        progress.configure(cfg.path(cfg.state_db).parent / "progress.json")
        if args.cmd == "harvest":
            return cmd_harvest(cfg)
        if args.cmd == "doctor":
            return cmd_doctor(cfg)
        if args.cmd == "auth":
            return cmd_auth(cfg, args.platform)
        if args.cmd == "login":
            return cmd_login(cfg)
        if args.cmd == "discover":
            return cmd_discover(cfg)
        if args.cmd == "edl":
            return cmd_edl(cfg, Path(args.file))
        if args.cmd == "upload":
            return cmd_upload(cfg, args.clip_id, args.platform)
        if args.cmd == "dashboard":
            from clipharness.dashboard import serve
            serve(cfg, args.port, open_browser=not args.no_browser)
            return 0
        if args.cmd == "process":
            return cmd_process(cfg, args)
        if args.cmd == "tick":
            tick(cfg)
            return 0
        if args.cmd == "daemon":
            return cmd_daemon(cfg, args.minutes)
        return cmd_status(cfg)
    except (ConfigError, LockedError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
