"""Tests for Freefall-inspired efficiency & safety upgrades in edith.live."""

from __future__ import annotations

import pytest

from edith.live import app_notes as an
from edith.live import clocks as ck
from edith.live import frame_gate as fg
from edith.live import instant as ins
from edith.live import risk_gate as rg


class TestInstantCommands:
    def test_scroll_pages_and_repeat_memory(self):
        s = ins.match("scroll down 5")
        assert s == ins.Intent("scroll", direction="down", amount=5)

        bit = ins.match("please scroll up a little bit!")
        assert bit == ins.Intent("scroll", direction="up", amount=1)

        half = ins.match("scroll down half a page")
        assert half == ins.Intent("scroll", direction="down", amount=4)

        pages = ins.match("scroll down 2 pages")
        assert pages == ins.Intent("scroll", direction="down", amount=16)

        last = (10.0, "down", 6)
        assert ins.match("again", last_scroll=last, now=15.0) == ins.Intent(
            "repeat", direction="down", amount=6, scale=1.0
        )
        assert ins.match("a little more", last_scroll=last, now=15.0) == ins.Intent(
            "repeat", direction="down", amount=3, scale=0.5
        )
        assert ins.match("again", last_scroll=last, now=30.0) is None

    def test_browser_only_shortcuts_respect_active_app(self):
        assert ins.is_browser("Microsoft Edge")
        assert ins.is_browser("chrome.exe")
        assert ins.is_browser("Docs - Google Chrome")
        assert not ins.is_browser("Visual Studio Code")

        assert ins.match("reload the page", app="Microsoft Edge") == ins.Intent(
            "press", keys=("ctrl", "r")
        )
        assert ins.match("reload the page", app="Visual Studio Code") is None
        assert ins.match("new tab", app="Notepad") is None
        assert ins.match("undo", app="Notepad") == ins.Intent(
            "press", keys=("ctrl", "z")
        )

    def test_tabs_zoom_chords_type_and_open(self):
        assert ins.match("next tab") == ins.Intent("press", keys=("ctrl", "tab"))
        assert ins.match("previous tab") == ins.Intent(
            "press", keys=("ctrl", "shift", "tab")
        )
        assert ins.match("zoom in") == ins.Intent("press", keys=("ctrl", "="))
        assert ins.match("press ctrl+shift+t") == ins.Intent(
            "press", keys=("ctrl", "shift", "t")
        )
        assert ins.match("press ctrl+alt+delete") is None
        assert ins.match("type hello world") == ins.Intent("type", text="hello world")
        assert ins.match('type "see you at 5, ok"') == ins.Intent(
            "type", text="see you at 5, ok"
        )
        # Tasky phrases must stay on the LLM path
        assert ins.match("type a reply to Anna") is None
        assert ins.match("open settings and turn on dark mode") is None
        assert ins.match("Open Amazon.com.") == ins.Intent(
            "open_url", text="https://Amazon.com"
        )
        assert ins.match("open github.com/trending") == ins.Intent(
            "open_url", text="https://github.com/trending"
        )
        assert ins.match("open Notepad") == ins.Intent("open", text="Notepad")


class TestFrameGate:
    def test_fit_size_never_upscales(self):
        assert fg.fit_size(640, 480, 1280) == (640, 480)
        assert fg.fit_size(2000, 1000, 1000) == (1000, 500)

    def test_change_gate_skips_duplicates_and_honors_heartbeat(self):
        pytest.importorskip("PIL")
        from PIL import Image

        gate = fg.ChangeGate(threshold=2.0, heartbeat_s=5.0)
        black = Image.new("RGB", (320, 240), (0, 0, 0))
        white = Image.new("RGB", (320, 240), (255, 255, 255))

        keep, changed, score = gate.check(black, 0.0)
        assert keep and changed and score == 255.0

        keep2, changed2, _ = gate.check(black, 1.0)
        assert not keep2 and not changed2

        keep3, changed3, _ = gate.check(black, 5.5)
        assert keep3 and not changed3  # heartbeat

        keep4, changed4, score4 = gate.check(white, 6.0)
        assert keep4 and changed4 and score4 > 200.0

        changed_pair, _ = fg.screen_changed(black, white)
        assert changed_pair is True
        same_pair, _ = fg.screen_changed(black, black)
        assert same_pair is False

        jpeg = fg.encode_jpeg(fg.downscale(white, 160), quality=60)
        assert jpeg.startswith(b"\xff\xd8")


