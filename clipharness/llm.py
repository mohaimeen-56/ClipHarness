"""Optional local-LLM re-ranking through Ollama (free, runs on your PC).

The model only sees transcripts and measured signals. Its output is treated as
untrusted: parsed defensively, clamped, and never used to invent game names.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from typing import Optional, Sequence

import requests

from clipharness.config import LLMConfig
from clipharness.models import Candidate

log = logging.getLogger(__name__)
MAX_HOOK_WORDS = 6
MAX_HOOK_CHARS = 48
MAX_TRANSCRIPT_CHARS = 600


@dataclass(frozen=True)
class LLMPick:
    score: float
    hook_text: str
    title: str


def _extract_json(raw: str):
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(raw[start: end + 1])
    except json.JSONDecodeError:
        return None


def parse_llm_ranking(raw: str, n: int) -> dict[int, LLMPick]:
    data = _extract_json(raw or "")
    items = data.get("clips") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {}
    picks: dict[int, LLMPick] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < n:
            continue
        try:
            score = float(item.get("score"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(score):
            continue
        hook = " ".join(str(item.get("hook") or "").split()[:MAX_HOOK_WORDS])[:MAX_HOOK_CHARS]
        title = " ".join(str(item.get("title") or "").split())[:90]
        picks[idx] = LLMPick(score=min(max(score, 0.0), 10.0), hook_text=hook, title=title)
    return picks


def build_prompt(game: str, cands: Sequence[Candidate]) -> str:
    lines = [
        f"You are a demanding YouTube Shorts editor for {game} gameplay.",
        "Score each candidate clip 0-10 for how well it would stop a scroll and hold viewers:",
        "hook power, stakes or skill, surprise or humor, and payoff.",
        "Signals are measured from audio loudness and scene cuts; transcripts are the player's speech.",
        "Write `hook` (2-6 words of on-screen text) ONLY if the transcript clearly supports it; otherwise use \"\".",
        "Never invent kills, scores, names or events that are not in the transcript.",
        'Reply with JSON only: {"clips":[{"index":0,"score":7.5,"hook":"...","title":"..."}]}',
        "",
    ]
    for i, c in enumerate(cands):
        sig = ", ".join(f"{k}={v:.1f}" for k, v in c.features.items())
        text = (c.transcript or "(no speech)")[:MAX_TRANSCRIPT_CHARS]
        lines.append(f"[{i}] length={c.segment.duration:.0f}s signals: {sig}\ntranscript: {text}\n")
    return "\n".join(lines)


class OllamaClient:
    def __init__(self, url: str, model: str, timeout: float = 180):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def available(self) -> bool:
        try:
            resp = requests.get(f"{self.url}/api/tags", timeout=2)
            resp.raise_for_status()
            models = resp.json().get("models", [])
        except (requests.RequestException, ValueError, AttributeError):
            return False
        names = [m.get("name", "") for m in models if isinstance(m, dict)]
        return any(n == self.model or n.split(":")[0] == self.model.split(":")[0] for n in names)

    def generate(self, prompt: str, images: Optional[list] = None) -> str:
        """`images` are base64-encoded PNG/JPEG strings (vision models only)."""
        # keep_alive keeps the model loaded between candidates; num_predict bounds CPU generation time.
        payload = {"model": self.model, "prompt": prompt, "stream": False, "format": "json", "keep_alive": "15m",
                   "options": {"temperature": 0.2, "num_predict": 220}}
        if images:
            payload["images"] = images
        resp = requests.post(f"{self.url}/api/generate", timeout=self.timeout, json=payload)
        resp.raise_for_status()
        return str(resp.json().get("response", ""))


def rank_with_llm(cfg: LLMConfig, game: str, cands: Sequence[Candidate]) -> dict[int, LLMPick]:
    if cfg.provider == "none" or not cands:
        return {}
    client = OllamaClient(cfg.url, cfg.model)
    if not client.available():
        level = logging.WARNING if cfg.provider == "ollama" else logging.INFO
        log.log(level, "Ollama model %s not reachable at %s; using heuristic scores only", cfg.model, cfg.url)
        return {}
    try:
        return parse_llm_ranking(client.generate(build_prompt(game, cands)), len(cands))
    except (requests.RequestException, ValueError) as exc:
        log.warning("LLM ranking failed, using heuristic scores: %s", exc)
        return {}
