"""EDITH's live voice: endpointing, standby, turn states, barge-in and the player."""

from __future__ import annotations

import threading
import time

import numpy as np

from edith.live_voice import endpointing, text, turn, vad
from edith.live_voice.player import Player
from edith.live_voice.standby import StandbyGate


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


# -- endpointing ----------------------------------------------------------------------


def test_crisp_command_commits_after_450ms():
    assert endpointing.decide("open chrome", 300) == "wait"
    assert endpointing.decide("open chrome", 450) == "commit"


def test_mid_thought_pause_holds_until_1350ms():
    for said in ("open chrome and", "um", "remind me to call, ", "search for the..."):
        assert endpointing.decide(said, 900) == "wait", said
        assert endpointing.decide(said, 1350) == "commit", said


def test_empty_partial_waits_for_the_long_hold():
    assert endpointing.decide("", 800) == "wait"
    assert endpointing.decide("", 1400) == "commit"


# -- text -------------------------------------------------------------------------------


def test_markdown_is_never_spoken():
    md = "## Plan\n- **Open** `chrome`\n1. read [the docs](http://x.y)\n```py\nprint(1)\n```"
    assert text.strip_markdown(md) == "Plan Open chrome read the docs"


def test_sentence_stream_speaks_the_first_clause_early_then_sentences():
    st = text.SentenceStream()
    out = []
    for d in [
        "Certainly, Karthikeyan, opening ",
        "Chrome for you now. It is ",
        "ready. Done",
    ]:
        out += st.feed(d)
    assert out[0] == "Certainly, Karthikeyan, opening Chrome for you now."
    assert out[1:] == ["It is ready."]
    assert st.flush() == "Done"


# -- standby gate -----------------------------------------------------------------------


def test_standby_counts_only_genuine_silence():
    c = Clock()
    g = StandbyGate(15.0, clock=c)
    g.arm()
    c.t += 10
    assert not g.tick(
        user_speaking=False, edith_speaking=True, executing=False
    )  # EDITH talking resets
    c.t += 14
    assert not g.tick(
        user_speaking=False, edith_speaking=False, executing=True
    )  # a task resets
    c.t += 14.9
    assert not g.tick(user_speaking=False, edith_speaking=False, executing=False)
    c.t += 0.2
    assert g.tick(
        user_speaking=False, edith_speaking=False, executing=False
    )  # 15 s of quiet
    assert not g.tick(
        user_speaking=False, edith_speaking=False, executing=False
    )  # fires once


# -- turn states ------------------------------------------------------------------------


def test_turn_cycle_and_standby_after_15s():
    c = Clock()
    t = turn.LiveTurn(15.0, clock=c)
    assert t.state is turn.State.STANDBY
    assert t.woke() is turn.State.LISTENING
    assert t.committed() is turn.State.PROCESSING_OR_EXECUTING
    c.t += 60  # a long task never times out the conversation
    assert t.tick(user_speaking=False, edith_speaking=False) is None
    assert t.speaking() is turn.State.SPEAKING
    assert t.done() is turn.State.LISTENING
    c.t += 15.1
    assert t.tick(user_speaking=False, edith_speaking=False) is turn.State.STANDBY
    assert t.interrupted() is turn.State.LISTENING and t.interruptions == 1
    assert t.standby() is turn.State.STANDBY


# -- barge-in detection -----------------------------------------------------------------


def test_onset_needs_120ms_of_continuous_speech():
    o = vad.Onset()
    assert [o.feed(True) for _ in range(5)] == [False] * 5
    assert o.feed(True)  # 6 x 20 ms
    o.feed(False)
    assert not o.feed(True)


def test_echo_gate_ignores_edith_and_hears_the_user():
    g = vad.EchoGate()
    for _ in range(200):  # EDITH speaking alone: mic hears ~0.3 x her level
        g.learn(300.0, 1000.0)
    assert not g.is_user(320.0, 1000.0, noise=50.0)  # just her echo
    assert g.is_user(2500.0, 1000.0, noise=50.0)  # someone talking over her


def test_frames_are_20ms():
    assert [len(f) for f in vad.frames(np.zeros(1280, np.int16))] == [320] * 4


# -- player: one voice, hard flush ------------------------------------------------------


class FakeStream:
    """Calls the callback every 20 ms like PortAudio; abort() stops it at once."""

    def __init__(self, sr, callback, finished):
        self.sr, self.cb, self.finished = sr, callback, finished
        self.aborted_at = None
        self._halt = threading.Event()

    def start(self):
        def run():
            n = int(self.sr * 0.02)
            out = np.zeros((n, 1), np.float32)
            while not self._halt.is_set():
                try:
                    self.cb(out, n, None, None)
                except Exception:
                    break
                time.sleep(0.02)
            self.finished()

        threading.Thread(target=run, daemon=True).start()

    def abort(self):
        if self.aborted_at is None:
            self.aborted_at = time.perf_counter()
        self._halt.set()

    def close(self):
        self._halt.set()