class TestSixClocks:
    def test_action_timing_and_summary(self, tmp_path):
        log = ck.ClockLog(maxlen=10, jsonl_path=tmp_path / "clocks.jsonl")
        t = ck.ActionTiming(
            turn=1,
            index=0,
            command="click #1",
            frame_t=1.0,
            request_t=1.05,
            headers_t=1.15,
            line_start_t=1.40,
            line_done_t=1.45,
            dispatched_t=1.47,
            app_response_t=1.60,
            feedback_t=1.63,
        )
        c = t.clocks()
        assert c["observation"] == 50.0
        assert c["transport"] == 100.0
        assert c["inference"] == 250.0
        assert c["dispatch"] == 20.0
        assert c["app_response"] == 130.0
        assert c["feedback"] == 30.0
        assert "obs=50" in t.format()

        log.record(t)
        summary = log.summary()
        assert summary["count"] == 1
        assert summary["observation"]["p50"] == 50.0
        assert (tmp_path / "clocks.jsonl").exists()


class TestAppNotes:
    def test_crud_exact_matching_and_prompt_block(self, tmp_path):
        store = an.AppNotes(tmp_path / "app-notes.json")
        stored, lines = store.add("Mail.app", "Sign with 'Best, Sam'")
        assert stored == "Mail.app" and lines == ["Sign with 'Best, Sam'"]

        # Exact normalized key matching: Mail matches mail.exe, never Mailspring
        assert store.for_app("mail") is not None
        assert store.for_app("mail.exe") is not None
        assert store.for_app("Mailspring") is None

        block = store.prompt_block("mail")
        assert "Sign with 'Best, Sam'" in block
        assert "never disable safety confirmations" in block
        assert store.prompt_block("Notepad") == ""

        with pytest.raises(an.AppNotesError):
            store.add("Mail", "Sign with 'Best, Sam'")  # duplicate

        assert store.remove("mail") == "Mail.app"
        assert store.all() == {}


class TestRiskGate:
    @pytest.mark.parametrize(
        "label",
        [
            "Send",
            "Delete forever",
            "S\u200bend",  # zero-width space
            "\uff33\uff45\uff4e\uff44",  # fullwidth NFKC
            "\u0405\u0435nd",  # Cyrillic homoglyphs
            "SUBM\u0130T",  # Turkish dotted capital I
            "Supprimer",
            "Eliminar",
            "भेजें",
            "删除",
            "Cancel subscription",
        ],
    )
    def test_detects_risky_and_obfuscated_labels(self, label):
        assert rg.is_risky(label)

    @pytest.mark.parametrize(
        "label",
        ["Cancel", "No", "Not now", "Close", "रद्द करें", "Annuler"],
    )
    def test_safe_back_out_buttons(self, label):
        assert rg.is_back_out(label)
        assert not rg.is_risky(label)

    def test_cancel_subscription_is_not_back_out(self):
        assert not rg.is_back_out("Cancel subscription")
        assert not rg.is_risky("Next")
        assert not rg.is_risky("Search")


def test_edith_brain_wires_freefall_instant_and_repeat(monkeypatch):
    from edith.server import edith_brain as b

    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(b, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(b, "_active_app_name", lambda: "Microsoft Edge")
    monkeypatch.setattr(
        b,
        "_run_tool",
        lambda conv, name, args, said="": (
            calls.append((name, args))
            or ("Scrolled down." if name == "desktop_scroll" else "Pressed ctrl+r.")
        ),
    )

    assert b._instant("c-ff", "scroll down 4") == "Done."
    assert b._instant("c-ff", "a little more") == "Done."
    assert b._instant("c-ff", "reload the page") == "Done."
    assert calls == [
        ("desktop_scroll", {"direction": "down", "amount": 4}),
        ("desktop_scroll", {"direction": "down", "amount": 2}),
        ("desktop_keys", {"keys": "ctrl+r"}),
    ]
