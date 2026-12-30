"""Voice commands run only when addressed to EDITH ("Edith, ..." / "Hey Edith, ...")."""

from __future__ import annotations

import time
import types

import numpy as np

from edith import edith_desktop as d
from edith.live_voice.turn import State


class Stream:
    """A quiet microphone: like the real one, each read blocks for its 20 ms block."""

    def read(self, n):
        time.sleep(n / d.SR)
        return np.zeros((n, 1), np.int16), False


class STT:
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio, **kw):
        return [types.SimpleNamespace(text=self.text)], None


def make_ears(monkeypatch, text):
    asked, said = [], []
    mouth = types.SimpleNamespace(
        stop=lambda: None, say=said.append, echo=lambda t: False, last_spoke=0.0
    )
    app = types.SimpleNamespace(
        s={"follow_up_s": 15},
        mouth=mouth,
        conversing=False,
        armed_until=0.0,
        brain=types.SimpleNamespace(ask=asked.append),
        set_state=lambda st: None,
        turn=types.SimpleNamespace(
            standby=lambda: None,
            woke=lambda: None,
            interrupted=lambda: None,
            state=State.STANDBY,  # asleep until her name is heard
        ),
    )
    ears = d.Ears.__new__(d.Ears)
    ears.app = app
    ears.wake = STT("")  # the quick end-of-turn look
    monkeypatch.setattr(d.voice_id, "is_owner", lambda audio, follow_up=False: True)
    app.captions = []  # what the HUD would show; nothing is posted from a test
    monkeypatch.setattr(d, "report_caption", lambda *a: app.captions.append(a))
    monkeypatch.setattr(
        d.threading,
        "Thread",
        lambda target, args, daemon: types.SimpleNamespace(start=lambda: target(*args)),
    )
    return ears, app, asked, said, STT(text)


def frames():
    return [np.full(d.CHUNK, 3000, np.int16)]


def test_words_without_her_name_are_ignored(monkeypatch):
    ears, app, asked, _, stt = make_ears(monkeypatch, "I'm trying to get away.")
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=False)
    assert asked == []
    assert app.captions == []  # and never shown on screen


def test_edith_then_command_runs(monkeypatch):
    ears, app, asked, _, stt = make_ears(monkeypatch, "Hey Edith, open Chrome.")
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=False)
    assert asked == ["open Chrome."]


def test_wake_word_heard_in_the_burst_runs(monkeypatch):
    ears, app, asked, _, stt = make_ears(monkeypatch, "Edith what's the time")
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=True)
    assert asked == ["what's the time"]


def test_bare_edith_arms_exactly_one_command(monkeypatch):
    from edith.server import presence

    ears, app, asked, said, stt = make_ears(monkeypatch, "Edith.")
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=True)
    assert (
        len(said) == 1
        and said[0] in presence._FLAVOR_LINES["wake"]
        and app.armed_until > time.time()
    )
    ears2, _, _, _, stt2 = make_ears(monkeypatch, "open notepad")
    ears2.app, ears2.wake = app, STT("")
    ears2._hear(Stream(), stt2, frames(), 300.0, wake_word=False, armed=True)
    assert asked == [
        "open notepad"
    ]  # the one command after "Edith" runs without her name
    assert app.armed_until == 0.0  # used up


def test_voice_over_edith_only_ducks_her_unless_named(monkeypatch):
    ducks = []
    ears, app, asked, _, stt = make_ears(monkeypatch, "")
    stopped = []
    app.mouth.player = types.SimpleNamespace(duck=ducks.append)
    app.mouth.stop = lambda: stopped.append(1)
    ears.burst_text = lambda wake, audio: "Welcome to Chrome, see you in the next one"
    ears._talked_over(Stream(), None, stt, frames(), 300.0)
    assert ducks == [True, False] and stopped == []  # a video: she keeps talking

    ears.burst_text = lambda wake, audio: "Edith, stop"
    app.brain.interrupt = lambda: None
    app.turn.interrupted = lambda: None
    called = []
    monkeypatch.setattr(ears, "_hear", lambda *a, **k: called.append(k))
    ears._talked_over(Stream(), None, stt, frames(), 300.0)
    assert stopped == [1] and called == [{"wake_word": True, "armed": False}]


def _awake_ears(monkeypatch, voice_interrupt: bool):
    from edith.live import prefs

    monkeypatch.setattr(
        prefs, "load", lambda: {"voice_interrupt": voice_interrupt, "awake_min": 10}
    )
    ears, app, asked, _, stt = make_ears(monkeypatch, "")
    stopped, called = [], []
    app.turn.state = State.LISTENING  # awake: woken once, mid-conversation
    app.mouth.player = types.SimpleNamespace(duck=lambda on: None)
    app.mouth.stop = lambda: stopped.append(1)
    app.brain.interrupt = lambda: None
    monkeypatch.setattr(ears, "_hear", lambda *a, **k: called.append(k))
    return ears, app, stt, stopped, called


def test_awake_your_voice_interrupts_her_without_her_name(monkeypatch):
    ears, app, stt, stopped, called = _awake_ears(monkeypatch, voice_interrupt=True)
    ears.burst_text = lambda wake, audio: "no, open YouTube instead"
    ears._talked_over(Stream(), None, stt, frames(), 300.0)
    assert stopped == [1] and called == [{"wake_word": False, "armed": True}]


def test_awake_her_own_echo_never_interrupts_her(monkeypatch):
    ears, app, stt, stopped, called = _awake_ears(monkeypatch, voice_interrupt=True)
    app.mouth.echo = lambda t: True  # what the mic heard is what she is saying
    ears.burst_text = lambda wake, audio: "the weather in Chennai is sunny"
    ears._talked_over(Stream(), None, stt, frames(), 300.0)
    assert stopped == [] and called == []


def test_tap_only_mode_ignores_voices_but_not_her_name(monkeypatch):
    ears, app, stt, stopped, called = _awake_ears(monkeypatch, voice_interrupt=False)
    ears.burst_text = lambda wake, audio: "no, open YouTube instead"
    ears._talked_over(Stream(), None, stt, frames(), 300.0)
    assert stopped == []  # only a tap (or "Edith, ...") stops her now
    ears.burst_text = lambda wake, audio: "Edith, stop"
    ears._talked_over(Stream(), None, stt, frames(), 300.0)
    assert stopped == [1]


def test_awake_commands_need_no_name_and_sleep_ends_it(monkeypatch):
    ears, app, asked, said, stt = make_ears(monkeypatch, "open notepad")
    woke = []
    app.turn.woke = lambda: woke.append(1)
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=False, armed=True)
    assert asked == ["open notepad"] and woke == [1]  # the conversation stays awake

    ears2, app2, asked2, said2, stt2 = make_ears(
        monkeypatch, "That's all, thanks Edith."
    )
    slept = []
    app2.turn.standby = lambda: slept.append(1)
    ears2._hear(Stream(), stt2, frames(), 300.0, wake_word=False, armed=True)
    assert asked2 == [] and slept == [1] and "Going quiet" in said2[-1]


def test_player_duck_lowers_and_restores_the_voice():
    from edith.live_voice.player import Player

    p = Player(stream_factory=lambda *a: None)
    p.duck(True)
    assert p.gain == 0.2
    p.duck(False)
    assert p.gain == 1.0
