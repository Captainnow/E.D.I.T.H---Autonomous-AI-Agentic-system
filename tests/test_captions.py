"""The HUD's captions for the desktop voice: in memory, short-lived, both speakers."""

from __future__ import annotations

import pytest

from edith.server import sentinel_mode as sm


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setattr(sm, "_captions", {})
    monkeypatch.setattr(sm, "_FILE", tmp_path / "look.json")


def test_each_speaker_has_one_caption():
    sm.set_caption("you", " open Inzx ")
    sm.set_caption("edith", "Opening Inzx, sir.")
    caps = sm.presence()["captions"]
    assert caps["you"]["text"] == "open Inzx"
    assert caps["edith"]["text"] == "Opening Inzx, sir."


def test_unknown_speakers_and_empty_words_are_dropped():
    sm.set_caption("someone", "hello")
    sm.set_caption("you", "   ")
    assert sm.presence()["captions"] == {}


def test_captions_expire_and_are_not_written_to_disk(monkeypatch, tmp_path):
    sm.set_caption("you", "hello")
    assert list(tmp_path.iterdir()) == []
    real = sm.time.time
    monkeypatch.setattr(sm.time, "time", lambda: real() + sm.CAPTION_S + 1)
    assert sm.presence()["captions"] == {}
