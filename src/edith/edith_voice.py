"""EDITH's voice.

Best first: the cloned voice from ~/.edith/voices/edith_ref.wav (Chatterbox / F5-TTS
in the local voice server), then the online Edge voice en-US-JennyNeural at +4%.
Markdown is stripped before anything is spoken. Used by the desktop app, the HUD
(/v1/edith/speak) and Telegram voice notes.
Tune with EDITH_VOICE / EDITH_RATE / EDITH_PITCH, EDITH_FX (0 = clean, the default;
1 = the old metallic effect) and EDITH_CLONE_VOICE=0 to skip the cloned voice.
"""

from __future__ import annotations

import asyncio
import collections
import importlib.util
import io
import os
import re
import threading
from typing import Callable

import numpy as np

VOICE = os.environ.get("EDITH_VOICE", "en-US-JennyNeural")
PITCH = os.environ.get("EDITH_PITCH", "+0Hz")
RATE = os.environ.get("EDITH_RATE", "+4%")
# Hindi (Devanagari) read by an English voice comes out mangled: it gets a Hindi voice.
HINDI_VOICE = os.environ.get("EDITH_HINDI_VOICE", "hi-IN-SwaraNeural")
# Hindi in Latin letters ("haan sir, koi aur baat") too: the model often writes it that
# way, and the Hindi voice reads it far better (Whisper check: 0.97 vs 0.78 match).
# ponytail: a word list, not a language model; grow it from what EDITH actually says.
_HINGLISH = set(
    "hai hain tha thi nahi nahin kya kyun kyon haan aur toh bhi abhi kuch koi baat kar karo "
    "karna karenge karunga raha rahi rahe gaya gayi bolo batao theek thik accha acha aap tum "
    "mujhe aapka aapki aapko kaise kaisa kab kahan yeh woh mein ka ki ke ko se ne lekin "
    "kyunki bahut zyada thoda thodi chahiye sakta sakte hoga hogi baad pehle aaj kal".split()
)


