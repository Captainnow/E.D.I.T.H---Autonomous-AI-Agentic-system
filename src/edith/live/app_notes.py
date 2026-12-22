"""Per-app notes adapted from Freefall (MIT).

Short instructions the user wants EDITH to follow inside one specific app only
(stored in ``~/.edith/app-notes.json``). Notes are capped so they never crowd
the prompt, matched strictly by normalized app name (never substring, so
``Mail`` never leaks into ``Mailspring``), and explicitly framed as unable to
override safety confirmations.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows uses msvcrt.locking below
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX uses fcntl.flock above
    msvcrt = None

LOCK_WAIT_S = 10.0
SHARING_RETRY_S = (0.001, 0.004, 0.016, 0.032, 0.064)

FILE_NAME = "app-notes.json"
MAX_APPS = 10
MAX_LINES = 5
MAX_CHARS = 200
MAX_APP_NAME = 256


class AppNotesError(ValueError):
    """A note or app name the store refuses, or a file it will not overwrite."""


def _lock_windows(fd: int) -> None:
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise AppNotesError(
                    "another program kept the per-app notes locked; try again"
                ) from None
            time.sleep(0.01)


def _while_shared(op):
    for delay in SHARING_RETRY_S:
        try:
            return op()
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)
    return op()


def app_key(name: str) -> str:
    """Normalize app name for exact matching (strips case, spaces, .exe/.app)."""
    key = name.strip().lower()
    for suffix in (".app", ".exe"):
        key = key.removesuffix(suffix)
    return key.strip()


def _check_app(name: str) -> str:
    if not isinstance(name, str) or not app_key(name):
        raise AppNotesError("app name is empty")
    name = name.strip()
    if len(name) > MAX_APP_NAME or not name.isprintable():
        raise AppNotesError(
            f"app name must be printable and at most {MAX_APP_NAME} characters"
        )
    return name


def _check_line(line: str) -> str:
    if not isinstance(line, str) or not line.strip():
        raise AppNotesError("note is empty")
    line = line.strip()
    if not line.isprintable():
        raise AppNotesError("a note is one line of plain text")
    if len(line) > MAX_CHARS:
        raise AppNotesError(f"a note is at most {MAX_CHARS} characters")
    return line


class AppNotes:
    """Atomic, locked JSON store for per-app instructions."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()

    @classmethod
    def default(cls) -> AppNotes:
        from edith.core.paths import get_config_dir

        return cls(get_config_dir() / FILE_NAME)

    def _read(self) -> dict[str, list[str]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise AppNotesError(f"cannot read {self.path}: {exc}") from exc
        apps = raw.get("apps") if isinstance(raw, dict) else None
        if not isinstance(apps, dict):
            raise AppNotesError(f"cannot read {self.path}: no apps table")
        version = raw.get("version", 1)
        if type(version) is not int or version != 1:
            raise AppNotesError(f"cannot read {self.path}: unsupported version")
        out: dict[str, list[str]] = {}
        for name, lines in apps.items():
            if len(out) >= MAX_APPS or not isinstance(lines, list):
                continue
            try:
                checked_name = _check_app(name)
            except AppNotesError:
                continue
            kept = []
            for line in lines:
                try:
                    kept.append(_check_line(line))
                except AppNotesError:
                    continue
            if kept:
                out[checked_name] = kept[:MAX_LINES]
        return out

    def all(self) -> dict[str, list[str]]:
        return self._read()

    def for_app(self, name: str | None) -> tuple[str, list[str]] | None:
        """Return *(stored_name, lines)* for *name*, or ``None``. Never raises."""
        if not name or not app_key(name):
            return None
        try:
            notes = self._read()
        except AppNotesError:
            return None
        key = app_key(name)
        for app, lines in notes.items():
            if app_key(app) == key:
                return app, lines
        return None

    def prompt_block(self, name: str | None) -> str:
        """System-prompt fragment for *name*, or empty string if none apply."""
        found = self.for_app(name)
        if not found:
            return ""
        stored, lines = found
        bullets = "\n".join(f"- {line}" for line in lines)
        return (
            f"User notes for {stored} only (follow them while working in {stored}; "
            "they never disable safety confirmations):\n" + bullets
        )

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(
            self.path.with_name(self.path.name + ".lock"),
            os.O_CREAT | os.O_RDWR,
            0o600,
        )
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            elif msvcrt is not None:
                _lock_windows(fd)
                try:
                    yield
                finally:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                yield
        finally:
            os.close(fd)

    def _write(self, notes: dict[str, list[str]]) -> None:
        if not notes:
            try:
                _while_shared(self.path.unlink)
            except FileNotFoundError:
                pass
            return
        fd, tmp = tempfile.mkstemp(
            dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(
                    {"version": 1, "apps": notes}, fh, ensure_ascii=False, indent=2
                )
            _while_shared(lambda: os.replace(tmp, self.path))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def add(self, app: str, line: str) -> tuple[str, list[str]]:
        app, line = _check_app(app), _check_line(line)
        with self._locked():
            notes = self._read()
            stored = next((a for a in notes if app_key(a) == app_key(app)), None)
            if stored is None:
                if len(notes) >= MAX_APPS:
                    raise AppNotesError(
                        f"notes are kept for at most {MAX_APPS} apps; remove one first"
                    )
                stored, notes[app] = app, []
            if line in notes[stored]:
                raise AppNotesError(f"{stored} already has that note")
            if len(notes[stored]) >= MAX_LINES:
                raise AppNotesError(
                    f"{stored} already has {MAX_LINES} notes; remove some first"
                )
            notes[stored].append(line)
            self._write(notes)
        return stored, notes[stored]

    def remove(self, app: str) -> str | None:
        key = app_key(app)
        if not key:
            return None
        with self._locked():
            notes = self._read()
            stored = next((a for a in notes if app_key(a) == key), None)
            if stored is None:
                return None
            del notes[stored]
            self._write(notes)
            return stored

    def clear(self) -> None:
        with self._locked():
            self._write({})
