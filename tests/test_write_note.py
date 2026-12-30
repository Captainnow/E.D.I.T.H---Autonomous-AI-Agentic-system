"""A checklist in Notepad gets written, and an old self-dev failure stays quiet."""

from __future__ import annotations

import time

import pytest

from edith.server import assistant_tools as at
from edith.server import edith_brain, self_dev

ASK = "write a check list of currect status to check  and make it effecient in notepad new tab"


@pytest.fixture
def opened(monkeypatch, tmp_path):
    seen: list[list[str]] = []
    monkeypatch.setattr(at, "_HOME", tmp_path)
    monkeypatch.setattr(at.subprocess, "Popen", lambda argv, **_k: seen.append(argv))
    return seen


def job(monkeypatch, state, age_s):
    at_ = time.time() - age_s
    row = {"state": state, "request": "x", "error": "[WinError 2]", "at": at_}
    monkeypatch.setattr(self_dev, "_job", row)
    monkeypatch.setattr(self_dev, "_test", {})


def test_the_checklist_request_reaches_the_model(monkeypatch):
    job(monkeypatch, "planning", 60)  # even while a real job is running
    assert edith_brain._instant("t", ASK) is None


def test_asking_about_her_work_still_answers_at_once(monkeypatch):
    job(monkeypatch, "planning", 60)
    assert "is planning" in edith_brain._instant("t", "what's the status?")


def test_an_old_failure_is_not_brought_up(monkeypatch):
    job(monkeypatch, "failed", 6 * 86400)
    assert self_dev.activity() == ""
    job(monkeypatch, "failed", 60)
    assert "is failed" in self_dev.activity()


def test_a_note_is_saved_and_opened(opened, tmp_path):
    text = "[ ] Memory: 0.9 GB free\n[ ] Disk: 40 GB free"
    said = at.run("write_note", {"title": "PC: status?", "text": text}, ASK)
    path = tmp_path / "Documents" / "EDITH Notes" / "PC status.txt"
    assert path.read_text("utf-8-sig") == text + "\n"
    assert opened == [["notepad.exe", str(path)]] and "Notepad" in said


def test_a_second_note_never_replaces_the_first(opened, tmp_path):
    for body in ("one", "two"):
        at.run("write_note", {"title": "List", "text": body}, ASK)
    folder = tmp_path / "Documents" / "EDITH Notes"
    assert (folder / "List.txt").read_text("utf-8-sig") == "one\n"
    assert (folder / "List 2.txt").read_text("utf-8-sig") == "two\n"


def test_a_title_cannot_leave_the_folder(opened, tmp_path):
    at.run("write_note", {"title": "..\\..\\evil", "text": "x"}, ASK)
    assert (tmp_path / "Documents" / "EDITH Notes" / "evil.txt").exists()


def test_nothing_is_written_unasked(opened, tmp_path):
    said = at.run("write_note", {"title": "a", "text": "b"}, "good edith nice work")
    assert said.startswith("Not done") and not opened
    assert not (tmp_path / "Documents").exists()
