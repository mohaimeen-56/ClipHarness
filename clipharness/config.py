"""Load and validate config.yaml into immutable dataclasses."""
from __future__ import annotations

import dataclasses
import typing
from dataclasses import dataclass, field
from pathlib import Path

import yaml


MIN_SHORT_SECONDS = 5  # QC rejects anything shorter


class ConfigError(ValueError):
    """Raised when config.yaml is missing a required value or has an invalid one."""


@dataclass(frozen=True)
class SourceConfig:
    url: str
    game: str
    rights: str
    genre_tag: str = "Gaming"
    max_new_videos: int = 2
    max_height: int = 1080
    rating: typing.Optional[str] = None   # ESRB-style, used by made_for_kids: auto


@dataclass(frozen=True)
class DiscoveryConfig:
    """Auto-find Creative Commons (reuse allowed) gameplay on YouTube."""

    enabled: bool = False
    games: typing.Union[str, tuple] = "all"
    videos_per_harvest: int = 1
    max_attempts: int = 3          # extra videos to try in one harvest when one yields no Short
    candidates_per_query: int = 12
    min_source_seconds: float = 240
    max_source_seconds: float = 3600
    min_height: int = 720
    max_height: int = 1080
    prefer_streams: bool = False   # rank past live streams first, then by views
    languages: tuple = ()          # e.g. ["en"]: skip videos whose spoken language is known and different


@dataclass(frozen=True)
class LongStreamConfig:
    """Long VODs/streams: analyse audio (and chat) of the whole thing, download only the best sections."""

    enabled: bool = True
    min_source_seconds: float = 1800     # sources at least this long use long-stream mode
    min_clips: int = 5
    max_clips: int = 10
    minutes_per_clip: float = 20         # target clips = duration / this, clamped to min..max
    candidate_factor: float = 2.0        # sections downloaded per wanted clip (the rest are rejected)
    skip_intro_seconds: float = 600      # "starting soon" screens
    skip_outro_seconds: float = 300
    peak_min_distance: float = 90
    section_before: float = 40           # seconds downloaded before each peak
    section_after: float = 20
    peak_search: float = 8               # re-locate the peak inside the section (keyframe drift)
    use_chat: bool = True                # live chat replay spikes help find the best moments
    chat_weight: float = 0.5


@dataclass(frozen=True)
class FormatsConfig:
    """Format-driven Shorts: each harvest follows one named pattern (see clipharness/formats.py)."""

    enabled: bool = False
    rotation: tuple = ("what_if", "secret", "location", "how_to", "mission")
    clips_per_video: int = 2          # items turned into Shorts per source video
    min_source_seconds: float = 45    # format videos are often short ("What happens if..." = 1-4 min)
    max_source_seconds: float = 2400
    hook_seconds: float = 3.0         # the format's question/label stays on screen this long
    narrated_bgm_db: float = -26      # music under a guide's voice-over (game/voice stays clear)
    voice: bool = True                # spoken guide line at the start ("In GTA 6, if you want to ...")
    voice_outro: bool = True          # spoken "Follow for more GTA 6 secrets." at the end
    voice_model: str = "./assets/voices/en_US-ryan-high.onnx"   # Piper voice (Windows speech if missing)
    voice_speed: float = 0.92         # Piper length scale: < 1 speaks faster (Kokoro gets 1/x)
    voice_name: str = "am_michael"    # Kokoro speaker (used when voice_model is a kokoro*.onnx)
    voice_fallback_model: str = "./assets/voices/en_US-ryan-high.onnx"   # Piper, if Kokoro fails
    candidates_per_query: int = 15


@dataclass(frozen=True)
class ClipConfig:
    min_seconds: float = 15
    max_seconds: float = 45
    pre_roll: float = 9.0
    post_roll: float = 4.0
    clips_per_video: int = 3
    min_score: float = 6.0
    min_gap_seconds: float = 20
    cold_open_tease: bool = True
    tease_seconds: float = 1.5
    hero_slowmo: bool = False      # slow the peak (Master Prompt 3: 1-3 hero moments)
    hero_speed: float = 0.5
    hero_before: float = 0.6       # seconds of source slowed before the peak
    hero_after: float = 0.6
    hero_zoom: float = 1.15        # punch-in during the hero moment
    structure: str = "single"      # single | auto (2-3 qualifying moments become one escalating montage)
    montage_max_moments: int = 3
    montage_pre_roll: float = 5.0
    montage_post_roll: float = 3.0


@dataclass(frozen=True)
class AnalysisConfig:
    hop_seconds: float = 0.5
    scene_threshold: float = 10.0
    peak_min_distance: float = 12.0
    candidates_to_transcribe: int = 8
    transcribe: bool = True
    whisper_model: str = "base"
    language: typing.Optional[str] = "en"
    skip_intro_seconds: float = 10.0   # source intros (logos, "welcome back")
    skip_outro_seconds: float = 30.0   # source outros (end screens, "like & subscribe")
    keywords: tuple = ("no way", "let's go", "oh my god", "clutch", "insane", "wow")


