"""EDITH live: one wake word, interrupts, latency, lazy models, perception, memory, settle."""

from __future__ import annotations

import time
from collections import namedtuple

import pytest

from edith.live import conversation, latency, prefs
from edith.live.memory import Memory
from edith.live.models import Lazy
from edith.live.perception import El, View, prune

# -- prefs -------------------------------------------------------------------------------


def test_prefs_defaults_save_and_clamp(tmp_path, monkeypatch):
    monkeypatch.setattr(prefs, "path", lambda: tmp_path / "live.json")
    assert prefs.load() == {
        "voice_interrupt": True,
        "quick_ack": True,
        "listening_sounds": False,
        "awake_min": 10,
    }
    assert prefs.save({"voice_interrupt": False, "awake_min": 500, "junk": 1}) == {
        "voice_interrupt": False,
        "quick_ack": True,
        "listening_sounds": False,
        "awake_min": 120,
    }
    assert prefs.load()["voice_interrupt"] is False
    assert (
        prefs.save({"awake_min": "abc"})["awake_min"] == 120
    )  # bad input keeps the value
    assert prefs.awake_s() == 7200.0
    (tmp_path / "live.json").write_text("{not json", encoding="utf-8")
    time.sleep(0.01)
    import os

    os.utime(tmp_path / "live.json", None)
    assert prefs.load()["awake_min"] == 10  # a broken file falls back to the defaults


# -- conversation ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "go to sleep",
        "Edith, go to sleep.",
        "that's all",
        "Thanks, that's all for now",
        "bye edith",
        "good night",
        "you can rest now",
        "stop listening",
        "okay that will be all sir",
        "That's all, thanks Edith.",
        "go to sleep now, bye",
    ],
)
def test_sleep_phrases(said):
    assert conversation.is_sleep(said)


@pytest.mark.parametrize(
    "said",
    [
        "go to sleep mode settings in windows",
        "open the sleep settings",
        "play that's all folks",
        "what time is it",
        "stop the music in spotify",
    ],
)
def test_not_sleep(said):
    assert not conversation.is_sleep(said)


@pytest.mark.parametrize(
    "said",
    [
        "stop",
        "Edith, stop",
        "wait",
        "hold on",
        "never mind",
        "cancel that",
        "quiet please",
    ],
)
def test_stop_words(said):
    assert conversation.is_stop(said)


def test_who_may_interrupt():
    i = conversation.interrupts
    assert i(
        named=True, awake=False, voice_interrupt=False, words=""
    )  # her name: always
    assert i(
        named=False, awake=True, voice_interrupt=True, words="no open youtube instead"
    )
    assert i(named=False, awake=True, voice_interrupt=True, words="stop")
    assert not i(
        named=False, awake=True, voice_interrupt=True, words="mm"
    )  # a sound, not words
    assert not i(
        named=False, awake=True, voice_interrupt=False, words="open youtube"
    )  # tap only
    assert not i(
        named=False, awake=False, voice_interrupt=True, words="open youtube"
    )  # asleep


# -- latency -----------------------------------------------------------------------------


def test_turn_latency_breakdown():
    latency.TURNS.clear()
    latency.mark("speech_end", 9.5)  # your last word
    latency.mark("commit", 10.0)  # the turn is judged over
    latency.mark("heard", 10.3)
    latency.mark("first_token", 11.0)
    latency.mark("first_audio", 11.25)
    latency.mark("first_audio", 12.0)  # later sentences don't count
    assert latency.TURNS[-1] == {
        "reply_ms": 1750,
        "pause_ms": 500,
        "hear_ms": 300,
        "think_ms": 700,
        "voice_ms": 250,
    }
    latency.mark("barge_in", 20.0)
    latency.mark("silent", 20.04)
    s = latency.summary()
    assert s["reply_ms"] == 1750 and s["barge_ms"] == 40 and s["turns"] == 1


def test_tool_latency():
    latency.TOOLS.clear()
    latency.tool("ui_act:click", 420.0, 300.0, True)
    assert latency.summary()["tool_ms"] == 420


