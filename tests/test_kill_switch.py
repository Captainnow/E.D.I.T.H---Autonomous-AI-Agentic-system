"""The kill switch stops everything at once (HUD button, tray, "stop everything"), and
EDITH wakes the way she should: "Hey Edith" -> "Yes, sir?" and one command without her
name; "Edith, <task>" -> the task, straight away."""

from __future__ import annotations

import sys
import time
import types

import pytest

from edith.server import kill_switch, pilot_mode, task_runner


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setenv("EDITH_HOME", str(tmp_path / "home"))
    monkeypatch.setitem(kill_switch.STATE, "at", 0.0)
    monkeypatch.setitem(kill_switch.STATE, "int", 0.0)
    kill_switch._CORE.reset()
    kill_switch._SEEN["mtime"] = 0.0
    monkeypatch.setattr(
        task_runner, "STATE", {"running": False, "conv": "", "since": 0.0, "stop": ""}
    )
    task_runner._NEXT.clear()
    monkeypatch.setitem(pilot_mode.STATE, "on", False)
    yield
    task_runner._NEXT.clear()


@pytest.mark.parametrize(
    "said",
    [
        "stop everything",
        "Edith, stop everything!",
        "hey edith stop all tasks",
        "kill switch",
        "emergency stop now",
        "cancel everything",
        "cancel all tasks please",
        "abort",
        "stop whatever you're doing",
    ],
)
def test_kill_phrases(said):
    assert kill_switch.is_kill(said)


@pytest.mark.parametrize(
    "said",
    [
        "stop",
        "cancel",
        "stop the music",
        "stop recording",
        "can you stop everything later",
        "edith",
    ],
)
def test_ordinary_words_are_not_the_kill_switch(said):
    assert not kill_switch.is_kill(said)


class _Watcher:  # stands in for pilot_mode._Stop (which watches the keyboard on Windows)
    def __init__(self):
        self.why = ""


def test_fire_stops_the_task_the_queue_the_watchers_and_pilot(monkeypatch):
    task_runner.STATE["running"] = True
    task_runner._NEXT.update(conv="c", messages=[], ts=time.time())
    w = _Watcher()
    pilot_mode._LIVE.add(w)
    pilot_mode.STATE["on"] = True
    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    say = kill_switch.fire("test")
    assert (
        task_runner.stopped() == kill_switch.WHY
    )  # the task's next round never starts
    assert task_runner._NEXT == {}  # nor does the command that was waiting
    assert w.why == kill_switch.WHY  # Esc watchers: Pilot runs, skill replays
    assert pilot_mode.STATE["on"] is False
    assert say == "Stopped the task, Pilot mode."
    assert kill_switch.fired_since(time.time() - 5)


def test_fire_pauses_a_recording_instead_of_losing_it(monkeypatch):
    from edith.neural_learner import session

    paused = []
    monkeypatch.setattr(session, "SESSION", types.SimpleNamespace(paused=False))
    monkeypatch.setattr(session, "pause", lambda on=True: paused.append(on))
    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    assert "recording (paused, not lost)" in kill_switch.fire("test")
    assert paused == [True]


def test_with_nothing_running_it_still_answers(monkeypatch):
    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    assert kill_switch.fire("test") == "Stopped everything."


# -- the routes ------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from edith.server import edith_brain

    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    app = FastAPI()
    app.include_router(edith_brain.edith_router)
    return TestClient(app, base_url="http://127.0.0.1")


def test_hud_button_route_and_events(client):
    task_runner.STATE["running"] = True
    before = client.get("/v1/edith/events", params={"client": "desktop"}).json()
    assert before["task_on"] is True and before["kill_at"] == 0.0
    r = client.post("/v1/edith/kill").json()
    assert r["say"] == "Stopped the task." and r["at"] > 0
    assert (
        client.get("/v1/edith/events", params={"client": "desktop"}).json()["kill_at"]
        == r["at"]
    )


def test_saying_stop_everything_is_not_queued_behind_the_task(client):
    task_runner.STATE["running"] = True
    body = {"messages": [{"role": "user", "content": "Edith, stop everything"}]}
    text = client.post("/v1/edith/reply/stream", json=body).text
    assert "Stopped the task" in text and "still finishing" not in text
    assert task_runner.stopped() == kill_switch.WHY


# -- a skill replay stops between steps and isn't blamed for it --------------------------


