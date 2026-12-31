"""Whisper without PyTorch.

faster-whisper runs on CTranslate2, which on import also tries `torch` and
`transformers` for its model converters. EDITH never converts a model, but both are
installed here (for the optional offline voice), so every start loaded them twice, in
the desktop app and in the server: thousands of files and hundreds of megabytes.
"""

from __future__ import annotations

import sys
import threading
from contextlib import contextmanager
from typing import Any, Iterator

UNUSED = ("torch", "transformers", "tensorflow")
_lock = threading.Lock()


@contextmanager
def without(names: tuple[str, ...] = UNUSED) -> Iterator[None]:
    """Make importing *names* fail inside the block, unless they are loaded already."""
    blocked = [n for n in names if n not in sys.modules]
    for n in blocked:
        sys.modules[n] = None  # type: ignore[assignment]  # import raises ImportError
    try:
        yield
    finally:
        for n in blocked:
            if sys.modules.get(n, 0) is None:
                del sys.modules[n]


def faster_whisper() -> Any:
    with _lock:
        if (loaded := sys.modules.get("faster_whisper")) is not None:
            return loaded
        with without():
            import faster_whisper as module
        return module


def ctranslate2() -> Any:
    faster_whisper()
    return sys.modules["ctranslate2"]
