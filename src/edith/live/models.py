"""A heavy model that loads on first use and unloads after it has sat idle.

The desktop ears keep the tiny wake-word model resident (it listens all the time),
but the bigger speech-to-text model is only needed while you're talking to EDITH:
it is loaded on the first command and dropped after EDITH_STT_IDLE_MIN (5) quiet
minutes, giving its RAM back.
"""

from __future__ import annotations

import gc
import logging
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)


class Lazy:
    def __init__(
        self,
        load: Callable[[], Any],
        idle_s: float = 300.0,
        name: str = "model",
        clock=time.monotonic,
    ) -> None:
        self._load = load
        self.idle_s = idle_s
        self.name = name
        self.clock = clock
        self._obj: Any = None
        self._used = 0.0
        self._lock = threading.Lock()
        self.loads = 0

    def get(self) -> Any:
        with self._lock:
            if self._obj is None:
                t = time.perf_counter()
                self._obj = self._load()
                self.loads += 1
                log.info("Loaded %s in %.1f s", self.name, time.perf_counter() - t)
            self._used = self.clock()
            return self._obj

    @property
    def loaded(self) -> bool:
        return self._obj is not None

    def touch(self) -> None:
        self._used = self.clock()

    def sweep(self) -> bool:
        """Unload if idle for idle_s. True when it did. Call now and then."""
        with self._lock:
            if self._obj is None or self.clock() - self._used < self.idle_s:
                return False
            self._obj = None
        gc.collect()
        log.info("Unloaded %s after %.0f idle minutes", self.name, self.idle_s / 60)
        return True

    def warm(self) -> None:
        """Load in the background (e.g. the moment the wake word is heard)."""
        threading.Thread(target=self.get, daemon=True, name=f"warm-{self.name}").start()