def test_skill_replay_stops_on_the_kill_switch(monkeypatch):
    pytest.importorskip("msgpack")
    from edith.neural_learner import eskill, gestures, index, recorder, replay

    dc = types.ModuleType("edith.server.desktop_control")
    monkeypatch.setitem(sys.modules, "edith.server.desktop_control", dc)
    import edith.server as server_pkg

    monkeypatch.setattr(server_pkg, "desktop_control", dc, raising=False)
    tg = {
        "zone": "z",
        "uia": {"name": "Win"},
        "label": "Win",
        "app": "app.exe",
        "before": {"cls": "W"},
    }
    b = gestures.Builder()
    for k in ("ctrl+a", "ctrl+c", "ctrl+v"):
        b.keys(k, 0, tg)
    path, _, _ = eskill.write(
        index.folder(), {"name": "copy all", "app": ""}, b.finish()
    )
    index.add(
        {
            "id": path.stem,
            "name": "copy all",
            "app": "",
            "steps": 3,
            "file": path.name,
            "runs": "",
        }
    )
    monkeypatch.setattr(replay, "wait_ready", lambda want, timeout=4.0: True)
    monkeypatch.setattr(recorder.Targets, "_top", staticmethod(lambda h: h))
    pressed = []

    def press(k):
        pressed.append(k)
        if len(pressed) == 1:
            kill_switch.STATE["at"] = time.time() + 1  # pressed during the first step

    dc.press = press
    out = replay.run("copy all")
    assert pressed == ["ctrl+a"]
    assert "stopped at step 2 of 3" in out and "kill switch" in out
    assert (
        next(e for e in index.load() if e["name"] == "copy all")["runs"] == ""
    )  # not the skill's fault


# -- waking: "Hey Edith" and "Edith, <task>" ---------------------------------------------


def test_hey_edith_wakes_her_and_the_window_starts_after_her_answer(monkeypatch):
    from edith.server import presence
    from tests.test_wake_word_only import Stream, frames, make_ears

    ears, app, asked, said, stt = make_ears(monkeypatch, "Hey Edith.")
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=True)
    assert (
        len(said) == 1 and said[0] in presence._FLAVOR_LINES["wake"] and asked == []
    )  # woken, nothing sent to the brain
    assert (
        app.arm_after_speech is True
    )  # the 8 s are counted once she finishes speaking


@pytest.mark.parametrize(
    ("heard", "task"),
    [
        (
            "Hey Edith, play rage of raga song in inzx app",
            "play rage of raga song in inzx app",
        ),
        ("Edith open notepad", "open notepad"),
        ("Okay Edith, what's the weather?", "what's the weather?"),
    ],
)
def test_edith_with_a_task_does_the_task_at_once(monkeypatch, heard, task):
    from tests.test_wake_word_only import Stream, frames, make_ears

    ears, app, asked, said, stt = make_ears(monkeypatch, heard)
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=True)
    assert asked == [task] and said == []


# -- nothing that began before the press may act again -----------------------------------