def test_player_plays_to_the_end():
    p = Player(stream_factory=FakeStream, lock=threading.Lock())
    assert p.play(np.zeros(1600, np.float32), 16000) is True  # 0.1 s
    assert not p.playing


def test_barge_in_flushes_audio_within_50ms():
    streams = []

    def factory(*a):
        streams.append(FakeStream(*a))
        return streams[-1]

    p = Player(stream_factory=factory, lock=threading.Lock())
    result = {}
    th = threading.Thread(
        target=lambda: result.update(
            ok=p.play(np.ones(16000 * 5, np.float32) * 0.1, 16000)
        )
    )
    th.start()
    time.sleep(0.2)
    assert p.playing and p.level > 0
    t0 = time.perf_counter()
    p.stop()
    th.join(1)
    assert result["ok"] is False and not p.playing
    assert streams[0].aborted_at - t0 < 0.05


def test_single_audio_mutex_never_overlaps():
    lock = threading.Lock()
    active, peak = [0], [0]

    class Counting(FakeStream):
        def start(self):
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            super().start()

        def close(self):
            active[0] -= 1
            super().close()

    a, b = Player(Counting, lock), Player(Counting, lock)
    ts = [
        threading.Thread(target=p.play, args=(np.zeros(3200, np.float32), 16000))
        for p in (a, b)
    ]
    [t.start() for t in ts]
    [t.join(2) for t in ts]
    assert peak[0] == 1


def test_stale_answer_is_not_played():
    p = Player(stream_factory=FakeStream, lock=threading.Lock())
    assert p.play(np.zeros(16000, np.float32), 16000, alive=lambda: False) is False


# -- cloned voice -----------------------------------------------------------------------


def test_clone_voice_needs_a_reference_file(tmp_path, monkeypatch):
    from edith.live_voice import tts_client

    monkeypatch.setenv("EDITH_VOICE_REF", str(tmp_path / "missing.wav"))
    assert tts_client.available() is False


def test_voice_server_imports_without_edith_or_torch():
    import ast
    import inspect

    from edith.live_voice import voice_server

    tree = ast.parse(inspect.getsource(voice_server))
    top = {
        (n.names[0].name if isinstance(n, ast.Import) else n.module).split(".")[0]
        for n in tree.body
        if isinstance(n, (ast.Import, ast.ImportFrom))
    }
    assert top <= {
        "__future__",
        "argparse",
        "gc",
        "io",
        "json",
        "logging",
        "threading",
        "time",
        "http",
    }
    assert voice_server.IDLE_UNLOAD_S == 180.0


def test_voice_text_is_clean_and_edge_fallback_is_jenny(monkeypatch):
    from edith import edith_voice

    assert edith_voice.VOICE == "en-US-JennyNeural" and edith_voice.RATE == "+4%"
    seen = {}
    monkeypatch.setattr(
        edith_voice,
        "_edge",
        lambda t, v=None: seen.setdefault("t", t) and (np.zeros(1), 24000),
    )
    monkeypatch.setattr("edith.live_voice.tts_client.available", lambda: False)
    edith_voice.synth("**Hello** `there`")
    assert seen["t"] == "Hello there"


# -- brain: streamed answer, interruption note ---------------------------------------


class _FakeResp:
    def __init__(self, parts):
        self.parts = parts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_text(self):
        yield from self.parts


class _Mouth:
    def __init__(self):
        self.gen = 0
        self.spoken = []

    def say(self, t):
        self.spoken.append(t)


def test_brain_streams_pieces_and_notes_interruptions(monkeypatch):
    from edith import edith_desktop as d

    monkeypatch.setattr(
        d.httpx,
        "stream",
        lambda *a, **k: _FakeResp(["Right away, sir, opening ", "Chrome now. Done."]),
    )
    monkeypatch.setattr(d, "_persona", lambda t: t)
    t = turn.LiveTurn()
    b = d.Brain(_Mouth(), t)
    b.ask("open chrome")
    assert b.mouth.spoken == ["Right away, sir, opening Chrome now.", "Done."]
    assert t.state is turn.State.LISTENING and not b.busy

    def interrupted_stream(*a, **k):
        b.interrupt()
        return _FakeResp(["The weather today is "])

    monkeypatch.setattr(d.httpx, "stream", interrupted_stream)
    monkeypatch.setenv("EDITH_CREATOR", "Karthikeyan")
    b.ask("weather")
    assert b.history[-1]["content"].endswith("[interrupted by Karthikeyan]")
