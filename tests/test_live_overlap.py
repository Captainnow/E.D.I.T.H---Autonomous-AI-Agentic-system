"""EDITH listens, thinks and speaks at the same time, instead of one after another."""

from __future__ import annotations

import threading
import time
import types

import numpy as np
import pytest

from edith import edith_desktop as d
from edith import edith_voice
from edith.live_voice.early_ears import EarlyText
from edith.live_voice.endpointing import HOLD_MS
from edith.live_voice.player import Player
from edith.live_voice.sound import LiveSound
from edith.live_voice.turn import State

SR = 24000

# -- early text ------------------------------------------------------------------------


def test_only_the_newest_pause_counts():
    def slow(audio):
        time.sleep(0.05)
        return audio

    e = EarlyText(slow)
    e.start("first pause", "open")
    e.start("second pause", "open chrome")
    assert e.peek("second pause") is None  # never waits
    assert e.result("second pause") == "open chrome"
    assert e.result("first pause") is None


def test_failed_early_text_falls_back():
    e = EarlyText(lambda a: 1 / 0)
    e.start("p", "x")
    assert e.result("p", timeout=1) is None


# -- hearing ---------------------------------------------------------------------------


class Mic:
    """A script of (seconds, level) heard in real time."""

    def __init__(self, *script):
        self.levels = [
            lv for secs, lv in script for _ in range(round(secs * d.SR / d.CHUNK))
        ]
        self.i = 0

    def read(self, n):
        time.sleep(n / d.SR)
        level = self.levels[self.i] if self.i < len(self.levels) else 0
        self.i += 1
        return np.full((n, 1), level, np.int16), False


