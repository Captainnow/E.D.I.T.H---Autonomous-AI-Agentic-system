"""EDITH's first start copies the previous install's data into ~/.edith."""

from __future__ import annotations

from pathlib import Path

from edith.core import legacy_migration as lm
from edith.core import paths


def _old_home(base: Path, name: str = ".openjarvis") -> Path:
    old = base / name
    (old / "voiceid").mkdir(parents=True)
    (old / "voiceid" / "owner.npy").write_bytes(b"print")
    (old / f"{lm.OLD_NAME}.db").write_bytes(b"db")
    (old / f"{lm.OLD_NAME}-look.json").write_text("{}")
    (old / f"{lm.OLD_NAME}_history.jsonl").write_text("{}\n")
    (old / "cloud-keys.env").write_text(
        f"{lm.OLD_NAME.upper()}_PROVIDER=gemini\nGEMINI_API_KEY=k\n# {lm.OLD_NAME.upper()}_X stays a comment\n"
    )
    (old / "server.json").write_text("{}")
    (old / "desktop.log").write_text("log")
    (old / "_stale_1").mkdir()
    return old


def test_copies_data_renames_files_and_keys(tmp_path):
    old = _old_home(tmp_path)
    home = tmp_path / ".edith"
    assert lm.migrate(home, user_home=tmp_path) == old
    names = sorted(p.name for p in home.iterdir())
    assert names == sorted(
        [
            "voiceid",
            "edith.db",
            "edith-look.json",
            "edith_history.jsonl",
            "cloud-keys.env",
            "voices",
            "neural_skills",
        ]
    )
    assert (home / "voiceid" / "owner.npy").read_bytes() == b"print"
    env = (home / "cloud-keys.env").read_text()
    assert "EDITH_PROVIDER=gemini" in env and "GEMINI_API_KEY=k" in env
    assert (old / "cloud-keys.env").exists()  # originals are kept


def test_newer_home_wins_and_existing_home_is_left_alone(tmp_path):
    _old_home(tmp_path, ".openjarvis")
    newer = _old_home(tmp_path, f".{lm.OLD_NAME}")
    home = tmp_path / ".edith"
    assert lm.migrate(home, user_home=tmp_path) == newer
    (home / "mine.txt").write_text("keep")
    assert lm.migrate(home, user_home=tmp_path) is None
    assert (home / "mine.txt").read_text() == "keep"


def test_nothing_to_migrate(tmp_path):
    assert lm.migrate(tmp_path / ".edith", user_home=tmp_path) is None
    assert not (tmp_path / ".edith").exists()


def test_edith_home_env_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("EDITH_HOME", str(tmp_path / "custom"))
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path / "other"))
    assert paths.get_config_dir() == (tmp_path / "custom").resolve()


def test_default_home_is_dot_edith(tmp_path, monkeypatch):
    for var in ("EDITH_HOME", "OPENJARVIS_HOME", "XDG_DATA_HOME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(lm, "_done", False)
    _old_home(tmp_path)
    home = paths.get_config_dir()
    assert home == (tmp_path / ".edith").resolve()
    assert (home / "edith.db").exists()
