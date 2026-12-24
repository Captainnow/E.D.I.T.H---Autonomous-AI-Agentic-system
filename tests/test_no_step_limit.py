"""No step budget, a loop guard instead, and a Stop all that ends a model call at once."""

from __future__ import annotations

import json
import threading
import time

import pytest

from edith.server import assistant_tools, edith_brain, kill_switch, task_runner


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setenv("EDITH_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("EDITH_MAX_STEPS", raising=False)
    monkeypatch.setitem(kill_switch.STATE, "at", 0.0)
    monkeypatch.setitem(kill_switch.STATE, "int", 0.0)
    kill_switch._CORE.reset()
    monkeypatch.setattr(
        task_runner, "STATE", {"running": False, "conv": "", "since": 0.0, "stop": ""}
    )
    monkeypatch.setattr(edith_brain, "_instant", lambda *a, **k: None)
    monkeypatch.setattr(edith_brain, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(edith_brain, "desktop_control_enabled", lambda: False)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: [])
    edith_brain._DRAFTS.clear()
    edith_brain._FINAL.clear()
    yield
    task_runner._NEXT.clear()


MSGS = [{"role": "user", "content": "rename all 20 photos"}]


def _rounds(n: int, same: bool = False):
    """A model that makes `n` tool calls, one per round, then answers."""
    state = {"n": 0}

    def chat_stream(_convo, *_a, **_k):
        state["n"] += 1
        if state["n"] <= n:
            args = {"step": 1 if same else state["n"]}
            call = {
                "id": f"c{state['n']}",
                "function": {"name": "desktop_keys", "arguments": json.dumps(args)},
            }
            return {"content": "", "tool_calls": [call]}
            yield  # pragma: no cover
        yield "All done, sir."
        return {"content": "All done, sir."}

    return chat_stream, state


def _text(items) -> str:
    return "".join(i for i in items if isinstance(i, str)).strip()


def test_a_long_task_is_never_cut_off_by_a_step_budget(monkeypatch):
    stream, _ = _rounds(25)  # well past the old cap of 12
    ran: list[str] = []
    monkeypatch.setattr(edith_brain, "_chat_stream", stream)
    monkeypatch.setattr(
        edith_brain, "_run_tool", lambda c, n, a, s="": ran.append(n) or f"did {a}"
    )
    out = _text(edith_brain.reply_events("t", MSGS))
    assert len(ran) == 25 and out == "All done, sir."
    assert "out of steps" not in out


def test_the_same_actions_with_the_same_results_five_times_is_a_loop(monkeypatch):
    stream, state = _rounds(1000, same=True)
    monkeypatch.setattr(edith_brain, "_chat_stream", stream)
    monkeypatch.setattr(
        edith_brain, "_run_tool", lambda c, n, a, s="": "nothing changed"
    )
    monkeypatch.setattr(
        edith_brain,
        "_chat",
        lambda *a, **k: {"content": "The Save button never responds."},
    )
    out = _text(edith_brain.reply_events("t", MSGS))
    assert state["n"] == 5  # stopped at the fifth identical round, not 1000
    assert out == "The Save button never responds."


def test_repeating_a_step_that_changes_things_is_not_a_loop(monkeypatch):
    stream, _ = _rounds(8, same=True)  # "press Next" eight times
    pages = iter(range(100))
    monkeypatch.setattr(edith_brain, "_chat_stream", stream)
    monkeypatch.setattr(
        edith_brain, "_run_tool", lambda c, n, a, s="": f"page {next(pages)}"
    )
    assert _text(edith_brain.reply_events("t", MSGS)) == "All done, sir."


def test_an_optional_cap_still_works(monkeypatch):
    monkeypatch.setenv("EDITH_MAX_STEPS", "3")
    stream, state = _rounds(10)
    monkeypatch.setattr(edith_brain, "_chat_stream", stream)
    monkeypatch.setattr(edith_brain, "_run_tool", lambda c, n, a, s="": "ok")
    monkeypatch.setattr(
        edith_brain, "_chat", lambda *a, **k: {"content": "Stopping here."}
    )
    assert (
        _text(edith_brain.reply_events("t", MSGS)) == "Stopping here."
        and state["n"] == 3
    )


def _press_stop_in(seconds: float) -> None:
    threading.Timer(seconds, kill_switch.fire, args=("test",)).start()


def test_stop_all_ends_a_call_still_waiting_for_its_first_byte():
    closed = threading.Event()
    seq = kill_switch.epoch()
    _press_stop_in(0.1)
    t = time.time()
    with pytest.raises(edith_brain.Stopped):
        edith_brain._abortable(
            lambda: time.sleep(1.0) or "late answer",
            seq,
            cleanup=lambda _v: closed.set(),
        )
    assert time.time() - t < 0.5  # instant, not when the provider finally answers
    assert closed.wait(2)  # and the late connection is closed, never used


def test_stop_all_during_a_one_shot_call_returns_nothing_and_never_falls_back(
    monkeypatch,
):
    monkeypatch.setattr(
        edith_brain, "_candidate_providers", lambda **k: [("gemini", "m")]
    )
    monkeypatch.setattr(
        edith_brain, "_load_brain_prefs", lambda: {"race_mode": "sequential"}
    )
    monkeypatch.setattr(
        edith_brain, "_prepare_chat_req", lambda *a, **k: ("u", {"x": "y"}, "m", {})
    )
    monkeypatch.setattr(edith_brain._HTTP, "post", lambda *a, **k: time.sleep(1.0))
    local: list[int] = []
    monkeypatch.setattr(
        edith_brain, "_local", lambda m: local.append(1) or {"content": "local"}
    )
    _press_stop_in(0.1)
    t = time.time()
    msg = edith_brain._chat([{"role": "user", "content": "hi"}], tools=False)
    assert time.time() - t < 0.5
    assert msg["content"] == "" and local == []


def test_a_stop_never_puts_the_provider_on_cooldown(monkeypatch):
    edith_brain._MODEL_HEALTH.pop(("gemini", "m"), None)
    edith_brain._note_brain_err("gemini", "m", edith_brain.Stopped())
    assert ("gemini", "m") not in edith_brain._MODEL_HEALTH