@dataclass(frozen=True)
class RenderConfig:
    layout: str = "blurfill"
    zoom: float = 1.12
    fps: typing.Union[str, int] = "auto"
    crf: int = 19
    preset: str = "medium"
    lut: typing.Optional[str] = None
    contrast: float = 1.05
    saturation: float = 1.08
    gamma: float = 1.0
    sharpen: float = 0.35
    captions: bool = True
    bgm_dir: typing.Optional[str] = None
    bgm_db: float = -20.0
    slowmo_boost_db: float = 9.0    # music swell while slow motion mutes the game audio
    smooth_slowmo: bool = True      # motion-interpolated slow motion (no stutter)


@dataclass(frozen=True)
class LLMConfig:
    provider: str = "auto"
    url: str = "http://localhost:11434"
    model: str = "gemma3:4b"
    weight: float = 0.4
    vision: bool = True            # model can see images: review frames of each candidate
    review_top: int = 6            # candidates reviewed per video (each takes ~1 min on CPU)
    require_vision: bool = False   # true = never clip a video without the vision review (fail closed)
    timeout: float = 300


@dataclass(frozen=True)
class MetadataConfig:
    series_name: str = ""
    cta: str = "Follow for more clips."
    game_first_title: bool = False  # "GTA 6: <hook>" (keyword first for search) instead of "<hook> | GTA 6"
    extra_tags: tuple = ("gaming", "gameplay", "highlights")
    language: str = "en"


@dataclass(frozen=True)
class RetentionConfig:
    """Local disk only: posted Shorts stay on YouTube; clips waiting to post are never deleted."""
    enabled: bool = True
    keep_shorts: int = 10              # newest render folders kept in output/
    work_max_age_hours: float = 24     # work/ leftovers untouched this long are deleted


@dataclass(frozen=True)
class QCConfig:
    max_duration: float = 60
    min_duration: float = MIN_SHORT_SECONDS
    target_lufs: float = -14.0
    lufs_tolerance: float = 2.0
    max_true_peak: float = -1.0
    dead_air_seconds: float = 3.0
    max_black_seconds: float = 0.3
    freeze_seconds: float = 2.5


@dataclass(frozen=True)
class YouTubeConfig:
    enabled: bool = True
    client_secrets: str = "./secrets/client_secret.json"
    token: str = "./secrets/youtube_token.json"
    category_id: str = "20"
    privacy_if_not_approved: str = "private"
    daily_quota: int = 10000
    upload_cost: int = 1600
    method: str = "api"                       # api (Data API, OAuth) | browser (YouTube Studio, no API)
    browser_profile: str = "./secrets/browser_profile"
    browser_channel: str = "msedge"           # msedge | chrome (an installed browser)
    headless: bool = False


@dataclass(frozen=True)
class FacebookConfig:
    enabled: bool = False
    page_id: str = ""
    token_env: str = "FB_PAGE_TOKEN"
    graph_version: str = "v23.0"


@dataclass(frozen=True)
class PublishConfig:
    made_for_kids: typing.Union[bool, str]    # true | false | auto (decided per video, reason logged)
    public_approved: bool = False
    harvest_interval_hours: float = 6
    post_interval_hours: float = 4
    max_posts_per_day: int = 4
    youtube: YouTubeConfig = field(default_factory=YouTubeConfig)
    facebook: FacebookConfig = field(default_factory=FacebookConfig)


