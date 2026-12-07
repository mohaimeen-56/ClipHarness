from pathlib import Path

import pytest
import yaml

from clipharness.config import ConfigError, load_config, parse_config

ROOT = Path(__file__).resolve().parents[1]


def _example():
    return yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))


def test_example_config_loads():
    cfg = load_config(ROOT / "config.example.yaml")
    assert cfg.sources[0].game == "Valorant"
    assert cfg.publish.public_approved is False
    assert cfg.path("./work") == (ROOT / "work").resolve()


def test_made_for_kids_required():
    data = _example()
    del data["publish"]["made_for_kids"]
    with pytest.raises(ConfigError, match="made_for_kids"):
        parse_config(data, ROOT)


def test_rights_required():
    data = _example()
    data["sources"][0]["rights"] = "found it online"
    with pytest.raises(ConfigError, match="rights"):
        parse_config(data, ROOT)


def test_game_required():
    data = _example()
    data["sources"][0]["game"] = "  "
    with pytest.raises(ConfigError, match="game"):
        parse_config(data, ROOT)


def test_unknown_key_rejected():
    data = _example()
    data["render"]["colour"] = 1
    with pytest.raises(ConfigError, match="unknown"):
        parse_config(data, ROOT)


def test_clip_lengths_validated():
    data = _example()
    data["clip"]["max_seconds"] = 90
    with pytest.raises(ConfigError, match="max_seconds"):
        parse_config(data, ROOT)
