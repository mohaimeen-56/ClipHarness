from clipharness.captions import (
    CAPTION_MARGIN_V,
    HOOK_MARGIN_V,
    PLAY_H,
    PLAY_W,
    SIDE_MARGIN,
    CaptionEvent,
    build_ass,
    build_srt,
    escape_ass,
    fmt_ass_time,
    fmt_srt_time,
    words_to_events,
)
from clipharness.models import Segment, Word


def test_time_formats():
    assert fmt_ass_time(3725.456) == "1:02:05.46"
    assert fmt_srt_time(3725.456) == "01:02:05,456"
    assert fmt_ass_time(-1) == "0:00:00.00"


def test_escape_ass_removes_override_chars():
    assert escape_ass("a{b}c\\d\ne") == "a(b)c/d e"


def test_safe_zones_match_master_prompt():
    assert CAPTION_MARGIN_V >= 0.20 * PLAY_H
    assert HOOK_MARGIN_V >= 0.10 * PLAY_H
    assert SIDE_MARGIN >= 0.12 * PLAY_W


def test_words_mapped_to_output_timeline_with_tease():
    words = [Word(100.0, 100.4, "no"), Word(100.4, 100.8, "way"), Word(95.0, 95.5, "push")]
    segs = (Segment(99.4, 100.9), Segment(91.0, 104.0))  # tease 1.5 s, then main
    events = words_to_events(words, segs)
    # tease copy of "no way" starts at 0.6 s, main copy at 1.5 + 9.0 = 10.5 s
    starts = sorted(round(e.start, 2) for e in events)
    assert 0.6 in starts and 10.5 in starts
    push = [e for e in events if "PUSH" in e.text.upper()]
    assert push and abs(push[0].start - (1.5 + 4.0)) < 1e-6


def test_words_chunked_max_words_and_gap():
    words = [Word(i * 0.3, i * 0.3 + 0.25, f"w{i}") for i in range(9)]
    words.append(Word(10.0, 10.3, "late"))
    events = words_to_events(words, (Segment(0, 20),), max_words=4)
    assert all(len(e.text.split()) <= 4 for e in events)
    assert events[-1].text.lower() == "late"


def test_events_dont_overlap():
    words = [Word(i * 0.2, i * 0.2 + 0.5, f"w{i}") for i in range(12)]
    events = words_to_events(words, (Segment(0, 20),), max_words=3)
    for a, b in zip(events, events[1:]):
        assert a.end <= b.start + 1e-9


def test_build_ass_has_styles_and_hook():
    ass = build_ass([CaptionEvent(0.5, 1.2, "LETS GO")], hook_text="1v4 clutch", hook_seconds=2.0)
    assert f"PlayResX: {PLAY_W}" in ass and f"PlayResY: {PLAY_H}" in ass
    assert "Style: Caption" in ass and "Style: Hook" in ass
    assert "Dialogue: 1,0:00:00.00,0:00:02.00,Hook" in ass
    assert "LETS GO" in ass


def test_build_ass_without_hook():
    ass = build_ass([], hook_text=None)
    assert ",Hook," not in ass.split("[Events]")[1]


def test_build_srt():
    srt = build_srt([CaptionEvent(0.0, 1.0, "hi"), CaptionEvent(1.0, 2.5, "there")])
    assert srt.startswith("1\n00:00:00,000 --> 00:00:01,000\nhi\n\n2\n")


def test_events_carry_word_times_on_the_output_timeline():
    words = [Word(10.0, 10.4, "you"), Word(10.4, 10.9, "can"), Word(10.9, 11.5, "drive")]
    [ev] = words_to_events(words, [Segment(9.0, 20.0)])
    assert [w[2] for w in ev.words] == ["you", "can", "drive"]
    assert ev.words[0][0] == 1.0 and ev.words[-1][1] == 2.5


def test_active_word_is_highlighted_one_line_per_word():
    ev = CaptionEvent(1.0, 2.5, "you can drive", words=((1.0, 1.4, "you"), (1.4, 1.9, "can"), (1.9, 2.5, "drive")))
    ass = build_ass([ev])
    lines = [l for l in ass.splitlines() if l.startswith("Dialogue: 0,")]
    assert len(lines) == 3
    assert lines[0].startswith("Dialogue: 0,0:00:01.00,0:00:01.40,Caption")
    assert lines[-1].startswith("Dialogue: 0,0:00:01.90,0:00:02.50,Caption")
    assert r"{\c&H0000E5FF&}CAN{\r}" in lines[1] and "YOU " in lines[1] and " DRIVE" in lines[1]


def test_event_without_words_stays_one_line():
    ass = build_ass([CaptionEvent(0.5, 1.2, "LETS GO")])
    assert sum(l.startswith("Dialogue: 0,") for l in ass.splitlines()) == 1
