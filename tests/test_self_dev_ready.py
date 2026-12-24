"""Self-dev says what this PC is missing, in plain words, before it starts a job."""

from __future__ import annotations

from edith.server import self_dev


def test_a_pc_without_its_tools_gets_install_steps_not_winerror_2(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(self_dev.shutil, "which", lambda _n: None)
    monkeypatch.delenv("EDITH_DEV_CLAUDE", raising=False)
    monkeypatch.setattr(self_dev.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(self_dev, "_gateway_up", lambda: False)
    monkeypatch.setattr(self_dev, "HOME", tmp_path)
    monkeypatch.setattr(self_dev, "_SAVED", tmp_path / "job.json")
    self_dev._job.clear()
    said = self_dev.start("add a battery badge to the HUD top bar")
    assert "can't change my own code on this PC yet" in said
    assert (
        "Git" in said
        and "irm https://claude.ai/install.ps1 | iex" in said
        and "OmniRoute" in said
    )
    assert self_dev._job == {}  # nothing half-started: no job, no branch


def test_claude_code_is_found_where_the_native_installer_puts_it(monkeypatch, tmp_path):
    monkeypatch.delenv("EDITH_DEV_CLAUDE", raising=False)
    monkeypatch.setattr(self_dev.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "nowhere"))
    monkeypatch.setattr(self_dev.shutil, "which", lambda _n: None)
    assert self_dev.claude_exe() == ""
    exe = tmp_path / ".local" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    assert self_dev.claude_exe() == str(exe)


def test_never_the_cmd_shim(monkeypatch, tmp_path):
    monkeypatch.delenv("EDITH_DEV_CLAUDE", raising=False)
    monkeypatch.setattr(self_dev.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(self_dev.shutil, "which", lambda _n: r"C:\npm\claude.cmd")
    assert self_dev.claude_exe() == ""
