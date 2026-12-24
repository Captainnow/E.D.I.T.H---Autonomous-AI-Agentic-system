"""Loud noise (a door, a cough, the fan) must not cost a Whisper run on the wake-word path."""

from __future__ import annotations

import numpy as np

from edith import edith_desktop as d
from edith.live_voice.vad import SileroVAD


class _ScriptedVAD(SileroVAD):
    """A Silero stand-in: each 512-sample window gets the next scripted probability."""

    def __init__(self, probs: list[float]) -> None:  # no model file needed
        self.probs = probs
        self.reset()

    def reset(self) -> None:
        self.i = 0

    def feed(self, pcm16: np.ndarray) -> float:
        p = self.probs[self.i] if self.i < len(self.probs) else 0.0
        self.i += 1
        return p


def _ears(vad) -> d.Ears:
    ears = d.Ears.__new__(d.Ears)  # no microphone or models
    ears.burst_vad = vad
    return ears


def _burst(windows: int) -> list[np.ndarray]:
    return [np.zeros(512 * windows, np.int16)]


def test_speech_ms_counts_only_windows_above_threshold():
    vad = _ScriptedVAD([0.9, 0.2, 0.8, 0.95, 0.1])
    # three windows of 32 ms
    assert vad.speech_ms(np.zeros(512 * 5, np.int16)) == 96


def test_noise_burst_is_dropped_before_whisper():
    assert _ears(_ScriptedVAD([0.1] * 30))._has_voice(_burst(30)) is False


def test_a_spoken_edith_goes_on_to_whisper():
    assert _ears(_ScriptedVAD([0.9] * 12))._has_voice(_burst(30)) is True


def test_no_detector_or_a_detector_error_never_blocks_a_real_wake():
    assert _ears(None)._has_voice(_burst(10)) is True

    class Broken(_ScriptedVAD):
        def speech_ms(self, pcm16, threshold=0.5):
            raise RuntimeError("onnx hiccup")

    assert _ears(Broken([]))._has_voice(_burst(10)) is True


class _Resp:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, _n: int) -> bytes:
        return self.data


def test_the_speech_model_is_fetched_once_and_an_error_page_is_refused(
    tmp_path, monkeypatch
):
    import urllib.request

    from edith.live_voice import vad

    target = tmp_path / "models" / "silero_vad.onnx"
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: _Resp(b"<html>rate limited</html>")
    )
    assert vad._fetch(target) is False and not target.exists()
    model = b"\x08" + b"\x00" * 600_000  # starts like an ONNX file
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Resp(model))
    assert vad._fetch(target) is True and target.read_bytes() == model
