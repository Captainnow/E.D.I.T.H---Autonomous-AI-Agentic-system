"""Speech onset for barge-in, and the echo gate that keeps EDITH from interrupting herself.

The desktop mic has no echo cancelling, so while EDITH talks her own voice reaches
it. The echo gate learns how loud her voice is at the mic for a given playback
level and only counts sound clearly above that as the user talking over her.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

SR = 16000
FRAME = 320  # 20 ms
ONSET_MS = 120  # this much continuous speech is a barge-in
PREROLL_MS = 300  # kept from before the onset so the first word isn't clipped


def rms(x: np.ndarray) -> float:
    x = x.astype(np.float32)
    return float(np.sqrt(np.mean(x * x))) if x.size else 0.0


def frames(chunk: np.ndarray, size: int = FRAME) -> list[np.ndarray]:
    return [chunk[i : i + size] for i in range(0, len(chunk) - size + 1, size)]


class SileroVAD:
    """Silero VAD v5 on onnxruntime (~2 MB model in ~/.edith/models). None if missing."""

    WINDOW = 512
    CONTEXT = 64

    def __init__(self, path: Path) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        self.sess = ort.InferenceSession(
            str(path), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self.reset()

    def reset(self) -> None:
        self.state = np.zeros((2, 1, 128), np.float32)
        self.context = np.zeros((1, self.CONTEXT), np.float32)
        self.buf = np.zeros(0, np.float32)
        self.prob = 0.0

    def feed(self, pcm16: np.ndarray) -> float:
        """Feed int16 audio; returns the latest speech probability (0..1)."""
        self.buf = np.concatenate([self.buf, pcm16.astype(np.float32) / 32768.0])
        while len(self.buf) >= self.WINDOW:
            x = self.buf[: self.WINDOW][None, :]
            self.buf = self.buf[self.WINDOW :]
            inp = np.concatenate([self.context, x], axis=1)
            out, self.state = self.sess.run(
                None, {"input": inp, "state": self.state, "sr": np.array(SR, np.int64)}
            )
            self.context = inp[:, -self.CONTEXT :]
            self.prob = float(out.reshape(-1)[0])
        return self.prob

    def speech_ms(self, pcm16: np.ndarray, threshold: float = 0.5) -> int:
        """Milliseconds of speech in a whole clip. Resets the detector before and after."""
        self.reset()
        windows = 0
        for i in range(0, len(pcm16) - self.WINDOW + 1, self.WINDOW):
            if self.feed(pcm16[i : i + self.WINDOW]) >= threshold:
                windows += 1
        self.reset()
        return windows * self.WINDOW * 1000 // SR

    @classmethod
    def load(cls) -> "SileroVAD | None":
        from edith.core.paths import get_config_dir

        path = Path(
            os.environ.get(
                "EDITH_VAD_MODEL", get_config_dir() / "models" / "silero_vad.onnx"
            )
        )
        if not path.is_file() and not _fetch(path):
            return None
        try:
            return cls(path)
        except Exception:
            return None


# The same official copy "Install EDITH Voice" fetches. Without it EDITH falls back to the
# loudness detector, and every loud noise costs a Whisper run.
VAD_URL = "https://raw.githubusercontent.com/snakers4/silero-vad/master/src/silero_vad/data/silero_vad.onnx"


def _fetch(path: Path) -> bool:
    """Download the 2 MB Silero model once. False (energy detector) if offline."""
    import urllib.request

    tmp = path.with_suffix(".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Fixed HTTPS constant (VAD_URL) pointing to the official Silero repo.
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected  # noqa: E501
        with urllib.request.urlopen(VAD_URL, timeout=15) as r:
            data = r.read(8 * 1024 * 1024)
        if (
            len(data) < 500_000 or data[:1] != b"\x08"
        ):  # an ONNX model, not an error page
            return False
        tmp.write_bytes(data)
        tmp.replace(path)
        return True
    except OSError:
        tmp.unlink(missing_ok=True)
        return False


class EchoGate:
    """Learns mic level per unit of playback level while EDITH speaks alone."""

    def __init__(self, coupling: float = 0.5, margin: float = 2.5) -> None:
        self.coupling = coupling
        self.margin = margin

    def learn(self, mic: float, out: float) -> None:
        if out > 1e-4:
            ratio = min(mic / out, 50.0)
            self.coupling = 0.95 * self.coupling + 0.05 * ratio

    def is_user(self, mic: float, out: float, noise: float) -> bool:
        """Louder than EDITH's own echo by a clear margin, and above the room's noise."""
        return mic > max(noise * 4.0, 350.0, self.coupling * out * self.margin)


class Onset:
    """True once speech has gone on for ONSET_MS without a gap."""

    def __init__(self, onset_ms: int = ONSET_MS, frame_ms: int = 20) -> None:
        self.need = max(1, onset_ms // frame_ms)
        self.run = 0

    def reset(self) -> None:
        self.run = 0

    def feed(self, is_speech: bool) -> bool:
        self.run = self.run + 1 if is_speech else 0
        return self.run >= self.need
