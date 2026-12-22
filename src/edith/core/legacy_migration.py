"""One-time move of the previous install's data into EDITH's home (``~/.edith``).

This is the one module that names the old install on purpose: it has to find
its data. Everything is *copied*; the old folders are left untouched so the
previous version keeps working and nothing can be lost.

What comes over: settings, API keys (``cloud-keys.env``, with ``ULTRON_*``
settings renamed to ``EDITH_*``), databases (memory, reminders, approvals,
history), the voiceprint, the look and the change list. What is left behind:
logs, lock files, "which server is running" records and old ``_stale*``
folders, which only describe processes of the old install.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

# Old homes, newest first. The first one that exists is copied.
LEGACY_HOMES = (".ultron", ".openjarvis")
OLD_NAME = "ultron"
NEW_NAME = "edith"

# Process records and logs of the old install: meaningless for EDITH.
_SKIP_NAMES = {
    "server.json",
    "server.pid",
    "server.lock",
    "server.identity.json",
    "frontend.json",
    "frontend.lock",
    "desktop.log",
    "desktop-services.log",
    "clean-restart.log",
}
_SKIP_PREFIXES = ("_stale",)
_SKIP_SUFFIXES = (".lock", ".log")
_ENV_KEY = re.compile(r"^(\s*(?:export\s+)?)ULTRON_", re.M)

_done = False
_lock = threading.Lock()


def _new_name(name: str) -> str:
    return name.replace(OLD_NAME, NEW_NAME).replace(OLD_NAME.capitalize(), "Edith")


def _skip(name: str) -> bool:
    return (
        name in _SKIP_NAMES
        or name.startswith(_SKIP_PREFIXES)
        or name.endswith(_SKIP_SUFFIXES)
    )


def _copy_env(src: Path, dst: Path) -> None:
    text = src.read_bytes().decode("utf-8", errors="replace")
    dst.write_bytes(_ENV_KEY.sub(r"\1EDITH_", text).encode("utf-8"))
    shutil.copystat(src, dst)


def _copy_tree(src: Path, dst: Path) -> int:
    count = 0
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if _skip(item.name):
            continue
        target = dst / _new_name(item.name)
        try:
            if item.is_symlink():
                continue
            if item.is_dir():
                count += _copy_tree(item, target)
            elif ".env" in item.name:
                _copy_env(item, target)
                count += 1
            else:
                shutil.copy2(item, target)
                count += 1
        except OSError as exc:  # a locked file must not stop the rest
            logger.warning("Could not copy %s: %s", item, exc)
    return count


def migrate(home: Path, user_home: Path | None = None) -> Path | None:
    """Copy the newest legacy home into *home* if *home* does not exist yet.

    Returns the folder copied from, or ``None`` when there was nothing to do.
    """
    if home.exists():
        return None
    base = user_home or Path.home()
    for name in LEGACY_HOMES:
        old = base / name
        if old.is_dir():
            tmp = home.with_name(home.name + ".migrating")
            shutil.rmtree(tmp, ignore_errors=True)  # a half copy from a crash
            count = _copy_tree(old, tmp)
            for sub in ("voices", "neural_skills"):
                (tmp / sub).mkdir(exist_ok=True)
            os.replace(tmp, home)  # appears complete or not at all
            logger.info("Copied %d files from %s to %s", count, old, home)
            return old
    return None


def migrate_once(home: Path, user_home: Path | None = None) -> None:
    """Run :func:`migrate` at most once per process; never raises."""
    global _done
    if _done:
        return
    with _lock:
        if _done:
            return
        _done = True
        try:
            migrate(home, user_home=user_home)
        except Exception:  # EDITH must still start with a fresh home
            logger.exception("Moving the previous install's data failed")