@dataclass(frozen=True)
class Config:
    base_dir: Path
    publish: PublishConfig
    sources: tuple = ()
    discovery: DiscoveryConfig = field(default_factory=DiscoveryConfig)
    workdir: str = "./work"
    output_dir: str = "./output"
    state_db: str = "./state/state.db"
    clip: ClipConfig = field(default_factory=ClipConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    render: RenderConfig = field(default_factory=RenderConfig)
    long_stream: LongStreamConfig = field(default_factory=LongStreamConfig)
    formats: FormatsConfig = field(default_factory=FormatsConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    metadata: MetadataConfig = field(default_factory=MetadataConfig)
    qc: QCConfig = field(default_factory=QCConfig)
    retention: RetentionConfig = field(default_factory=RetentionConfig)

    def path(self, value: str | None) -> Path | None:
        """Resolve a config path relative to the config file's folder."""
        if value is None:
            return None
        p = Path(value)
        return p if p.is_absolute() else (self.base_dir / p).resolve()


_NESTED = {
    "clip": ClipConfig,
    "analysis": AnalysisConfig,
    "render": RenderConfig,
    "llm": LLMConfig,
    "metadata": MetadataConfig,
    "qc": QCConfig,
    "youtube": YouTubeConfig,
    "facebook": FacebookConfig,
    "discovery": DiscoveryConfig,
    "long_stream": LongStreamConfig,
    "formats": FormatsConfig,
    "retention": RetentionConfig,
}
RIGHTS = ("own", "permission", "cc-by")


def _build(cls, data: dict | None, where: str):
    data = dict(data or {})
    names = {f.name for f in dataclasses.fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {sorted(unknown)}")
    kwargs = {}
    for key, value in data.items():
        if key in _NESTED and isinstance(value, dict):
            value = _build(_NESTED[key], value, f"{where}.{key}")
        elif isinstance(value, list):
            value = tuple(value)
        kwargs[key] = value
    try:
        return cls(**kwargs)
    except TypeError as exc:
        raise ConfigError(f"{where}: {exc}") from exc


def _validate(cfg: Config) -> None:
    if cfg.retention.keep_shorts < 1:
        raise ConfigError("retention.keep_shorts must be at least 1")
    if cfg.retention.work_max_age_hours < 1:
        raise ConfigError("retention.work_max_age_hours must be at least 1 (a harvest may still be using work/)")
    for i, src in enumerate(cfg.sources):
        if not str(src.game).strip():
            raise ConfigError(f"sources[{i}].game is required (the harness never guesses the game)")
        if src.rights not in RIGHTS:
            raise ConfigError(f"sources[{i}].rights must be one of {RIGHTS}")
    c = cfg.clip
    if not MIN_SHORT_SECONDS <= c.min_seconds <= c.max_seconds <= cfg.qc.max_duration:
        raise ConfigError(f"need {MIN_SHORT_SECONDS} <= clip.min_seconds <= clip.max_seconds <= qc.max_duration")
    if cfg.qc.min_duration > c.min_seconds:
        raise ConfigError("qc.min_duration must not exceed clip.min_seconds")
    ls = cfg.long_stream
    if not 1 <= ls.min_clips <= ls.max_clips:
        raise ConfigError("need 1 <= long_stream.min_clips <= long_stream.max_clips")
    if c.structure not in ("single", "auto"):
        raise ConfigError("clip.structure must be single or auto")
    if not 0.5 <= c.hero_speed <= 1.0:
        raise ConfigError("clip.hero_speed must be between 0.5 and 1.0")
    if not 1.0 <= c.hero_zoom <= 1.5:
        raise ConfigError("clip.hero_zoom must be between 1.0 and 1.5")
    if cfg.render.layout not in ("blurfill", "crop"):
        raise ConfigError("render.layout must be 'blurfill' or 'crop'")
    if cfg.render.fps not in ("auto", 30, 60):
        raise ConfigError("render.fps must be auto, 30 or 60")
    if cfg.llm.provider not in ("auto", "ollama", "none"):
        raise ConfigError("llm.provider must be auto, ollama or none")
    if not (isinstance(cfg.publish.made_for_kids, bool) or cfg.publish.made_for_kids == "auto"):
        raise ConfigError("publish.made_for_kids must be true, false or auto")
    yt = cfg.publish.youtube
    if yt.privacy_if_not_approved not in ("private", "unlisted"):
        raise ConfigError("publish.youtube.privacy_if_not_approved must be private or unlisted")
    if yt.method not in ("api", "browser"):
        raise ConfigError("publish.youtube.method must be api or browser")
    from clipharness.formats import FORMAT_KEYS
    rot = cfg.formats.rotation
    if not rot or any(k not in FORMAT_KEYS for k in rot):
        raise ConfigError(f"formats.rotation must list one or more of {list(FORMAT_KEYS)}")
    if cfg.formats.clips_per_video < 1:
        raise ConfigError("formats.clips_per_video must be at least 1")
    if cfg.discovery.enabled:
        from clipharness.games import select_games
        try:
            select_games(cfg.discovery.games)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc


def parse_config(data: dict, base_dir: Path) -> Config:
    data = dict(data or {})
    publish = data.pop("publish", None) or {}
    if "made_for_kids" not in publish:
        raise ConfigError("publish.made_for_kids is required: answer it explicitly for your content")
    sources_raw = data.pop("sources", None) or []
    sources = tuple(_build(SourceConfig, s, f"sources[{i}]") for i, s in enumerate(sources_raw))
    publish_cfg = _build(PublishConfig, publish, "publish")
    base = _build_top(data, base_dir, publish_cfg, sources)
    _validate(base)
    return base


def _build_top(data: dict, base_dir: Path, publish: PublishConfig, sources: tuple) -> Config:
    names = {f.name for f in dataclasses.fields(Config)} - {"base_dir", "publish", "sources"}
    unknown = set(data) - names
    if unknown:
        raise ConfigError(f"config: unknown key(s) {sorted(unknown)}")
    kwargs = {}
    for key, value in data.items():
        kwargs[key] = _build(_NESTED[key], value, key) if key in _NESTED else value
    return Config(base_dir=base_dir, publish=publish, sources=sources, **kwargs)


def load_config(path: str | Path) -> Config:
    path = Path(path).resolve()
    if not path.exists():
        raise ConfigError(f"{path} not found. Run `python -m clipharness init` first.")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return parse_config(data, path.parent)
