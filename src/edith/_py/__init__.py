"""Pure-Python fallbacks for the modules ported to Rust (``openjarvis_rust``).

Each ported module ends with a call to :func:`fallback`. When the compiled
extension is missing (not built on this machine, or broken by a Python update),
the module's original Python implementation, kept here from just before the
port, runs inside that module's own namespace. It replaces the Rust-backed
functions and classes, so callers, ``isinstance`` checks and test monkeypatches
keep working, only slower. With Rust present, nothing here runs.

Two small additions keep the API the same as the Rust versions:
``SessionStore._db_path`` and the stores' ``pragmas()``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

_HERE = Path(__file__).parent
_warned: set[str] = set()
log = logging.getLogger(__name__)


def _unregister(module: str) -> None:
    """Drop registry entries the Rust-backed module made, so the original can register them again."""
    from edith.core.registry import RegistryBase

    todo = list(RegistryBase.__subclasses__())
    while todo:
        reg = todo.pop()
        todo.extend(reg.__subclasses__())
        entries = reg._entries()
        for key in [
            k for k, v in entries.items() if getattr(v, "__module__", None) == module
        ]:
            del entries[key]


def fallback(namespace: dict[str, Any], rel_path: str) -> None:
    """Run the pure-Python original of ``rel_path`` inside ``namespace``."""
    _unregister(namespace.get("__name__", ""))
    path = _HERE / rel_path
    code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
    # Runs our own shipped pure-Python fallback inside the caller's namespace.
    # nosemgrep: python.lang.security.audit.exec-detected.exec-detected
    exec(code, namespace)  # noqa: S102 - our own source file, shipped with EDITH
    if not _warned:
        log.warning(
            "Rust extension unavailable: using the pure-Python fallbacks (slower)."
        )
    _warned.add(rel_path)
