"""How long from your last word to EDITH's first sound? Runs the real voice code (ears,
brain client, voice, player) with a pretend microphone, Whisper, model and online voice.

    python scripts/bench_reply_latency.py [turns]

The pretend services take as long as the real ones did in desktop.log, so this measures
the pipeline, not the network. Real numbers: "latency:" lines in ~/.edith/desktop.log.
"""

from __future__ import annotations

import io
import logging
import random
import statistics
import sys
import threading
import time
import types

import numpy as np

logging.disable(logging.CRITICAL)
sys.modules.setdefault("comtypes", types.SimpleNamespace(CoInitialize=lambda: None))


def mp3(seconds: float) -> bytes:
    """A tone with a little silence first, like the online voice sends."""
    import av

    sr, out = 24000, io.BytesIO()
    t = np.arange(int(sr * seconds)) / sr
    tone = (np.sin(2 * np.pi * 220 * t) * 9000 * (t > 0.1)).astype(np.int16)
    with av.open(out, "w", format="mp3") as box:
        stream = box.add_stream("mp3", rate=sr)
        stream.bit_rate = 48000
        stream.layout = "mono"
        frame = av.AudioFrame.from_ndarray(tone[None], format="s16p", layout="mono")
        frame.sample_rate = sr
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            box.mux(packet)
    return out.getvalue()


class Mic:
    """You talk for `talk` seconds, then stop. Reads take as long as a real mic's."""

    def __init__(self, sr: int, talk: float) -> None:
        self.sr, self.t0, self.n, self.end = sr, time.perf_counter(), 0, talk

    def read(self, n):
        self.n += n
        due = self.t0 + self.n / self.sr
        time.sleep(max(0.0, due - time.perf_counter()))
        loud = self.n / self.sr <= self.end
        return np.full((n, 1), 3000 if loud else 0, np.int16), False


def main(turns: int = 12) -> dict[str, float]:
    import edge_tts

    from edith import edith_desktop as d
    from edith import edith_voice, voice_id
    from edith.live_voice.player import Player
    from edith.live_voice.turn import State

    rng = random.Random(7)  # the same turns for any version of the code
    voice_mp3 = mp3(2.5)
    cost = {}
    heard_at = {}

    class Whisper:
        def __init__(self, key):
            self.key = key

        def transcribe(self, audio, **kw):
            time.sleep(cost[self.key])
            return [types.SimpleNamespace(text="Open the weather for Chennai.")], None

    class Voice:
        def __init__(self, *a, **k): ...

        async def stream(self):
            import asyncio

            pieces = [voice_mp3[i : i + 720] for i in range(0, len(voice_mp3), 720)]
            await asyncio.sleep(cost["voice_first"])
            rest = (cost["voice_all"] - cost["voice_first"]) / len(pieces)
            for p in pieces:
                yield {"type": "audio", "data": p}
                await asyncio.sleep(rest)

    class Reply:
        def __enter__(self):
            time.sleep(cost["think"])
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self): ...

        def iter_text(self):
            for word in "It is thirty one degrees in Chennai, sir. ".split(" "):
                yield word + " "
                time.sleep(0.02)

    class Speaker:
        def __init__(self, sr, callback, finished):
            self.sr, self.cb, self.done = sr, callback, finished
            self.off = threading.Event()

        def start(self):
            def run():
                n = int(self.sr * 0.02)
                out = np.zeros((n, 1), np.float32)
                while not self.off.is_set():
                    try:
                        self.cb(out, n, None, None)
                    except Exception:
                        break
                    if np.abs(out).max() > 0.01:
                        heard_at.setdefault("t", time.perf_counter())
                    time.sleep(0.02)
                self.done()

            threading.Thread(target=run, daemon=True).start()

        def abort(self):
            self.off.set()

        close = abort

    edge_tts.Communicate = Voice
    d.httpx.stream = lambda *a, **k: Reply()
    d.httpx.post = lambda *a, **k: None
    voice_id.is_owner = lambda *a, **k: True
    edith_voice.warm = lambda: None
    d._persona("warm")
    mouth = d.Mouth({"private_voice": False, "voice": ""})
    mouth.player = Player(stream_factory=Speaker, lock=threading.Lock())
    turn = types.SimpleNamespace(
        standby=lambda: None,
        woke=lambda: None,
        thinking=lambda: None,
        speaking=lambda: None,
        listening=lambda: None,
        interrupted=lambda: None,
        state=State.LISTENING,
    )
    from edith.live_voice.turn import LiveTurn

    brain = d.Brain(mouth, LiveTurn())
    ears = d.Ears.__new__(d.Ears)
    ears.wake = Whisper("tiny")
    ears.app = types.SimpleNamespace(
        s={}, mouth=mouth, brain=brain, turn=turn, armed_until=0.0,
        conversing=True, set_state=lambda s: None, done=False,
    )  # fmt: skip
    waits = []
    for _ in range(turns):
        cost.update(
            tiny=rng.uniform(0.2, 0.35),
            base=rng.uniform(0.7, 1.3),
            think=rng.uniform(0.4, 1.9),
            voice_all=rng.uniform(1.0, 2.1),
        )
        cost["voice_first"] = cost["voice_all"] * 0.5
        heard_at.clear()
        time.sleep(0.3)
        mic = Mic(d.SR, 1.2)
        ears._hear(mic, Whisper("base"), [], 100.0, wake_word=False, armed=True)
        while "t" not in heard_at:
            time.sleep(0.005)
        waits.append(heard_at["t"] - mic.t0 - mic.end)
        mouth.stop()
    out = {
        "median": statistics.median(waits),
        "fastest": min(waits),
        "slowest": max(waits),
    }
    print(" ".join(f"{k} {v:.2f} s" for k, v in out.items()), f"({turns} turns)")
    print("each:", " ".join(f"{w:.2f}" for w in waits))
    return out


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 12)