# -- lazy models ---------------------------------------------------------------------------


def test_lazy_loads_once_and_unloads_when_idle():
    now = [0.0]
    made = []
    m = Lazy(lambda: made.append(1) or object(), idle_s=60, clock=lambda: now[0])
    assert not m.loaded
    a = m.get()
    assert m.get() is a and made == [1]
    now[0] = 30
    assert not m.sweep()  # still in use
    now[0] = 95
    assert m.sweep() and not m.loaded
    m.get()
    assert m.loads == 2


# -- perception ----------------------------------------------------------------------------

Raw = namedtuple("Raw", "name type x y password w h")
WIN = (100, 100, 1100, 800)


def raw_page():
    return [
        Raw("Search", "Edit", 600, 130, False, 400, 30),
        Raw("Believer", "ListItem", 600, 300, False, 600, 40),
        Raw("Thunder", "ListItem", 600, 350, False, 600, 40),
        Raw("Play", "Button", 600, 760, False, 40, 40),
        Raw("Next", "Button", 650, 760, False, 40, 40),
        Raw("", "Button", 700, 760, False, 40, 40),  # unnamed icon: can't be said
        Raw("Off screen", "Button", 1500, 300, False, 40, 40),
        Raw("Now playing", "Text", 300, 760, False, 100, 20),
    ]


def test_prune_reading_order_refs_and_grid():
    els = prune(raw_page(), WIN)
    assert [(e.ref, e.name) for e in els] == [
        ("e1", "Search"),
        ("e2", "Believer"),
        ("e3", "Thunder"),
        ("e4", "Play"),
        ("e5", "Next"),
    ]
    assert els[0].idx == 1 and els[4].idx == 5  # desktop_click ids line up
    assert els[3].box == (480, 914, 520, 971)  # its box on the 0..1000 window grid


def test_view_fingerprint_and_privacy():
    a = View(1, "inzx.exe", "Inzx", prune(raw_page(), WIN))
    b = View(1, "inzx.exe", "Inzx", prune(raw_page()[:3], WIN))
    assert a.fingerprint != b.fingerprint
    assert (
        a.fingerprint == View(1, "inzx.exe", "Inzx", prune(raw_page(), WIN)).fingerprint
    )
    assert not a.private
    pw = View(
        1,
        "x",
        "Sign in",
        prune([Raw("Password", "Edit", 500, 300, True, 200, 30)], WIN),
    )
    assert pw.private
    assert View(2, "notepad.exe", ".env - Notepad", []).private


# -- memory --------------------------------------------------------------------------------


@pytest.fixture
def mem():
    m = Memory()
    m.saw(View(1, "inzx.exe", "Inzx", prune(raw_page(), WIN)))
    return m


@pytest.mark.parametrize(
    "spec,name",
    [
        ("e2", "Believer"),
        ("4", "Play"),
        ("#5", "Next"),
        ("the second one", "Believer"),
        ("second result", "Thunder"),
        ("first item", "Believer"),
        ("last button", "Next"),
        ("the play button", "Play"),
        ("next", "Next"),
        ("search box", "Search"),
        ("believ", "Believer"),
        ("thunder song", None),
    ],
)
def test_resolve(mem, spec, name):
    got = mem.resolve(spec)
    assert (got.name if got else None) == name


def test_that_means_the_last_thing_acted_on(mem):
    assert mem.resolve("that") is None  # nothing acted on yet
    mem.did(mem.resolve("e3"), "click", "Clicked")
    # a new look renumbers the refs; "that" still finds the same control
    page = raw_page()
    page.insert(0, Raw("Home", "Button", 150, 130, False, 40, 40))
    mem.saw(View(1, "inzx.exe", "Inzx", prune(page, WIN)))
    assert mem.resolve("click that").name == "Thunder"
    assert mem.resolve("it").ref == "e4"


