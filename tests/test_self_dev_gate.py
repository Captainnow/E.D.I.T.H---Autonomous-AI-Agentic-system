import pytest

from edith.server import edith_brain, self_dev


@pytest.fixture(autouse=True)
def _tools_installed(monkeypatch):
    # These tests act as a PC with Git, Claude Code and OmniRoute (see test_self_dev_ready.py).
    monkeypatch.setattr(self_dev, "missing_tools", lambda: [])


@pytest.fixture(autouse=True)
def _self_dev_on(monkeypatch):
    # Self-dev is opt-in; these tests exercise it switched on.
    monkeypatch.setenv("EDITH_SELF_DEV", "1")


def test_self_coding_is_off_by_default(monkeypatch):
    monkeypatch.delenv("EDITH_SELF_DEV", raising=False)
    assert self_dev.enabled() is False
    off = edith_brain._run_tool_raw(
        "t", "self_dev", {"action": "start", "request": "x"}
    )
    assert "switched off" in off and "EDITH_SELF_DEV=1" in off


def test_self_coding_runs_when_opted_in_and_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("EDITH_SELF_DEV", "1")
    assert self_dev.enabled() is True
    # Vague request asks clarifying requirements instead of returning "switched off".
    self_dev._job.clear()
    said = edith_brain._run_tool_raw(
        "t", "self_dev", {"action": "start", "request": "improve yourself"}
    )
    assert "switched off" not in said
    assert "requirement" in said.lower()
    assert self_dev.clarifying() is True
    self_dev._job.clear()

    # Explicit opt-out still disables self-coding cleanly.
    monkeypatch.setenv("EDITH_SELF_DEV", "0")
    assert self_dev.enabled() is False
    off = edith_brain._run_tool_raw(
        "t", "self_dev", {"action": "start", "request": "x"}
    )
    assert "switched off" in off


def test_specific_request_skips_clarify_and_clarify_transitions_to_planning(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(self_dev, "HOME", tmp_path)
    monkeypatch.setattr(self_dev, "_SAVED", tmp_path / "job.json")
    assert self_dev.missing_requirements("improve yourself")
    assert (
        self_dev.missing_requirements(
            "add a compact battery indicator badge to the HUD top bar"
        )
        == []
    )
    assert self_dev.missing_requirements("improve yourself, just plan it") == []

    # Simulate clarifying -> planning handoff without touching real git worktrees.
    calls = []
    started = []
    monkeypatch.setattr(self_dev, "_git", lambda *a, **k: calls.append(a) or "")
    monkeypatch.setattr(
        self_dev.threading,
        "Thread",
        lambda **kw: type(
            "T", (), {"start": lambda self: started.append(kw["args"])}
        )(),
    )
    self_dev._job.clear()
    prompt = self_dev.start("improve yourself")
    assert "requirement check" in prompt.lower()
    assert self_dev.clarifying() is True
    reply = self_dev.clarify("Make the HUD interrupt button pulse red when active")
    assert "planning" in reply.lower()
    assert self_dev._job["state"] == "planning"
    assert "HUD interrupt button pulse red" in self_dev._job["request"]
    assert any(c[0] == "worktree" for c in calls)
    assert started
    self_dev._job.clear()
