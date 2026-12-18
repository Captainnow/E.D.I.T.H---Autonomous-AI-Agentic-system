"""One voice at a time, and a hard stop in well under 50 ms.

Audio goes out in 20 ms blocks through a callback stream. stop() aborts the
stream, which drops whatever is buffered, so a barge-in silences EDITH within
one block. A process-wide lock means two voices can never overlap.
"""

from __future__ import annotations

import threading

import numpy as np

BLOCK_MS = 20
VOICE_MUTEX = threading.Lock()  # the single-audio mutex


class Player:
    def __init__(self, stream_factory=None, lock: threading.Lock | None = None) -> None:
        self._factory = stream_factory or self._sd_stream
        self._lock = lock or VOICE_MUTEX
        self._stop = threading.Event()
        self._stream = None
        self.level = 0.0  # RMS of what is playing now (int16 scale), for the echo gate
        self.playing = False
        self.gain = 1.0  # duck() lowers it while EDITH checks whether you said her name

    @staticmethod
    def _sd_stream(sr: int, callback, finished):
        import sounddevice as sd

        return sd.OutputStream(
            samplerate=sr,
            channels=1,
            dtype="float32",
            blocksize=int(sr * BLOCK_MS / 1000),
            latency="low",
            callback=callback,
            finished_callback=finished,
        )

    def play(self, audio: np.ndarray, sr: int, alive=lambda: True) -> bool:
        """Blocks until the audio has played (True) or stop() cut it off (False).

        *alive* is checked every block too: the caller's "is this answer still wanted".
        """
        audio = np.asarray(audio, np.float32).reshape(-1)
        self._stop.clear()
        pos = 0
        done = threading.Event()

        def callback(out, n, _time, _status):
            nonlocal pos
            if self._stop.is_set() or not alive():
                out.fill(0)
                raise _abort()
            block = audio[pos : pos + n]
            out[: len(block), 0] = block * self.gain
            out[len(block) :, 0] = 0
            pos += n
            self.level = (
                float(np.sqrt(np.mean(block * block)) * 32768) if len(block) else 0.0
            )
            if pos >= len(audio):
                raise _complete()

        with self._lock:
            if self._stop.is_set() or not alive():
                return False
            self.playing = True
            try:
                self._stream = self._factory(sr, callback, done.set)
                self._stream.start()
                while not done.wait(0.01):
                    if self._stop.is_set() or not alive():
                        self._stream.abort()  # drops the buffer: silent within one block
                        break
                return not self._stop.is_set() and alive()
            finally:
                try:
                    if self._stream is not None:
                        self._stream.close()
                finally:
                    self._stream = None
                    self.playing = False
                    self.level = 0.0
                    self.gain = 1.0

    def duck(self, on: bool) -> None:
        """Quieter at once (next 20 ms block) while a voice is checked; back to full after."""
        self.gain = 0.2 if on else 1.0

    def stop(self) -> None:
        """Hard flush: callable from any thread; the playing audio ends at once."""
        self._stop.set()
        stream = self._stream
        if stream is not None:
            try:
                stream.abort()
            except Exception:
                pass

    def ready(self) -> None:
        """Allow the next play() after a stop()."""
        self._stop.clear()


def _abort():
    try:
        import sounddevice as sd

        return sd.CallbackAbort()
    except Exception:  # tests without PortAudio
        return _Stop()


def _complete():
    try:
        import sounddevice as sd

        return sd.CallbackStop()
    except Exception:
        return _Stop()


class _Stop(Exception):
    pass