# -- settle (closed loop) -----------------------------------------------------------------


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def view(names, hwnd=1, title="Inzx"):
    return View(
        hwnd,
        "inzx.exe",
        title,
        [El(f"e{i}", "Button", n, (0, 0, 10, 10), i) for i, n in enumerate(names, 1)],
    )


def test_settle_returns_once_the_change_is_stable():
    from edith.live.executor import settle

    c = Clock()
    seq = iter([view(["a"]), view(["a", "b"]), view(["a", "b"]), view(["a", "b"])])
    after, changed, ms = settle(
        view(["a"]), None, lambda: next(seq), lambda h: None, clock=c.now, sleep=c.sleep
    )
    assert changed and [e.name for e in after.els] == ["a", "b"]
    assert ms < 600


def test_settle_gives_up_quickly_when_nothing_changes():
    from edith.live import executor

    c = Clock()
    after, changed, ms = executor.settle(
        view(["a"]), 5, lambda: view(["a"]), lambda h: 5, clock=c.now, sleep=c.sleep
    )
    assert not changed
    assert executor.STILL_S * 1000 <= ms < executor.SETTLE_S * 1000


def test_settle_sees_a_picture_change_and_a_new_window():
    from edith.live.executor import settle

    c = Clock()
    pics = iter([0, 0xFFFF, 0xFFFF, 0xFFFF])
    _, changed, _ = settle(
        view(["a"]),
        0,
        lambda: view(["a"]),
        lambda h: next(pics),
        clock=c.now,
        sleep=c.sleep,
    )
    assert changed  # same controls, different picture (a song started playing)
    c2 = Clock()
    _, changed, _ = settle(
        view(["a"]),
        None,
        lambda: view(["a"], hwnd=2, title="Dialog"),
        lambda h: None,
        clock=c2.now,
        sleep=c2.sleep,
    )
    assert changed


def test_settle_never_waits_past_the_limit():
    from edith.live import executor

    c = Clock()
    n = [0]

    def moving():
        n[0] += 1
        return view([f"x{n[0]}"])  # keeps changing (an animation)

    _, changed, ms = executor.settle(
        view(["a"]), None, moving, lambda h: None, clock=c.now, sleep=c.sleep
    )
    assert changed and ms <= executor.SETTLE_S * 1000 + 150


# -- interrupt -----------------------------------------------------------------------------


def test_interrupt_stops_the_task_but_not_pilot_or_drafts(monkeypatch):
    from edith.server import edith_brain, kill_switch, pilot_mode, task_runner

    calls = []
    monkeypatch.setattr(task_runner, "running", lambda: True)
    monkeypatch.setattr(task_runner, "stop", lambda why: calls.append(("task", why)))
    monkeypatch.setattr(pilot_mode, "stop_all", lambda why: calls.append(("runs", why)))
    monkeypatch.setattr(
        pilot_mode, "set_on", lambda on: calls.append(("pilot_off", on))
    )
    edith_brain._DRAFTS["c"] = {"say": "Say yes to close Brave"}
    began = time.time() - 1
    try:
        say = kill_switch.interrupt("test")
        assert say == "Stopped the task."
        assert ("task", kill_switch.INT_WHY) in calls and (
            "runs",
            kill_switch.INT_WHY,
        ) in calls
        assert not any(c[0] == "pilot_off" for c in calls)
        assert "c" in edith_brain._DRAFTS  # an answer waiting for your yes survives
        assert kill_switch.fired_since(began)  # what began before must not act
        assert kill_switch.WHY == kill_switch.INT_WHY
    finally:
        edith_brain._DRAFTS.pop("c", None)
        kill_switch.STATE["int"] = 0.0
        kill_switch.WHY = kill_switch.KILL_WHY


def test_live_tools_are_registered():
    from edith.live import executor

    assert executor.NAMES == {"ui_look", "ui_act"}
    act = next(t for t in executor.TOOLS if t["function"]["name"] == "ui_act")
    assert act["function"]["parameters"]["properties"]["action"]["enum"] == [
        "click",
        "type",
        "keys",
        "scroll",
    ]
