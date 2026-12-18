"""Tasks run to the end (only Esc twice stops them); the latest command waits for a
running task and runs after it; plain talk stops as soon as the user speaks over it;
"close it" closes the focused tab or window and EDITH lets go."""

from __future__ import annotations

import time
import types

import pytest

from edith.server import assistant_tools
from edith.server import edith_brain as b
from edith.server import task_runner as tr


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    tr.STATE.update(running=False, conv="", since=0.0, stop="")
    tr._NEXT.clear()
    assistant_tools._EVENTS.clear()
    monkeypatch.setattr(tr.sys, "platform", "linux")  # no real Esc watcher in tests
    yield
    tr.STATE.update(running=False, conv="", since=0.0, stop="")


def _wait(cond, s=3.0):
    end = time.time() + s
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


def test_a_task_keeps_going_when_the_app_stops_listening(monkeypatch):
    monkeypatch.setattr(b, "GONE_AFTER_S", 0.1)
    done = []

    def task(conv, messages):
        tr.start(conv)
        try:
            for i in range(5):
                time.sleep(0.05)
                done.append(i)
                yield f"step {i}. "
        finally:
            tr.finish()

    monkeypatch.setattr(b, "reply_events", task)
    reader = b._detached("c", [])
    assert next(reader) == "step 0. "
    reader.close()  # the user spoke over EDITH: the app dropped this answer
    assert _wait(lambda: len(done) == 5), "the task finished anyway"
    assert _wait(lambda: any("step 4" in e["text"] for e in assistant_tools._EVENTS)), (
        "its answer is spoken later"
    )


def test_plain_talk_stops_when_the_user_speaks_over_it(monkeypatch):
    monkeypatch.setattr(b, "GONE_AFTER_S", 0.1)
    made = []

    def talk(conv, messages):
        for i in range(50):
            time.sleep(0.03)
            made.append(i)
            yield f"word {i} "

    monkeypatch.setattr(b, "reply_events", talk)
    reader = b._detached("c", [])
    next(reader)
    reader.close()

    def settled():
        n = len(made)
        time.sleep(0.25)
        return len(made) == n

    assert _wait(settled, 5), "stopped generating"
    assert len(made) < 50
    assert not assistant_tools._EVENTS


def test_only_the_latest_waiting_command_runs_after_the_task(monkeypatch):
    ran = []
    monkeypatch.setattr(
        b,
        "reply_events",
        lambda conv, m: (
            iter([f"did {m[-1]['content']}"])
            if not ran.append(m[-1]["content"])
            else iter([])
        ),
    )
    tr.start("a")
    assert "right after" in tr.queue("a", [{"role": "user", "content": "open notepad"}])
    tr.queue("a", [{"role": "user", "content": "play music"}])  # newer: replaces it
    tr.finish()
    assert _wait(lambda: ran == ["play music"])
    assert _wait(
        lambda: any(e["text"] == "did play music" for e in assistant_tools._EVENTS)
    )


def test_esc_twice_stops_a_task_between_steps(monkeypatch):
    monkeypatch.setattr(b, "desktop_control_enabled", lambda: False)
    monkeypatch.setattr(b, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(b, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: [])
    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda t: False)
    tools = []

    def run_tool(conv, name, args, said=""):
        tools.append(name)
        tr.STATE["stop"] = "You pressed Esc twice, so I stopped."  # the user, mid-task
        return "ok; the page changed"

    def stream(convo, *a, **k):
        if False:
            yield ""
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "1",
                    "type": "function",
                    "function": {"name": "system_status", "arguments": "{}"},
                },
                {
                    "id": "2",
                    "type": "function",
                    "function": {"name": "system_status", "arguments": "{}"},
                },
            ],
        }

    monkeypatch.setattr(b, "_run_tool", run_tool)
    monkeypatch.setattr(b, "_chat_stream", stream)
    out = "".join(
        x
        for x in b.reply_events(
            "t", [{"role": "user", "content": "check the system twice"}]
        )
        if isinstance(x, str)
    )
    assert tools == ["system_status"] and "Esc twice" in out
    assert not tr.running(), "the task ended cleanly"


def test_speech_does_not_stop_a_running_task_it_waits(monkeypatch):
    """While a task runs, a new spoken command is answered with 'I'll do that right after'."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setattr(b, "_check", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(b.edith_router)
    tr.start("desktop")
    r = TestClient(app).post(
        "/v1/edith/reply/stream",
        json={
            "conversation_id": "desktop",
            "messages": [{"role": "user", "content": "open spotify"}],
        },
    )
    assert "right after" in r.text and tr.running()
    assert tr._NEXT["messages"][-1]["content"] == "open spotify"


# -- "close it" -----------------------------------------------------------------------


@pytest.fixture
def dc(monkeypatch):
    from edith.server import focus_session as fs

    stub = types.SimpleNamespace(
        PIN={"hwnd": 0},
        LAST={"hwnd": 0},
        _BROWSERS={"msedge", "brave"},
        _user32=types.SimpleNamespace(IsWindow=lambda h: True),
        keys=[],
        closed=[],
    )
    stub.window_info = lambda h: {
        1: ("Mysore - Wikipedia - Brave", "brave"),
        2: ("Spotify", "spotify"),
    }[h]
    stub.execute = lambda action, args: (
        stub.keys.append((stub.PIN["hwnd"], args["keys"])) or "Pressed"
    )
    stub.close_window = lambda h: stub.closed.append(h) or True
    monkeypatch.setattr(fs, "_dc", lambda: stub)
    fs.clear()
    yield stub, fs
    fs.clear()


@pytest.mark.parametrize(
    "said",
    [
        "close it",
        "Close this tab.",
        "close the video",
        "close this window please",
        "ok close it",
    ],
)
def test_close_this_phrases(dc, said):
    _stub, fs = dc
    fs.set_focus("browser", 1, site="wikipedia.org", title="Mysore - Wikipedia - Brave")
    assert fs.is_close_this(said)


@pytest.mark.parametrize(
    "said", ["close spotify", "close all the tabs on the left", "closed captions on"]
)
def test_not_close_this(dc, said):
    _stub, fs = dc
    fs.set_focus("browser", 1, site="wikipedia.org", title="Mysore - Wikipedia - Brave")
    assert not fs.is_close_this(said)


def test_close_it_closes_the_focused_tab_and_lets_go(dc):
    stub, fs = dc
    fs.set_focus("browser", 1, site="wikipedia.org", title="Mysore - Wikipedia - Brave")
    out = fs.close_focused()
    assert stub.keys == [(1, "ctrl+w")] and "tab" in out and not fs.active()


def test_close_it_closes_an_app_window_like_its_x_button(dc):
    stub, fs = dc
    fs.set_focus("Spotify", 2, title="Spotify")
    fs.close_focused()
    assert stub.closed == [2] and not fs.active()


def test_a_finished_task_nobody_read_is_spoken(monkeypatch):
    """The app dropped the stream but the server never noticed: the task's last words
    are still said, through the events feed."""

    def task(conv, messages):
        tr.start(conv)
        try:
            yield "Pinging. "
            time.sleep(0.2)
            yield "Average time was 1 ms."
        finally:
            tr.finish()

    monkeypatch.setattr(b, "reply_events", task)
    reader = b._detached("c", [])
    assert next(reader) == "Pinging. "  # the reader stops here but is never closed
    assert _wait(
        lambda: any("Average time" in e["text"] for e in assistant_tools._EVENTS), 5
    )
