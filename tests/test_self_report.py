"""EDITH knows its own change log and reports how it runs from real measurements."""

from __future__ import annotations

import json
import time

import pytest

from edith.server import assistant_tools
from edith.server import self_report as sr


@pytest.fixture
def log(tmp_path, monkeypatch):
    f = sr.FILE  # conftest already points this at a temporary copy of the real log
    for k in (
        "replies",
        "tools",
        "tasks",
        "stopped",
        "retries",
        "fallbacks",
        "no_brain",
    ):
        sr.M[k] = 0
    sr.M["first_word_ms"].clear()
    assistant_tools._EVENTS.clear()
    return f


def test_the_shipped_log_is_valid():
    from pathlib import Path

    shipped = Path(sr.__file__).resolve().parents[1] / "upgrades.json"
    items = json.loads(shipped.read_text(encoding="utf-8"))
    assert len(items) >= 12 and all(
        {"date", "title", "what", "gain"} <= set(e) for e in items
    )


@pytest.mark.parametrize(
    "said",
    [
        "What changes were made to you?",
        "what's new in you",
        "tell me your upgrades",
        "what all tweaks and changes made to EDITH",
        "how have you been upgraded?",
        "recite your changes",
    ],
)
def test_asking_what_changed_recites_the_log(log, said):
    out = sr.instant(said)
    assert (
        out
        and "I talk like a person now" in out
        and "I only listen when you say Edith" in out
    )


@pytest.mark.parametrize(
    "said",
    [
        "How efficient are you now?",
        "how fast are you today",
        "what's your performance like",
        "how well are you running?",
    ],
)
def test_asking_about_efficiency_reports_measurements(log, said):
    sr.note("first_word_ms", 1500)
    sr.note("first_word_ms", 2500)
    sr.note("tools")
    sr.note("fallbacks")
    out = sr.instant(said)
    assert "2.0 seconds on average" in out and "backup brain 1 time" in out


@pytest.mark.parametrize(
    "said",
    [
        "what changes did you make to the file",
        "what's new on YouTube",
        "how are you doing",
        "how fast is my internet",
        "close it",
        "how fast can you type",
    ],
)
def test_other_questions_are_not_taken(log, said):
    assert sr.instant(said) is None


def test_no_timings_yet_says_so(log):
    assert "no timings yet" in sr.efficiency()


def test_new_changes_are_announced_once(log, monkeypatch):
    sr.mark_seen()
    sr.record("Louder voice", "My voice is louder.", "easier to hear")
    assert [e["title"] for e in sr.new_entries()] == ["Louder voice"]
    sr.announce_new(delay_s=0)
    end = time.time() + 3
    while time.time() < end and not assistant_tools._EVENTS:
        time.sleep(0.02)
    said = [e["text"] for e in assistant_tools._EVENTS]
    assert said and "upgraded" in said[0] and "Louder voice" in said[0]
    assert sr.new_entries() == []


def test_brain_answers_without_the_model(log, monkeypatch):
    from edith.server import edith_brain as b

    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda t: False)
    monkeypatch.setattr(
        b,
        "_chat_stream",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no model")),
    )
    out = "".join(
        x
        for x in b.reply_events(
            "t", [{"role": "user", "content": "What changes were made to you?"}]
        )
        if isinstance(x, str)
    )
    assert "changes made to me" in out
