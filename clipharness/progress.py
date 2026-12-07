"""Live 'what is it doing right now' beacon for the dashboard.

One small JSON file (state/progress.json) is rewritten at every stage change. It is best effort:
a failed write never affects the pipeline, and nothing happens until `configure()` is called
(the CLI does that), so library use and tests stay side-effect free.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

STAGES = ("discover", "download", "analyze", "transcribe", "review", "plan", "render", "qc", "queue", "publish")
_path: Optional[Path] = None
_video: dict = {}
_run: dict = {}   # {"run_started": iso} for the current run, set at its first stage


def configure(path: Path) -> None:
    global _path
    _path = Path(path)


def video(title: str, game: str = "") -> None:
    """Remember which video the following stages are working on."""
    _video.clear()
    _video.update({"video": title or "", "game": game or ""})


def stage(name: str, detail: str = "") -> None:
    index = STAGES.index(name) + 1 if name in STAGES else 0
    if not _run:
        _run["run_started"] = datetime.now(timezone.utc).isoformat()
    _write({"stage": name, "index": index, "detail": detail, **_video, **_run})


def idle(detail: str = "") -> None:
    """Back to standby; the last working stage is kept as `last` so the dashboard can show it."""
    previous = read(_path) if _path else {}
    last = previous if previous.get("stage") not in (None, "idle") else previous.get("last")
    _video.clear()
    _run.clear()
    _write({"stage": "idle", "index": 0, "detail": detail, **({"last": last} if last else {})})


def _write(payload: dict) -> None:
    if _path is None:
        return
    payload = {**payload, "pid": os.getpid(), "updated_at": datetime.now(timezone.utc).isoformat()}
    try:
        _path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, _path)
    except OSError:
        pass  # the dashboard beacon must never break the pipeline


def read(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
