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
