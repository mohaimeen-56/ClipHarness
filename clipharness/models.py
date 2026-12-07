"""Immutable value types shared across the pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional


@dataclass(frozen=True)
class Segment:
    """A time range in the SOURCE video, in seconds."""

    start: float
    end: float
    speed: float = 1.0   # < 1 = slow motion (hero moment)
    zoom: float = 1.0    # > 1 = punch-in

    @property
    def duration(self) -> float:
        """Length in the source video."""
        return self.end - self.start

    @property
    def out_duration(self) -> float:
        """Length in the edited Short (slow motion makes it longer)."""
        return self.duration / self.speed

    def overlaps(self, other: "Segment") -> bool:
        return self.start < other.end and other.start < self.end


@dataclass(frozen=True)
class Word:
    """One transcribed word, in source-video seconds."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Candidate:
    """A possible highlight: where it peaks, what we would cut, and how it scored."""

    peak: float
    segment: Segment
    features: Mapping[str, float]
    score: float
    heuristic_score: Optional[float] = None
    llm_score: Optional[float] = None
    transcript: str = ""
    words: tuple = field(default_factory=tuple)
    hook_text: str = ""
    scene_changes: int = 0
    llm_title: str = ""        # title idea from the vision review, grounded in the frames
    description: str = ""      # what the vision review saw happen
    rejected: str = ""         # why the vision review rejected it (menus, outro...)
    reviewed: bool = False     # True once the vision model has looked at it
    label: str = ""            # format item this moment is about (uploader's chapter/video title)
    screen_text: str = ""      # large overlaid text the vision review read (banners, result screens)
    on_topic: Optional[bool] = None  # vision review: do the frames show `label`? (None = not asked)