class STT:
    """Says how much speech it was given, so a test can see what was transcribed."""

    def __init__(self, texts, takes=0.1):
        self.texts, self.takes, self.calls = texts, takes, 0

    def transcribe(self, audio, **kw):
        self.calls += 1
        time.sleep(self.takes)
        blocks = int((np.abs(audio) > 0.05).sum() // d.CHUNK)
        return [types.SimpleNamespace(text=self.texts(blocks))], None


@pytest.fixture
def ears(monkeypatch):
    asked = []
    mouth = types.SimpleNamespace(
        stop=lambda: None,
        say=lambda t: None,
        echo=lambda t: False,
        aside=lambda t: True,
    )
    app = types.SimpleNamespace(
        mouth=mouth,
        armed_until=0.0,
        conversing=True,
        set_state=lambda s: None,
        brain=types.SimpleNamespace(ask=lambda t: asked.append((time.time(), t))),
        turn=types.SimpleNamespace(woke=lambda: None, state=State.LISTENING),
    )
    e = d.Ears.__new__(d.Ears)
    e.app, e.asked, e._warmed = app, asked, float("inf")
    monkeypatch.setattr(d.voice_id, "is_owner", lambda *a, **k: True)
    return e


def hear(ears, mic, stt):
    ears._hear(mic, stt, [], 100.0, wake_word=False, armed=True)
    time.sleep(0.05)
    return ears.asked[0][1]


def test_words_are_ready_when_the_pause_is_over(ears):
    stt = STT(lambda blocks: "Open Chrome.", takes=0.2)
    t = time.time()
    assert hear(ears, Mic((0.8, 3000)), stt) == "Open Chrome."
    waited = ears.asked[0][0] - t - 0.8
    assert stt.calls == 1  # not transcribed again afterwards
    assert waited < 0.65  # the 450 ms pause, and nothing after it


def test_carrying_on_after_a_pause_keeps_every_word(ears):
    def texts(blocks):
        return "Open Chrome." if blocks <= 10 else "Open Chrome and play music."

    mic = Mic((0.8, 3000), (0.32, 0), (0.8, 3000))
    assert hear(ears, mic, STT(texts)) == "Open Chrome and play music."


def test_a_slow_whisper_never_cuts_off_an_unfinished_sentence(ears):
    """0.6 s of quiet after "open Chrome and": still listening, even with no text yet."""

    def texts(blocks):
        return "Open Chrome and" if blocks <= 10 else "Open Chrome and play music."

    mic = Mic((0.8, 3000), (0.64, 0), (0.8, 3000))
    assert hear(ears, mic, STT(texts, takes=0.5)) == "Open Chrome and play music."
    assert HOLD_MS > 640


def test_a_quiet_last_word_is_transcribed_too(ears):
    def texts(blocks):
        return "loud only"

    stt = STT(texts)
    # "please" said softly: under the speech level, over the noise, after the early start
    hear(ears, Mic((0.8, 3000), (0.24, 0), (0.08, 350)), stt)
    assert stt.calls == 2


# -- a sound that is still arriving ----------------------------------------------------


class Speaker:
    def __init__(self, sr, callback, finished):
        self.sr, self.cb, self.finished = sr, callback, finished
        self.off = threading.Event()
        self.played = []

    def start(self):
        def run():
            n = int(self.sr * 0.02)
            while not self.off.is_set():
                out = np.zeros((n, 1), np.float32)
                try:
                    self.cb(out, n, None, None)
                except Exception:
                    self.played.append(out[:, 0].copy())
                    break
                self.played.append(out[:, 0].copy())
                time.sleep(0.02)
            self.finished()

        threading.Thread(target=run, daemon=True).start()

    def abort(self):
        self.off.set()

    close = abort


def test_plays_before_it_has_all_arrived_and_loses_nothing():
    s, speakers, began = LiveSound(SR), [], []
    audio = np.linspace(0.1, 0.9, SR // 2, dtype=np.float32)  # 0.5 s

    def network():
        for part in np.split(audio, 10):
            s.feed(part)
            time.sleep(0.03)
        s.close()

    def factory(*a):
        speakers.append(Speaker(*a))
        return speakers[-1]

    p = Player(stream_factory=factory, lock=threading.Lock())
    t = time.time()
    threading.Thread(target=network, daemon=True).start()
    assert s.wait_start()
    assert p.play(s, SR, on_start=lambda: began.append(time.time() - t))
    assert len(began) == 1 and began[0] < 0.25  # it took 0.3 s to arrive
    out = np.concatenate(speakers[0].played)
    np.testing.assert_allclose(out[out > 0], audio)


def test_leading_silence_is_skipped():
    s = LiveSound(SR)
    s.feed(np.zeros(SR // 2, np.float32))
    s.feed(np.concatenate([np.zeros(1000), np.full(1000, 0.5)]))
    s.close()
    assert len(s.read(SR)) <= 1000 + int(0.02 * SR)


def test_a_voice_that_fails_is_noticed():
    s = LiveSound(SR)
    s.close()
    assert s.empty and s.wait_start() is False
    waiting = LiveSound(SR)
    assert waiting.wait_start(alive=lambda: False) is False  # interrupted meanwhile


# -- voice -----------------------------------------------------------------------------


def _mp3(seconds):
    av = pytest.importorskip("av")
    import io

    out = io.BytesIO()
    tone = np.sin(np.arange(int(SR * seconds)) * 0.05) * 9000
    with av.open(out, "w", format="mp3") as box:
        stream = box.add_stream("mp3", rate=SR)
        stream.layout = "mono"
        frame = av.AudioFrame.from_ndarray(
            tone.astype(np.int16)[None], format="s16p", layout="mono"
        )
        frame.sample_rate = SR
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            box.mux(packet)
    return out.getvalue()


def test_mp3_is_decoded_as_it_arrives():
    data = _mp3(1.0)
    dec = edith_voice.Mp3Pieces()
    first = dec.feed(data[: len(data) // 2])
    rest = dec.feed(data[len(data) // 2 :]) + dec.feed(b"")
    n = sum(map(len, first)) + sum(map(len, rest))
    assert first and abs(n - SR) < SR * 0.1
    assert 0.2 < max(np.abs(b).max() for b in rest) < 0.4  # the level survives


def test_short_lines_play_from_memory(monkeypatch):
    import importlib.util

    calls = []

    async def edge(text, voice, out, alive):
        calls.append(text)
        out(np.ones(10, np.float32))

    real_find_spec = importlib.util.find_spec
    monkeypatch.delenv("EDITH_FX", raising=False)
    monkeypatch.setattr(
        edith_voice.importlib.util,
        "find_spec",
        lambda name, *a, **k: (
            object() if name == "av" else real_find_spec(name, *a, **k)
        ),
    )
    monkeypatch.setattr(edith_voice, "_edge_stream", edge)
    monkeypatch.setattr("edith.live_voice.tts_client.available", lambda: False)
    monkeypatch.setattr(edith_voice, "_LINES", type(edith_voice._LINES)())
    got = []
    for _ in range(2):
        edith_voice.stream("Yes, sir?", None, got.append)
    assert calls == ["Yes, sir?"] and len(got) == 2
    long = "A much longer answer that is only ever said once, so it is not kept."
    edith_voice.stream(long, None, got.append)
    assert edith_voice.cached(long) is None


# -- slow answers and interruptions ------------------------------------------------------


def _brain(monkeypatch, wait):
    asides = []

    class Mouth:
        gen = 0

        def say(self, t): ...

        def aside(self, t):
            asides.append(t)

    class Resp:
        def __enter__(self):
            time.sleep(wait)
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self): ...

        def iter_text(self):
            yield "Done, sir."

    monkeypatch.setattr(d, "ACK_AFTER_S", 0.1)
    monkeypatch.setattr(d.httpx, "stream", lambda *a, **k: Resp())
    from edith.live_voice.turn import LiveTurn

    d.Brain(Mouth(), LiveTurn()).ask("check my mail")
    time.sleep(0.15)
    return asides


def test_one_moment_only_when_the_answer_is_slow(monkeypatch):
    from edith.live import prefs

    monkeypatch.setattr(prefs, "load", lambda: dict(prefs.DEFAULTS))
    d._tls.cache_clear()  # cold SSL setup must not trigger a premature ack
    assert _brain(monkeypatch, wait=0.0) == []
    assert len(_brain(monkeypatch, wait=0.25)) == 1
    monkeypatch.setattr(prefs, "load", lambda: {**prefs.DEFAULTS, "quick_ack": False})
    assert _brain(monkeypatch, wait=0.25) == []


def _talk_over(monkeypatch, ears, words):
    read = []

    class Talking(Mic):
        def read(self, n):
            read.append(1)
            return np.full((n, 1), 3000, np.int16), False

    ears.app.mouth.player = types.SimpleNamespace(duck=lambda on: None)
    ears.app.brain.interrupt = lambda: None
    ears.app.turn.interrupted = lambda: None
    ears.burst_text = lambda wake, audio: words
    monkeypatch.setattr(ears, "_hear", lambda *a, **k: None)
    stopped = []
    ears.app.mouth.stop = lambda: stopped.append(len(read))
    ears._talked_over(Talking(), None, None, [np.zeros(d.CHUNK, np.int16)], 100.0)
    return stopped


def test_talking_over_her_stops_her_on_the_first_words(monkeypatch, ears):
    assert _talk_over(monkeypatch, ears, "Edith, wait") == [d.EARLY_LOOK - 1]


def test_two_unclear_words_are_judged_at_the_end(monkeypatch, ears):
    assert _talk_over(monkeypatch, ears, "no open") == [21]


# -- the HUD's voice ---------------------------------------------------------------------


@pytest.fixture
def server():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from edith.server.edith_brain import edith_router

    app = FastAPI()
    app.include_router(edith_router)
    return TestClient(app, client=("127.0.0.1", 5000), base_url="http://127.0.0.1")


def test_hud_voice_is_streamed_as_pcm(monkeypatch, server):
    def stream(text, voice, feed, alive=lambda: True):
        feed(np.full(4, 0.5, np.float32))
        feed(np.full(2, -2.0, np.float32))  # too loud: clipped, not wrapped round
        return SR

    monkeypatch.setattr(edith_voice, "stream", stream)
    r = server.post("/v1/edith/speak/stream", json={"text": "Hello"})
    assert r.status_code == 200
    assert np.frombuffer(r.content, "<i2").tolist() == [16383] * 4 + [-32767] * 2


def test_hud_hears_that_the_voice_failed(monkeypatch, server):
    def broken(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(edith_voice, "stream", broken)
    r = server.post("/v1/edith/speak/stream", json={"text": "Hello"})
    assert r.status_code == 503  # the HUD then uses the browser's voice


def test_warming_up_is_not_repeated(monkeypatch, server):
    from edith.server import edith_brain

    calls = []
    monkeypatch.setattr(edith_brain, "warm_brain", lambda **k: calls.append(k))
    monkeypatch.setattr(edith_brain, "_WARMED_AT", -1e9)
    for _ in range(2):
        assert server.post("/v1/edith/warm").status_code == 200
    assert calls == [{"force": True}]
