"""Local, read-only web dashboard.

    python -m clipharness dashboard        ->  http://127.0.0.1:8765

Shows what the harness is doing now, when it will harvest and post next, every Short with
its preview, scores, QC and upload outcome, the reports, failure screenshots and the live log.
It only binds to 127.0.0.1, never changes state, and serves files only from the output/ and
logs/ folders.
"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from clipharness import progress
from clipharness.config import Config
from clipharness.scheduling import quota_day, utc_day
from clipharness.state import State

log = logging.getLogger(__name__)
HOST = "127.0.0.1"
DEFAULT_PORT = 8765
WEB = Path(__file__).parent / "web"
LOG_TAIL_BYTES = 64_000
LOG_LINES = 150
CACHE_SECONDS = 30
CHUNK = 256 * 1024
CLIP_FILES = {"short.mp4": "video/mp4", "report.md": "text/plain; charset=utf-8",
              "captions.srt": "text/plain; charset=utf-8"}
SHOT_NAME = re.compile(r"^studio_fail_\d{8}_\d{6}\.png$")
_cache: dict = {}


def _cached(key: str, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = fn()
    if value:  # a failed or empty lookup is retried next time instead of being cached
        _cache[key] = (time.time(), value)
    return value


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def tail(path: Path, lines: int = LOG_LINES) -> list[str]:
    if not path.exists():
        return []
    with path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - LOG_TAIL_BYTES))
        text = fh.read().decode("utf-8", "replace")
    return text.splitlines()[-lines:]


def run_state(cfg: Config) -> dict:
    """Is a harvest/upload running right now (the run lock is held by a live process)?"""
    from clipharness.cli import pid_alive
    lock = cfg.path(cfg.state_db).parent / "run.lock"
    try:
        pid = int(lock.read_text(encoding="utf-8").strip() or 0) if lock.exists() else 0
    except (OSError, ValueError):
        pid = 0
    return {"busy": bool(pid) and pid_alive(pid), "pid": pid or None}


def scheduled_task() -> dict:
    """Windows Task Scheduler entry for ClipHarness (cached; empty off Windows or if missing)."""
    def query() -> dict:
        try:
            out = subprocess.run(["schtasks", "/query", "/tn", "ClipHarness", "/fo", "LIST", "/v"],
                                 capture_output=True, text=True, timeout=15, errors="replace")
        except (OSError, subprocess.TimeoutExpired):
            return {}
        if out.returncode != 0:
            return {"registered": False}
        fields = {}
        for line in out.stdout.splitlines():
            key, _, value = line.partition(":")
            if value:
                fields[key.strip()] = value.strip()
        return {"registered": True, "status": fields.get("Status"), "next_run": fields.get("Next Run Time"),
                "last_run": fields.get("Last Run Time"), "last_result": fields.get("Last Result")}
    return _cached("task", query)


def vision_model(cfg: Config) -> dict:
    def check() -> dict:
        if cfg.llm.provider == "none" or not cfg.llm.vision:
            return {"enabled": False, "model": cfg.llm.model, "available": False}
        from clipharness.llm import OllamaClient
        return {"enabled": True, "model": cfg.llm.model,
                "available": OllamaClient(cfg.llm.url, cfg.llm.model).available()}
    return _cached("vision", check)


def live_stage(cfg: Config) -> dict:
    """The stage the pipeline reported last; 'idle' whenever no run holds the lock."""
    beacon = progress.read(cfg.path(cfg.state_db).parent / "progress.json")
    if not run_state(cfg)["busy"]:
        last = beacon if beacon.get("stage") not in (None, "idle") else beacon.get("last")
        return {"stage": "idle", "index": 0, "detail": "", "updated_at": beacon.get("updated_at"), "last": last}
    return beacon or {"stage": "starting", "index": 0, "detail": ""}


# --- actions (local only) ----------------------------------------------------

ACTIONS = {
    "harvest": ["harvest"],
    "login": ["login", "youtube"],
}
_last_action: dict = {}


def _spawn(cfg: Config, args: list) -> int:
    """Start `python -m clipharness <args>` detached, with no console window."""
    flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0
    proc = subprocess.Popen([sys.executable, "-m", "clipharness", *args], cwd=str(cfg.base_dir),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=flags, start_new_session=os.name != "nt")
    return proc.pid


def run_action(cfg: Config, state: State, name: str, clip_id: Optional[int] = None) -> tuple[int, dict]:
    """Start one of the allowed actions. Returns (HTTP status, JSON body)."""
    if run_state(cfg)["busy"]:
        return HTTPStatus.CONFLICT, {"ok": False, "message": "ClipHarness is already working; try when it is idle."}
    if name == "publish":
        clip = state.get_clip(clip_id) if clip_id else None
        if clip is None:
            return HTTPStatus.NOT_FOUND, {"ok": False, "message": f"Short #{clip_id} not found."}
        if clip["status"] not in ("ready", "review") or state.is_uploaded(clip_id, "youtube"):
            return HTTPStatus.CONFLICT, {"ok": False, "message": f"Short #{clip_id} is not waiting to be published."}
        args, label = ["upload", str(clip_id)], f"Publishing Short #{clip_id}"
    elif name in ACTIONS:
        args = ACTIONS[name]
        label = {"harvest": "Harvest started", "login": "YouTube sign-in window opening"}[name]
    else:
        return HTTPStatus.NOT_FOUND, {"ok": False, "message": "Unknown action."}
    pid = _spawn(cfg, args)
    _last_action.clear()
    _last_action.update({"name": name, "label": label, "pid": pid,
                         "at": datetime.now(timezone.utc).isoformat()})
    log.info("dashboard action: %s (pid %s)", label, pid)
    return HTTPStatus.ACCEPTED, {"ok": True, "message": label}


def request_is_local(headers, port: int) -> bool:
    """Only the dashboard page itself may act: same host, same origin, and the custom header.

    The custom header forces browsers to preflight cross-site requests (which this server never
    approves), the Host check defeats DNS rebinding, and the Origin check refuses other sites.
    """
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if headers.get("X-ClipHarness") != "1" or headers.get("Host") not in allowed:
        return False
    origin = headers.get("Origin")
    return origin is None or origin in {f"http://{h}" for h in allowed}


def queue_counts(state: State) -> dict:
    """What is actually waiting: an uploaded clip counts as 'uploaded', not as 'ready'."""
    counts: dict = {}
    for c in state.list_clips(limit=1000):
        label = "uploaded" if c["link"] else c["status"]
        counts[label] = counts.get(label, 0) + 1
    return counts


def status_payload(cfg: Config, state: State, now: datetime) -> dict:
    pub = cfg.publish
    raw = state.get_kv("last_harvest")
    last_harvest = datetime.fromisoformat(raw) if raw else None
    next_harvest = last_harvest + timedelta(hours=pub.harvest_interval_hours) if last_harvest else now
    last_post = state.last_upload_at("youtube")
    posts_today = state.uploads_on_day("youtube", utc_day(now))
    if posts_today >= pub.max_posts_per_day:
        next_post, post_note = None, "daily cap reached"
    else:
        next_post = last_post + timedelta(hours=pub.post_interval_hours) if last_post else now
        post_note = "when a Short is ready"
    logs = tail(cfg.base_dir / "logs" / "clipharness.log", 1)
    return {
        "now": _iso(now),
        "run": run_state(cfg),
        "last_activity": logs[-1] if logs else "",
        "last_harvest": _iso(last_harvest),
        "next_harvest": _iso(max(next_harvest, now)),
        "last_post": _iso(last_post),
        "next_post": _iso(max(next_post, now)) if next_post else None,
        "next_post_note": post_note,
        "posts_today": posts_today,
        "max_posts_per_day": pub.max_posts_per_day,
        "public": pub.public_approved,
        "upload_method": pub.youtube.method,
        "quota_used": state.quota_used("youtube", quota_day(now)) if pub.youtube.method == "api" else None,
        "counts": state.status_counts(),
        "queue": queue_counts(state),
        "stages": list(progress.STAGES),
        "live": live_stage(cfg),
        "action": dict(_last_action),
        "discovery": cfg.discovery.enabled,
        "vision": vision_model(cfg),
        "task": scheduled_task(),
    }


def clips_payload(state: State, limit: int = 60) -> list[dict]:
    out = []
    for c in state.list_clips(limit):
        meta, qc = c["meta"], c["qc"] or c["meta"].get("qc") or {}
        metrics = qc.get("metrics") or {}
        folder = Path(c["path"]).parent
        out.append({
            "id": c["id"], "status": c["status"], "created_at": c["created_at"],
            "title": meta.get("title") or "(untitled)", "game": meta.get("game"),
            "score": meta.get("score"), "structure": meta.get("structure"), "series": meta.get("series"),
            "made_for_kids": meta.get("made_for_kids"), "kids_reason": meta.get("kids_reason"),
            "duration": metrics.get("duration"), "lufs": metrics.get("lufs"),
            "qc_passed": qc.get("passed"), "issues": qc.get("issues") or [],
            "source_url": meta.get("source_url"), "link": c["link"], "uploaded_at": c["uploaded_at"],
            "last_error": c["last_error"], "failures": c["failures"],
            "has_video": (folder / "short.mp4").exists(), "has_report": (folder / "report.md").exists(),
            "folder": folder.name,
        })
    return out


def clip_file(cfg: Config, state: State, clip_id: int, name: str) -> Optional[Path]:
    """A clip's file, only if it is one of the known names and lives inside output/."""
    if name not in CLIP_FILES:
        return None
    clip = state.get_clip(clip_id)
    if clip is None:
        return None
    folder = Path(clip["path"]).parent.resolve()
    root = cfg.path(cfg.output_dir).resolve()
    if root not in folder.parents and folder != root:
        return None
    path = folder / name
    return path if path.is_file() else None