def test_a_kill_while_the_model_is_still_thinking_stops_the_reply_before_any_tool(
    monkeypatch,
):
    pytest.importorskip("fastapi")
    from edith.server import edith_brain

    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    monkeypatch.setattr(edith_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(edith_brain, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(edith_brain, "desktop_control_enabled", lambda: False)
    ran: list[str] = []
    monkeypatch.setattr(
        edith_brain,
        "_run_tool_raw",
        lambda conv, name, args, said="": ran.append(name) or "ok",
    )

    def chat_stream(
        _convo, *_a, **_k
    ):  # the press lands mid-answer, before the tool call
        yield "Opening "
        kill_switch.fire("test")
        yield "it now. "
        return {
            "content": "",
            "tool_calls": [
                {"id": "1", "function": {"name": "open_app", "arguments": "{}"}}
            ],
        }

    monkeypatch.setattr(edith_brain, "_chat_stream", chat_stream)
    out = "".join(
        x
        for x in edith_brain.reply_events(
            "k", [{"role": "user", "content": "open calc"}]
        )
        if isinstance(x, str)
    )
    assert ran == [] and kill_switch.WHY in out
    assert task_runner.running() is False  # the task never even started


def test_tools_refuse_after_a_kill_but_the_next_command_works(monkeypatch):
    from edith.server import edith_brain

    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    monkeypatch.setattr(
        edith_brain, "_run_tool_raw", lambda conv, name, args, said="": "done"
    )
    kill_switch.begin("c")
    time.sleep(0.01)
    kill_switch.fire("test")
    assert edith_brain._run_tool("c", "open_app", {}) == f"Not done: {kill_switch.WHY}"
    time.sleep(0.01)
    kill_switch.begin("c")  # the user's next command: a new reply
    assert edith_brain._run_tool("c", "open_app", {}) == "done"


def test_waiting_confirmations_and_whatsapp_drafts_are_disarmed(monkeypatch):
    from edith.server import edith_brain, whatsapp

    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    edith_brain._DRAFTS["c"] = {"action": "close", "ts": time.time()}
    whatsapp.DRAFT.update(to="Mohit", chat="Mohit", text="hi", at=time.time())
    say = kill_switch.fire("test")
    assert edith_brain._DRAFTS == {} and whatsapp.DRAFT == {}
    assert (
        "the action waiting for your yes" in say and "WhatsApp draft (not sent)" in say
    )
    assert whatsapp.handle("send it") is None  # nothing left to send


def test_the_signal_file_works_without_the_web_routes(monkeypatch):
    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    kill_switch._SEEN["mtime"] = 0.0
    p = kill_switch.signal_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")  # the desktop app, when the server's routes don't answer
    task_runner.STATE["running"] = True
    assert (
        kill_switch.check_signal() is True and task_runner.stopped() == kill_switch.WHY
    )
    assert kill_switch.check_signal() is False  # one press, one kill
    import os

    os.utime(p, (time.time() + 1, time.time() + 1))
    kill_switch.STATE["at"] = 0.0
    assert kill_switch.check_signal() is True  # another press


def test_an_old_signal_file_is_not_a_press():
    import os

    p = kill_switch.signal_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")
    old = time.time() - 120
    os.utime(p, (old, old))
    kill_switch._SEEN["mtime"] = 0.0
    assert kill_switch.check_signal() is False and kill_switch.STATE["at"] == 0.0


def test_fire_never_raises_even_when_parts_fail(monkeypatch):
    monkeypatch.setattr(
        "edith.server.self_dev.stop",
        lambda: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    monkeypatch.setattr(
        pilot_mode, "stop_all", lambda why: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    task_runner.STATE["running"] = True
    assert "the task" in kill_switch.fire("test")  # the rest still stopped


def test_replay_waits_end_at_once_on_a_kill(monkeypatch):
    from edith.neural_learner import replay

    monkeypatch.setattr(
        replay,
        "locate",
        lambda *a, **k: (_ for _ in ()).throw(replay.StepFailed("not yet")),
    )
    calls = {"n": 0}

    def sleep(_s):
        calls["n"] += 1
        kill_switch.STATE["at"] = time.time() + 1  # pressed while waiting for results

    monkeypatch.setattr(replay.time, "sleep", sleep)
    with pytest.raises(replay._UserStop):
        replay.locate_wait({"uia": {}}, timeout=30)
    assert calls["n"] == 1  # not 30 seconds of retries


def test_whatsapp_stops_before_enter_after_a_kill():
    from edith.server import whatsapp

    t = time.time()
    kill_switch.STATE["at"] = t + 1
    with pytest.raises(whatsapp.Problem, match="kill switch"):
        whatsapp._halt_if_killed(t)


def test_desktop_handles_a_spoken_kill_itself(monkeypatch):
    from tests.test_wake_word_only import Stream, frames, make_ears

    ears, app, asked, said, stt = make_ears(monkeypatch, "Edith, stop everything")
    killed = []
    app._kill = lambda *a: killed.append(True)
    ears._hear(Stream(), stt, frames(), 300.0, wake_word=True)
    assert (
        killed == [True] and asked == []
    )  # not sent to the brain (or queued behind a task)


def test_events_say_when_edith_waits_for_a_yes_or_send(client):
    from edith.server import edith_brain, whatsapp

    feed = lambda: client.get("/v1/edith/events", params={"client": "desktop"}).json()  # noqa: E731
    assert feed()["confirm_wait"] is False
    whatsapp.DRAFT.update(to="Mohit", chat="Mohit", text="hi", at=time.time())
    assert feed()["confirm_wait"] is True  # the HUD plays its "waiting for you" cue
    whatsapp.DRAFT.clear()
    edith_brain._DRAFTS["c"] = {"action": "close", "ts": time.time()}
    assert feed()["confirm_wait"] is True
    edith_brain._DRAFTS.clear()
    assert feed()["confirm_wait"] is False


def test_rust_abort_hooks_and_wait_for_change(monkeypatch):
    import threading

    monkeypatch.setattr("edith.server.self_dev.stop", lambda: "Nothing is running.")
    aborted = []
    h = kill_switch.register_abort("c", lambda: aborted.append(1))
    try:
        seq = kill_switch.epoch()
        t = threading.Thread(
            target=lambda: (time.sleep(0.02), kill_switch.fire("test")), daemon=True
        )
        t.start()
        res = kill_switch.wait_for_change(seq, timeout_ms=3000)
        t.join(timeout=2)
        assert res["changed"] is True
        assert res["kind"] == "kill"
        assert res["seq"] > seq
        assert aborted == [1]
    finally:
        kill_switch.unregister_abort(h)


def test_control_wait_endpoint_reports_rust_state(client):
    seq = kill_switch.epoch()
    kill_switch.interrupt("hud")
    d = client.get(
        "/v1/edith/control/wait", params={"seq": seq, "timeout_ms": 500}
    ).json()
    assert d["changed"] is True
    assert d["kind"] == "interrupt"
    assert d["seq"] > seq
    assert "rust" in d
