"""Tests for speech configuration."""

from edith.core.config import EdithConfig, SpeechConfig


def test_speech_config_defaults():
    cfg = SpeechConfig()
    assert cfg.backend == "auto"
    assert cfg.model == "base"
    assert cfg.language == ""
    assert cfg.device == "auto"
    assert cfg.compute_type == "float16"


def test_edith_config_has_speech():
    cfg = EdithConfig()
    assert hasattr(cfg, "speech")
    assert isinstance(cfg.speech, SpeechConfig)
    assert cfg.speech.backend == "auto"


def test_edith_system_has_speech_backend():
    """EdithSystem has a speech_backend attribute."""
    from edith.system import EdithSystem

    assert "speech_backend" in EdithSystem.__dataclass_fields__