def screenshots(cfg: Config, limit: int = 6) -> list[str]:
    logs = cfg.base_dir / "logs"
    if not logs.is_dir():
        return []
    shots = sorted((p for p in logs.iterdir() if SHOT_NAME.match(p.name)), key=lambda p: p.name, reverse=True)
    return [p.name for p in shots[:limit]]


def make_handler(cfg: Config):
    state = State(cfg.path(cfg.state_db))

    class Handler(BaseHTTPRequestHandler):
        server_version = "ClipHarness"

        def log_message(self, fmt, *args):  # keep the console quiet
            return

        def _json(self, payload) -> None:
            body = json.dumps(payload, default=str).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path, ctype: str) -> None:
            size = path.stat().st_size
            start, end = 0, size - 1
            rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if rng and (rng.group(1) or rng.group(2)):
                if rng.group(1):
                    start = int(rng.group(1))
                    end = min(int(rng.group(2)), size - 1) if rng.group(2) else end
                else:  # suffix range: last N bytes
                    start = max(0, size - int(rng.group(2)))
                if start > end or start >= size:
                    self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    return
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            with path.open("rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def do_GET(self):  # noqa: N802 (http.server API)
            path = self.path.split("?", 1)[0]
            try:
                self._route(path)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # browser closed the request (e.g. while seeking a video)

        def do_POST(self):  # noqa: N802 (http.server API)
            port = self.server.server_address[1]
            if not request_is_local(self.headers, port):
                return self.send_error(HTTPStatus.FORBIDDEN)
            m = re.fullmatch(r"/api/action/(harvest|login|publish)(?:/(\d+))?", self.path.split("?", 1)[0])
            if not m:
                return self.send_error(HTTPStatus.NOT_FOUND)
            code, body = run_action(cfg, state, m.group(1), int(m.group(2)) if m.group(2) else None)
            data = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _route(self, path: str) -> None:
            if path in ("/", "/index.html"):
                return self._file(WEB / "index.html", "text/html; charset=utf-8")
            if path == "/api/status":
                return self._json(status_payload(cfg, state, datetime.now(timezone.utc)))
            if path == "/api/clips":
                return self._json(clips_payload(state))
            if path == "/api/log":
                return self._json(tail(cfg.base_dir / "logs" / "clipharness.log"))
            if path == "/api/shots":
                return self._json(screenshots(cfg))
            m = re.fullmatch(r"/clip/(\d+)/([\w.]+)", path)
            if m:
                found = clip_file(cfg, state, int(m.group(1)), m.group(2))
                return self._file(found, CLIP_FILES[m.group(2)]) if found else self.send_error(HTTPStatus.NOT_FOUND)
            m = re.fullmatch(r"/shot/([\w.]+)", path)
            if m and SHOT_NAME.match(m.group(1)):
                shot = cfg.base_dir / "logs" / m.group(1)
                if shot.is_file():
                    return self._file(shot, mimetypes.guess_type(shot.name)[0] or "image/png")
            self.send_error(HTTPStatus.NOT_FOUND)

    return Handler


def serve(cfg: Config, port: int = DEFAULT_PORT, open_browser: bool = True) -> None:
    server = ThreadingHTTPServer((HOST, port), make_handler(cfg))
    url = f"http://{HOST}:{port}"
    print(f"ClipHarness dashboard: {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
