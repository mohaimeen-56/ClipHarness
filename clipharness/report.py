"""Per-Short report covering the Master Prompt's Final Deliverables.

Moment log, rejected moments, treatment, QC, metadata with backup titles, pinned comment,
retention plan, follow-up ideas and a post-publish checklist.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from clipharness.metadata import Metadata
from clipharness.models import Candidate
from clipharness.qc import QCReport


def tc(t: float) -> str:
    m, s = divmod(round(max(0.0, t), 1), 60)
    h, m = divmod(int(m), 60)
    return f"{h}:{m:02d}:{s:04.1f}" if h else f"{m}:{s:04.1f}"


def cover_time(segments: Sequence, peak: float) -> float:
    """Output time of the peak in its last appearance (after any tease): the suggested cover frame."""
    offset, found = 0.0, None
    for s in segments:
        if s.start <= peak <= s.end:
            found = offset + (peak - s.start) / s.speed
        offset += s.out_duration
    return round(found if found is not None else 0.0, 2)


def _fmt(v: Optional[float]) -> str:
    return "-" if v is None else f"{v:.2f}"


def backup_titles(game: str, moments: Sequence[Candidate], meta: Metadata) -> list[str]:
    lead = max(moments, key=lambda c: c.score)
    ideas = []
    if lead.hook_text:
        ideas.append(f"{lead.hook_text} | {game}")
    if lead.description:
        ideas.append(f"{game}: {lead.description.rstrip('.')}"[:90])
    ideas.append(f"{game} moments that hit different" if len(moments) > 1 else f"{game} clip worth a replay")
    return [t for t in dict.fromkeys(ideas) if t != meta.title][:2]


def _moment_rows(moments: Sequence[Candidate]) -> list[str]:
    rows = ["| # | In | Out | Peak | Score | Measured | Vision | What happens |", "|---|---|---|---|---|---|---|---|"]
    for i, c in enumerate(moments, start=1):
        what = (c.description or c.transcript or "-")[:110]
        rows.append(f"| {i} | {tc(c.segment.start)} | {tc(c.segment.end)} | {tc(c.peak)} | {c.score:.2f} | "
                    f"{_fmt(c.heuristic_score)} | {_fmt(c.llm_score)} | {what} |")
    return rows


def _rejected(all_cands: Sequence[Candidate], used: set) -> list[str]:
    out = []
    for c in all_cands[:10]:
        if c.peak in used:
            continue
        why = c.rejected or "below the quality bar or overlapping a better moment"
        out.append(f"- {tc(c.segment.start)}-{tc(c.segment.end)} score {c.score:.2f}: {why}")
    return out or ["- none"]


def _strategy(game: str, moments: Sequence[Candidate], all_cands: Sequence[Candidate], used: set,
              meta: Metadata) -> list[str]:
    leftovers = [c for c in all_cands if c.peak not in used and not c.rejected and c.score >= 4.0][:3]
    follow = [f"- Moment at {tc(c.peak)} (score {c.score:.2f}){': ' + c.description if c.description else ''}"
              for c in leftovers] or ["- Find a new source video: this one had no other strong moments."]
    lead = max(moments, key=lambda c: c.score)
    pinned = (f"Would you have handled this the same way in {game}?" if not lead.description
              else f"{lead.description.rstrip('.')}. Would you have done the same in {game}?")
    return [
        "## Strategy", "",
        "**Retention plan:** cold-open tease of the strongest payoff, then "
        + ("the moments from weakest to strongest (escalation ladder)" if len(moments) > 1 else "the full setup and payoff")
        + ", ending on the peak (no fade-out) so the loop flows back into the tease.", "",
        "**Backup titles:**", *[f"- {t}" for t in backup_titles(game, moments, meta)], "",
        f"**Pinned comment:** {pinned}", "",
        "**Follow-up Short ideas (from this source):**", *follow, "",
        "**Post-publish checklist (YouTube Studio > Analytics):**",
        "- 1 hour: viewed vs swiped away. Under ~60% viewed means the first second needs a stronger hook.",
        "- 24 hours: average percentage viewed and the retention curve. Find the drop and cut it next time.",
        "- 7 days: compare with your other Shorts; repeat the game/format that held viewers best.",
    ]


def write_report(path: Path, *, game: str, game_evidence: str, source_title: str, source_url: str, rights: str,
                 moments: Sequence[Candidate], all_cands: Sequence[Candidate], segments: Sequence,
                 treatment: dict, qc: QCReport, meta: Metadata, bgm_name: Optional[str]) -> None:
    lead = max(moments, key=lambda c: c.score)
    used = {c.peak for c in moments}
    lines = [
        f"# Short report: {meta.title}", "",
        f"- **Game:** {game} ({game_evidence})",
        f"- **Source:** {source_title} ({source_url}), rights: {rights}",
        f"- **Duration:** {sum(s.out_duration for s in segments):.1f}s",
        f"- **Suggested cover frame:** {tc(cover_time(segments, lead.peak))} in the Short",
        f"- **QC:** {'PASSED' if qc.passed else 'FAILED'}", "",
        "## Moments used (in order)", "", *_moment_rows(moments), "",
        "Criteria of the strongest moment (0-10): " + ", ".join(f"{k} {v:.1f}" for k, v in lead.features.items()), "",
        "## Rejected moments", "", *_rejected(all_cands, used), "",
        "## Treatment", "", *[f"- {k}: {v}" for k, v in treatment.items()], "",
        "## QC", "", *([f"- {i}" for i in qc.issues] or ["- all checks passed"]),
        f"- loudness {qc.metrics.get('lufs')} LUFS, true peak {qc.metrics.get('true_peak')} dBTP", "",
        "## Metadata", "", f"**Title:** {meta.title}", "", "**Description:**", "", "```", meta.description, "```", "",
        f"**Hashtags:** {' '.join(meta.hashtags)}", "", f"**Tags:** {', '.join(meta.tags)}", "",
        *_strategy(game, moments, all_cands, used, meta), "",
    ]
    if bgm_name:
        lines += [f"**Music:** {bgm_name} (check its license)", ""]
    lines += ["## Not automated: check by hand", "",
              "- Licensed in-game music (radio, lobby/emote songs) and other players' voices or usernames.",
              "- That the hook text and title are true to the footage."]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
