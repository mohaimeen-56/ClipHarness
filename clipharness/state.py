"""SQLite state: processed sources, rendered clips, uploads, quota."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

MAX_UPLOAD_ATTEMPTS = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, url TEXT, title TEXT, seen_at TEXT);
CREATE TABLE IF NOT EXISTS clips (
  id INTEGER PRIMARY KEY AUTOINCREMENT, source_key TEXT, path TEXT,
  meta_json TEXT, qc_json TEXT, status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS uploads (
  id INTEGER PRIMARY KEY AUTOINCREMENT, clip_id INTEGER, platform TEXT,
  remote_id TEXT, status TEXT, error TEXT, uploaded_at TEXT);
CREATE TABLE IF NOT EXISTS quota (platform TEXT, day TEXT, units INTEGER, PRIMARY KEY (platform, day));
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class State:
    def __init__(self, path: Path):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # sources
    def seen(self, key: str) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM seen WHERE key=?", (key,)).fetchone() is not None

    def mark_seen(self, key: str, url: str, title: str) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO seen VALUES (?,?,?,?)", (key, url, title, _now()))

    # clips
    def add_clip(self, source_key: str, path: Path, meta: dict, qc: dict, status: str) -> int:
        with self._db() as db:
            cur = db.execute(
                "INSERT INTO clips (source_key, path, meta_json, qc_json, status, created_at) VALUES (?,?,?,?,?,?)",
                (source_key, str(path), json.dumps(meta), json.dumps(qc), status, _now()))
            return int(cur.lastrowid)

    def set_clip_status(self, clip_id: int, status: str) -> None:
        with self._db() as db:
            db.execute("UPDATE clips SET status=? WHERE id=?", (status, clip_id))

    def next_ready_clip(self, platform: str) -> Optional[dict]:
        sql = """
        SELECT c.* FROM clips c
        WHERE c.status='ready'
          AND NOT EXISTS (SELECT 1 FROM uploads u WHERE u.clip_id=c.id AND u.platform=? AND u.status='uploaded')
          AND (SELECT COUNT(*) FROM uploads u WHERE u.clip_id=c.id AND u.platform=? AND u.status='failed') < ?
        ORDER BY c.id LIMIT 1"""
        with self._db() as db:
            row = db.execute(sql, (platform, platform, MAX_UPLOAD_ATTEMPTS)).fetchone()
        if row is None:
            return None
        clip = dict(row)
        clip["meta"] = json.loads(clip.pop("meta_json") or "{}")
        clip["qc"] = json.loads(clip.pop("qc_json") or "{}")
        return clip

    def get_clip(self, clip_id: int) -> Optional[dict]:
        with self._db() as db:
            row = db.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone()
        if row is None:
            return None
        clip = dict(row)
        clip["meta"] = json.loads(clip.pop("meta_json") or "{}")
        clip["qc"] = json.loads(clip.pop("qc_json") or "{}")
        return clip

    def list_clips(self, limit: int = 50) -> list[dict]:
        """Newest clips first, with their latest upload outcome (for the dashboard)."""
        sql = """
        SELECT c.id, c.source_key, c.path, c.meta_json, c.qc_json, c.status, c.created_at,
          (SELECT remote_id FROM uploads u WHERE u.clip_id=c.id AND u.status='uploaded' ORDER BY u.id DESC LIMIT 1) AS link,
          (SELECT uploaded_at FROM uploads u WHERE u.clip_id=c.id AND u.status='uploaded' ORDER BY u.id DESC LIMIT 1) AS uploaded_at,
          (SELECT error FROM uploads u WHERE u.clip_id=c.id AND u.status='failed' ORDER BY u.id DESC LIMIT 1) AS last_error,
          (SELECT COUNT(*) FROM uploads u WHERE u.clip_id=c.id AND u.status='failed') AS failures
        FROM clips c ORDER BY c.id DESC LIMIT ?"""
        with self._db() as db:
            rows = db.execute(sql, (limit,)).fetchall()
        out = []
        for row in rows:
            clip = dict(row)
            clip["meta"] = json.loads(clip.pop("meta_json") or "{}")
            clip["qc"] = json.loads(clip.pop("qc_json") or "{}")
            out.append(clip)
        return out

    def is_uploaded(self, clip_id: int, platform: str) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM uploads WHERE clip_id=? AND platform=? AND status='uploaded'",
                              (clip_id, platform)).fetchone() is not None

    def episode_count(self) -> int:
        with self._db() as db:
            return int(db.execute("SELECT COUNT(*) FROM clips").fetchone()[0])

    def format_count(self, fmt: str) -> int:
        """Shorts made in one format series (numbers the series: 'GTA 6 Secrets #4')."""
        with self._db() as db:
            row = db.execute("SELECT COUNT(*) FROM clips WHERE json_extract(meta_json, '$.format') = ? "
                             "AND status NOT IN ('superseded', 'qc_failed', 'rejected')", (fmt,)).fetchone()
        return int(row[0])

    def status_counts(self) -> dict:
        with self._db() as db:
            rows = db.execute("SELECT status, COUNT(*) FROM clips GROUP BY status").fetchall()
            ups = db.execute("SELECT platform, status, COUNT(*) FROM uploads GROUP BY platform, status").fetchall()
        return {"clips": {r[0]: r[1] for r in rows}, "uploads": {f"{r[0]}:{r[1]}": r[2] for r in ups}}

    # uploads
    def record_upload(self, clip_id: int, platform: str, remote_id: Optional[str], status: str,
                      error: Optional[str], when: datetime) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO uploads (clip_id, platform, remote_id, status, error, uploaded_at) VALUES (?,?,?,?,?,?)",
                (clip_id, platform, remote_id, status, error, when.astimezone(timezone.utc).isoformat()))

    def uploads_on_day(self, platform: str, day: str) -> int:
        with self._db() as db:
            return int(db.execute(
                "SELECT COUNT(*) FROM uploads WHERE platform=? AND status='uploaded' AND substr(uploaded_at,1,10)=?",
                (platform, day)).fetchone()[0])

    def last_upload_at(self, platform: str, status: str = "uploaded") -> Optional[datetime]:
        with self._db() as db:
            row = db.execute("SELECT MAX(uploaded_at) FROM uploads WHERE platform=? AND status=?",
                             (platform, status)).fetchone()
        return datetime.fromisoformat(row[0]) if row and row[0] else None

    # quota
    def add_quota(self, platform: str, day: str, units: int) -> None:
        with self._db() as db:
            db.execute("INSERT INTO quota VALUES (?,?,?) ON CONFLICT(platform, day) DO UPDATE SET units=units+excluded.units",
                       (platform, day, units))

    def quota_used(self, platform: str, day: str) -> int:
        with self._db() as db:
            row = db.execute("SELECT units FROM quota WHERE platform=? AND day=?", (platform, day)).fetchone()
        return int(row[0]) if row else 0

    # key/value
    def set_kv(self, key: str, value: str) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, value))

    def get_kv(self, key: str) -> Optional[str]:
        with self._db() as db:
            row = db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row[0] if row else None
