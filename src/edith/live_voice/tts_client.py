"""The cloned voice, from EDITH's local voice server (its own Python, own GPU memory).

The server (voice_server.py) runs in .venv-voice so the heavy TTS libraries never
touch EDITH's main environment. If it isn't running, or there is no reference
voice yet, callers fall back to the online voice.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

PORT = int(os.environ.get("EDITH_VOICE_PORT", "8011"))
URL = f"http://127.0.0.1:{PORT}"


def ref_path() -> Path:
    from edith.core.paths import get_config_dir

    return Path(
        os.environ.get("EDITH_VOICE_REF", get_config_dir() / "voices" / "edith_ref.wav")
    )


def available() -> bool:
    """A reference voice exists and the voice server answers."""
    if os.environ.get("EDITH_CLONE_VOICE", "1") == "0" or not ref_path().is_file():
        return False
    import httpx

    try:
        return httpx.get(f"{URL}/health", timeout=0.5).status_code == 200
    except Exception:
        return False


def synth(text: str, timeout: float = 30.0):
    """Text -> (mono float32 audio, sample rate) in the cloned voice. Raises on failure."""
    import httpx
    import soundfile as sf

    r = httpx.post(
        f"{URL}/tts", json={"text": text, "ref": str(ref_path())}, timeout=timeout
    )
    r.raise_for_status()
    data, sr = sf.read(io.BytesIO(r.content), dtype="float32")
    return (data.mean(axis=1) if data.ndim > 1 else data), sr
