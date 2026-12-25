"""A sound that can start playing while the rest of it is still arriving.

The online voice sends its audio in small pieces, much faster than real time. Waiting
for the last piece before playing the first cost most of the gap before EDITH spoke.
"""

from __future__ import annotations

import threading

import numpy as np

SILENCE = 0.004  # quieter than this at the very start is dead air: skip it
KEEP_S = 0.02  # but keep this much before the first sound, so it doesn't click
START_S = 0.2  # buffered before playing, so a slow piece doesn't make her stutter


class LiveSound:
    def __init__(self, sr: int = 24000, aside: bool = False) -> None:
        self.sr = sr
        self.aside = aside  # "One moment, sir": not the answer, so not timed as one
        self._parts: list[np.ndarray] = []
        self._pos = 0  # samples of _parts[0] already played
        self._have = 0
        self._total = 0
        self._lead: np.ndarray | None = np.zeros(0, np.float32)
        self._cond = threading.Condition()
        self.closed = False

    @classmethod
    def of(cls, audio: np.ndarray, sr: int) -> "LiveSound":
        """A finished sound, played exactly as it is."""
        s = cls(sr)
        s._lead = None
        s.feed(np.asarray(audio, np.float32).reshape(-1))
        s.close()
        return s

    def feed(self, block: np.ndarray) -> None:
        block = np.asarray(block, np.float32).reshape(-1)
        if self._lead is not None:  # still in the silence before the first word
            lead = np.concatenate([self._lead, block])
            loud = np.flatnonzero(np.abs(lead) > SILENCE)
            keep = int(KEEP_S * self.sr)
            if not len(loud):
                self._lead = lead[-keep:]
                return
            block, self._lead = lead[max(0, loud[0] - keep) :], None
        if not len(block):
            return
        with self._cond:
            self._parts.append(block)
            self._have += len(block)
            self._total += len(block)
            self._cond.notify_all()

    def close(self) -> None:
        with self._cond:
            self.closed = True
            self._cond.notify_all()

    @property
    def empty(self) -> bool:
        """Closed without a single sound: the voice failed."""
        return self.closed and self._total == 0

    def wait_start(self, alive=lambda: True) -> bool:
        """Block until enough is buffered to start. False: failed, or no longer wanted."""
        need = int(START_S * self.sr)
        with self._cond:
            while not self.closed and self._have < need:
                if not alive():
                    return False
                self._cond.wait(0.05)
        return alive() and not self.empty

    def read(self, n: int) -> np.ndarray:
        """Up to n samples, without waiting. Fewer (or none) if they haven't arrived."""
        out: list[np.ndarray] = []
        with self._cond:
            while n > 0 and self._parts:
                part = self._parts[0][self._pos : self._pos + n]
                out.append(part)
                n -= len(part)
                self._have -= len(part)
                self._pos += len(part)
                if self._pos >= len(self._parts[0]):
                    self._parts.pop(0)
                    self._pos = 0
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    @property
    def finished(self) -> bool:
        with self._cond:
            return self.closed and not self._parts
