"""Channel performance audit: which Shorts formats and title patterns actually get views.

Reads the channel's public Shorts list (yt-dlp, no API key, no sign-in) and joins it with
ClipHarness's own upload log (state.db) so each Short carries its format (secret, location, ...).

    python scripts/channel_audit.py --channel @mupunk
    python scripts/channel_audit.py --channel @mupunk --out docs/audit_latest.md

Public view counts lag a few hours and YouTube rounds them (1.2K): use Studio for exact numbers.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "state" / "state.db"
TOP_N = 8
HIT_VIEWS = 500
PATTERNS = {  # title shape -> regex; first match wins
    "what happens if": r"what happens if",
    "where to find": r"where to find|\blocations?\b",
    "most players miss": r"most players miss|secret|easter egg",
    "how to / guide": r"how to|guide",
    "mission": r"mission",
}


def fetch_shorts(channel: str) -> list[dict]:
    from yt_dlp import YoutubeDL
    url = f"https://www.youtube.com/{channel.lstrip('/')}/shorts"
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return [{"id": e.get("id"), "title": e.get("title") or "", "views": e.get("view_count")}
            for e in info.get("entries") or [] if e and e.get("id")]


def formats_by_video(db: Path) -> dict[str, str]:
    """remote video id -> ClipHarness format key, from the upload log."""
    if not db.exists():
        return {}
    con = sqlite3.connect(db)
    try:
        rows = con.execute("SELECT u.remote_id, c.meta_json FROM uploads u JOIN clips c ON c.id = u.clip_id "
                           "WHERE u.status = 'uploaded' AND u.remote_id IS NOT NULL").fetchall()
    finally:
        con.close()
    out = {}
    for remote, meta in rows:
        vid = remote.rstrip("/").rsplit("/", 1)[-1]
        try:
            out[vid] = json.loads(meta or "{}").get("format") or "loudness clip"
        except json.JSONDecodeError:
            out[vid] = "unknown"
    return out


def pattern_of(title: str) -> str:
    low = title.lower()
    return next((name for name, rx in PATTERNS.items() if re.search(rx, low)), "other")


def _table(groups: dict[str, list[int]]) -> list[str]:
    lines = ["| Group | Shorts | Median views | Mean | Best | Share >= 500 |", "|---|---|---|---|---|---|"]
    ranked = sorted(groups.items(), key=lambda kv: statistics.median(kv[1]), reverse=True)
    for name, views in ranked:
        hits = sum(v >= HIT_VIEWS for v in views) / len(views)
        lines.append(f"| {name} | {len(views)} | {statistics.median(views):.0f} | {statistics.mean(views):.0f} "
                     f"| {max(views)} | {hits:.0%} |")
    return lines


def _row(s: dict, fmt_of: dict[str, str]) -> str:
    return f"| {s['views']} | {fmt_of.get(s['id'], '-')} | {s['title']} | https://youtube.com/shorts/{s['id']} |"


def build_report(channel: str, shorts: list[dict], fmt_of: dict[str, str]) -> str:
    rated = [s for s in shorts if isinstance(s["views"], int)]
    if not rated:
        return f"# Channel audit {channel}\n\nNo Shorts with public view counts found.\n"
    views = [s["views"] for s in rated]
    by_fmt, by_pat = defaultdict(list), defaultdict(list)
    for s in rated:
        by_fmt[fmt_of.get(s["id"], "not from ClipHarness")].append(s["views"])
        by_pat[pattern_of(s["title"])].append(s["views"])
    ranked = sorted(rated, key=lambda s: s["views"], reverse=True)
    head = ["| Views | Format | Title | Link |", "|---|---|---|---|"]
    out = [
        f"# Channel audit {channel} ({date.today():%Y-%m-%d})", "",
        f"- Shorts with public views: {len(rated)} (of {len(shorts)} listed)",
        f"- Total views: {sum(views)}; median {statistics.median(views):.0f}; mean {statistics.mean(views):.0f}",
        f"- Shorts at 1k+: {sum(v >= 1000 for v in views)}; under 20: {sum(v < 20 for v in views)}", "",
        "## By ClipHarness format", "", *_table(by_fmt), "",
        "## By title pattern", "", *_table(by_pat), "",
        f"## Top {TOP_N}", "", *head, *(_row(s, fmt_of) for s in ranked[:TOP_N]), "",
        f"## Bottom {TOP_N}", "", *head, *(_row(s, fmt_of) for s in ranked[-TOP_N:]), "",
        "## Read this before acting",
        "- Public counts cannot show *why*. In Studio, open each top and bottom Short and compare "
        "'Viewed vs swiped away' and average % viewed.",
        "- Act on a pattern only when it has 5+ Shorts; smaller groups are noise.",
    ]
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--channel", required=True, help="handle (@name) or channel/UC... path")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--out", type=Path, help="write the markdown here instead of printing it")
    args = ap.parse_args(argv)
    try:
        shorts = fetch_shorts(args.channel)
    except Exception as exc:  # network, bad handle, YouTube bot check
        print(f"could not read {args.channel}: {exc}", file=sys.stderr)
        return 1
    report = build_report(args.channel, shorts, formats_by_video(args.db))
    if args.out:
        args.out.write_text(report, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        sys.stdout.buffer.write(report.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
