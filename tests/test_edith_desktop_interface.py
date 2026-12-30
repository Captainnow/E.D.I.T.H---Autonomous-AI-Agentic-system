"""Tests for floating orb removal and interface-gated desktop lifecycle."""

from __future__ import annotations

import types

import pytest

edith_desktop = pytest.importorskip("edith.edith_desktop")


def test_floating_orb_removed():
    assert not hasattr(edith_desktop, "orb_frames")
    assert not hasattr(edith_desktop, "Widget")
    assert not hasattr(edith_desktop.EdithApp, "toggle_widget")
    assert hasattr(edith_desktop, "PilotOverlay")


def test_interface_active_tracks_hud_state_and_window(monkeypatch):
    app = edith_desktop.EdithApp.__new__(edith_desktop.EdithApp)
    app.hud_active = False
    monkeypatch.setattr(edith_desktop, "_hud_window", lambda: 0)
    assert app.interface_active is False

    app.hud_active = True
    assert app.interface_active is True

    app.hud_active = False
    monkeypatch.setattr(edith_desktop, "_hud_window", lambda: 12345)
    assert app.interface_active is True


def test_events_shuts_down_after_interface_closes(monkeypatch):
    app = edith_desktop.EdithApp.__new__(edith_desktop.EdithApp)
    app.started = 0.0
    app.s = dict(edith_desktop._DEFAULTS)
    app.mouth = types.SimpleNamespace(say=lambda *_a, **_k: None, stop=lambda: None)
    app.icon = None
    app.done = False
    app.hud_listening = False
    app.hud_active = False
    app._hud_seen = False
    app._hud_down_since = 0.0
    app._boot_at = 0.0
    app.pilot = ""
    app.pilot_info = {"step": 0, "since": 0.0, "took": 0.0}

    shutdowns = []
    monkeypatch.setattr(
        app, "shutdown", lambda: shutdowns.append(1) or setattr(app, "done", True)
    )
    monkeypatch.setattr(edith_desktop, "_hud_window", lambda: 0)
    monkeypatch.setattr(edith_desktop, "float_hud", lambda *_a: None)

    responses = iter(
        [
            {"hud_active": True, "hud_listening": False, "events": []},
            {"hud_active": False, "hud_listening": False, "events": []},
            {"hud_active": False, "hud_listening": False, "events": []},
        ]
    )
    monkeypatch.setattr(
        edith_desktop.httpx,
        "get",
        lambda *_a, **_k: types.SimpleNamespace(json=lambda: next(responses)),
    )
    now = [100.0]
    monkeypatch.setattr(edith_desktop.time, "time", lambda: now[0])

    def advance_sleep(_s):
        now[0] += 7.0

    monkeypatch.setattr(edith_desktop.time, "sleep", advance_sleep)

    app._events()
    assert app._hud_seen is True
    assert shutdowns == [1]


def _booting(monkeypatch, replies):
    app = edith_desktop.EdithApp.__new__(edith_desktop.EdithApp)
    app.started = 0.0
    app.s = dict(edith_desktop._DEFAULTS)
    app.mouth = types.SimpleNamespace(say=lambda *_a, **_k: None, stop=lambda: None)
    app.icon = None
    app.done = app.hud_listening = app.hud_active = False
    app._hud_seen = app._hud_reopened = False
    app._hud_down_since = 0.0
    app._boot_at = 100.0
    app.pilot, app.pilot_info = "", {"step": 0, "since": 0.0, "took": 0.0}
    log = []
    monkeypatch.setattr(
        app, "shutdown", lambda: log.append("quit") or setattr(app, "done", True)
    )
    monkeypatch.setattr(edith_desktop, "open_hud", lambda: log.append("open"))
    monkeypatch.setattr(edith_desktop, "_hud_window", lambda: 0)
    monkeypatch.setattr(edith_desktop, "float_hud", lambda *_a: None)
    monkeypatch.setattr(
        edith_desktop.httpx,
        "get",
        lambda *_a, **_k: types.SimpleNamespace(json=lambda: replies(log, app)),
    )
    now = [100.0]
    monkeypatch.setattr(edith_desktop.time, "time", lambda: now[0])
    monkeypatch.setattr(
        edith_desktop.time, "sleep", lambda _s: now.__setitem__(0, now[0] + 7.0)
    )
    app._events()
    return log, now[0] - 100.0


def test_slow_start_reopens_the_window_once_before_quitting(monkeypatch):
    log, took = _booting(monkeypatch, lambda log, app: {"hud_active": False})
    assert log == ["open", "quit"] and took >= 240


def test_slow_start_stays_on_when_the_reopened_window_appears(monkeypatch):
    seen = []

    def replies(log, app):
        if "open" in log:
            seen.append(1)
            app.done = len(seen) > 40  # long after the old limit: end the test
            return {"hud_active": True}
        return {"hud_active": False}

    log, _ = _booting(monkeypatch, replies)
    assert log == ["open"]
