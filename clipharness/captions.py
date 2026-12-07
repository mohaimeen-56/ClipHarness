"""Caption timing and ASS/SRT generation, inside YouTube Shorts safe zones."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable, Optional, Sequence

from clipharness.models import Segment, Word

PLAY_W, PLAY_H = 1080, 1920
# Master Prompt 6: avoid the top 10 %, bottom 20 % and right 12 % of the frame.
SIDE_MARGIN = 140        # >= 12 % of 1080
CAPTION_MARGIN_V = 420   # bottom-aligned; >= 20 % of 1920
HOOK_MARGIN_V = 220      # top-aligned; >= 10 % of 1920
ACTIVE_WORD_COLOUR = "&H0000E5FF&"   # ASS BGR: the same yellow as the hook
_BREAK_PUNCT = (".", ",", "!", "?", ";", ":")


@dataclass(frozen=True)
class CaptionEvent:
    start: float
    end: float
    text: str
    words: tuple = ()        # ((start, end, text), ...) on the output timeline: drives the active-word highlight


def fmt_ass_time(t: float) -> str:
    cs = int(round(max(0.0, t) * 100))
    return f"{cs // 360000}:{(cs // 6000) % 60:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}"


def fmt_srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{(ms // 60000) % 60:02d}:{(ms // 1000) % 60:02d},{ms % 1000:03d}"


def escape_ass(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def _chunk(words: Sequence[Word], max_words: int, max_gap: float, max_dur: float) -> list[list[Word]]:
    chunks: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        if cur and (
            len(cur) >= max_words
            or w.start - cur[-1].end > max_gap
            or w.end - cur[0].start > max_dur
            or cur[-1].text.endswith(_BREAK_PUNCT)
        ):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def words_to_events(
    words: Iterable[Word],
    segments: Sequence[Segment],
    max_words: int = 4,
    max_gap: float = 0.6,
    max_dur: float = 1.8,
) -> list[CaptionEvent]:
    """Map source-time words onto the edited (output) timeline, chunked for reading."""
    clean = sorted((Word(w.start, w.end, w.text.strip()) for w in words if w.text.strip()), key=lambda w: w.start)
    events: list[CaptionEvent] = []
    offset = 0.0
    for seg in segments:
        inside = [w for w in clean if seg.start <= w.start < seg.end]
        for ch in _chunk(inside, max_words, max_gap, max_dur):
            start = offset + (ch[0].start - seg.start) / seg.speed
            end = offset + (min(ch[-1].end, seg.end) - seg.start) / seg.speed
            timed = tuple((round(offset + (w.start - seg.start) / seg.speed, 3),
                           round(offset + (min(w.end, seg.end) - seg.start) / seg.speed, 3), w.text) for w in ch)
            events.append(CaptionEvent(round(start, 3), round(max(end, start + 0.2), 3),
                                       " ".join(w.text for w in ch), timed))
        offset += seg.out_duration
    return _remove_overlaps(events)


def _remove_overlaps(events: list[CaptionEvent]) -> list[CaptionEvent]:
    out: list[CaptionEvent] = []
    for i, ev in enumerate(events):
        nxt = events[i + 1].start if i + 1 < len(events) else None
        out.append(replace(ev, end=nxt) if nxt is not None and ev.end > nxt else ev)
    return out


def build_ass(events: Sequence[CaptionEvent], hook_text: Optional[str] = None, hook_seconds: float = 2.0) -> str:
    style_fmt = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
                 "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
                 "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
    caption = (f"Style: Caption,Arial Black,82,&H00FFFFFF,&H000000FF,&H00000000,&H78000000,-1,0,0,0,100,100,1,0,1,7,2,"
               f"2,{SIDE_MARGIN},{SIDE_MARGIN},{CAPTION_MARGIN_V},1")
    hook = (f"Style: Hook,Arial Black,76,&H0000E5FF,&H000000FF,&H00000000,&H78000000,-1,0,0,0,100,100,1,0,1,7,2,"
            f"8,{SIDE_MARGIN},{SIDE_MARGIN},{HOOK_MARGIN_V},1")
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {PLAY_W}", f"PlayResY: {PLAY_H}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]", style_fmt, caption, hook, "",
        "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if hook_text and hook_text.strip():
        lines.append(f"Dialogue: 1,{fmt_ass_time(0)},{fmt_ass_time(hook_seconds)},Hook,,0,0,0,,"
                     f"{{\\fad(0,200)}}{escape_ass(hook_text.strip().upper())}")
    for ev in events:
        lines += _caption_lines(ev)
    return "\n".join(lines) + "\n"


def _caption_lines(ev: CaptionEvent) -> list[str]:
    """One line per spoken word: the whole phrase stays put and the word being said turns yellow."""
    if not ev.words:
        return [f"Dialogue: 0,{fmt_ass_time(ev.start)},{fmt_ass_time(ev.end)},Caption,,0,0,0,,"
                f"{{\\fad(60,0)}}{escape_ass(ev.text.upper())}"]
    texts = [escape_ass(w[2].upper()) for w in ev.words]
    out = []
    for i, (w_start, _, _) in enumerate(ev.words):
        a = ev.start if i == 0 else w_start
        b = ev.words[i + 1][0] if i + 1 < len(ev.words) else ev.end
        if b <= a:
            continue
        shown = " ".join(f"{{\\c{ACTIVE_WORD_COLOUR}}}{t}{{\\r}}" if j == i else t for j, t in enumerate(texts))
        out.append(f"Dialogue: 0,{fmt_ass_time(a)},{fmt_ass_time(b)},Caption,,0,0,0,,{shown}")
    return out


def build_srt(events: Sequence[CaptionEvent]) -> str:
    blocks = [f"{i}\n{fmt_srt_time(e.start)} --> {fmt_srt_time(e.end)}\n{e.text}\n"
              for i, e in enumerate(events, start=1)]
    return "\n".join(blocks)