def is_hindi(text: str) -> bool:
    """Devanagari, or mostly Hindi words written in Latin letters."""
    if re.search("[\u0900-\u097f]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in words)
    return hits >= 2 and hits >= 0.25 * len(words)


def fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    """Metallic resonance + a second, slightly late voice + a faint digital buzz."""
    from scipy.signal import butter, lfilter

    k = float(os.environ.get("EDITH_FX", "0")) if amount is None else amount
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = x.astype(np.float32)
    if k <= 0:
        return x
    d = int(sr * 0.0085)  # ~118 Hz comb = hollow metal-mask ring
    a = np.zeros(d + 1)
    a[0], a[d] = 1.0, -0.5
    comb = lfilter([1.0], a, x)
    late = np.concatenate([np.zeros(int(sr * 0.021), np.float32), x])[
        : len(x)
    ]  # layered "many voices"
    b, a2 = butter(2, 260 / (sr / 2))
    low = lfilter(b, a2, x)
    t = np.arange(len(x)) / sr
    ring = x * np.sin(2 * np.pi * 46 * t)
    y = x + k * (0.32 * comb + 0.28 * late + 0.55 * low + 0.12 * ring)
    peak = float(np.max(np.abs(y))) or 1.0
    return (y / peak * 0.9).astype(np.float32)


def warm() -> None:
    """Import the voice libraries in the background so the first reply isn't late.

    scipy.signal alone took ~40 s to import on a busy PC, and the HUD waited on
    it before speaking the first sentence after every server start.
    """

    def load() -> None:
        import edge_tts  # noqa: F401
        import scipy.signal  # noqa: F401
        import soundfile  # noqa: F401

    threading.Thread(target=load, name="edith-voice-warm", daemon=True).start()


def synth(text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio, sample rate): the cloned voice when it is set up,
    otherwise the online Edge voice (needs internet)."""
    from edith.live_voice import tts_client
    from edith.live_voice.text import strip_markdown

    text = strip_markdown(text)
    if not is_hindi(text) and not voice and tts_client.available():
        try:
            audio, sr = tts_client.synth(text)
            return fx(audio, sr), sr
        except Exception:
            pass  # the online voice below
    return _edge(text, voice)


# Short lines EDITH says again and again ("Yes, sir?", "One moment, sir."): kept in memory,
# so they start at once. Like PersonaPlex's voice prompt, prepared before it is needed.
_SOFT = re.compile(
    r"\b(sorry|rough|hard day|take your time|get some (rest|sleep)|that hurts|i understand|"
    r"no rush|it's late|tired)\b",
    re.I,
)
_BRIGHT = re.compile(
    r"\b(nice|great|nailed it|brilliant|congratulations|finally|love it|well done)\b",
    re.I,
)


def delivery(text: str) -> tuple[str, str]:
    """Pace and pitch for one sentence, so she doesn't say everything the same way: a
    question lifts, good news is quicker, bad news slower and lower. EDITH_EXPRESSIVE=0
    keeps one steady tone."""
    rate = int(RATE.rstrip("%"))
    pitch = int(PITCH.rstrip("Hz"))
    if os.environ.get("EDITH_EXPRESSIVE", "1") != "0" and not is_hindi(text):
        if _SOFT.search(text):
            rate, pitch = rate - 8, pitch - 4
        elif text.rstrip().endswith("?"):
            pitch += 6
        elif text.rstrip().endswith("!") or _BRIGHT.search(text):
            rate, pitch = rate + 5, pitch + 4
    return f"{rate:+d}%", f"{pitch:+d}Hz"


CACHE_CHARS, CACHE_MAX = 60, 64
_LINES: collections.OrderedDict[tuple[str, str], np.ndarray] = collections.OrderedDict()
_LINES_LOCK = threading.Lock()
EDGE_SR = 24000  # what the online voice sends


def cached(text: str, voice: str | None = None) -> np.ndarray | None:
    with _LINES_LOCK:
        return _LINES.get((text, voice or VOICE))


def _remember(text: str, voice: str | None, audio: np.ndarray) -> None:
    if len(text) > CACHE_CHARS or not len(audio):
        return
    with _LINES_LOCK:
        _LINES[(text, voice or VOICE)] = audio
        while len(_LINES) > CACHE_MAX:
            _LINES.popitem(last=False)


def stream(
    text: str,
    voice: str | None,
    feed: Callable[[np.ndarray], None],
    alive: Callable[[], bool] = lambda: True,
) -> int:
    """Like synth(), but hands the audio to *feed* piece by piece as it arrives, so
    speaking starts on the first piece. Returns the sample rate. Raises if the voice
    failed (pieces already fed are good)."""
    from edith.live_voice import tts_client
    from edith.live_voice.text import strip_markdown

    text = strip_markdown(text)
    if (line := cached(text, voice)) is not None:
        feed(line)
        return EDGE_SR
    whole = float(os.environ.get("EDITH_FX", "0")) > 0  # the effect needs all of it
    pieces = importlib.util.find_spec("av") is not None  # comes with faster-whisper
    cloned = not is_hindi(text) and not voice and tts_client.available()
    if whole or cloned or not pieces:
        audio, sr = synth(text, voice)
        if sr != EDGE_SR:
            audio = np.interp(
                np.arange(0, len(audio), sr / EDGE_SR), np.arange(len(audio)), audio
            ).astype(np.float32)
        feed(audio)
        return EDGE_SR

    got: list[np.ndarray] = []

    def out(block: np.ndarray) -> None:
        got.append(block)
        feed(block)

    asyncio.run(_edge_stream(text, voice, out, alive))
    if alive():
        _remember(text, voice, np.concatenate(got) if got else np.zeros(0, np.float32))
    return EDGE_SR


async def _edge_stream(text, voice, out, alive) -> None:  # noqa: ANN001
    rate, pitch = delivery(text)
    import edge_tts

    decode, raw, heard = Mp3Pieces(), b"", False
    async for chunk in edge_tts.Communicate(
        text,
        HINDI_VOICE if is_hindi(text) else voice or VOICE,
        rate=rate,
        pitch=pitch,
    ).stream():
        if not alive():
            return
        if chunk["type"] == "audio":
            raw += chunk["data"]
            for block in decode.feed(chunk["data"]):
                heard = True
                out(block)
    for block in decode.feed(b""):
        heard = True
        out(block)
    if raw and not heard:  # not decodable in pieces: all at once, as before
        import soundfile

        out(soundfile.read(io.BytesIO(raw), dtype="float32")[0])


class Mp3Pieces:
    """MP3 bytes in, mono float32 blocks out, without waiting for the end of the file."""

    def __init__(self) -> None:
        import av

        self._codec = av.CodecContext.create("mp3", "r")

    def feed(self, data: bytes) -> list[np.ndarray]:
        """b"" means that was all: returns whatever is left."""
        import av

        blocks = []
        packets = self._codec.parse(data)
        if not data:
            packets = [*packets, None]
        for packet in packets:
            try:
                frames = self._codec.decode(packet)
            except av.error.FFmpegError:
                continue  # a header or a damaged piece: the next one is fine
            for frame in frames:
                a = frame.to_ndarray()
                a = a.mean(axis=0) if frame.format.is_planar else a.reshape(-1)
                if a.dtype == np.int16 or frame.format.name.startswith("s16"):
                    a = a / 32768.0
                blocks.append(a.astype(np.float32))
        return blocks


def prime(lines, voice: str | None = None) -> None:  # noqa: ANN001
    """Fetch EDITH's stock lines in the background so they play from memory."""

    def load() -> None:
        for line in lines:
            try:
                stream(line, voice, lambda _b: None)
            except Exception:  # noqa: BLE001 - offline: they're fetched when first said
                return

    threading.Thread(target=load, name="edith-voice-prime", daemon=True).start()


def _edge(text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
    rate, pitch = delivery(text)
    import edge_tts
    import soundfile as sf

    async def grab() -> bytes:
        buf = b""
        async for chunk in edge_tts.Communicate(
            text,
            HINDI_VOICE if is_hindi(text) else voice or VOICE,
            rate=rate,
            pitch=pitch,
        ).stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
        return buf

    data, sr = sf.read(io.BytesIO(asyncio.run(grab())), dtype="float32")
    return fx(data, sr), sr


def wav_bytes(
    audio: np.ndarray, sr: int, fmt: str = "WAV", subtype: str | None = None
) -> bytes:
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, audio, sr, format=fmt, subtype=subtype)
    return out.getvalue()


if __name__ == "__main__":
    import sys

    sr = 24000
    tone = np.sin(2 * np.pi * 220 * np.arange(sr) / sr).astype(np.float32) * 0.5
    y = fx(tone, sr, 1)
    assert (
        y.shape == tone.shape and np.max(np.abs(y)) <= 0.91 and not np.allclose(y, tone)
    )
    assert np.allclose(fx(tone, sr, 0), tone) and np.allclose(
        fx(tone, sr), tone
    )  # clean by default
    assert is_hindi("Haan, sir, Vishal sir ne kiya hai. Koi aur baat?")
    assert is_hindi(
        "Aaj Hyderabad mein clear sky hai, temperature 23.7°C aur feels like 24.9°C."
    )
    assert is_hindi("नमस्ते सर")
    assert not is_hindi("It's 12:26 AM. Your latest email is from GitHub.")
    assert not is_hindi("Open my email and read the latest message to me.")
    print("edith fx ok")
    if len(sys.argv) > 1:  # python -m edith.edith_voice out.wav "text"
        a, r = synth(
            sys.argv[2] if len(sys.argv) > 2 else "I am EDITH. How can I help, sir?"
        )
        open(sys.argv[1], "wb").write(wav_bytes(a, r))
        print("wrote", sys.argv[1])
