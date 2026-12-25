"""Listening and thinking at the same time (the PersonaPlex idea, for a pipeline).

A full-duplex model works on every 80 ms frame as it arrives, so when you stop talking
it already knows what you said. EDITH's Whisper needs a whole phrase, so the nearest
thing is this: the moment you go quiet, transcribe what there is so far while the pause
is still being judged. If you carry on, that text is thrown away; if you were done, it
is ready (or nearly) when the turn ends.
"""

from __future__ import annotations

import threading
from threading import Thread
from typing import Any, Callable

START_MS = 230  # this much quiet (3 mic blocks) starts it; less fires inside words


class EarlyText:
    """One transcription at a time; only the newest pause's text is ever returned."""

    def __init__(self, transcribe: Callable[[Any], str]) -> None:
        self._transcribe = transcribe
        self._turn = threading.Lock()  # Whisper runs one job at a time
        self._cond = threading.Condition()
        self._key: Any = None
        self._text: str | None = None
        self._done = False

    def start(self, key: Any, audio: Any) -> None:
        """Transcribe *audio* in the background; *key* names this pause."""
        with self._cond:
            if key == self._key:
                return
            self._key, self._text, self._done = key, None, False
        Thread(
            target=self._run, args=(key, audio), daemon=True, name="edith-early-text"
        ).start()

    def _run(self, key: Any, audio: Any) -> None:
        with self._turn:
            if key != self._key:
                return  # you spoke again while this one waited
            try:
                text = self._transcribe(audio)
            except Exception:  # noqa: BLE001 - the caller transcribes it the usual way
                text = None
        with self._cond:
            if key == self._key:
                self._text, self._done = text, True
                self._cond.notify_all()

    def peek(self, key: Any) -> str | None:
        """The text for this pause if it is ready, else None. Never waits."""
        with self._cond:
            return self._text if key == self._key and self._done else None

    def result(self, key: Any, timeout: float = 20.0) -> str | None:
        """Wait for this pause's text. None if it failed or belongs to another pause."""
        with self._cond:
            if key != self._key:
                return None
            self._cond.wait_for(lambda: self._done, timeout)
            return self._text if self._done else None
