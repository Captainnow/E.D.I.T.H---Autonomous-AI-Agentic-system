"""The health score says whether something is wrong, and EDITH only types when asked."""

from __future__ import annotations

import types

import psutil
import pytest

from edith.server import edith_brain, self_dev
from edith.server import typing_gate as dc


def check(monkeypatch, *, ram_used, cpu=12.0, disk_gb=38, battery=80, plugged=False):
    stats = {"cpu": cpu, "ram_used": ram_used, "ram_total": 7.6, "reply_ms": 1200}
    stats["gpu"] = {"util": 20, "vram_used": 1.0, "vram_total": 4.0}
    monkeypatch.setattr(edith_brain, "machine_stats", lambda **_k: stats)
    monkeypatch.setattr(edith_brain, "brain_health_summary", lambda: (100, "ready"))
    monkeypatch.setattr(
        psutil,
        "disk_usage",
        lambda _p: types.SimpleNamespace(free=disk_gb * 2**30, percent=89),
    )
    monkeypatch.setattr(
        psutil,
        "sensors_battery",
        lambda: types.SimpleNamespace(percent=battery, power_plugged=plugged),
        raising=False,
    )
    monkeypatch.setattr(
        self_dev, "memory_users", lambda: [("Brave", 2.14), ("EDITH", 1.3)]
    )
    monkeypatch.setattr(self_dev, "_test", {})
    return self_dev.syscheck()


def test_a_pc_with_nothing_wrong_is_100(monkeypatch):
    said = check(monkeypatch, ram_used=5.2)
    assert "100% healthy" in said and "Everything looks good" in said


def test_low_memory_still_counts_and_names_what_uses_it(monkeypatch):
    said = check(monkeypatch, ram_used=6.9)
    assert "100% healthy" not in said and "Weakest is memory" in said
    assert "Brave 2.1 GB, EDITH 1.3 GB" in said


@pytest.mark.parametrize(
    "trouble", [{"cpu": 99.0}, {"disk_gb": 4}, {"battery": 8}, {"ram_used": 7.4}]
)
def test_real_trouble_is_not_hidden(monkeypatch, trouble):
    assert "100% healthy" not in check(monkeypatch, **{"ram_used": 5.2, **trouble})


def test_all_of_edith_counts_as_edith(monkeypatch):
    def proc(name, gb, line=""):
        rss = types.SimpleNamespace(rss=gb * 2**30)
        return types.SimpleNamespace(
            info={"name": name, "memory_info": rss}, cmdline=lambda: line.split()
        )

    running = [
        proc("pythonw.exe", 0.5, "pythonw -m edith.edith_desktop"),
        proc("node.exe", 0.4, "node C:\\Users\\ASUS\\E.D.I.T.H\\frontend vite"),
        proc(
            "msedge.exe",
            0.3,
            "msedge --user-data-dir=C:\\Users\\ASUS\\.edith\\hud-profile",
        ),
        proc("msedge.exe", 0.2, "msedge"),
        proc("brave.exe", 0.6),
        proc("brave.exe", 0.9),
    ]
    monkeypatch.setattr(psutil, "process_iter", lambda _a: running)
    users = [(n, round(gb, 1)) for n, gb in self_dev.memory_users()]
    assert users == [("Brave", 1.5), ("EDITH", 1.2), ("Microsoft Edge", 0.2)]


CHAT = "E.D.I.T.H autonomous agent QA \u2014 Claude"


def test_praise_is_never_typed_anywhere():
    for said in ("good edith nice work", "thanks, that was great", "how are you", ""):
        assert dc.unasked("desktop_type", {"text": said}, said, CHAT).startswith(
            "Not done"
        )
        assert dc.unasked("desktop_keys", {"keys": "enter"}, said, CHAT)


def test_messages_only_go_out_on_send():
    enter = {"keys": "Enter"}
    assert not dc.unasked("desktop_type", {}, "type hello in claude", CHAT)
    assert dc.unasked("desktop_keys", enter, "type hello in claude", CHAT).startswith(
        "Not sent"
    )
    assert dc.unasked("desktop_keys", enter, "yes", CHAT).startswith("Not sent")
    assert not dc.unasked(
        "desktop_keys", enter, "type hello in claude and send it", CHAT
    )


def test_ordinary_requests_still_work():
    for said, keys in (
        ("search youtube for lofi", "enter"),
        ("play believer", "enter"),
        ("open notepad and write my list", "enter"),
        ("save it", "ctrl+s"),
        ("go back", "alt+left"),
        ("yes", "tab"),
        ("\u0917\u093e\u0928\u093e \u091a\u0932\u093e\u0913", "space"),
    ):
        assert not dc.unasked(
            "desktop_keys", {"keys": keys}, said, "YouTube - Brave"
        ), said
